from datetime import datetime, timedelta
from typing import Final

from app.core.enums import PurchaseChannel
from app.modules.users.dto import UserDto

# every bot update and cabinet request would otherwise rewrite the row
LAST_SEEN_INTERVAL: Final[timedelta] = timedelta(minutes=1)


def last_seen_is_stale(user: UserDto, channel: PurchaseChannel, now: datetime) -> bool:
    return (
        user.last_seen_at is None
        or user.last_seen_channel is not channel
        or now - user.last_seen_at >= LAST_SEEN_INTERVAL
    )
