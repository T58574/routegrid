"""Storage backend factory — SQLite only."""

import logging

from memory.storage.base import StorageBackend
from memory.storage.sqlite_backend import SQLiteBackend

logger = logging.getLogger(__name__)


async def get_backend(settings=None) -> StorageBackend:
    """Create and initialize the SQLite storage backend."""
    backend = SQLiteBackend()
    await backend.initialize()
    logger.info("Storage backend: SQLite (local)")
    return backend
