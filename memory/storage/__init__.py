"""Storage backend factory.

Selects Supabase (cloud) or SQLite (local) based on config and availability.
"""

import logging

from memory.storage.base import StorageBackend

logger = logging.getLogger(__name__)


async def get_backend(settings) -> StorageBackend:
    """Create and initialize the appropriate storage backend.

    Priority:
    1. If supabase_url is configured and supabase-py is installed → SupabaseBackend
    2. Otherwise → SQLiteBackend (always available)
    """
    if getattr(settings, "supabase_url", "") and getattr(settings, "supabase_key", ""):
        try:
            from memory.storage.supabase_backend import SupabaseBackend, SUPABASE_AVAILABLE

            if SUPABASE_AVAILABLE:
                backend = SupabaseBackend(settings.supabase_url, settings.supabase_key)
                await backend.initialize()
                logger.info("Storage backend: Supabase (cloud)")
                return backend
            else:
                logger.warning("supabase-py not installed, falling back to SQLite")
        except Exception as e:
            logger.warning(f"Supabase backend failed ({e}), falling back to SQLite")

    from memory.storage.sqlite_backend import SQLiteBackend

    backend = SQLiteBackend()
    await backend.initialize()
    logger.info("Storage backend: SQLite (local)")
    return backend
