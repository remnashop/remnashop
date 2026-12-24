import hashlib
import hmac
import json
import time
from decimal import Decimal
from typing import Any, Optional

import pytest

from app.core.enums import Currency, TransactionStatus
from app.core.exceptions import PaymentGatewayError
from app.modules.transactions.gateways.base import PaymentHttpClient, WebhookSignal
from app.modules.transactions.gateways.cripay import CripayGateway
from tests.modules.transactions.gateways.support import (
    NO_HTTP,
    ORDER_REF,
    PAYMENT_TEXT,
    RETURN_URL,
    WEBHOOK_URL,
    HttpRecorder,
    json_response,
    make_order,
    webhook,
)

_SETTINGS = {"api_key": "cpr_test_key", "webhook_secret": "whsec_secret"}
_PAYMENT_ID = "pay_01JH5Q2V7K8XM3N4P5R6S7T8U9"
_SIGNAL = WebhookSignal(reference=ORDER_REF, claims_paid=True, provider_payment_id=_PAYMENT_ID)


def _gateway(*, http: PaymentHttpClient = NO_HTTP) -> CripayGateway:
    return CripayGateway(
        settings=_SETTINGS, webhook_url=WEBHOOK_URL, return_url=RETURN_URL, http=http
    )


def _payment(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": _PAYMENT_ID,
        "object": "payment",
        "mode": "test",
        "status": "confirmed",
        "amount": "5.50",
        "currency": "USD",
        "merchant_order_id": ORDER_REF,
        "checkout_url": f"https://cripay.app/pay/{_PAYMENT_ID}",
    }
    data.update(overrides)
    return data


def _event(event_type: str, **payment: Any) -> dict[str, Any]:
    return {
        "id": "evt_1",
        "object": "event",
        "type": event_type,
        "mode": "test",
        "data": {"payment_intent": _payment(**payment)},
    }


def _signed(
    body: dict[str, Any], *, secret: bytes = b"whsec_secret", timestamp: Optional[int] = None
) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body, separators=(",", ":")).encode()
    ts = str(int(time.time()) if timestamp is None else timestamp)
    signature = hmac.new(secret, ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return raw, {"X-CryptoPay-Timestamp": ts, "X-CryptoPay-Signature": f"v1={signature}"}


async def test_create_payment_sends_the_order_and_its_idempotency_key() -> None:
    http = HttpRecorder(json_response(_payment(status="pending"), status_code=201))
    order = make_order(currency=Currency.USD, final_price=Decimal("5.5"))

    intent = await _gateway(http=http.client).create_payment(order, PAYMENT_TEXT)

    payload = http.last_json()
    assert http.last.url == "https://api.cripay.app/v1/payments"
    assert http.last.headers["Authorization"] == "Bearer cpr_test_key"
    assert http.last.headers["Idempotency-Key"] == ORDER_REF
    assert payload["amount"] == "5.50"
    assert payload["currency"] == "USD"
    assert payload["merchant_order_id"] == ORDER_REF
    assert payload["description"] == PAYMENT_TEXT.localized_description
    assert payload["success_url"] == RETURN_URL
    assert 5 <= payload["expires_in_minutes"] <= 30
    assert intent.provider_payment_id == _PAYMENT_ID
    assert intent.confirmation_url == f"https://cripay.app/pay/{_PAYMENT_ID}"


async def test_create_payment_rejects_a_response_without_a_checkout_url() -> None:
    http = HttpRecorder(json_response({"id": _PAYMENT_ID}, status_code=201))
    with pytest.raises(PaymentGatewayError):
        await _gateway(http=http.client).create_payment(make_order(), PAYMENT_TEXT)


@pytest.mark.parametrize("event_type", ["payment.confirmed", "payment.overpaid"])
async def test_parse_webhook_reads_a_signed_paid_event(event_type: str) -> None:
    status = event_type.removeprefix("payment.")
    raw, headers = _signed(_event(event_type, status=status))

    signal = await _gateway().parse_webhook(webhook(raw, headers))

    assert signal is not None and signal.claims_paid is True
    assert signal.reference == ORDER_REF
    assert signal.provider_payment_id == _PAYMENT_ID


async def test_parse_webhook_accepts_either_signature_after_a_secret_rotation() -> None:
    raw, headers = _signed(_event("payment.confirmed"))
    headers["X-CryptoPay-Signature"] = f"v1={'0' * 64}, {headers['X-CryptoPay-Signature']}"

    assert await _gateway().parse_webhook(webhook(raw, headers)) is not None


@pytest.mark.parametrize(
    "headers",
    [
        {"X-CryptoPay-Signature": "v1=" + "0" * 64},
        {"X-CryptoPay-Signature": "0" * 64},
        {"X-CryptoPay-Timestamp": "not-a-number"},
    ],
)
async def test_parse_webhook_refuses_a_bad_signature(headers: dict[str, str]) -> None:
    raw, signed = _signed(_event("payment.confirmed"))
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(raw, {**signed, **headers}))
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(raw))


async def test_parse_webhook_refuses_an_altered_body() -> None:
    raw, headers = _signed(_event("payment.confirmed"))
    tampered = raw.replace(b'"5.50"', b'"0.01"')
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(tampered, headers))


async def test_parse_webhook_refuses_an_old_delivery() -> None:
    raw, headers = _signed(_event("payment.confirmed"), timestamp=int(time.time()) - 301)
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(raw, headers))


async def test_parse_webhook_does_not_accept_the_api_key_as_the_signing_key() -> None:
    raw, headers = _signed(_event("payment.confirmed"), secret=b"cpr_test_key")
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(raw, headers))


@pytest.mark.parametrize(
    ("status", "reported"),
    [("failed", TransactionStatus.FAILED), ("cancelled", TransactionStatus.CANCELED)],
)
async def test_parse_webhook_reports_a_payment_that_can_no_longer_be_paid(
    status: str, reported: TransactionStatus
) -> None:
    raw, headers = _signed(_event("payment.failed", status=status))

    signal = await _gateway().parse_webhook(webhook(raw, headers))

    assert signal is not None and signal.claims_paid is False
    assert signal.reported_status is reported


@pytest.mark.parametrize(
    ("event_type", "status"),
    [
        ("payment.created", "pending"),
        ("payment.processing", "processing"),
        ("payment.underpaid", "underpaid"),
        ("payment.expired", "expired"),
        ("payment.held", "held"),
    ],
)
async def test_parse_webhook_ignores_events_that_do_not_settle_an_order(
    event_type: str, status: str
) -> None:
    raw, headers = _signed(_event(event_type, status=status))
    assert await _gateway().parse_webhook(webhook(raw, headers)) is None


async def test_parse_webhook_ignores_events_without_one_of_our_orders() -> None:
    ping, ping_headers = _signed({"id": "evt_2", "type": "test.ping", "data": {}})
    assert await _gateway().parse_webhook(webhook(ping, ping_headers)) is None

    other, other_headers = _signed(_event("payment.confirmed", merchant_order_id=None))
    assert await _gateway().parse_webhook(webhook(other, other_headers)) is None


async def test_fetch_payment_reads_the_payment_by_id() -> None:
    http = HttpRecorder(json_response(_payment()))

    payment = await _gateway(http=http.client).fetch_payment(make_order(), _SIGNAL)

    assert http.last.method == "GET"
    assert http.last.url == f"https://api.cripay.app/v1/payments/{_PAYMENT_ID}"
    assert http.last.headers["Authorization"] == "Bearer cpr_test_key"
    assert payment.paid is True
    assert payment.amount == Decimal("5.50")
    assert payment.currency == "USD"
    assert payment.reference == ORDER_REF


async def test_fetch_payment_falls_back_to_the_stored_payment_id() -> None:
    http = HttpRecorder(json_response(_payment()))
    order = make_order(external_payment_id=_PAYMENT_ID)

    await _gateway(http=http.client).fetch_payment(
        order, WebhookSignal(reference=ORDER_REF, claims_paid=True)
    )

    assert http.last.url.path == f"/v1/payments/{_PAYMENT_ID}"


async def test_fetch_payment_without_a_payment_id_fails() -> None:
    with pytest.raises(PaymentGatewayError):
        await _gateway().fetch_payment(
            make_order(), WebhookSignal(reference=ORDER_REF, claims_paid=True)
        )


@pytest.mark.parametrize(
    "status", ["pending", "processing", "underpaid", "expired", "held", "failed"]
)
async def test_fetch_payment_does_not_claim_an_unpaid_payment(status: str) -> None:
    http = HttpRecorder(json_response(_payment(status=status)))
    payment = await _gateway(http=http.client).fetch_payment(make_order(), _SIGNAL)
    assert payment.paid is False


async def test_confirm_credits_a_full_payment() -> None:
    order = make_order(currency=Currency.USD, final_price=Decimal("5.50"))
    http = HttpRecorder(json_response(_payment()))

    assert await _gateway(http=http.client).confirm(order, _SIGNAL) is not None


async def test_confirm_rejects_a_payment_for_another_order() -> None:
    order = make_order(currency=Currency.USD, final_price=Decimal("5.50"))
    http = HttpRecorder(json_response(_payment(merchant_order_id="another-order")))

    assert await _gateway(http=http.client).confirm(order, _SIGNAL) is None


async def test_confirm_rejects_a_smaller_amount_or_another_currency() -> None:
    order = make_order(currency=Currency.USD, final_price=Decimal("5.50"))
    cheaper = HttpRecorder(json_response(_payment(amount="5.00")))
    in_euros = HttpRecorder(json_response(_payment(currency="EUR")))

    assert await _gateway(http=cheaper.client).confirm(order, _SIGNAL) is None
    assert await _gateway(http=in_euros.client).confirm(order, _SIGNAL) is None
