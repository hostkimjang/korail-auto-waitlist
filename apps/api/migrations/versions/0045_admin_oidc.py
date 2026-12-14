"""Bind administrator sessions to their authentication policy."""

import sqlalchemy as sa
from alembic import op

revision = "0045_admin_oidc"
down_revision = "0044_webpush_consecutive_cleanup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_logouts",
        sa.Column("jti_hash", sa.String(64), primary_key=True),
        sa.Column("auth_binding", sa.String(64), nullable=False),
        sa.Column("sid_hash", sa.String(64)),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("admin_accounts") as batch:
        batch.alter_column("password_hash", existing_type=sa.String(512), nullable=True)
    with op.batch_alter_table("admin_sessions") as batch:
        batch.add_column(
            sa.Column("auth_binding", sa.String(64), nullable=False, server_default="local")
        )
        batch.add_column(sa.Column("oidc_sid_hash", sa.String(64)))
        batch.add_column(sa.Column("refresh_ciphertext", sa.Text()))
        batch.add_column(sa.Column("verify_before", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_table("admin_logouts")
    # Older versions cannot distinguish an OIDC session from a password session.
    op.execute("DELETE FROM admin_sessions WHERE auth_binding <> 'local'")
    op.execute("UPDATE admin_accounts SET password_hash = '!' WHERE password_hash IS NULL")
    with op.batch_alter_table("admin_sessions") as batch:
        for name in ("verify_before", "refresh_ciphertext", "oidc_sid_hash", "auth_binding"):
            batch.drop_column(name)
    with op.batch_alter_table("admin_accounts") as batch:
        batch.alter_column("password_hash", existing_type=sa.String(512), nullable=False)
