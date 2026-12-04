"""Local lifecycle lock shared by ingestion and project deletion."""

import asyncio
from weakref import WeakValueDictionary

from .runtime import ProjectGraph


_locks: WeakValueDictionary[tuple[int, str], asyncio.Lock] = WeakValueDictionary()


def project_lock(project: ProjectGraph) -> asyncio.Lock:
    """Serialize writes for one group within the single runtime process."""
    key = (id(project.graph), project.group_id)
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock
