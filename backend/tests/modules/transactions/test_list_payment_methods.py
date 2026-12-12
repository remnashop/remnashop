import pytest

from app.core.db.uow import UnitOfWork
from app.core.enums import (
    Currency,
    Locale,
    PaymentGatewayType,
    PaymentMethodKind,
    TransactionStatus,
)
from app.modules.gateways.repository import GatewayRepository
from app.modules.settings.dto import UpdateShopSettingsDto
from app.modules.settings.repository import SettingsRepository
from app.modules.transactions.dto import ListPaymentMethodsDto, PaymentMethodDto
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.usecases import ListPaymentMethodsUseCase
from app.modules.translations import TranslationRepository
from app.modules.users import UserRepository
from app.modules.users.dto import CreateUserDto, UserDto
from tests.modules.transactions.test_repository import _order_dto

_IN_CABINET = ListPaymentMethodsDto(in_telegram=False, split_methods=True)
_IN_OLD_CABINET = ListPaymentMethodsDto(in_telegram=False)
_IN_TELEGRAM = ListPaymentMethodsDto(in_telegram=True)


@pytest.fixture
def use_case(
    gateway_repository: GatewayRepository,
    transaction_repository: TransactionRepository,
    settings_repository: SettingsRepository,
    translation_repository: TranslationRepository,
    uow: UnitOfWork,
) -> ListPaymentMethodsUseCase:
    return ListPaymentMethodsUseCase(
        gateway_repository, transaction_repository, settings_repository, translation_repository, uow
    )


@pytest.fixture
async def actor(user_repository: UserRepository) -> UserDto:
    return await user_repository.create(CreateUserDto(name="buyer", telegram_id=700_101))


async def _activate_yookassa(
    gateway_repository: GatewayRepository, uow: UnitOfWork, **extra: str
) -> None:
    async with uow:
        await gateway_repository.update_settings(
            PaymentGatewayType.YOOKASSA, {"shop_id": "1", "api_key": "k", **extra}
        )
        await gateway_repository.set_active(PaymentGatewayType.YOOKASSA, True)


@pytest.fixture
async def active_yookassa(gateway_repository: GatewayRepository, uow: UnitOfWork) -> None:
    await _activate_yookassa(gateway_repository, uow)


@pytest.fixture
async def receipt_yookassa(gateway_repository: GatewayRepository, uow: UnitOfWork) -> None:
    await _activate_yookassa(gateway_repository, uow, vat_code="1")


@pytest.fixture
async def active_stars_paid_only(gateway_repository: GatewayRepository, uow: UnitOfWork) -> None:
    async with uow:
        await gateway_repository.update_settings(
            PaymentGatewayType.TELEGRAM_STARS, {"require_paid_purchase": "true"}
        )
        await gateway_repository.set_active(PaymentGatewayType.TELEGRAM_STARS, True)


@pytest.fixture
async def paid_yookassa_order(
    transaction_repository: TransactionRepository, uow: UnitOfWork, actor: UserDto, plan_id: int
) -> None:
    async with uow:
        created = await transaction_repository.create(
            _order_dto(user_id=actor.id, plan_id=plan_id, idempotency_key="paid-order")
        )
        await transaction_repository.mark_status(created.id, TransactionStatus.PAID)


async def test_lists_only_active_configured_gateways(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, active_yookassa: None
) -> None:
    methods = await use_case(actor, _IN_CABINET)

    assert [m.gateway_type for m in methods] == [PaymentGatewayType.YOOKASSA]
    assert methods[0].currency is Currency.RUB
    assert methods[0].requires_email is False


async def test_flags_a_gateway_that_needs_an_email(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, receipt_yookassa: None
) -> None:
    methods = await use_case(actor, _IN_CABINET)

    assert [(m.gateway_type, m.requires_email) for m in methods] == [
        (PaymentGatewayType.YOOKASSA, True)
    ]


async def test_shop_payment_email_means_no_email_is_asked(
    use_case: ListPaymentMethodsUseCase,
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
    actor: UserDto,
    receipt_yookassa: None,
) -> None:
    async with uow:
        await settings_repository.update_shop_settings(
            UpdateShopSettingsDto(
                payment_email="owner@shop.example", fields_set=frozenset({"payment_email"})
            )
        )

    assert [(m.requires_email, m.asks_email) for m in await use_case(actor, _IN_CABINET)] == [
        (False, False)
    ]


async def test_stars_hidden_until_a_paid_purchase(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, active_stars_paid_only: None
) -> None:
    assert await use_case(actor, _IN_TELEGRAM) == []


async def test_stars_shown_after_a_paid_purchase(
    use_case: ListPaymentMethodsUseCase,
    actor: UserDto,
    active_stars_paid_only: None,
    paid_yookassa_order: None,
) -> None:
    assert [m.gateway_type for m in await use_case(actor, _IN_TELEGRAM)] == [
        PaymentGatewayType.TELEGRAM_STARS
    ]


@pytest.fixture
async def active_stars(gateway_repository: GatewayRepository, uow: UnitOfWork) -> None:
    async with uow:
        await gateway_repository.set_active(PaymentGatewayType.TELEGRAM_STARS, True)


async def test_telegram_offers_only_stars_and_the_cabinet_never_does(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, active_yookassa: None, active_stars: None
) -> None:
    assert [m.gateway_type for m in await use_case(actor, _IN_TELEGRAM)] == [
        PaymentGatewayType.TELEGRAM_STARS
    ]
    assert [m.gateway_type for m in await use_case(actor, _IN_CABINET)] == [
        PaymentGatewayType.YOOKASSA
    ]


async def test_channel_flags_decide_where_a_gateway_is_offered(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
    active_yookassa: None,
) -> None:
    async with uow:
        await gateway_repository.set_channels(
            PaymentGatewayType.YOOKASSA, telegram_enabled=True, cabinet_enabled=False
        )

    assert [m.gateway_type for m in await use_case(actor, _IN_TELEGRAM)] == [
        PaymentGatewayType.YOOKASSA
    ]
    assert await use_case(actor, _IN_CABINET) == []


async def test_name_comes_from_the_customers_language_then_the_default(
    use_case: ListPaymentMethodsUseCase,
    translation_repository: TranslationRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
    actor: UserDto,
    active_yookassa: None,
    active_stars: None,
) -> None:
    russian = await user_repository.create(
        CreateUserDto(name="ru buyer", telegram_id=700_102, language=Locale.RU)
    )
    async with uow:
        await translation_repository.seed_missing(Locale.EN, "gateway-name", "YOOKASSA", "Card")
        await translation_repository.seed_missing(Locale.RU, "gateway-name", "YOOKASSA", "Карта")
        await translation_repository.seed_missing(
            Locale.EN, "gateway-name", "TELEGRAM_STARS", "Stars"
        )
        await translation_repository.seed_missing(Locale.RU, "gateway-name", "TELEGRAM_STARS", " ")

    def names(methods: list[PaymentMethodDto]) -> dict[PaymentGatewayType, str]:
        return {m.gateway_type: m.name for m in methods}

    assert names(await use_case(russian, _IN_CABINET)) == {PaymentGatewayType.YOOKASSA: "Карта"}
    assert names(await use_case(russian, _IN_TELEGRAM)) == {
        PaymentGatewayType.TELEGRAM_STARS: "Stars"
    }
    assert names(await use_case(actor, _IN_CABINET)) == {PaymentGatewayType.YOOKASSA: "Card"}


async def test_name_falls_back_to_the_gateway_type(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, active_yookassa: None
) -> None:
    assert [m.name for m in await use_case(actor, _IN_CABINET)] == ["YOOKASSA"]


async def test_yookassa_expands_into_its_configured_methods(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    translation_repository: TranslationRepository,
    uow: UnitOfWork,
    actor: UserDto,
    active_stars: None,
) -> None:
    await _activate_yookassa(
        gateway_repository, uow, payment_methods="SBP,BANK_CARD,ALL", payment_mode="both"
    )
    async with uow:
        await translation_repository.seed_missing(Locale.EN, "gateway-method-name", "SBP", "SBP")
        await translation_repository.seed_missing(
            Locale.EN, "gateway-method-name", "ALL", "Other methods"
        )

    methods = await use_case(actor, _IN_CABINET)
    yookassa = [m for m in methods if m.gateway_type is PaymentGatewayType.YOOKASSA]

    assert [m.method for m in yookassa] == [
        PaymentMethodKind.SBP,
        PaymentMethodKind.BANK_CARD,
        None,
    ]
    assert [m.name for m in yookassa] == ["SBP", "BANK_CARD", "Other methods"]
    assert all(m.currency is Currency.RUB and m.recurring_available for m in yookassa)
    # the rows of one gateway stay together, where the gateway itself stands
    types = [m.gateway_type for m in methods]
    first = types.index(PaymentGatewayType.YOOKASSA)
    assert types[first : first + 3] == [PaymentGatewayType.YOOKASSA] * 3


async def test_yookassa_without_methods_is_one_row(
    use_case: ListPaymentMethodsUseCase, actor: UserDto, active_yookassa: None
) -> None:
    methods = await use_case(actor, _IN_CABINET)

    assert [(m.gateway_type, m.method) for m in methods] == [(PaymentGatewayType.YOOKASSA, None)]
    assert methods[0].name == "YOOKASSA"


async def test_yookassa_with_only_all_methods_stays_the_gateway_row(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="ALL")

    methods = await use_case(actor, _IN_CABINET)

    assert [(m.method, m.name) for m in methods] == [(None, "YOOKASSA")]


async def test_a_client_that_does_not_ask_for_methods_gets_one_yookassa_row(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="SBP,BANK_CARD")

    methods = await use_case(actor, _IN_OLD_CABINET)

    assert [(m.gateway_type, m.method, m.name) for m in methods] == [
        (PaymentGatewayType.YOOKASSA, None, "YOOKASSA")
    ]


async def test_name_drops_a_premium_emoji_set_for_the_bot(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    translation_repository: TranslationRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="SBP")
    async with uow:
        await translation_repository.seed_missing(
            Locale.EN, "gateway-method-name", "SBP", "[💳](emoji:5425004029442798024) SBP"
        )

    # the cabinet shows the method's logo in its place
    assert [m.name for m in await use_case(actor, _IN_CABINET)] == ["SBP"]


async def _recommend_yookassa(
    gateway_repository: GatewayRepository, uow: UnitOfWork, method: PaymentMethodKind
) -> None:
    async with uow:
        await gateway_repository.set_recommended(PaymentGatewayType.YOOKASSA, method)


async def test_recommended_yookassa_method_marks_only_its_row(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="SBP,BANK_CARD")
    await _recommend_yookassa(gateway_repository, uow, PaymentMethodKind.SBP)

    methods = await use_case(actor, _IN_CABINET)

    assert [(m.method, m.is_recommended) for m in methods] == [
        (PaymentMethodKind.SBP, True),
        (PaymentMethodKind.BANK_CARD, False),
    ]


async def test_unsplit_yookassa_row_is_recommended(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="SBP,BANK_CARD")
    await _recommend_yookassa(gateway_repository, uow, PaymentMethodKind.SBP)

    (method,) = await use_case(actor, _IN_OLD_CABINET)

    assert method.is_recommended


async def test_removed_method_marks_nothing(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="SBP,BANK_CARD")
    await _recommend_yookassa(gateway_repository, uow, PaymentMethodKind.SBERPAY)

    methods = await use_case(actor, _IN_CABINET)

    assert not any(m.is_recommended for m in methods)


async def test_recommended_gateway_hidden_in_channel_marks_nothing(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow)
    async with uow:
        await gateway_repository.set_active(PaymentGatewayType.TELEGRAM_STARS, True)
        await gateway_repository.set_recommended(PaymentGatewayType.YOOKASSA, None)

    methods = await use_case(actor, _IN_TELEGRAM)

    assert [(m.gateway_type, m.is_recommended) for m in methods] == [
        (PaymentGatewayType.TELEGRAM_STARS, False)
    ]


async def test_recommended_method_comes_first(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow, payment_methods="BANK_CARD,SBP,SBERPAY")
    await _recommend_yookassa(gateway_repository, uow, PaymentMethodKind.SBERPAY)

    methods = await use_case(actor, _IN_CABINET)

    assert [m.method for m in methods] == [
        PaymentMethodKind.SBERPAY,
        PaymentMethodKind.BANK_CARD,
        PaymentMethodKind.SBP,
    ]


async def test_recommended_gateway_comes_before_earlier_gateways(
    use_case: ListPaymentMethodsUseCase,
    gateway_repository: GatewayRepository,
    uow: UnitOfWork,
    actor: UserDto,
) -> None:
    await _activate_yookassa(gateway_repository, uow)
    async with uow:
        await gateway_repository.set_active(PaymentGatewayType.TELEGRAM_STARS, True)
        await gateway_repository.set_channels(
            PaymentGatewayType.YOOKASSA, telegram_enabled=True, cabinet_enabled=True
        )
        await gateway_repository.reorder(
            [PaymentGatewayType.TELEGRAM_STARS, PaymentGatewayType.YOOKASSA]
            + [
                t
                for t in PaymentGatewayType
                if t not in {PaymentGatewayType.TELEGRAM_STARS, PaymentGatewayType.YOOKASSA}
            ]
        )
        await gateway_repository.set_recommended(PaymentGatewayType.YOOKASSA, None)

    methods = await use_case(actor, _IN_TELEGRAM)

    assert [m.gateway_type for m in methods] == [
        PaymentGatewayType.YOOKASSA,
        PaymentGatewayType.TELEGRAM_STARS,
    ]
