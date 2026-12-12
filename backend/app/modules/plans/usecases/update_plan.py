from dataclasses import fields
from typing import Final

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.events import changed_fields
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.plans.dto import PlanDto, UpdatePlanDto
from app.modules.plans.events import PlanChangedEvent
from app.modules.plans.plan_parts import require_part_permissions, save_parts
from app.modules.plans.repository import PlanRepository
from app.modules.plans.rules import normalize_update

_PLAN_FIELDS: Final[tuple[str, ...]] = tuple(
    field.name
    for field in fields(UpdatePlanDto)
    if field.name not in ("plan_id", "cleared", "parts")
)


def _edits_fields(data: UpdatePlanDto) -> bool:
    return bool(data.cleared) or any(getattr(data, name) is not None for name in _PLAN_FIELDS)


class UpdatePlanUseCase(UseCase[UpdatePlanDto, PlanDto]):
    required_permission = Permission.PLANS_UPDATE

    def __init__(
        self, plan_repository: PlanRepository, uow: UnitOfWork, event_publisher: EventPublisher
    ) -> None:
        self._plan_repository = plan_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: UpdatePlanDto) -> PlanDto:
        require_part_permissions(actor, data.parts)
        async with self._uow:
            # locked: a concurrent activation must see the new durations or wait for them
            current = await self._plan_repository.get_by_id_for_update(data.plan_id)
            plan = await self._plan_repository.update(normalize_update(current, data))
            if _edits_fields(data):
                await self._event_publisher.publish(
                    PlanChangedEvent(
                        actor=actor,
                        action="update",
                        plan_id=plan.id,
                        changed_fields=changed_fields(current, plan, _PLAN_FIELDS),
                    )
                )
            plan = await save_parts(
                self._plan_repository, self._event_publisher, actor, plan, data.parts
            )
        logger.info(f"{actor.log} Updated plan '{plan.id}'")
        return plan
