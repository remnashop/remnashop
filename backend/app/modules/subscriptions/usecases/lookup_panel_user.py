from remnapy import RemnawaveSDK
from remnapy.exceptions import NotFoundError as RemnawaveNotFoundError
from remnapy.models import UserResponseDto
from remnapy.models.users import ResolveUserRequestBodyDto

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotFoundError
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.plans import PlanRepository
from app.modules.subscriptions.dto import LookupPanelUserDto, PanelCandidateDto, PanelMatch
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.usecases._panel_candidates import contact_matches, panel_candidate
from app.modules.users import UserRepository, get_visible_target


class LookupPanelUserUseCase(UseCase[LookupPanelUserDto, PanelCandidateDto]):
    """One panel user by its id, username or short uuid, as a candidate for the customer."""

    required_permission = Permission.SUBSCRIPTIONS_PANEL_USER_LOOKUP

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        plan_repository: PlanRepository,
        remnawave_sdk: RemnawaveSDK,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._plan_repository = plan_repository
        self._remnawave_sdk = remnawave_sdk
        self._uow = uow

    async def _execute(self, actor: Actor, data: LookupPanelUserDto) -> PanelCandidateDto:
        async with self._uow:
            customer = await get_visible_target(self._user_repository, actor, data.user_id)
            plans = await self._plan_repository.list_all()
        user = await self._find(data.query.strip())
        async with self._uow:
            candidate = await panel_candidate(
                self._subscription_repository,
                self._user_repository,
                actor,
                user,
                customer,
                [PanelMatch.MANUAL, *contact_matches(user, customer)],
                plans,
                datetime_now(),
            )
        if candidate is None:
            raise self._not_found(data.query)
        return candidate

    async def _find(self, query: str) -> UserResponseDto:
        keys = [
            ResolveUserRequestBodyDto(username=query),
            ResolveUserRequestBodyDto(short_uuid=query),
        ]
        if query.isdigit():
            keys.insert(0, ResolveUserRequestBodyDto(id=int(query)))
        for key in keys:
            try:
                resolved = await self._remnawave_sdk.users.resolve_user(key)
                return await self._remnawave_sdk.users.get_user_by_id(resolved.id)
            except RemnawaveNotFoundError:
                continue
        raise self._not_found(query)

    def _not_found(self, query: str) -> NotFoundError:
        # a panel user of hidden staff answers like a missing one
        return NotFoundError(f"Panel user '{query}' not found", code=ErrorCode.PANEL_USER_NOT_FOUND)
