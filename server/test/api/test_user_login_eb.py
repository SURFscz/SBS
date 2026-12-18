import urllib.parse
import uuid

import requests
from sqlalchemy import text

from server.auth.user_codes import UserCode
from server.db.db import db
from server.db.domain import UserNonce, ServiceAup, Service, User
from server.test.abstract_test import AbstractTest
from server.test.seed import (service_mail_entity_id,
                              service_wireless_entity_id, service_cloud_entity_id, sarah_nonce, user_sarah_name,
                              service_mail_name)
from server.test.seed import ssh_nonsense_key as ssh_key_from_seed


class TestUserLoginEB(AbstractTest):

    def test_authz_eb_missing_key(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=400,
                        body={"user_id": "urn:unknown",
                              "service_id": service_wireless_entity_id,
                              "issuer_id": "issuer.com"})
        message = res["message"]
        self.assertEqual("Missing key 'continue_url'", message)

    def test_authz_eb_unauthorized(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": "nope",
                                 "Content-Type": "application/json"},
                        response_status_code=403,
                        body={"user_id": "unknown",
                              "service_id": service_wireless_entity_id,
                              "issuer_id": "issuer.com"})
        self.assertTrue("Forbidden" in res["message"])

    def test_authz_eb_free_rider_service(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=200,
                        body={"user_id": "urn:collab:person:unknown",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_wireless_entity_id,
                              "issuer_id": "issuer.com"})
        msg = res["msg"]
        self.assertEqual("interrupt", msg)
        self.assertEqual(UserCode.NEW_FREE_RIDE_USER.name, res["message"])
        user_nonce = UserNonce.query.filter(UserNonce.nonce == res["nonce"]).one()
        self.assertEqual(user_nonce.error_status, UserCode.NEW_FREE_RIDE_USER.value)

    def test_authz_eb_user_not_connected(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=200,
                        body={"user_id": "urn:collab:person:example.com:mary",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_cloud_entity_id,
                              "issuer_id": "issuer.com"})
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(UserCode.SERVICE_NOT_CONNECTED.name, res["message"])
        user_nonce = UserNonce.query.filter(UserNonce.nonce == res["nonce"]).one()
        self.assertEqual(user_nonce.error_status, UserCode.SERVICE_NOT_CONNECTED.value)

    def test_authz_eb_unknown_service(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=200,
                        body={"user_id": "urn:sarah",
                              "eppn": "sarah@woods.io",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": "nope",
                              "issuer_id": "issuer.com"})
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(UserCode.SERVICE_UNKNOWN.name, res["message"])
        user_nonce = UserNonce.query.filter(UserNonce.nonce == res["nonce"]).one()
        self.assertEqual(user_nonce.error_status, UserCode.SERVICE_UNKNOWN.value)

    def test_authz_eb_unknown_user(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=200,
                        body={"user_id": "unknown",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_cloud_entity_id,
                              "issuer_id": "issuer.com"})
        self.assertEqual(UserCode.USER_UNKNOWN.name, res["message"])
        self.assertEqual("interrupt", res["msg"])

    def _authz_eb_crm_organisation(self, user_id, schac_home_organisation, issuer_id="issuer.com"):
        return self.post("/api/users/authz_eb",
                         headers={"Authorization": self.app.app_config.engine_block.api_token,
                                  "Content-Type": "application/json"},
                         response_status_code=200,
                         body={"user_id": user_id,
                               "eppn": "jdoe@uni-harderwijk.nl",
                               "email": ["fallback@uni-harderwijk.nl"],
                               "continue_url": "https://engine.surf.nl",
                               "service_id": service_cloud_entity_id,
                               "issuer_id": issuer_id,
                               "attributes": {
                                   "urn:mace:terena.org:attribute-def:schacHomeOrganization": [
                                       schac_home_organisation],
                                   "urn:mace:dir:attribute-def:givenName": ["Jane"],
                                   "urn:mace:dir:attribute-def:sn": ["Doe"],
                                   "urn:mace:dir:attribute-def:mail": ["jane.doe@uni-harderwijk.nl"],
                                   "urn:mace:dir:attribute-def:eduPersonScopedAffiliation": [
                                       "employee@uni-harderwijk.nl"],
                                   "urn:mace:dir:attribute-def:ou": ["Not stored"]
                               }})

    def test_authz_eb_unknown_user_crm_organisation(self):
        user_id = "urn:collab:person:uni-harderwijk.nl:jdoe"
        res = self._authz_eb_crm_organisation(user_id, "Uni-Harderwijk.nl")
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(UserCode.NEW_FREE_RIDE_USER.name, res["message"])

        user = User.query.filter(User.uid == user_id).one()
        self.assertEqual(user_id, user.collab_person_id)
        self.assertEqual("jdoe@uni-harderwijk.nl", user.eduperson_principal_name)
        self.assertEqual("uni-harderwijk.nl", user.schac_home_organisation)
        self.assertEqual("Jane", user.given_name)
        self.assertEqual("Doe", user.family_name)
        self.assertEqual("Jane Doe", user.name)
        self.assertEqual("jane.doe@uni-harderwijk.nl", user.email)
        self.assertEqual("employee@uni-harderwijk.nl", user.scoped_affiliation)
        self.assertEqual("jdoe", user.username)
        user_nonce = UserNonce.query.filter(UserNonce.nonce == res["nonce"]).one()
        self.assertEqual(user.id, user_nonce.user_id)

        # After the SRAM AUP is accepted in the interrupt flow, the user is authorized without a membership
        # (the cloud service has no service AUP)
        self.add_aup_to_user(user_id)
        res = self._authz_eb_crm_organisation(user_id, "uni-harderwijk.nl", issuer_id="https://idp.test")
        self.assertEqual("authorized", res["msg"])
        base_scope = self.app.app_config.base_scope
        attributes = res["attributes"]
        self.assertEqual([f"jdoe@{base_scope}"], attributes["urn:mace:surf.nl:attribute-def:voPersonExternalID"])
        self.assertEqual(["employee@uni-harderwijk.nl"],
                         attributes["urn:mace:surf.nl:attribute-def:voPersonExternalAffiliation"])

    def test_authz_eb_unknown_user_other_organisation(self):
        user_id = "urn:collab:person:example.org:jdoe"
        res = self._authz_eb_crm_organisation(user_id, "example.org")
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(UserCode.USER_UNKNOWN.name, res["message"])
        self.assertIsNone(User.query.filter(User.uid == user_id).first())

    def test_authz_eb_existing_user_schac_home_organisation_updated(self):
        # Mary is not a member of a collaboration connected to the service and is stored with another organisation,
        # without the sync she would be SERVICE_NOT_CONNECTED
        res = self._authz_eb_crm_organisation("urn:collab:person:example.com:mary", "uni-harderwijk.nl")
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(UserCode.SECOND_FA_REQUIRED.name, res["message"])
        mary = User.query.filter(User.uid == "urn:mary").one()
        self.assertEqual("uni-harderwijk.nl", mary.schac_home_organisation)
        # Only the schac_home_organisation is synced for existing users
        self.assertEqual("Mary Doe", mary.name)
        self.assertEqual("mary@example.org", mary.email)

    def _post_attributes_eb(self, nonce, response_status_code):
        return self.post("/api/users/attributes_eb", response_status_code=response_status_code,
                         headers={"Authorization": self.app.app_config.engine_block.api_token,
                                  "Content-Type": "application/json"},
                         body={"nonce": nonce})

    def _mary_cloud_nonce(self, user_code: UserCode):
        # Mary has no access to the cloud service, but has accepted the SRAM AUP and needs no MFA from this IdP
        self.add_aup_to_user("urn:mary")
        mary = User.query.filter(User.uid == "urn:mary").one()
        cloud = Service.query.filter(Service.entity_id == service_cloud_entity_id).one()
        nonce = str(uuid.uuid4())
        self.save_entity(UserNonce(user=mary, service=cloud, nonce=nonce, error_status=user_code.value,
                                   continue_url="https://engine.surf.nl", issuer_id="https://idp.test"))
        return nonce

    def test_attributes_eb_dead_end_nonce(self):
        # EB may call attributes_eb without the user visiting the interrupt, so a dead end must stay a dead end
        nonce = self._mary_cloud_nonce(UserCode.SERVICE_NOT_CONNECTED)
        res = self._post_attributes_eb(nonce, 403)
        self.assertIn(f"error_status {UserCode.SERVICE_NOT_CONNECTED.value} is not allowed", res["message"])

    def test_attributes_eb_no_access(self):
        nonce = self._mary_cloud_nonce(UserCode.AUP_NOT_AGREED)
        res = self._post_attributes_eb(nonce, 403)
        self.assertIn("has_user_access_to_service: False", res["message"])

    def test_attributes_eb_unknown_user_nonce(self):
        cloud = Service.query.filter(Service.entity_id == service_cloud_entity_id).one()
        nonce = str(uuid.uuid4())
        self.save_entity(UserNonce(service=cloud, nonce=nonce, error_status=UserCode.USER_UNKNOWN.value,
                                   continue_url="https://engine.surf.nl", issuer_id="https://idp.test",
                                   requested_user_id="urn:nope"))
        self._post_attributes_eb(nonce, 403)

    def test_expired_nonce(self):
        with db.engine.connect() as conn:
            with conn.begin():
                conn.execute(text("UPDATE user_nonces SET created_at = '2018-03-20 14:51:40' "
                                  f"WHERE nonce = '{sarah_nonce}'"))
        self._post_attributes_eb(sarah_nonce, 404)
        res = self.client.get("/api/users/interrupt", query_string={"nonce": sarah_nonce})
        self.assertEqual(404, res.status_code)

    def test_authz_eb_suspended_user_reactivated(self):
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        with db.engine.connect() as conn:
            with conn.begin():
                conn.execute(text("UPDATE users SET suspended = 1 WHERE uid = 'urn:sarah'"))
        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"user_id": "urn:sarah",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_mail_entity_id,
                              "issuer_id": "https://idp.test"})
        self.assertEqual("authorized", res["msg"])
        self.assertFalse(User.query.filter(User.uid == "urn:sarah").one().suspended)

    def test_authz_eb_interrupt(self):
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"user_id": "urn:sarah",
                              "eppn": "sarah@woods.io",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_mail_entity_id,
                              "issuer_id": "nope"})
        self.assertEqual(res["msg"], "interrupt")
        self.assertEqual(res["message"], UserCode.SECOND_FA_REQUIRED.name)
        nonce = res["nonce"]
        user_nonce = UserNonce.query.filter(UserNonce.nonce == nonce).one()
        self.assertEqual("urn:sarah", user_nonce.user.uid)

        # Check that user can't bypass the MFA enforcement
        error_res = self.post("/api/users/attributes_eb", response_status_code=403,
                              headers={"Authorization": self.app.app_config.engine_block.api_token,
                                       "Content-Type": "application/json"},
                              body={"nonce": nonce})
        self.assertTrue("user_requires_sram_mfa(user, nope): True" in error_res["message"])

    def test_authz_eb_service_aup(self):
        user = self.find_entity_by_name(User, user_sarah_name)
        service = self.find_entity_by_name(Service, service_mail_name)
        ServiceAup.query.filter(ServiceAup.user == user, ServiceAup.service == service).delete()
        db.session.commit()

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"user_id": "urn:sarah",
                              "eppn": "sarah@woods.io",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_mail_entity_id,
                              "issuer_id": "https://idp.test"})
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(res["message"], UserCode.SERVICE_AUP_NOT_AGREED.name)
        # Check that user can't bypass the service AUP enforcement
        nonce = res["nonce"]
        error_res = self.post("/api/users/attributes_eb", response_status_code=403,
                              headers={"Authorization": self.app.app_config.engine_block.api_token,
                                       "Content-Type": "application/json"},
                              body={"nonce": nonce})
        self.assertTrue("has_agreed_with(user, Mail Services): False" in error_res["message"])

    def test_authz_eb_sbs_aup(self):
        self.remove_aup_from_user("urn:sarah")
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"user_id": "urn:sarah",
                              "eppn": "sarah@woods.io",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": service_mail_entity_id,
                              "issuer_id": "https://idp.test"})
        self.assertEqual("interrupt", res["msg"])
        self.assertEqual(res["message"], UserCode.AUP_NOT_AGREED.name)

        # Check that user can't bypass the AUP enforcement
        nonce = res["nonce"]
        error_res = self.post("/api/users/attributes_eb", response_status_code=403,
                              headers={"Authorization": self.app.app_config.engine_block.api_token,
                                       "Content-Type": "application/json"},
                              body={"nonce": nonce})
        self.assertTrue("has_agreed_with_aup: False" in error_res["message"])

        # Now call attributes and ensure the aup is added
        self.add_aup_to_user("urn:sarah")
        nonce = res["nonce"]
        res = self.post("/api/users/attributes_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"nonce": nonce})
        self.assertEqual("authorized", res["msg"])
        user_nonce = UserNonce.query.filter(UserNonce.nonce == nonce).first()
        # UserNonce must be deleted after attributes are called
        self.assertIsNone(user_nonce)

    def test_authz_eb_authorized(self):
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        body = {"user_id": "urn:sarah",
                "eppn": "nonexisting:eppn",
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])
        self.assertEqual(res["attributes"]['urn:mace:surf.nl:attribute-def:ssh-key'], [ssh_key_from_seed])
        self.assertIn(
            'urn:example:sbs:group:uniharderwijk',
            res["attributes"]['urn:mace:dir:attribute-def:eduPersonEntitlement']
        )

    def test_authz_eb_authorized_with_eppn(self):
        self.add_service_aup_to_user("urn:john", service_mail_entity_id)
        body = {"user_id": "nonexisting:userid",
                "eppn": "john@woods.io",
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])

    def test_authz_eb_authorized_with_external_subject_id(self):
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        body = {"user_id": "nonexisting:userid",
                "eppn": "nonexisting:eppn",
                "attributes": {
                    "urn:oasis:names:tc:SAML:attribute:subject-id": [
                        "urn:sarah"
                    ],
                },
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])

    def test_authz_eb_authorized_with_emails(self):
        self.add_service_aup_to_user("urn:john", service_mail_entity_id)
        body = {"user_id": "nonexisting:userid",
                "eppn": "nonexisting:eppn",
                "email": ["unknown@email.nl", "john@example.org"],
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])

    def test_authz_eb_authorized_with_first_of_emails(self):
        self.add_service_aup_to_user("urn:john", service_mail_entity_id)
        body = {"user_id": "nonexisting:userid",
                "eppn": "nonexisting:eppn",
                "email": ["john@example.org", "unknown@email.nl"],
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])

    def test_authz_eb_authorized_with_upstream_subject_id(self):
        self.add_service_aup_to_user("urn:sarah", service_mail_entity_id)
        body = {"user_id": "nonexisting:userid",
                "eppn": "nonexisting:eppn",
                "attributes": {
                    "urn:oasis:names:tc:SAML:attribute:subject-id": [
                        "urn:sarah"
                    ],
                },
                "continue_url": "https://engine.surf.nl",
                "service_id": service_mail_entity_id,
                "issuer_id": "https://idp.test"}

        res = self.post("/api/users/authz_eb", response_status_code=200,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body=body)
        self.assertEqual("authorized", res["msg"])

    def test_authz_eb_sbs_login(self):
        res = self.post("/api/users/authz_eb",
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        response_status_code=200,
                        body={"user_id": "urn:unknown",
                              "continue_url": "https://engine.surf.nl",
                              "service_id": "sram",
                              "issuer_id": "issuer.com"})
        msg = res["msg"]
        self.assertEqual("authorized", msg)
        self.assertEqual(0, len(res["attributes"]))

    def test_interrupt_eb(self):
        user_nonce = UserNonce.query.filter(UserNonce.nonce == sarah_nonce).one()
        with requests.Session():
            res = self.client.get("/api/users/interrupt",
                                  query_string={"nonce": user_nonce.nonce})
            parameters = {
                "dummy": "value",
                "service_name": "Cloud",
                "service_id": user_nonce.service.uuid4,
                "continue_url": user_nonce.continue_url,
                "entity_id": service_cloud_entity_id,
                "issuer_id": None,
                "user_id": user_nonce.user.uid,
                "error_status": user_nonce.error_status,
                "eb_toggle": True
            }
            args = urllib.parse.urlencode(parameters)

            self.assertEqual(f"http://localhost:3000/interrupt?{args}",
                             res.location)

            # Now verify that a call to me returns the correct user, e.g. sarah
            user = self.client.get("/api/users/me", ).json
            self.assertFalse(user.get("admin"))
            self.assertFalse(user.get("guest"))
            self.assertFalse(user.get("second_factor_auth"))
            self.assertFalse(user.get("second_factor_confirmed"))
            self.assertEqual("urn:sarah", user.get("uid"))
            self.assertEqual("sarah@uni-franeker.nl", user.get("email"))

    def test_interrupt_eb_dead_end(self):
        user_nonce = UserNonce(continue_url="https://engine.surf.nl", nonce=str(uuid.uuid4()),
                               error_status=UserCode.SERVICE_UNKNOWN.value, issuer_id="https://eb",
                               requested_service_entity_id="https://cloud", requested_user_id="urn:nope")
        self.save_entity(user_nonce)
        with requests.Session():
            res = self.client.get("/api/users/interrupt",
                                  query_string={"nonce": user_nonce.nonce})
            parameters = {
                "dummy": "value",
                "service_name": user_nonce.requested_service_entity_id,
                "service_id": None,
                "continue_url": user_nonce.continue_url,
                "entity_id": user_nonce.requested_service_entity_id,
                "issuer_id": user_nonce.issuer_id,
                "user_id": user_nonce.requested_user_id,
                "error_status": user_nonce.error_status,
                "eb_toggle": True
            }
            args = urllib.parse.urlencode(parameters)

            self.assertEqual(f"http://localhost:3000/service-denied?{args}",
                             res.location)

            # Now verify that a call to me returns the none user
            user = self.client.get("/api/users/me", ).json
            self.assertFalse(user.get("admin"))
            self.assertTrue(user.get("guest"))
            self.assertIsNotNone(user.get("uid"))

    def test_authz_eb_nonce_not_found(self):
        res = self.post("/api/users/attributes_eb",
                        response_status_code=404,
                        headers={"Authorization": self.app.app_config.engine_block.api_token,
                                 "Content-Type": "application/json"},
                        body={"nonce": "nope"})
        self.assertTrue("No user_nonce found for nonce nope" in res["message"])

    def test_interrupt_nonce_not_found(self):
        res = self.client.get("/api/users/interrupt",
                              query_string={"nonce": "bogus"})
        self.assertEqual(404, res.status_code)
