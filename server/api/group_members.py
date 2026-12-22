from flask import Blueprint, request as current_request, g as request_context, abort

from server.api.base import json_endpoint, emit_socket
from server.auth.security import confirm_collaboration_admin
from server.db.db import db
from server.db.activity import update_last_activity_date
from server.db.domain import Group, CollaborationMembership
from server.schemas import json_schema_validator
from server.scim.events import broadcast_group_changed

group_members_api = Blueprint("group_members_api", __name__,
                              url_prefix="/api/group_members")


def do_add_group_members(data, assert_collaboration_admin, broadcast_change):
    group_id = int(data["group_id"])
    collaboration_id = int(data["collaboration_id"])
    if assert_collaboration_admin and "skip_collaboration_admin_confirmation" not in request_context:
        confirm_collaboration_admin(collaboration_id)

    group = db.session.get(Group, group_id)

    if int(collaboration_id) != group.collaboration_id:
        abort(403, description="You do not have permission to access this resource.")

    members_ids = data["members_ids"]
    memberships = [db.session.get(CollaborationMembership, int(members_id)) for members_id in members_ids]
    if any(not membership or membership.collaboration_id != collaboration_id for membership in memberships):
        abort(403, description="You do not have permission to access this resource.")

    group.collaboration_memberships.extend(memberships)

    db.session.merge(group)
    db.session.commit()

    emit_socket(f"collaboration_{collaboration_id}")
    if broadcast_change:
        broadcast_group_changed(group.id)

    return len(members_ids)


@group_members_api.route("/", methods=["PUT"], strict_slashes=False)
@json_endpoint
@json_schema_validator.validate("models", "group_members")
def add_group_members():
    data = current_request.get_json()
    count = do_add_group_members(data, True, True)

    collaboration_id = int(data["collaboration_id"])
    update_last_activity_date(collaboration_id)

    return ({}, 201) if count > 0 else (None, 404)


@group_members_api.route("/<group_id>/<collaboration_membership_id>/<collaboration_id>",
                         methods=["DELETE"], strict_slashes=False)
@json_endpoint
def delete_group_members(group_id, collaboration_membership_id, collaboration_id):
    confirm_collaboration_admin(collaboration_id)

    group = db.session.get(Group, group_id)
    if int(collaboration_id) != group.collaboration_id:
        abort(403, description="You do not have permission to access this resource.")

    group.collaboration_memberships.remove(db.session.get(CollaborationMembership, collaboration_membership_id))
    db.session.merge(group)

    update_last_activity_date(collaboration_id)

    db.session.commit()

    emit_socket(f"collaboration_{collaboration_id}", include_current_user_id=True)
    broadcast_group_changed(group_id)

    return group, 204
