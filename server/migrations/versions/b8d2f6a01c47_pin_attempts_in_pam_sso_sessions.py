"""Added pin_attempts to pam_sso_sessions

Revision ID: b8d2f6a01c47
Revises: a4e7c2b91d36
Create Date: 2026-12-24 10:00:00.000000

"""
from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision = 'b8d2f6a01c47'
down_revision = 'a4e7c2b91d36'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    conn.execute(text("ALTER TABLE pam_sso_sessions ADD COLUMN pin_attempts int NOT NULL DEFAULT 0"))


def downgrade():
    conn = op.get_bind()
    conn.execute(text("ALTER TABLE pam_sso_sessions DROP COLUMN pin_attempts"))
