from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from pydantic import Field

from app.core.dto import BaseDto, TimestampMixin
from app.core.enums import PaymentGatewayType, PaymentMethodKind


def default_telegram_enabled(gateway_type: PaymentGatewayType) -> bool:
    # Telegram allows only Stars for digital goods in bots and Mini Apps
    return gateway_type is PaymentGatewayType.TELEGRAM_STARS


def cabinet_allowed(gateway_type: PaymentGatewayType) -> bool:
    # Stars are paid only through Telegram's invoice popup, never in a browser
    return gateway_type is not PaymentGatewayType.TELEGRAM_STARS


class PaymentGatewayDto(BaseDto, TimestampMixin):
    type: PaymentGatewayType
    order_index: int = 0
    is_active: bool = False
    is_configured: bool = False
    flags: dict[str, bool] = Field(default_factory=dict)
    # non-secret settings as stored; secrets never leave the repository
    values: dict[str, str] = Field(default_factory=dict)
    splits_channels: bool = False
    telegram_enabled: bool = False
    cabinet_enabled: bool = True
    is_recommended: bool = False
    recommended_method: Optional[PaymentMethodKind] = None

    def offered_in(self, *, in_telegram: bool) -> bool:
        return self.telegram_enabled if in_telegram else self.cabinet_enabled


class PaymentMethodMarkupDto(BaseDto):
    gateway_type: PaymentGatewayType
    # None: the gateway as a whole, YooKassa's full payment page included
    method: Optional[PaymentMethodKind] = None
    percent: Decimal


@dataclass(frozen=True, kw_only=True)
class GatewayMarkupDto:
    # None: the gateway as a whole, YooKassa's full payment page included
    method: Optional[PaymentMethodKind] = None
    percent: Decimal


@dataclass(frozen=True, kw_only=True)
class SetGatewayMarkupsDto:
    gateway_type: PaymentGatewayType
    markups: list[GatewayMarkupDto]


@dataclass(frozen=True, kw_only=True)
class UpdateGatewaySettingsDto:
    type: PaymentGatewayType
    values: dict[str, str]


@dataclass(frozen=True, kw_only=True)
class ReorderGatewaysDto:
    ordered_types: list[PaymentGatewayType]


@dataclass(frozen=True, kw_only=True)
class SetRecommendedGatewayDto:
    type: PaymentGatewayType
    method: Optional[PaymentMethodKind] = None


@dataclass(frozen=True, kw_only=True)
class SetGatewayActiveDto:
    type: PaymentGatewayType
    is_active: bool


@dataclass(frozen=True, kw_only=True)
class UpdateGatewayChannelsDto:
    type: PaymentGatewayType
    telegram_enabled: Optional[bool] = None
    cabinet_enabled: Optional[bool] = None
