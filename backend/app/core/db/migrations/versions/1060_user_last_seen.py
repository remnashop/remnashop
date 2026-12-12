from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1060"
down_revision: Union[str, None] = "1059"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "last_seen_channel",
            postgresql.ENUM(name="purchasechannel", create_type=False),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_users_last_seen_at",
        "users",
        [sa.literal_column("last_seen_at DESC NULLS LAST")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_users_last_seen_at", table_name="users")
    op.drop_column("users", "last_seen_channel")
    op.drop_column("users", "last_seen_at")
