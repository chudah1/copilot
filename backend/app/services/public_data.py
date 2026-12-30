"""Coalesce concurrent reads of the same public data, never user-specific work."""
import asyncio
from collections.abc import Awaitable, Callable, Hashable
from typing import TypeVar

T = TypeVar("T")
_pending: dict[tuple[asyncio.AbstractEventLoop, Hashable], asyncio.Task] = {}


async def singleflight(key: Hashable, fetch: Callable[[], Awaitable[T]]) -> T:
    """Each waiter owns its timeout, not the shared lookup. Results aren't retained."""
    slot = (asyncio.get_running_loop(), key)
    task = _pending.get(slot)
    if task is None:
        async def run():
            try:
                return await fetch()
            finally:
                _pending.pop(slot, None)

        task = asyncio.create_task(run())
        _pending[slot] = task
        # Retrieve any exception even if every waiter has already timed out.
        task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
    return await asyncio.shield(task)
