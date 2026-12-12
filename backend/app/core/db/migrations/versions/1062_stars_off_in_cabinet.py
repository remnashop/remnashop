from typing import Sequence, Union

from alembic import op

revision: str = "1062"
down_revision: Union[str, None] = "1061"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE payment_gateways SET cabinet_enabled = false WHERE type = 'TELEGRAM_STARS'")


def downgrade() -> None:
    op.execute("UPDATE payment_gateways SET cabinet_enabled = true WHERE type = 'TELEGRAM_STARS'")
