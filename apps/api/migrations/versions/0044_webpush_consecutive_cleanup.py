"""Track consecutive web push failures for the staged 401/403 cleanup (t_25aaa462).

A 401/403 VAPID auth failure stays transient per attempt so a key-pair mix-up
cannot retire every subscription at once. These two columns let the delivery
loop retire one channel at a time instead: the streak of consecutive rejections
is counted per channel and the channel is disabled with a reason category once
the streak reaches the application limit; any successful send resets it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0044_webpush_consecutive_cleanup"
down_revision = "0043_protection_halt_fence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("notification_channels") as batch_op:
        batch_op.add_column(
            sa.Column(
                "consecutive_failures",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.add_column(sa.Column("disabled_reason", sa.String(length=80), nullable=True))

    # The application owns the default; existing rows keep the stored zero.
    with op.batch_alter_table("notification_channels") as batch_op:
        batch_op.alter_column(
            "consecutive_failures",
            type_=sa.Integer(),
            existing_type=sa.Integer(),
            nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    with op.batch_alter_table("notification_channels") as batch_op:
        batch_op.drop_column("disabled_reason")
        batch_op.drop_column("consecutive_failures")
