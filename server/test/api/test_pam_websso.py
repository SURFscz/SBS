from datetime import timedelta

import requests

from server.api.pam_websso import MAX_PIN_ATTEMPTS, _claim_pin_attempt
from server.db.db import db
from server.db.domain import PamSSOSession, User, Service, Group, CollaborationMembership
from server.test.abstract_test import AbstractTest
from server.test.seed import pam_session_id, service_storage_name, service_storage_token, \
    pam_invalid_service_session_id, user_roger_name, service_storage_abbreviation, group_science_name
from server.tools import dt_now


class TestPamWebSSO(AbstractTest):

    def test_get(self):
        res = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)
        self.assertEqual(res["service"]["name"], service_storage_name)
        self.assertFalse("validation" in res)

    def test_get_invalid_short_name(self):
        self.get(f"/pam-weblogin/nope/{pam_session_id}", with_basic_auth=False, response_status_code=403)

    def test_get_404(self):
        self.get("/pam-weblogin/storage/nope", with_basic_auth=False, response_status_code=404)

    def test_get_with_pin(self):
        self.login("urn:peter")
        res = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)
        self.assertEqual(service_storage_name, res["service"]["name"])
        self.assertEqual("1234", res["pin"])
        self.assertEqual("SUCCESS", res["validation"]["result"])
        # Second time is not allowed
        self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False, response_status_code=403)

    def test_get_status(self):
        self.login("urn:peter")
        res = self.get(f"/pam-weblogin/status/success/{pam_session_id}", with_basic_auth=False)
        self.assertFalse(res)
        PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).delete()
        res = self.get(f"/pam-weblogin/status/success/{pam_session_id}", with_basic_auth=False)
        self.assertTrue(res)

    def test_get_session_different_user(self):
        self.login("urn:sarah")
        res = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)
        self.assertEqual("FAIL", res["validation"]["result"])

    def test_check_pin_no_service_access(self):
        self.login("urn:james")
        res = self.get(f"/pam-weblogin/storage/{pam_invalid_service_session_id}", with_basic_auth=False)
        self.assertEqual("FAIL", res["validation"]["result"])

    def test_get_expired(self):
        self.expire_pam_session(pam_session_id)
        self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False, response_status_code=404)

    def test_start(self):
        res = self.post("/pam-weblogin/start",
                        body={"user_id": "roger@example.org",
                              "attribute": "email",
                              "cache_duration": 5 * 60},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertEqual(res["result"], "OK")
        self.assertEqual(res["cached"], False)
        challenge = f"Get a verification code via: {self.app.app_config.base_url}/weblogin/storage/{res['session_id']}"
        self.assertTrue(challenge in res["challenge"])

        res = self.get(f"/pam-weblogin/storage/{res['session_id']}", with_basic_auth=False)
        self.assertEqual(res["service"]["name"], service_storage_name)

    def test_start_without_user(self):
        res = self.post("/pam-weblogin/start",
                        body={"cache_duration": 5 * 60},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertEqual(res["result"], "OK")
        self.assertEqual(res["cached"], False)
        challenge = f"Get a verification code via: {self.app.app_config.base_url}/weblogin/storage/{res['session_id']}"
        self.assertTrue(challenge in res["challenge"])

        res = self.get(f"/pam-weblogin/storage/{res['session_id']}", with_basic_auth=False)
        self.assertEqual(res["service"]["name"], service_storage_name)

    def test_start_404(self):
        self.post("/pam-weblogin/start",
                  body={"user_id": "nope",
                        "attribute": "email",
                        "cache_duration": 5 * 60},
                  headers={"Authorization": f"bearer {service_storage_token}"},
                  with_basic_auth=False,
                  response_status_code=404)

    def test_start_denied(self):
        self.post("/pam-weblogin/start",
                  body={"user_id": "john@example.org",
                        "attribute": "email",
                        "cache_duration": 5 * 60},
                  headers={"Authorization": f"bearer {service_storage_token}"},
                  with_basic_auth=False,
                  response_status_code=404)

    def test_start_cached_login(self):
        self.login_user_2fa("urn:roger")
        roger = self.find_entity_by_name(User, user_roger_name)
        roger.pam_last_login_date = dt_now()
        db.session.merge(roger)
        db.session.commit()

        res = self.post("/pam-weblogin/start",
                        body={"user_id": "roger@example.org",
                              "attribute": "email",
                              "cache_duration": 5 * 60},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertTrue(res["cached"])

    def test_check_pin_fail(self):
        with requests.Session():
            response = self.client.post("/pam-weblogin/check-pin",
                                        headers={"Authorization": f"bearer {service_storage_token}"},
                                        data="faulty")
            res = response.json
            self.assertEqual("FAIL", res["result"])

    def test_check_pin_no_challenge(self):
        self.login("urn:peter", user_info={"name": "urn:peter"})
        res = self.post("/pam-weblogin/check-pin",
                        body={"nope": "nope"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("FAIL", res["result"])

    def test_check_pin_no_user(self):
        pam_sso_session = PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).one()
        pam_sso_session.user = None
        self.save_entity(pam_sso_session)

        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": "1234"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("FAIL", res["result"])

    def _start(self, body=None):
        return self.post("/pam-weblogin/start",
                         body=body or {"user_id": "urn:peter", "attribute": "uid"},
                         with_basic_auth=False,
                         headers={"Authorization": f"bearer {service_storage_token}"})

    def _check_pin(self, session_id, pin):
        return self.post("/pam-weblogin/check-pin",
                         body={"session_id": session_id, "pin": pin},
                         with_basic_auth=False,
                         headers={"Authorization": f"bearer {service_storage_token}"})

    def test_start_pin_format(self):
        session_id = self._start()["session_id"]
        pam_sso_session = PamSSOSession.query.filter(PamSSOSession.session_id == session_id).one()
        self.assertRegex(pam_sso_session.pin, "^[0-9]{4}$")

    def test_check_pin_not_shown(self):
        # Without the victim opening the link, even the correct PIN is useless
        res = self._check_pin(pam_session_id, "1234")
        self.assertEqual("FAIL", res["result"])
        self.assertNotIn("username", res)

        # These guesses do not count, the user can still finish the login
        for _ in range(MAX_PIN_ATTEMPTS):
            self.assertEqual("FAIL", self._check_pin(pam_session_id, "nope")["result"])
        self.login("urn:peter")
        pin = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)["pin"]
        self.assertEqual("SUCCESS", self._check_pin(pam_session_id, pin)["result"])

    def test_check_pin_max_attempts(self):
        self.login("urn:peter")
        pin = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)["pin"]
        for _ in range(MAX_PIN_ATTEMPTS):
            self.assertEqual("FAIL", self._check_pin(pam_session_id, "nope")["result"])

        # The correct PIN is no longer accepted
        res = self._check_pin(pam_session_id, pin)
        self.assertEqual("TIMEOUT", res["result"])
        self.assertNotIn("username", res)
        # The browser polls this endpoint and must not report a successful login
        self.assertFalse(self.get(f"/pam-weblogin/status/success/{pam_session_id}", with_basic_auth=False))

        # The user is not locked out and can log in with a new session
        session_id = self._start()["session_id"]
        pin = self.get(f"/pam-weblogin/storage/{session_id}", with_basic_auth=False)["pin"]
        self.assertEqual("SUCCESS", self._check_pin(session_id, pin)["result"])

    def test_check_pin_last_attempt(self):
        self.login("urn:peter")
        pin = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)["pin"]
        for _ in range(MAX_PIN_ATTEMPTS - 1):
            self.assertEqual("FAIL", self._check_pin(pam_session_id, "nope")["result"])
        self.assertEqual("SUCCESS", self._check_pin(pam_session_id, pin)["result"])

    def test_claim_pin_attempt_ignores_stale_counter(self):
        # A parallel request holds an instance that was loaded before the attempts were used
        pam_sso_session = PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).one()
        claims = [_claim_pin_attempt(pam_sso_session) for _ in range(MAX_PIN_ATTEMPTS + 1)]
        self.assertEqual([True] * MAX_PIN_ATTEMPTS + [False], claims)

    def test_check_pin_success(self):
        self.login("urn:peter", user_info={"name": "urn:peter"})
        self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)

        # Peter is a member of ufra_research (linked to storage) but not of its groups by default.
        # Add him to Science only — the response must not include other CO groups.
        peter = self.find_entity_by_name(User, "urn:peter")
        membership = CollaborationMembership.query.filter(
            CollaborationMembership.user_id == peter.id).one()
        science = self.find_entity_by_name(Group, group_science_name)
        science.collaboration_memberships.append(membership)
        self.save_entity(science)

        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": "1234"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("SUCCESS", res["result"])
        self.assertEqual("peter", res["username"])
        self.assertEqual(1, len(res["collaborations"]))
        self.assertEqual(1, len(res["groups"]))
        self.assertEqual("science", res["groups"][0]["short_name"])
        # The session must be removed
        self.get(f"/pam-weblogin/{pam_session_id}", with_basic_auth=False, response_status_code=404)
        peter = self.find_entity_by_name(User, "urn:peter")
        self.assertIsNotNone(peter.pam_last_login_date)

        service = self.find_entity_by_name(Service, service_storage_name)
        collaborations = [cm.collaboration for cm in peter.collaboration_memberships if
                          service in cm.collaboration.services]
        self.assertEqual(1, len(collaborations))
        self.assertIsNotNone(collaborations[0].last_activity_date)

    def test_check_pin_other_service(self):
        # The seeded session belongs to the storage service, move it to another service
        other_service = Service.query.filter(Service.name != service_storage_name).first()
        pam_sso_session = PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).one()
        pam_sso_session.service_id = other_service.id
        self.save_entity(pam_sso_session)

        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": "1234"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("TIMEOUT", res["result"])
        self.assertNotIn("username", res)
        self.assertEqual(1, PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).count())

    def test_check_pin_wrong_pin(self):
        self.login("urn:peter")
        self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)
        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": "nope"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("FAIL", res["result"])

    def test_check_pin_time_out(self):
        self.login("urn:peter")
        pam_sso_session = PamSSOSession.query.filter(PamSSOSession.session_id == pam_session_id).one()
        pam_sso_session.created_at = dt_now() - timedelta(days=500)
        db.session.merge(pam_sso_session)
        db.session.commit()

        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": "1234"},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("TIMEOUT", res["result"])

    def test_ssh_keys(self):
        res = self.get("/pam-weblogin/ssh_keys", with_basic_auth=False,
                       headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual(1, len(res))
        self.assertEqual("some-lame-key", res[0])

    def test_anonymous_pam_websso_login_flow(self):
        res = self.post("/pam-weblogin/start",
                        body={},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        pam_session_id = res["session_id"]
        self.assertEqual(res["result"], "OK")

        self.login("urn:peter")
        res = self.get(f"/pam-weblogin/storage/{pam_session_id}", with_basic_auth=False)
        pin = res["pin"]
        self.assertEqual(res["service"]["name"], service_storage_name)

        res = self.post("/pam-weblogin/check-pin",
                        body={"session_id": pam_session_id,
                              "pin": pin},
                        with_basic_auth=False,
                        headers={"Authorization": f"bearer {service_storage_token}"})
        self.assertEqual("SUCCESS", res["result"])
        self.assertEqual("peter", res["username"])

    def test_full_pam_flow(self):
        self.login("urn:peter")
        # SSH server starts pam weblogin SSO flow by calling the start endpoint with the api token
        # Peter should have access to the storage service by being a member of the ufra_research collaboration
        session_response = self.post("/pam-weblogin/start",
                                        body={"user_id": "urn:peter",
                                                "attribute": "uid"},
                                        with_basic_auth=False,
                                        headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertEqual(session_response["result"], 'OK')

        session_id = session_response["session_id"]

        # User has clicked the given URL and calls the find_by_session_id endpoint
        pin_retrieval = self.get(f"/pam-weblogin/{service_storage_abbreviation}/{session_id}")

        # Since Peter has logged in and calls the backend with the session id linked to his user,
        # a correct pin is returned
        pin = pin_retrieval["pin"]
        pin_checking = self.post("/pam-weblogin/check-pin",
                                    body={"session_id": session_id,
                                            "pin": pin},
                                    with_basic_auth=False,
                                    headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertTrue(pin_checking["collaborations"])

    def test_full_pam_flow_with_wrong_user(self):
        self.login("urn:hannibal")
        # SSH server starts pam weblogin SSO flow by calling the start endpoint with the api token for user Peter
        session_response = self.post("/pam-weblogin/start",
                                        body={"user_id": "urn:peter",
                                                "attribute": "uid"},
                                        with_basic_auth=False,
                                        headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertEqual(session_response["result"], 'OK')

        session_id = session_response["session_id"]

        # User has clicked the given URL and calls the find_by_session_id endpoint
        pin_retrieval = self.get(f"/pam-weblogin/{service_storage_abbreviation}/{session_id}")

        # Since Hannibal has logged in and calls the backend with the session id linked to another user,
        # no pin is returned
        pin = pin_retrieval["pin"]
        self.assertFalse(pin)

        pin_checking = self.post("/pam-weblogin/check-pin",
                                    body={"session_id": session_id,
                                            "pin": pin},
                                    with_basic_auth=False,
                                    headers={"Authorization": f"bearer {service_storage_token}"})

        self.assertEqual(pin_checking["result"], 'FAIL')
