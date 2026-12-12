from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.blacklist.dto import BlacklistSettingsDto
from app.modules.blacklist.repository import BlacklistRepository


class GetBlacklistSettingsUseCase(UseCase[None, BlacklistSettingsDto]):
    required_permission = Permission.BLACKLIST_SETTINGS_VIEW

    def __init__(self, blacklist_repository: BlacklistRepository, uow: UnitOfWork) -> None:
        self._blacklist_repository = blacklist_repository
        self._uow = uow

    async def _execute(self, actor: Actor, data: None) -> BlacklistSettingsDto:
        async with self._uow:
            return await self._blacklist_repository.get_settings()
