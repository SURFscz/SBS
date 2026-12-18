import datetime
import logging
import time

from server.cron.shared import obtain_lock
from server.db.db import db
from server.db.defaults import USER_NONCE_VALIDITY_MINUTES
from server.db.domain import UserNonce
from server.tools import dt_now

user_nonces_cleanup_lock_name = "user_nonces_cleanup_lock_name"


def _result_container():
    return {"user_nonces": 0}


def _do_cleanup_user_nonces(app):
    with app.app_context():
        expiry_date = dt_now() - datetime.timedelta(minutes=USER_NONCE_VALIDITY_MINUTES)

        start = int(time.time() * 1000.0)
        logger = logging.getLogger("scheduler")
        logger.info("Start running cleanup_user_nonces job")

        deleted = UserNonce.query \
            .filter(UserNonce.created_at < expiry_date) \
            .delete(synchronize_session=False)
        db.session.commit()

        end = int(time.time() * 1000.0)
        logger.info(f"Finished running cleanup_user_nonces job in {end - start} ms, deleted {deleted} user_nonces")

        return {"user_nonces": deleted}


def cleanup_user_nonces(app):
    return obtain_lock(app, user_nonces_cleanup_lock_name, _do_cleanup_user_nonces, _result_container)
