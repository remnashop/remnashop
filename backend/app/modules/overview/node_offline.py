from datetime import datetime
from typing import Final

from app.modules.event_log import EventLogRepository
from app.modules.subscriptions import NodeConnectionLostEvent, NodeConnectionRestoredEvent

_LOST: Final[str] = NodeConnectionLostEvent.__name__
_RESTORED: Final[str] = NodeConnectionRestoredEvent.__name__


async def offline_since(repository: EventLogRepository, names: list[str]) -> dict[str, datetime]:
    # the panel's lastStatusChange is rewritten on every failed health check, so the
    # outage start comes from its node.connection_lost webhook; a restore newer than
    # the loss means this outage's webhook never arrived
    if not names:
        return {}
    last = await repository.last_occurred_by_payload_value(
        frozenset({_LOST, _RESTORED}), "node_name", names
    )
    result: dict[str, datetime] = {}
    for name in names:
        lost = last.get((_LOST, name))
        restored = last.get((_RESTORED, name))
        if lost is not None and (restored is None or lost > restored):
            result[name] = lost
    return result
