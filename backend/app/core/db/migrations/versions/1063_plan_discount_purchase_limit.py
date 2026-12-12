from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "1063"
down_revision: Union[str, None] = "1062"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("discount_purchase_limit", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_plans_discount_purchase_limit_positive"),
        "plans",
        "discount_purchase_limit IS NULL OR discount_purchase_limit >= 1",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_plans_discount_purchase_limit_positive"), "plans", type_="check")
    op.drop_column("plans", "discount_purchase_limit")
