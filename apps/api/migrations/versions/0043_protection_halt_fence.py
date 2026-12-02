"""Add the durable pending fence for protection halts (REPORT #270 item 1).

A protection verdict becomes visible to every process in two commits: this
pending-fence pair is committed first for the judged revision, so the create
and claim gates in any process close while the halt pair commit still fails or
lags; the pair statement then clears these columns atomically. Like the pair,
the fence binds to one row revision and expires when a newer authentication
write rotates updated_at.
"""

import sqlalchemy as sa
from alembic import op

revision = "0043_protection_halt_fence"
down_revision = "0042_protection_halt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("rail_provider_accounts") as batch_op:
        batch_op.add_column(
            sa.Column("protection_halt_pending_credential_version", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("protection_halt_pending_revision_micros", sa.BigInteger(), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_rail_provider_account_protection_halt_pending_pair",
            "(protection_halt_pending_credential_version IS NULL) = "
            "(protection_halt_pending_revision_micros IS NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("rail_provider_accounts") as batch_op:
        batch_op.drop_constraint(
            "ck_rail_provider_account_protection_halt_pending_pair",
            type_="check",
        )
        batch_op.drop_column("protection_halt_pending_revision_micros")
        batch_op.drop_column("protection_halt_pending_credential_version")
