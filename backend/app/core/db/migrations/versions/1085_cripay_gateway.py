from typing import Final, Sequence, Union

from alembic import op

revision: str = "1085"
down_revision: Union[str, None] = "1084"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PREVIOUS_LABELS: Final[tuple[str, ...]] = (
    "TELEGRAM_STARS",
    "YOOKASSA",
    "YOOMONEY",
    "VALUTIX",
    "CRYPTOMUS",
    "HELEKET",
    "CRYPTOPAY",
    "FREEKASSA",
    "MULENPAY",
    "PAYMASTER",
    "PLATEGA",
    "ROBOKASSA",
    "URLPAY",
    "WATA",
    "ROLLYPAY",
    "ANTILOPAY",
    "PAYPALYCH",
    "RIOPAY",
    "AURAPAY",
    "SEVERPAY",
    "LAVA",
    "CLOUDPAYMENTS",
    "PAYPEAR",
    "CISPAY",
    "PAY_2328",
    "RECRYPTO",
)


def upgrade() -> None:
    op.execute("ALTER TYPE payment_gateway_type ADD VALUE IF NOT EXISTS 'CRIPAY'")


# Postgres can't drop an enum label: the type is rebuilt without it, which
# fails while a transaction still uses CRIPAY.
def downgrade() -> None:
    op.execute("DELETE FROM payment_method_markups WHERE gateway_type = 'CRIPAY'")
    op.execute("DELETE FROM payment_gateways WHERE type = 'CRIPAY'")
    op.execute("ALTER TYPE payment_gateway_type RENAME TO payment_gateway_type_old")
    labels = ", ".join(f"'{label}'" for label in _PREVIOUS_LABELS)
    op.execute(f"CREATE TYPE payment_gateway_type AS ENUM ({labels})")
    for table, column in (
        ("payment_gateways", "type"),
        ("transactions", "gateway_type"),
        ("payment_method_markups", "gateway_type"),
    ):
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} "
            f"TYPE payment_gateway_type USING {column}::text::payment_gateway_type"
        )
    op.execute("DROP TYPE payment_gateway_type_old")
