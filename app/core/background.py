"""Fire-and-forget background work that is not silently lost.

``asyncio.create_task`` only keeps a *weak* reference to the task. If nothing else holds it,
the garbage collector can destroy the task part-way through (see the Python docs for
``asyncio.create_task``), so a streamed announcement could simply never be delivered.
Keeping a strong reference until the task finishes avoids that.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

_background_tasks: set[asyncio.Task] = set()


def spawn_background(coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task
