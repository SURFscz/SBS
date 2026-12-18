import uuid

from sqlalchemy import text

from server.cron.user_nonces_cleanup import cleanup_user_nonces
from server.db.db import db
from server.db.domain import UserNonce
from server.test.abstract_test import AbstractTest
from server.test.seed import sarah_nonce


class TestUserNoncesCleanup(AbstractTest):

    def test_cleanup_user_nonces(self):
        fresh_nonce = str(uuid.uuid4())
        self.save_entity(UserNonce(nonce=fresh_nonce, error_status=1, continue_url="https://engine.surf.nl"))
        with db.engine.connect() as conn:
            with conn.begin():
                conn.execute(text("UPDATE user_nonces SET created_at = '2018-03-20 14:51:40' "
                                  f"WHERE nonce = '{sarah_nonce}'"))

        res = cleanup_user_nonces(self.app)

        self.assertEqual(1, res["user_nonces"])
        self.assertIsNone(UserNonce.query.filter(UserNonce.nonce == sarah_nonce).first())
        self.assertIsNotNone(UserNonce.query.filter(UserNonce.nonce == fresh_nonce).first())
