"""Keep the optional encrypted login policy on the existing administrator."""

import sqlalchemy as sa
from alembic import op

revision = "0046_admin_sso_settings"
down_revision = "0045_admin_oidc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("admin_accounts", sa.Column("sso_settings_ciphertext", sa.Text()))


def downgrade() -> None:
    # The older API only understands the environment policy. Do not silently change login.
    if op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM admin_accounts WHERE sso_settings_ciphertext IS NOT NULL")
    ):
        raise RuntimeError("Reset web SSO settings from the server terminal before downgrade")
    with op.batch_alter_table("admin_accounts") as batch:
        batch.drop_column("sso_settings_ciphertext")
