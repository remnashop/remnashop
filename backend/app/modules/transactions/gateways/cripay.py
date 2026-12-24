import time
from typing import Any, Final, Optional

from app.core.enums import Currency, TransactionStatus
from app.core.exceptions import PaymentGatewayError
from app.modules.gateways import CripaySettings
from app.modules.transactions.dto import PaymentTextDto, TransactionDto, WebhookRequest
from app.modules.transactions.gateways.base import (
    PaymentGateway,
    PaymentIntent,
    ProviderPayment,
    WebhookSignal,
)
from app.modules.transactions.gateways.common import (
    PROVIDER_API_TIMEOUT_S,
    compact_json,
    hmac_hex,
    link_lifetime,
    parse_json,
    safe_equals,
    to_decimal,
)

_API_BASE: Final[str] = "https://api.cripay.app"
_MIN_LIFETIME_MIN: Final[int] = 5
_MAX_LIFETIME_MIN: Final[int] = 2880
_MAX_DESCRIPTION: Final[int] = 500
# older deliveries are refused, so a captured one can't be replayed later
_MAX_SIGNATURE_AGE_S: Final[int] = 300
_SIGNATURE_PREFIX: Final[str] = "v1="
_PAID_STATUSES: Final[frozenset[str]] = frozenset({"confirmed", "overpaid"})
# final statuses: an expired payment can still be paid late, so it isn't here
_REPORTED_STATUSES: Final[dict[str, TransactionStatus]] = {
    "failed": TransactionStatus.FAILED,
    "cancelled": TransactionStatus.CANCELED,
}


# Docs: https://docs.cripay.app/docs/quickstart
class CripayGateway(PaymentGateway[CripaySettings]):
    settings_model = CripaySettings
    currency = Currency.USD

    async def create_payment(self, order: TransactionDto, text: PaymentTextDto) -> PaymentIntent:
        payload: dict[str, Any] = {
            "amount": f"{order.final_price:.2f}",
            "currency": order.currency.value,
            "merchant_order_id": order.idempotency_key,
            "description": text.localized_description[:_MAX_DESCRIPTION],
            "success_url": self._return_url,
            "cancel_url": self._return_url,
            "expires_in_minutes": link_lifetime(
                order, unit="minutes", minimum=_MIN_LIFETIME_MIN, maximum=_MAX_LIFETIME_MIN
            ),
        }
        response = await self._http.post(
            f"{_API_BASE}/v1/payments",
            content=compact_json(payload),
            headers={
                **self._auth(),
                "Content-Type": "application/json",
                # the same key returns the same payment instead of a second one
                "Idempotency-Key": order.idempotency_key,
            },
            timeout=PROVIDER_API_TIMEOUT_S,
        )
        response.raise_for_status()
        data = parse_json(response.content, "Cripay")
        payment_id = data.get("id")
        checkout_url = data.get("checkout_url")
        if not payment_id or not checkout_url:
            raise PaymentGatewayError("Cripay response missing 'id'/'checkout_url'")
        return PaymentIntent(
            confirmation_url=str(checkout_url), provider_payment_id=str(payment_id)
        )

    async def parse_webhook(self, request: WebhookRequest) -> Optional[WebhookSignal]:
        self._verify_signature(request)

        event = parse_json(request.body, "Cripay")
        data = event.get("data")
        payment = data.get("payment_intent") if isinstance(data, dict) else None
        # payouts, fee notices and test pings carry no payment
        if not isinstance(payment, dict):
            return None
        reference = payment.get("merchant_order_id")
        payment_id = payment.get("id")
        # the endpoint also gets payments the shop created outside this bot
        if not reference or not payment_id:
            return None

        status = str(payment.get("status") or "")
        if status in _PAID_STATUSES:
            return WebhookSignal(
                reference=str(reference), claims_paid=True, provider_payment_id=str(payment_id)
            )
        reported = _REPORTED_STATUSES.get(status)
        if reported is not None:
            return WebhookSignal(
                reference=str(reference),
                claims_paid=False,
                provider_payment_id=str(payment_id),
                reported_status=reported,
            )
        # pending, processing, underpaid, expired, held: nothing to act on yet
        return None

    async def fetch_payment(self, order: TransactionDto, signal: WebhookSignal) -> ProviderPayment:
        payment_id = signal.provider_payment_id or order.external_payment_id
        if not payment_id:
            raise PaymentGatewayError("Cripay payment id is unknown")

        response = await self._http.get(
            f"{_API_BASE}/v1/payments/{payment_id}",
            headers=self._auth(),
            timeout=PROVIDER_API_TIMEOUT_S,
        )
        response.raise_for_status()
        data = parse_json(response.content, "Cripay")
        currency = data.get("currency")
        return ProviderPayment(
            paid=data.get("status") in _PAID_STATUSES,
            amount=to_decimal(data.get("amount")),
            currency=currency if isinstance(currency, str) else None,
            reference=str(data.get("merchant_order_id") or ""),
            provider_payment_id=str(data.get("id") or payment_id),
        )

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.api_key.get_secret_value()}"}

    def _verify_signature(self, request: WebhookRequest) -> None:
        # HMAC-SHA256 of "<timestamp>.<raw body>"; two v1= values after a secret rotation
        timestamp = request.headers.get("x-cryptopay-timestamp", "")
        if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > _MAX_SIGNATURE_AGE_S:
            raise PaymentGatewayError("Cripay webhook timestamp is missing or too old")
        expected = hmac_hex(
            self.settings.webhook_secret.get_secret_value(),
            timestamp.encode("ascii") + b"." + request.body,
        )
        candidates = [
            part.strip().removeprefix(_SIGNATURE_PREFIX)
            for part in request.headers.get("x-cryptopay-signature", "").split(",")
            if part.strip().startswith(_SIGNATURE_PREFIX)
        ]
        # every candidate is compared, so the time taken doesn't say which one matched
        matches = [safe_equals(expected, candidate, ignore_case=True) for candidate in candidates]
        if not any(matches):
            raise PaymentGatewayError("Invalid Cripay webhook signature")
