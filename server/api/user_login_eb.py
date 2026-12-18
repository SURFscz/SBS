import logging
import urllib.parse
import uuid
from datetime import timedelta

from flask import Blueprint, current_app, request as current_request, redirect, session, jsonify
from werkzeug.exceptions import Forbidden, NotFound

from server import tools
from server.api.base import json_endpoint, send_error_mail, query_param
from server.api.service_aups import has_agreed_with
from server.auth.mfa import user_requires_sram_mfa, store_user_in_session
from server.auth.service_access import has_user_access_to_service, collaboration_memberships_for_service
from server.auth.user_claims import user_memberships, co_tags, add_user_claims
from server.auth.user_codes import UserCode
from server.db.db import db
from server.db.defaults import PROXY_AUTHZ_EB, USER_NONCE_VALIDITY_MINUTES
from server.db.domain import User, Service, UserNonce
from server.db.models import log_user_login
from server.tools import dt_now

user_login_eb = Blueprint("user_login_eb", __name__, url_prefix="/api/users")

SAML_SCHAC_HOME_ORGANIZATION = "urn:mace:terena.org:attribute-def:schacHomeOrganization"
SAML_GIVEN_NAME = "urn:mace:dir:attribute-def:givenName"
SAML_SURNAME = "urn:mace:dir:attribute-def:sn"
SAML_MAIL = "urn:mace:dir:attribute-def:mail"
SAML_SCOPED_AFFILIATION = "urn:mace:dir:attribute-def:eduPersonScopedAffiliation"


def _first_saml_value(saml_attributes, name):
    values = saml_attributes.get(name) if saml_attributes else None
    return values[0] if values else None


def _new_user_claims(saml_attributes, emails, schac_home_organisation):
    # Only the claims needed for a user who has not logged in to SBS itself: a name and email for the interrupt
    # screens, given / family name for the generated username, the scoped affiliation released to the service and
    # the schac_home_organisation for the access rules. The claim names are those of the SBS OIDC login.
    claims = {
        "given_name": _first_saml_value(saml_attributes, SAML_GIVEN_NAME),
        "family_name": _first_saml_value(saml_attributes, SAML_SURNAME),
        "email": _first_saml_value(saml_attributes, SAML_MAIL) or (emails[0] if emails else None),
        "eduperson_scoped_affiliation": (saml_attributes or {}).get(SAML_SCOPED_AFFILIATION),
        "schac_home_organization": schac_home_organisation
    }
    # add_user_claims clears attributes for claims present with an empty value
    return {key: value for key, value in claims.items() if value}


def _authorization_error(service: Service, user: User, issuer_id: str):
    # if none of CO's are not active, then this is the same as none of the CO's are not connected to the Service
    if not has_user_access_to_service(service, user):
        return UserCode.SERVICE_NOT_CONNECTED
    if not has_agreed_with(user, service):
        return UserCode.SERVICE_AUP_NOT_AGREED
    # if IdP-base MFA is set, we assume everything is handled by the IdP, and we skip all checks here
    # also skip if user has already recently performed MFA
    if user_requires_sram_mfa(user, issuer_id):
        return UserCode.SECOND_FA_REQUIRED
    if not user.has_agreed_with_aup():
        return UserCode.AUP_NOT_AGREED
    return None


def _valid_user_nonce(nonce):
    created_after = dt_now() - timedelta(minutes=USER_NONCE_VALIDITY_MINUTES)
    user_nonce = UserNonce.query \
        .filter(UserNonce.nonce == nonce) \
        .filter(UserNonce.created_at > created_after) \
        .first()
    if user_nonce is None:
        raise NotFound(f"No user_nonce found for nonce {nonce}")
    return user_nonce


def user_attributes(service: Service, user: User):
    # All is well, we collect all memberships and return authorized
    user.successful_login()
    user = db.session.merge(user)
    memberships = collaboration_memberships_for_service(service, user)
    connected_collaborations = [cm.collaboration for cm in memberships]
    for coll in connected_collaborations:
        coll.last_activity_date = tools.dt_now()
        db.session.merge(coll)
    all_memberships = user_memberships(user, connected_collaborations)
    all_tags = co_tags(connected_collaborations)
    all_attributes = all_memberships.union(all_tags)

    affiliations = [
        value.strip()
        for value in user.scoped_affiliation.split(",")
        if value.strip()
    ] if user.scoped_affiliation else []

    log_user_login(PROXY_AUTHZ_EB, True, user, user.uid, service, service.entity_id, "AUTHORIZED")

    return {
        "msg": "authorized",
        "attributes": {
            "urn:mace:dir:attribute-def:eduPersonEntitlement": list(all_attributes),
            # eduTEAMS has always put this value here (member@sram.surf.nl in prod), also adhering to AARC-G025 spec
            "urn:mace:dir:attribute-def:eduPersonScopedAffiliation": [f"member@{current_app.app_config.base_scope.strip()}"],
            "urn:mace:surf.nl:attribute-def:voPersonExternalID": [
                f"{user.username}@{current_app.app_config.base_scope.strip()}"
            ],
            "urn:mace:surf.nl:attribute-def:voPersonID": [user.uid],
            "urn:mace:surf.nl:attribute-def:voPersonSoRID": [user.username],
            # To adhere to the AARC-G025 spec, which says home organisation information should be in voPersonExternalAffiliation
            "urn:mace:surf.nl:attribute-def:voPersonExternalAffiliation": affiliations,
            "urn:mace:surf.nl:attribute-def:ssh-key": [k.ssh_value for k in user.ssh_keys]
        }
    }


# Endpoint for EB for initial authentication
@user_login_eb.route("/authz_eb", methods=["POST"], strict_slashes=False)
@json_endpoint
def proxy_authz_eb():
    confirm_authorization()

    json_dict = current_request.get_json()
    logger = logging.getLogger("user_login_eb")
    logger.debug(f"authz_eb called with {json_dict}")

    collab_person_id = json_dict["user_id"]
    eppn = json_dict.get("eppn")

    upstream_saml_attributes = json_dict.get("attributes")
    if upstream_saml_attributes and upstream_saml_attributes.get("urn:oasis:names:tc:SAML:attribute:subject-id"):
        upstream_subject_id = upstream_saml_attributes.get("urn:oasis:names:tc:SAML:attribute:subject-id")[0]
    else:
        upstream_subject_id = None
    upstream_schac_home = _first_saml_value(upstream_saml_attributes, SAML_SCHAC_HOME_ORGANIZATION)
    schac_home_organisation = upstream_schac_home.lower() if upstream_schac_home else None
    emails = json_dict.get("email")
    service_entity_id = json_dict["service_id"].lower()
    issuer_id = json_dict["issuer_id"]
    continue_url = json_dict["continue_url"]

    # user who log in to SBS itself can continue here; their attributes are checked in user.py/resume_session()
    if service_entity_id == current_app.app_config.oidc.sram_service_entity_id.lower():
        logger.debug(f"Return authorized to start SBS login flow, service_entity_id={service_entity_id}")
        return {"msg": "authorized", "attributes": []}, 200

    service = Service.query.filter(Service.entity_id == service_entity_id).first()

    user = User.query.filter(User.uid == collab_person_id).first()

    if user is None and collab_person_id:
        user = User.query.filter(User.collab_person_id == collab_person_id).first()

    if user is None and eppn:
        user = User.query.filter(
            User.eduperson_principal_name == eppn
        ).first()

    if user is None and upstream_subject_id:
        user = User.query.filter(
            User.uid == upstream_subject_id
        ).first()

    if user is None and emails:
        for email in emails:
            user = User.query.filter(User.email == email).first()
            if user:
                break

    # Logic for unknown users is after the service check, but we want to add the collab_person_id if it is missing
    # and keep the schac_home_organisation in sync with the IdP, as it is used for the access rules
    if user:
        user_changed = False
        # Users are suspended for inactivity and the EB login is activity, like the SBS login in user.py
        if user.suspended:
            logger.info(f"Reactivating suspended user {user.uid} on EB login")
            user.suspended = False
            user.suspend_notifications = []
            user_changed = True
        if not user.collab_person_id:
            user.collab_person_id = collab_person_id
            user_changed = True
        if schac_home_organisation and user.schac_home_organisation != schac_home_organisation:
            user.schac_home_organisation = schac_home_organisation
            user_changed = True
        if user_changed:
            db.session.merge(user)
            db.session.commit()

    nonce = str(uuid.uuid4())
    user_nonce = UserNonce(user=user, service=service, nonce=nonce, continue_url=continue_url, issuer_id=issuer_id,
                           requested_service_entity_id=service_entity_id,
                           requested_user_id=user.uid if user else collab_person_id)
    # Unknown service is dead end, but we return interrupt
    if not service:
        msg = f"Returning interrupt for user {collab_person_id} and service_entity_id {service_entity_id} " \
              f"as the service is unknown"
        logger.error(msg)
        send_error_mail(tb=msg)
        user_nonce.error_status = UserCode.SERVICE_UNKNOWN.value
        results = {
            "msg": "interrupt",
            "nonce": nonce,
            "message": UserCode.SERVICE_UNKNOWN.name
        }
    elif not user:
        new_user = User(uid=collab_person_id, collab_person_id=collab_person_id, external_id=str(uuid.uuid4()),
                        eduperson_principal_name=eppn, schac_home_organisation=schac_home_organisation,
                        created_by="system", updated_by="system")
        free_rider = service.non_member_users_access_allowed
        # Users of the organisation of the service do not need a membership, so we provision them like free riders
        if free_rider or service.access_allowed_by_crm_organisation(new_user):
            add_user_claims(_new_user_claims(upstream_saml_attributes, emails, schac_home_organisation),
                            collab_person_id, new_user, prevent_overwriting_uid=True)
            user = db.session.merge(new_user)
            user_nonce.user = user
            user_nonce.error_status = UserCode.NEW_FREE_RIDE_USER.value
            results = {
                "msg": "interrupt",
                "nonce": nonce,
                "message": UserCode.NEW_FREE_RIDE_USER.name
            }
        else:
            user_nonce.error_status = UserCode.USER_UNKNOWN.value
            results = {
                "msg": "interrupt",
                "nonce": nonce,
                "message": UserCode.USER_UNKNOWN.name
            }
    else:
        user_code = _authorization_error(service, user, issuer_id)
        if user_code is None:
            attributes = user_attributes(service, user)
            logger.debug(f"Returning attributes {jsonify(attributes).json}")
            return attributes, 200
        logger.debug(f"Returning interrupt {user_code.name} for user {user.uid}, "
                     f"service_entity_id {service_entity_id} and issuer {issuer_id}")
        user_nonce.error_status = user_code.value
        results = {
            "msg": "interrupt",
            "nonce": nonce,
            "message": user_code.name
        }

    # Once we got here, we need to store the UserNonce
    user_nonce = db.session.merge(user_nonce)
    db.session.commit()

    logger.debug(f"Returning results {jsonify(results).json} for user_nonce {user_nonce.nonce}")

    return results, 200


def confirm_authorization():
    authorization_header = current_request.headers.get("Authorization")
    eb_api_token = current_app.app_config.engine_block.api_token
    if eb_api_token != authorization_header:
        raise Forbidden("Invalid authorization_header")


# Endpoint for EB for attributes
@user_login_eb.route("/attributes_eb", methods=["POST"], strict_slashes=False)
@json_endpoint
def proxy_attributes_eb():
    confirm_authorization()
    json_dict = current_request.get_json()

    logger = logging.getLogger("user_login_eb")
    logger.debug(f"attributes_eb called with {json_dict}")

    nonce = json_dict["nonce"]
    user_nonce = _valid_user_nonce(nonce)

    logger.debug(f"attributes_eb user_nonce {jsonify(user_nonce).json}")

    service = user_nonce.service
    user = user_nonce.user
    issuer_id = user_nonce.issuer_id
    if not user or not service or UserCode.dead_end(user_nonce.error_status):
        raise Forbidden(f"Nonce {nonce} with error_status {user_nonce.error_status} is not allowed for attributes")
    # Repeat all checks, to ensure the user has not bypassed the interrupt or lost access in the meantime
    if _authorization_error(service, user, issuer_id):
        raise Forbidden(f"User {user.uid} is not allowed for attributes. "
                        f"has_user_access_to_service: {has_user_access_to_service(service, user)}, "
                        f"has_agreed_with_aup: {user.has_agreed_with_aup()}, "
                        f"has_agreed_with(user, {service.name}): {has_agreed_with(user, service)}, "
                        f"user_requires_sram_mfa(user, {issuer_id}): {user_requires_sram_mfa(user, issuer_id)}")

    attributes = user_attributes(service, user)

    # Now delete the user_nonce
    db.session.delete(user_nonce)
    db.session.commit()

    return attributes, 200


@user_login_eb.route("/interrupt", methods=["GET"], strict_slashes=False)
def interrupt():
    nonce = query_param("nonce")

    logger = logging.getLogger("user_login_eb")
    logger.debug(f"interrupt called with {nonce}")

    user_nonce = _valid_user_nonce(nonce)

    user = user_nonce.user
    if user:
        # Put the user in the session if there is none or a different user, and pass control back to the GUI
        user_from_session = session.get("user", {})
        if user_from_session.get("guest", True) or not user.id == user_from_session.get("id"):
            user_accepted_aup = user.has_agreed_with_aup()
            second_factor_confirmed = not user_requires_sram_mfa(user, user_nonce.issuer_id)
            store_user_in_session(user, second_factor_confirmed, user_accepted_aup)
    continue_url = user_nonce.continue_url
    # The original destination is returned from both 2mfa endpoint and agree_aup endpoint
    session["original_destination"] = continue_url
    service = user_nonce.service
    # Add the parameters, which are used in some interrupt flows
    error_status = user_nonce.error_status
    parameters = {
        "dummy": "value",
        "service_name": service.name if service else user_nonce.requested_service_entity_id,
        "service_id": service.uuid4 if service else None,
        "continue_url": user_nonce.continue_url,
        "entity_id": service.entity_id if service else user_nonce.requested_service_entity_id,
        "issuer_id": user_nonce.issuer_id,
        "user_id": user.uid if user else user_nonce.requested_user_id,
        "error_status": error_status,
        "eb_toggle": True
    }

    client_base_url = current_app.app_config.base_url
    args = urllib.parse.urlencode(parameters)
    # Dead-end errors do not go the interrupt, which is a protected resource and enforces login, mfa, aup, service_aup.
    if UserCode.dead_end(error_status):
        # Now delete the user_nonce
        db.session.delete(user_nonce)
        db.session.commit()
        path = "service-denied"
    else:
        path = "interrupt"
    return redirect(f"{client_base_url}/{path}?{args}")
