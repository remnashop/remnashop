import pytest
from pydantic import SecretStr, ValidationError

from app.core.config.bot import BotConfig, _is_local_host


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("telegram-bot-api", True),
        ("localhost", True),
        ("127.0.0.1", True),
        ("10.0.0.5", True),
        ("::1", True),
        ("bot-api.example.com", False),
        ("8.8.8.8", False),
    ],
)
def test_plain_http_is_quiet_only_for_a_local_host(host: str, local: bool) -> None:
    assert _is_local_host(host) is local


def test_webhook_goes_to_app_domain_by_default() -> None:
    url = BotConfig(webhook_domain="").webhook_url(SecretStr("shop.example.com"))
    assert url.get_secret_value() == "https://shop.example.com/api/v1/telegram"


def test_webhook_goes_to_the_relay_when_set() -> None:
    config = BotConfig(webhook_domain="relay.example.net")
    url = config.webhook_url(SecretStr("shop.example.com"))
    assert url.get_secret_value() == "https://relay.example.net/api/v1/telegram"


def test_webhook_domain_rejects_a_url() -> None:
    with pytest.raises(ValidationError):
        BotConfig(webhook_domain="https://relay.example.net")
