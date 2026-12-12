from typing import Final

from app.core.actor import Actor
from app.core.events import changed_fields
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission, PermissionPolicy
from app.modules.plans.dto import PlanDto, PlanPartsDto
from app.modules.plans.events import PlanChangedEvent
from app.modules.plans.repository import PlanRepository

_SQUAD_FIELDS: Final[tuple[str, ...]] = ("internal_squads", "external_squad")
_ACCESS_FIELDS: Final[tuple[str, ...]] = ("availability", "allowed_telegram_ids", "allowed_emails")


def require_part_permissions(actor: Actor, parts: PlanPartsDto) -> None:
    for part, permission in (
        (parts.durations, Permission.PLANS_DURATIONS_MANAGE),
        (parts.squads, Permission.PLANS_SQUADS_MANAGE),
        (parts.access, Permission.PLANS_ACCESS_MANAGE),
    ):
        if part is not None:
            PermissionPolicy.require(actor, permission)


async def save_parts(
    repository: PlanRepository,
    event_publisher: EventPublisher,
    actor: Actor,
    plan: PlanDto,
    parts: PlanPartsDto,
) -> PlanDto:
    if parts.durations is not None:
        plan = await repository.set_durations(plan.id, parts.durations)
        await event_publisher.publish(
            PlanChangedEvent(actor=actor, action="durations", plan_id=plan.id)
        )
    if parts.squads is not None:
        before, plan = plan, await repository.update_squads(plan.id, parts.squads)
        await event_publisher.publish(
            PlanChangedEvent(
                actor=actor,
                action="squads",
                plan_id=plan.id,
                changed_fields=changed_fields(before, plan, _SQUAD_FIELDS),
            )
        )
    if parts.access is not None:
        before, plan = plan, await repository.update_access(plan.id, parts.access)
        await event_publisher.publish(
            PlanChangedEvent(
                actor=actor,
                action="access",
                plan_id=plan.id,
                changed_fields=changed_fields(before, plan, _ACCESS_FIELDS),
            )
        )
    return plan
