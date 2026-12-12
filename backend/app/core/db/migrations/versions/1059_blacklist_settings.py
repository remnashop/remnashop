from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1059"
down_revision: Union[str, None] = "1058"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ACTION = postgresql.ENUM("NONE", "DISABLE", "DELETE", name="blacklistsubscriptionaction")


def upgrade() -> None:
    _ACTION.create(op.get_bind())
    op.create_table(
        "blacklist_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "subscription_action",
            postgresql.ENUM(name="blacklistsubscriptionaction", create_type=False),
            server_default="NONE",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("timezone('UTC', now())"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_blacklist_settings")),
    )


def downgrade() -> None:
    op.drop_table("blacklist_settings")
    _ACTION.drop(op.get_bind())
