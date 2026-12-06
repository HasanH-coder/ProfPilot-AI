"""Running independent database reads at once.

Every call to the database is a round trip, so reads that don't depend on each other are made at the same
time: a request then waits for the slowest of them, not for their sum.
"""

import asyncio
from collections.abc import Awaitable
from typing import Any


async def concurrently(*calls: Awaitable[Any]) -> list[Any]:
    """The results of `calls`, run at once. Every call finishes before this returns (none is left running
    behind a failure), and a failure is raised in argument order: the error is the one the calls would have
    raised one after another, whichever happened to finish first."""
    results = await asyncio.gather(*calls, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results
