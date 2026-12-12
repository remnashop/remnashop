from datetime import datetime, timedelta
from typing import Final, Optional

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import BackupKind
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.backups.dto import BackupRunDto, BackupSettingsDto, BackupStatsDto
from app.modules.backups.repository import BackupRepository
from app.modules.backups.schedule import backup_due_at, scheduled_kinds

# failed runs are never rotated away: an old failure would stay on the page for good
FAILED_WINDOW: Final[timedelta] = timedelta(days=30)


def next_scheduled_run(
    settings: BackupSettingsDto, latest: Optional[BackupRunDto], now: datetime
) -> Optional[datetime]:
    # mirrors tasks.auto_backup: an hourly cron tick fires once the interval
    # since the last completed database backup has elapsed
    if not settings.enabled:
        return None
    due = backup_due_at(settings, latest, now)
    tick = due.replace(minute=0, second=0, microsecond=0)
    return tick if tick == due else tick + timedelta(hours=1)


class GetBackupStatsUseCase(UseCase[None, BackupStatsDto]):
    required_permission = Permission.BACKUPS_VIEW

    def __init__(self, backup_repository: BackupRepository, uow: UnitOfWork) -> None:
        self._backup_repository = backup_repository
        self._uow = uow

    async def _execute(self, actor: Actor, data: None) -> BackupStatsDto:
        async with self._uow:
            settings = await self._backup_repository.get_settings()
            latest = await self._backup_repository.find_latest_completed(BackupKind.DATABASE)
            now = datetime_now()
            completed, failed, total_size = await self._backup_repository.count_by_status(
                failed_since=now - FAILED_WINDOW
            )
            next_runs = []
            if settings.enabled:
                for kind in scheduled_kinds(settings):
                    last_run = latest
                    if kind is not BackupKind.DATABASE:
                        last_run = await self._backup_repository.find_latest_completed(kind)
                    next_run = next_scheduled_run(settings, last_run, now)
                    if next_run is not None:
                        next_runs.append(next_run)
        return BackupStatsDto(
            completed_count=completed,
            failed_count=failed,
            total_size_bytes=total_size,
            last_database_backup=latest,
            next_run_at=min(next_runs, default=None),
        )
