from remnapy import RemnawaveSDK
from remnapy.exceptions import NotFoundError as RemnawaveNotFoundError
from remnapy.models import UserResponseDto

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.plans import PlanDto, PlanRepository
from app.modules.subscriptions.dto import (
    PanelCandidateDto,
    PanelCandidateState,
    SubscriptionDto,
    SubscriptionPanelDiffDto,
    UserPanelCandidatesDto,
    UserPanelSubscriptionDto,
)
from app.modules.subscriptions.panel_squads import PanelSquadCatalog, missing_by_kind
from app.modules.subscriptions.panel_sync import panel_diff
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.usecases._panel_candidates import (
    contact_matches,
    panel_candidate,
    panel_users_where,
)
from app.modules.users import UserDto, UserRepository, get_visible_target


class GetUserPanelCandidatesUseCase(UseCase[int, UserPanelCandidatesDto]):
    """A customer's subscriptions against the panel, and the panel users sharing
    their Telegram id or email that no subscription of theirs stands for."""

    required_permission = Permission.SUBSCRIPTIONS_USER_PANEL_CANDIDATES_VIEW

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        plan_repository: PlanRepository,
        remnawave_sdk: RemnawaveSDK,
        squad_catalog: PanelSquadCatalog,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._plan_repository = plan_repository
        self._remnawave_sdk = remnawave_sdk
        self._squad_catalog = squad_catalog
        self._uow = uow

    async def _execute(self, actor: Actor, data: int) -> UserPanelCandidatesDto:
        async with self._uow:
            customer = await get_visible_target(self._user_repository, actor, data)
            subscriptions = await self._subscription_repository.get_live_by_user(customer.id)
            plans = await self._plan_repository.list_all()
        return UserPanelCandidatesDto(
            subscriptions=await self._subscription_rows(subscriptions, customer),
            candidates=await self._candidates(actor, customer, plans),
        )

    async def _subscription_rows(
        self, subscriptions: list[SubscriptionDto], customer: UserDto
    ) -> list[UserPanelSubscriptionDto]:
        if not subscriptions:
            return []
        # read fresh, once: a squad the admin has just made in the panel counts
        known = frozenset(squad.uuid for squad in await self._squad_catalog.fetch())
        rows: list[UserPanelSubscriptionDto] = []
        for subscription in subscriptions:
            missing = missing_by_kind(
                [(subscription.internal_squads, subscription.external_squad)], known
            )
            try:
                panel_user = await self._remnawave_sdk.users.get_user_by_id(
                    subscription.remnawave_user_id
                )
            except RemnawaveNotFoundError:
                fields, missing_in_panel = [], True
            else:
                fields, missing_in_panel = panel_diff(subscription, panel_user, customer), False
            diff = SubscriptionPanelDiffDto(
                subscription_id=subscription.id,
                missing_in_panel=missing_in_panel,
                fields=fields,
                missing_squads=missing,
            )
            rows.append(UserPanelSubscriptionDto(subscription=subscription, diff=diff))
        return rows

    async def _candidates(
        self, actor: Actor, customer: UserDto, plans: list[PlanDto]
    ) -> list[PanelCandidateDto]:
        found: dict[int, UserResponseDto] = {}
        if customer.telegram_id is not None:
            for user in await panel_users_where(
                self._remnawave_sdk, telegram_id=customer.telegram_id
            ):
                found[user.id] = user
        if customer.email:
            for user in await panel_users_where(self._remnawave_sdk, email=customer.email):
                found[user.id] = user

        now = datetime_now()
        candidates: list[PanelCandidateDto] = []
        async with self._uow:
            for user in sorted(found.values(), key=lambda user: user.id):
                # the panel's filter is trusted only as far as the keys really match
                if not (matches := contact_matches(user, customer)):
                    continue
                candidate = await panel_candidate(
                    self._subscription_repository,
                    self._user_repository,
                    actor,
                    user,
                    customer,
                    matches,
                    plans,
                    now,
                )
                if candidate is not None and candidate.state is not PanelCandidateState.LINKED_HERE:
                    candidates.append(candidate)
        return candidates
