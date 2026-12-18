import datetime

from server.auth.user_codes import UserCode
from server.cron.orphan_users import delete_orphan_users
from server.db.audit_mixin import AuditLog, ACTION_CREATE
from server.db.db import db
from server.db.domain import User, Service
from server.test.abstract_test import AbstractTest
from server.test.seed import user_jane_name, user_james_name, service_cloud_entity_id, service_wireless_entity_id
from server.tools import dt_now


class TestOrphanUsers(AbstractTest):

    def test_schedule(self):
        # insert some activity to test the assertion as audit logs are emptied before the test
        jane = self.find_entity_by_name(User, user_jane_name)
        james = self.find_entity_by_name(User, user_james_name)
        audit_log_jane = AuditLog(jane.id, None, None, "collaboration_memberships", None,
                                  None, None, None, ACTION_CREATE, None,
                                  None)
        audit_log_james = AuditLog(None, None, james.id, "users", None,
                                   None, None, None, ACTION_CREATE, None,
                                   None)
        db.session.merge(audit_log_jane)
        db.session.merge(audit_log_james)
        db.session.commit()

        mail = self.app.mail
        with mail.record_messages() as outbox:
            results = delete_orphan_users(self.app)

            self.assertEqual(1, len(outbox))
            self.assertTrue("urn:mary" in outbox[0].html)
            self.assertTrue("urn:james" in outbox[0].html)

            self.assertFalse("urn:peter" in outbox[0].html)
            self.assertFalse("urn:jane" in outbox[0].html)

            self.assertEqual(17, len(results["orphan_users"]))

            results = delete_orphan_users(self.app)
            self.assertEqual(0, len(results["orphan_users"]))

    def test_system_orphan_users(self):
        results = self.put("/api/system/orphan_users")
        self.assertEqual(18, len(results["orphan_users"]))

    def _login_eb(self, user_id, service_entity_id):
        return self.post("/api/users/authz_eb",
                         headers={"Authorization": self.app.app_config.engine_block.api_token,
                                  "Content-Type": "application/json"},
                         response_status_code=200,
                         body={"user_id": user_id,
                               "eppn": "jdoe@uni-harderwijk.nl",
                               "continue_url": "https://engine.surf.nl",
                               "service_id": service_entity_id,
                               "issuer_id": "https://idp.test",
                               "attributes": {
                                   "urn:mace:terena.org:attribute-def:schacHomeOrganization": ["uni-harderwijk.nl"],
                                   "urn:mace:dir:attribute-def:givenName": ["Jane"],
                                   "urn:mace:dir:attribute-def:sn": ["Doe"],
                                   "urn:mace:dir:attribute-def:mail": ["jane.doe@uni-harderwijk.nl"]
                               }})

    def _provision_and_login_eb(self, user_id, service_entity_id):
        res = self._login_eb(user_id, service_entity_id)
        self.assertEqual(UserCode.NEW_FREE_RIDE_USER.name, res["message"])
        # The SRAM AUP is accepted in the interrupt flow, the next login is authorized without any membership
        self.add_aup_to_user(user_id)
        res = self._login_eb(user_id, service_entity_id)
        self.assertEqual("authorized", res["msg"])

    @staticmethod
    def _backdate_user(user_id, created_days_ago, last_login_days_ago=None):
        user = User.query.filter(User.uid == user_id).one()
        user.created_at = dt_now() - datetime.timedelta(days=created_days_ago)
        if last_login_days_ago is not None:
            user.last_login_date = dt_now() - datetime.timedelta(days=last_login_days_ago)
        db.session.merge(user)
        db.session.commit()

    def _delete_orphan_users(self, delete_days_threshold=30):
        orphan_users_config = self.app.app_config.orphan_users
        original_threshold = orphan_users_config.delete_days_threshold
        orphan_users_config.delete_days_threshold = delete_days_threshold
        try:
            return delete_orphan_users(self.app)
        finally:
            orphan_users_config.delete_days_threshold = original_threshold

    def test_crm_organisation_user_with_recent_login_is_kept(self):
        # The cloud service allows users of its CRM organisation and has no service AUP
        user_id = "urn:collab:person:uni-harderwijk.nl:jdoe"
        self._provision_and_login_eb(user_id, service_cloud_entity_id)
        self._backdate_user(user_id, created_days_ago=60)

        results = self._delete_orphan_users()

        self.assertNotIn("jane.doe@uni-harderwijk.nl", results["orphan_users"])
        self.assertIsNotNone(User.query.filter(User.uid == user_id).first())

    def test_free_rider_user_with_recent_login_is_kept(self):
        wireless = Service.query.filter(Service.entity_id == service_wireless_entity_id).one()
        wireless.accepted_user_policy = None
        db.session.merge(wireless)
        db.session.commit()

        user_id = "urn:collab:person:example.org:free-rider"
        self._provision_and_login_eb(user_id, service_wireless_entity_id)
        self._backdate_user(user_id, created_days_ago=60)

        results = self._delete_orphan_users()

        self.assertNotIn("jane.doe@uni-harderwijk.nl", results["orphan_users"])
        self.assertIsNotNone(User.query.filter(User.uid == user_id).first())

    def test_crm_organisation_user_without_recent_login_is_deleted(self):
        user_id = "urn:collab:person:uni-harderwijk.nl:jdoe"
        self._provision_and_login_eb(user_id, service_cloud_entity_id)
        self.assertEqual(0, AuditLog.query.filter(AuditLog.target_type == "user_nonces").count())
        # UserNonces were audit logged before, these existing audit logs are no sign of activity
        user = User.query.filter(User.uid == user_id).one()
        db.session.merge(AuditLog(user.id, None, user.id, "user_nonces", None, None, None, None, ACTION_CREATE,
                                  None, None))
        db.session.commit()
        self._backdate_user(user_id, created_days_ago=60, last_login_days_ago=45)

        results = self._delete_orphan_users()

        self.assertEqual(["jane.doe@uni-harderwijk.nl"], results["orphan_users"])
        self.assertIsNone(User.query.filter(User.uid == user_id).first())
