import asyncio
import contextlib
from datetime import timedelta
from typing import Any

import pytest
from remnapy import RemnawaveSDK
from remnapy.models import UserResponseDto
from remnapy.models.users import GetUsersStreamResponseDto
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db.models import Subscription, User
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, PlanType, Role, SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security.permissions import TOKEN_GRANTABLE_PERMISSIONS, Permission
from app.core.utils.time import datetime_now
from app.modules.plans.dto import CreatePlanDto
from app.modules.plans.repository import PlanRepository
from app.modules.subscriptions.dto import (
    CreateSubscriptionDto,
    LinkPanelUserDto,
    LookupPanelUserDto,
    PanelCandidateState,
    PanelMatch,
)
from app.modules.subscriptions.panel_sync import import_snapshot
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.usecases import (
    GetUserPanelCandidatesUseCase,
    LinkPanelUserUseCase,
    LookupPanelUserUseCase,
)
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.panel_squads import FixedPanelSquads
from tests.fakes.remnawave import FakeUserStore, _user_payload, unused_sdk
from tests.modules.subscriptions.factories import create_subscription, make_eligibility

OWNER = UserDto(login="owner", name="owner", role=Role.OWNER, language=Locale.EN)


def _panel_user(remnawave_user_id: int, **overrides: Any) -> dict[str, Any]:
    payload = _user_payload(
        user_id=remnawave_user_id,
        username=f"panel_{remnawave_user_id}",
        expire_at=datetime_now() + timedelta(days=30),
    )
    payload["createdAt"] = (datetime_now() - timedelta(days=2)).isoformat()
    payload.update(overrides)
    return payload


def _candidates(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> GetUserPanelCandidatesUseCase:
    return GetUserPanelCandidatesUseCase(
        subscription_repository,
        user_repository,
        plan_repository,
        remnawave_sdk,
        FixedPanelSquads(),
        uow,
    )


def _lookup(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> LookupPanelUserUseCase:
    return LookupPanelUserUseCase(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )


async def test_candidates_match_by_telegram_id_and_email_once(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(
        CreateUserDto(name="c", telegram_id=92_001, email="c92001@example.com")
    )
    remnawave_store[92_001] = _panel_user(92_001, telegramId=92_001, email="c92001@example.com")

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, customer.id)

    assert result.subscriptions == []
    [candidate] = result.candidates
    assert candidate.remnawave_user_id == 92_001
    assert candidate.matched_by == [PanelMatch.TELEGRAM_ID, PanelMatch.EMAIL]
    assert candidate.state is PanelCandidateState.FREE
    assert candidate.plan_name == "Imported"


async def test_candidates_skip_the_panel_lookup_without_contacts(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="nobody"))
    remnawave_store[92_002] = _panel_user(92_002)

    # any request reaching the panel fails the test
    result = await _candidates(
        subscription_repository,
        user_repository,
        plan_repository,
        unused_sdk(),
        uow,
    )(OWNER, customer.id)

    assert result.candidates == []


async def test_candidate_linked_to_another_user_is_locked(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    other = await create_subscription(
        subscription_repository, user_repository, telegram_id=92_013, remnawave_user_id=92_003
    )
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=92_003))
    remnawave_store[92_003] = _panel_user(92_003, telegramId=92_003)

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, customer.id)

    [candidate] = result.candidates
    assert candidate.state is PanelCandidateState.LINKED_ELSEWHERE
    assert candidate.linked_user_id == other.user_id
    assert candidate.linked_subscription_id == other.id


async def test_candidate_with_a_deleted_subscription_is_free(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    gone = await create_subscription(
        subscription_repository, user_repository, telegram_id=92_014, remnawave_user_id=92_004
    )
    await subscription_repository.mark_deleted(gone.id)
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=92_004))
    remnawave_store[92_004] = _panel_user(92_004, telegramId=92_004)

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, customer.id)

    assert [c.state for c in result.candidates] == [PanelCandidateState.FREE]


async def test_recent_candidate_is_marked(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=92_005))
    remnawave_store[92_005] = _panel_user(
        92_005,
        telegramId=92_005,
        createdAt=(datetime_now() - timedelta(minutes=10)).isoformat(),
    )

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, customer.id)

    assert [c.state for c in result.candidates] == [PanelCandidateState.RECENT]


async def test_subscription_gone_from_the_panel_is_missing(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> None:
    subscription = await create_subscription(
        subscription_repository, user_repository, telegram_id=92_006, remnawave_user_id=92_006
    )

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, subscription.user_id)

    [row] = result.subscriptions
    assert row.subscription.id == subscription.id
    assert row.diff.missing_in_panel is True
    assert result.candidates == []


async def test_own_panel_user_is_not_a_candidate(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    subscription = await create_subscription(
        subscription_repository, user_repository, telegram_id=92_007, remnawave_user_id=92_007
    )
    remnawave_store[92_007] = _panel_user(
        92_007, telegramId=92_007, expireAt=subscription.expire_at.isoformat()
    )

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, subscription.user_id)

    assert [row.diff.missing_in_panel for row in result.subscriptions] == [False]
    assert result.candidates == []


async def test_lookup_finds_by_username_and_marks_own(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    subscription = await create_subscription(
        subscription_repository, user_repository, telegram_id=92_008, remnawave_user_id=92_008
    )
    remnawave_store[92_008] = _panel_user(92_008)

    found = await _lookup(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, LookupPanelUserDto(user_id=subscription.user_id, query="panel_92008"))

    assert found.remnawave_user_id == 92_008
    assert found.state is PanelCandidateState.LINKED_HERE
    assert found.linked_subscription_id == subscription.id
    assert found.matched_by == [PanelMatch.MANUAL]


async def test_lookup_finds_by_id(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=92_009))
    remnawave_store[92_009] = _panel_user(92_009, telegramId=92_009)

    found = await _lookup(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, LookupPanelUserDto(user_id=customer.id, query="92009"))

    assert found.state is PanelCandidateState.FREE
    assert found.matched_by == [PanelMatch.MANUAL, PanelMatch.TELEGRAM_ID]


async def test_lookup_unknown_is_not_found(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=92_010))

    with pytest.raises(NotFoundError) as caught:
        await _lookup(
            subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
        )(OWNER, LookupPanelUserDto(user_id=customer.id, query="nobody_here"))

    assert caught.value.code is ErrorCode.PANEL_USER_NOT_FOUND


async def test_candidates_hide_staff_from_admin(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    uow: UnitOfWork,
) -> None:
    admin = await user_repository.create(
        CreateUserDto(name="admin", telegram_id=92_011, role=Role.ADMIN)
    )
    staff = await user_repository.create(
        CreateUserDto(name="staff", telegram_id=92_012, role=Role.ADMIN)
    )

    with pytest.raises(NotFoundError):
        await _candidates(
            subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
        )(admin, staff.id)


def _link(
    session: AsyncSession, remnawave_sdk: RemnawaveSDK, publisher: RecordingEventPublisher
) -> LinkPanelUserUseCase:
    return LinkPanelUserUseCase(
        SubscriptionRepository(session),
        UserRepository(session),
        PlanRepository(session),
        remnawave_sdk,
        make_eligibility(session),
        publisher,
        UnitOfWork(session),
    )


async def test_link_creates_a_subscription_on_the_tagged_plan(
    session: AsyncSession,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
) -> None:
    plan = await plan_repository.create(
        CreatePlanDto(
            public_code="link-pro",
            name="Link Pro",
            type=PlanType.BOTH,
            traffic_limit=10,
            device_limit=1,
            tag="LINK_PRO",
        )
    )
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_001))
    remnawave_store[93_001] = _panel_user(93_001, tag="LINK_PRO", hwidDeviceLimit=4)
    publisher = RecordingEventPublisher()

    created = await _link(session, remnawave_sdk, publisher)(
        OWNER,
        LinkPanelUserDto(
            user_id=customer.id, remnawave_user_id=93_001, respect_subscription_limit=True
        ),
    )

    assert created.user_id == customer.id
    assert created.remnawave_user_id == 93_001
    assert created.plan_snapshot.plan_id == plan.id
    assert created.device_limit == 4
    [event] = publisher.events
    assert event.event_type == "SubscriptionEditedEvent"
    assert event.action == "link_panel_user"
    assert event.subscription_id == created.id


async def test_link_without_matching_contacts_is_allowed(
    session: AsyncSession,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_002))
    remnawave_store[93_002] = _panel_user(93_002, telegramId=777_777)

    created = await _link(session, remnawave_sdk, RecordingEventPublisher())(
        OWNER,
        LinkPanelUserDto(
            user_id=customer.id, remnawave_user_id=93_002, respect_subscription_limit=True
        ),
    )

    assert created.plan_snapshot.public_code == "imported"


async def test_link_refuses_an_already_linked_panel_user(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
) -> None:
    await create_subscription(
        subscription_repository, user_repository, telegram_id=93_013, remnawave_user_id=93_003
    )
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_003))
    remnawave_store[93_003] = _panel_user(93_003)

    with pytest.raises(ConflictError) as caught:
        await _link(session, remnawave_sdk, RecordingEventPublisher())(
            OWNER,
            LinkPanelUserDto(
                user_id=customer.id, remnawave_user_id=93_003, respect_subscription_limit=True
            ),
        )

    assert caught.value.code is ErrorCode.PANEL_USER_ALREADY_LINKED


async def test_link_refuses_a_recent_panel_user(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_004))
    remnawave_store[93_004] = _panel_user(
        93_004, createdAt=(datetime_now() - timedelta(minutes=5)).isoformat()
    )

    with pytest.raises(ConflictError) as caught:
        await _link(session, remnawave_sdk, RecordingEventPublisher())(
            OWNER,
            LinkPanelUserDto(
                user_id=customer.id, remnawave_user_id=93_004, respect_subscription_limit=True
            ),
        )

    assert caught.value.code is ErrorCode.PANEL_USER_TOO_RECENT
    assert await subscription_repository.find_by_remnawave_user_id(93_004) is None


async def test_link_refuses_an_unknown_panel_user(
    session: AsyncSession,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_008))

    with pytest.raises(NotFoundError) as caught:
        await _link(session, remnawave_sdk, RecordingEventPublisher())(
            OWNER,
            LinkPanelUserDto(
                user_id=customer.id, remnawave_user_id=93_008, respect_subscription_limit=True
            ),
        )

    assert caught.value.code is ErrorCode.PANEL_USER_NOT_FOUND


@pytest.mark.parametrize("respect_limit", [True, False])
async def test_link_respects_the_subscription_cap_only_when_asked(
    session: AsyncSession,
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    respect_limit: bool,
) -> None:
    # default cap is 3
    first = await create_subscription(
        subscription_repository, user_repository, telegram_id=93_005, remnawave_user_id=93_050
    )
    for remnawave_user_id in (93_051, 93_052):
        await subscription_repository.create(
            CreateSubscriptionDto(
                user_id=first.user_id,
                remnawave_user_id=remnawave_user_id,
                status=first.status,
                is_trial=False,
                traffic_limit=first.traffic_limit,
                device_limit=first.device_limit,
                expire_at=first.expire_at,
                url=f"https://example.com/sub/{remnawave_user_id}",
                plan_snapshot=first.plan_snapshot,
            )
        )
    remnawave_store[93_053] = _panel_user(93_053)
    link = _link(session, remnawave_sdk, RecordingEventPublisher())
    data = LinkPanelUserDto(
        user_id=first.user_id, remnawave_user_id=93_053, respect_subscription_limit=respect_limit
    )

    if respect_limit:
        with pytest.raises(ValidationError):
            await link(OWNER, data)
    else:
        assert (await link(OWNER, data)).remnawave_user_id == 93_053


async def test_link_refuses_an_unmanageable_target(
    session: AsyncSession,
    user_repository: UserRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
) -> None:
    admin = await user_repository.create(
        CreateUserDto(name="admin", telegram_id=93_006, role=Role.ADMIN)
    )
    peer = await user_repository.create(
        CreateUserDto(name="peer", telegram_id=93_007, role=Role.ADMIN)
    )
    remnawave_store[93_007] = _panel_user(93_007)

    with pytest.raises(NotFoundError):
        await _link(session, remnawave_sdk, RecordingEventPublisher())(
            admin,
            LinkPanelUserDto(
                user_id=peer.id, remnawave_user_id=93_007, respect_subscription_limit=True
            ),
        )


def test_panel_link_permissions_are_token_grantable() -> None:
    assert Permission.SUBSCRIPTIONS_LINK_PANEL_USER in TOKEN_GRANTABLE_PERMISSIONS
    assert Permission.SUBSCRIPTIONS_USER_PANEL_CANDIDATES_VIEW in TOKEN_GRANTABLE_PERMISSIONS
    assert Permission.SUBSCRIPTIONS_PANEL_USER_LOOKUP in TOKEN_GRANTABLE_PERMISSIONS


async def test_concurrent_links_create_one_subscription(
    engine: AsyncEngine, remnawave_sdk: RemnawaveSDK, remnawave_store: FakeUserStore
) -> None:
    remnawave_store[93_100] = _panel_user(93_100)
    telegram_ids = (93_101, 93_102)

    async def one_link(conn: object, user_id: int) -> str:
        session = AsyncSession(bind=conn, expire_on_commit=False)  # type: ignore[arg-type]
        try:
            await _link(session, remnawave_sdk, RecordingEventPublisher())(
                OWNER,
                LinkPanelUserDto(
                    user_id=user_id, remnawave_user_id=93_100, respect_subscription_limit=False
                ),
            )
            return "ok"
        except ConflictError as error:
            assert error.code is ErrorCode.PANEL_USER_ALREADY_LINKED
            return "conflict"
        finally:
            await session.close()

    try:
        async with contextlib.AsyncExitStack() as stack:
            conns = [await stack.enter_async_context(engine.connect()) for _ in range(3)]
            setup = AsyncSession(bind=conns[0], expire_on_commit=False)
            customers = [
                await UserRepository(setup).create(CreateUserDto(name="race", telegram_id=tg))
                for tg in telegram_ids
            ]
            await setup.commit()
            await setup.close()

            results = await asyncio.gather(
                *(one_link(conns[i + 1], customer.id) for i, customer in enumerate(customers))
            )

            assert sorted(results) == ["conflict", "ok"]
            check = AsyncSession(bind=conns[0])
            rows = (
                await check.execute(
                    select(Subscription.id).where(Subscription.remnawave_user_id == 93_100)
                )
            ).all()
            assert len(rows) == 1
            await check.close()
    finally:
        async with engine.begin() as cleanup:
            await cleanup.execute(
                delete(Subscription).where(Subscription.remnawave_user_id == 93_100)
            )
            await cleanup.execute(delete(User).where(User.telegram_id.in_(telegram_ids)))


async def test_create_refuses_a_second_live_row_for_one_panel_user(
    subscription_repository: SubscriptionRepository, user_repository: UserRepository
) -> None:
    first = await create_subscription(
        subscription_repository, user_repository, telegram_id=93_200, remnawave_user_id=93_200
    )

    with pytest.raises(ConflictError) as caught:
        await subscription_repository.create(
            CreateSubscriptionDto(
                user_id=first.user_id,
                remnawave_user_id=93_200,
                status=first.status,
                is_trial=False,
                traffic_limit=first.traffic_limit,
                device_limit=first.device_limit,
                expire_at=first.expire_at,
                url="https://example.com/sub/dup",
                plan_snapshot=first.plan_snapshot,
            )
        )

    assert caught.value.code is ErrorCode.PANEL_USER_ALREADY_LINKED


async def test_lookup_hides_a_panel_user_of_hidden_staff(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
) -> None:
    admin = await user_repository.create(
        CreateUserDto(name="admin", telegram_id=93_300, role=Role.ADMIN)
    )
    owner = await user_repository.create(
        CreateUserDto(name="boss", telegram_id=93_301, role=Role.OWNER)
    )
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_302))
    await subscription_repository.create(
        CreateSubscriptionDto(
            user_id=owner.id,
            remnawave_user_id=93_301,
            status=SubscriptionStatus.ACTIVE,
            is_trial=False,
            traffic_limit=0,
            device_limit=0,
            expire_at=datetime_now() + timedelta(days=30),
            url="https://example.com/sub/boss",
            plan_snapshot=import_snapshot(UserResponseDto.model_validate(_panel_user(93_301)), []),
        )
    )
    remnawave_store[93_301] = _panel_user(93_301, telegramId=93_302)

    with pytest.raises(NotFoundError) as caught:
        await _lookup(
            subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
        )(admin, LookupPanelUserDto(user_id=customer.id, query="panel_93301"))
    assert caught.value.code is ErrorCode.PANEL_USER_NOT_FOUND

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(admin, customer.id)
    assert result.candidates == []


async def test_candidates_drop_panel_users_matching_no_contact(
    subscription_repository: SubscriptionRepository,
    user_repository: UserRepository,
    plan_repository: PlanRepository,
    remnawave_sdk: RemnawaveSDK,
    remnawave_store: FakeUserStore,
    uow: UnitOfWork,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=93_400))
    remnawave_store[93_400] = _panel_user(93_400, telegramId=93_400)
    remnawave_store[93_401] = _panel_user(93_401, telegramId=1)

    # a panel whose filter lets through more than the exact value
    async def loose_stream(**_: Any) -> Any:
        return GetUsersStreamResponseDto.model_validate(
            {"users": list(remnawave_store.values()), "nextCursor": None, "hasMore": False}
        )

    monkeypatch.setattr(remnawave_sdk.users, "get_users_stream", loose_stream)

    result = await _candidates(
        subscription_repository, user_repository, plan_repository, remnawave_sdk, uow
    )(OWNER, customer.id)

    assert [c.remnawave_user_id for c in result.candidates] == [93_400]
