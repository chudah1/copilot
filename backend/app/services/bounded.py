"""Ordered, bounded I/O for independent items. Keep database sessions out of workers."""
import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")


async def bounded_map(fn: Callable[[T], Awaitable[R]], items: Iterable[T], *, limit: int = 4) -> list[R]:
    if limit < 1:
        raise ValueError("limit must be positive")
    pending = enumerate(items)
    completed: dict[int, R] = {}

    async def worker():
        for index, item in pending:
            completed[index] = await fn(item)

    tasks = [asyncio.create_task(worker()) for _ in range(limit)]
    try:
        await asyncio.gather(*tasks)
    finally:
        # Preserve the original exception (including HTTP errors), not an ExceptionGroup.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return [completed[i] for i in range(len(completed))]
