from server.db.db import db
from server.db.domain import Collaboration, CollaborationRequest, Group, Organisation, Service, ServiceGroup, Unit, \
    User, UserToken
from server.test.abstract_test import AbstractTest
from server.test.seed import co_ai_computing_name, co_research_name, collaboration_request_name, \
    group_ai_researchers, schac_home_organisation_unihar, service_cloud_name, service_group_mail_name, unifra_name, \
    unifra_unit_cloud_name, unihard_name, unihard_unit_research_name, unihard_unit_support_name, user_john_name


class TestObjectOwnership(AbstractTest):
    """Identifiers in a request body must never give access to objects the user is not authorized for"""

    def _new_collaboration(self, organisation_name, **kwargs):
        organisation = self.find_entity_by_name(Organisation, organisation_name)
        return {"name": "Takeover", "short_name": "takeover", "description": "takeover",
                "organisation_id": organisation.id, **kwargs}

    def _collaboration_state(self, name):
        collaboration = self.find_entity_by_name(Collaboration, name)
        return (collaboration.id, collaboration.identifier, collaboration.organisation_id,
                sorted(m.user_id for m in collaboration.collaboration_memberships))

    def test_request_collaboration_existing_id(self):
        state = self._collaboration_state(co_research_name)

        self.login("urn:james", schac_home_organisation_unihar)
        res = self.post("/api/collaboration_requests", with_basic_auth=False,
                        body=self._new_collaboration(unihard_name, id=state[0]))

        self.assertNotEqual(state[0], res["id"])
        self.assertEqual(state, self._collaboration_state(co_research_name))

    def test_request_collaboration_other_organisation(self):
        self.login("urn:james", schac_home_organisation_unihar)
        self.post("/api/collaboration_requests", with_basic_auth=False, response_status_code=403,
                  body=self._new_collaboration(unifra_name))
        self.assertIsNone(Collaboration.query.filter(Collaboration.name == "Takeover").first())

    def test_request_collaboration_member_organisation_no_auto_create(self):
        # Paul is manager of unifra, but automatic creation is only for users of the schac_home_organisation
        organisation = self.find_entity_by_name(Organisation, unifra_name)
        organisation.collaboration_creation_allowed = True
        self.save_entity(organisation)

        self.login("urn:paul", schac_home_organisation_unihar)
        res = self.post("/api/collaboration_requests", with_basic_auth=False,
                        body=self._new_collaboration(unifra_name))
        self.assertEqual("open", res["status"])
        self.assertIsNone(Collaboration.query.filter(Collaboration.name == "Takeover").first())

    def test_request_collaboration_existing_request_id(self):
        organisation = self.find_entity_by_name(Organisation, unihard_name)
        organisation.collaboration_creation_allowed = False
        self.save_entity(organisation)
        request_id = self.find_entity_by_name(CollaborationRequest, collaboration_request_name).id

        self.login("urn:james", schac_home_organisation_unihar)
        res = self.post("/api/collaboration_requests", with_basic_auth=False,
                        body=self._new_collaboration(unihard_name, id=request_id))

        self.assertNotEqual(request_id, res["id"])
        self.assertEqual("urn:peter", db.session.get(CollaborationRequest, request_id).requester.uid)

    def test_request_collaboration_does_not_move_unit(self):
        other_organisation_id = self.find_entity_by_name(Organisation, unifra_name).id
        unit = self.find_entity_by_name(Unit, unihard_unit_research_name)
        unit_id, organisation_id = unit.id, unit.organisation_id

        self.login("urn:james", schac_home_organisation_unihar)
        units = [{"id": unit_id, "name": unihard_unit_research_name, "organisation_id": other_organisation_id}]
        self.post("/api/collaboration_requests", with_basic_auth=False,
                  body=self._new_collaboration(unihard_name, units=units))

        self.assertEqual(organisation_id, db.session.get(Unit, unit_id).organisation_id)

    def test_approve_collaboration_request_other_organisation(self):
        collaboration_request = self.find_entity_by_name(CollaborationRequest, collaboration_request_name)
        organisation_id = collaboration_request.organisation_id

        self.login("urn:paul")
        res = self.put(f"/api/collaboration_requests/approve/{collaboration_request.id}", with_basic_auth=False,
                       body=self._new_collaboration(unifra_name))

        self.assertEqual(organisation_id, res["organisation_id"])

    def test_update_collaboration_identifier(self):
        victim_identifier = self.find_entity_by_name(Collaboration, co_ai_computing_name).identifier
        state = self._collaboration_state(co_research_name)

        self.login("urn:sarah")
        body = self.get(f"/api/collaborations/{state[0]}", with_basic_auth=False)
        body["identifier"] = victim_identifier
        body.pop("tags")
        self.put("/api/collaborations", body=body, with_basic_auth=False)

        self.assertEqual(state, self._collaboration_state(co_research_name))

    def _group_state(self):
        group = self.find_entity_by_name(Group, group_ai_researchers)
        return (group.id, group.identifier, group.collaboration_id, group.service_group_id,
                sorted(m.id for m in group.collaboration_memberships))

    def _group_body(self, **kwargs):
        collaboration = self.find_entity_by_name(Collaboration, co_research_name)
        return {"name": "Takeover", "short_name": "takeover", "description": "takeover",
                "auto_provision_members": False, "collaboration_id": collaboration.id, **kwargs}

    def test_save_group_existing_id(self):
        state = self._group_state()
        self.login("urn:sarah")
        self.post("/api/groups", body=self._group_body(id=state[0]), with_basic_auth=False)
        self.assertEqual(state, self._group_state())

    def test_save_group_service_group(self):
        service_group_id = self.find_entity_by_name(ServiceGroup, service_group_mail_name).id
        self.login("urn:sarah")
        res = self.post("/api/groups", body=self._group_body(service_group_id=service_group_id),
                        with_basic_auth=False)
        self.assertIsNone(res["service_group_id"])

    def test_update_group_other_collaboration(self):
        state = self._group_state()
        self.login("urn:sarah")
        self.put("/api/groups", body=self._group_body(id=state[0], identifier=state[1]),
                 with_basic_auth=False, response_status_code=403)
        self.assertEqual(state, self._group_state())

    def test_update_group_server_owned_fields(self):
        victim_identifier = self._group_state()[1]
        service_group_id = self.find_entity_by_name(ServiceGroup, service_group_mail_name).id
        self.login("urn:sarah")
        group = self.post("/api/groups", body=self._group_body(), with_basic_auth=False)
        res = self.put("/api/groups", with_basic_auth=False,
                       body=self._group_body(id=group["id"], identifier=victim_identifier,
                                             service_group_id=service_group_id))
        self.assertEqual(group["identifier"], res["identifier"])
        self.assertIsNone(res["service_group_id"])

    def _service_group_body(self):
        service_group = self.find_entity_by_name(ServiceGroup, service_group_mail_name)
        service = self.find_entity_by_name(Service, service_cloud_name)
        return service_group.service_id, {"id": service_group.id, "name": "Takeover", "short_name": "takeover",
                                          "description": "takeover", "auto_provision_members": False,
                                          "service_id": service.id}

    def test_save_service_group_existing_id(self):
        service_id, body = self._service_group_body()
        self.login("urn:james")
        self.post("/api/servicegroups", body=body, with_basic_auth=False)
        self.assertEqual(service_id, db.session.get(ServiceGroup, body["id"]).service_id)

    def test_update_service_group_other_service(self):
        service_id, body = self._service_group_body()
        self.login("urn:james")
        self.put("/api/servicegroups", body=body, with_basic_auth=False, response_status_code=403)
        self.assertEqual(service_id, db.session.get(ServiceGroup, body["id"]).service_id)

    def _save_api_key(self, response_status_code, **kwargs):
        organisation_id = self.find_entity_by_name(Organisation, unifra_name).id
        self.login("urn:jane")
        secret = self.get("/api/api_keys", with_basic_auth=False)["value"]
        return self.post("/api/api_keys", with_basic_auth=False, response_status_code=response_status_code,
                         body={"organisation_id": organisation_id, "hashed_secret": secret,
                               "description": "takeover", **kwargs})

    def test_api_key_unit_other_organisation(self):
        unit = self.find_entity_by_name(Unit, unihard_unit_research_name)
        unit_id, organisation_id = unit.id, unit.organisation_id
        self._save_api_key(400, units=[{"id": unit_id, "name": "takeover"}])

        unit = db.session.get(Unit, unit_id)
        self.assertEqual((unihard_unit_research_name, organisation_id), (unit.name, unit.organisation_id))

    def test_api_key_nested_collaboration(self):
        state = self._collaboration_state(co_ai_computing_name)
        unit = self.find_entity_by_name(Unit, unifra_unit_cloud_name)
        organisation_id = self.find_entity_by_name(Organisation, unifra_name).id
        self._save_api_key(201, units=[{"id": unit.id, "name": unit.name, "collaborations": [
            {"id": state[0], "organisation_id": organisation_id}]}])
        self.assertEqual(state, self._collaboration_state(co_ai_computing_name))

    def _update_organisation(self, change):
        organisation_id = self.find_entity_by_name(Organisation, unifra_name).id
        self.login("urn:jane")
        body = self.get(f"/api/organisations/{organisation_id}", with_basic_auth=False)
        change(body)
        self.put("/api/organisations", body=body, with_basic_auth=False, response_status_code=400)

    def test_update_organisation_unit_other_organisation(self):
        unit = self.find_entity_by_name(Unit, unihard_unit_support_name)
        unit_id, organisation_id = unit.id, unit.organisation_id
        self._update_organisation(lambda body: body["units"].append({"id": unit_id, "name": "takeover"}))
        self.assertEqual(organisation_id, db.session.get(Unit, unit_id).organisation_id)

    def test_update_organisation_nested_tag_unit_other_organisation(self):
        unit_id = self.find_entity_by_name(Unit, unihard_unit_support_name).id
        self._update_organisation(lambda body: body.update({"tags": [
            {"tag_value": "takeover", "is_default": True, "units": [{"id": unit_id, "name": "takeover"}]}]}))
        self.assertEqual(unihard_unit_support_name, db.session.get(Unit, unit_id).name)

    def _user_token_body(self):
        user_token = UserToken.query.filter(UserToken.user.has(User.uid == "urn:sarah")).one()
        user = self.find_entity_by_name(User, user_john_name)
        service = self.find_entity_by_name(Service, service_cloud_name)
        return {"id": user_token.id, "name": "takeover", "user_id": user.id, "service_id": service.id}

    def test_save_user_token_existing_id(self):
        body = self._user_token_body()
        self.login("urn:john")
        body["hashed_token"] = self.get("/api/user_tokens/generate_token", with_basic_auth=False)["value"]
        self.post("/api/user_tokens", body=body, with_basic_auth=False)
        self.assertEqual("urn:sarah", db.session.get(UserToken, body["id"]).user.uid)

    def test_update_user_token_other_user(self):
        body = self._user_token_body()
        self.login("urn:john")
        self.put("/api/user_tokens", body=body, with_basic_auth=False, response_status_code=403)
        self.put("/api/user_tokens/renew_lease", body=body, with_basic_auth=False, response_status_code=403)
        self.assertNotEqual("takeover", db.session.get(UserToken, body["id"]).name)
