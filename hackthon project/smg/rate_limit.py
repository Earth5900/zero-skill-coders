from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

_ATTEMPTS = defaultdict(deque)
THRESHOLD = 5
WINDOW = timedelta(minutes=5)


def is_blocked(key: str) -> bool:
    now = datetime.now(timezone.utc)
    q = _ATTEMPTS[key]
    while q and now - q[0] > WINDOW:
        q.popleft()
    return len(q) >= THRESHOLD


def record_failure(key: str) -> None:
    _ATTEMPTS[key].append(datetime.now(timezone.utc))


def reset(key: str) -> None:
    _ATTEMPTS.pop(key, None)
