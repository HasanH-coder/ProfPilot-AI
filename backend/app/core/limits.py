"""Spending and load controls: how much AI work one professor, and this server, can ask for at once.

Who may do what is decided by authentication and Row Level Security; these limits decide how much. They
keep one account (a script, a stuck page, many assessments at once) from multiplying provider charges
and load for everyone:

- requests that may start AI work, per professor, in a sliding window (`admit_ai_request`);
- background jobs running at once, per professor, counted in the database (see JobRunner.start), so it
  holds whatever server the jobs run on;
- OpenAI requests in flight from this server, for everyone together (`ai_slot`): the others wait.

The request window and the in-flight cap are kept by this server process (the API runs as one process;
see jobs.py). Settings: app/core/config.py.
"""

import asyncio
import time
import weakref
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.errors import RateLimitedError

_recent: dict[str, deque[float]] = defaultdict(deque)
_slots: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]]" = weakref.WeakKeyDictionary()


def admit_ai_request(professor_id: str) -> None:
    """Counts one request that may start AI work; refuses it when this professor has made too many lately."""
    now = time.monotonic()
    window = _recent[professor_id]
    while window and now - window[0] > settings.ai_request_window_seconds:
        window.popleft()
    if len(window) >= settings.ai_requests_per_window:
        wait = max(1, round(settings.ai_request_window_seconds - (now - window[0])))
        minutes = max(1, round(wait / 60))
        raise RateLimitedError(
            f"That's a lot of AI work in a short time. Please wait about {minutes} minute{'s' if minutes > 1 else ''} "
            "and try again."
        )
    window.append(now)


def reset() -> None:
    """Forgets every request counted (tests)."""
    _recent.clear()


@asynccontextmanager
async def ai_slot() -> AsyncIterator[None]:
    """Held while one OpenAI request is in flight: at most MAX_CONCURRENT_AI_REQUESTS at once on this server."""
    loop = asyncio.get_running_loop()
    size = settings.max_concurrent_ai_requests
    held = _slots.get(loop)
    if held is None or held[0] != size:
        held = _slots[loop] = (size, asyncio.Semaphore(size))
    async with held[1]:
        yield
