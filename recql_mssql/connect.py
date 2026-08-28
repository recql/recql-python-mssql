"""Open a Microsoft SQL Server pool + RecQL plugin registry from a DSN."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from recql.catalog import EngineCatalog
from recql.plugins.base import PluginRegistry


async def open_connection(
    dsn: str,
    *,
    catalog: EngineCatalog | None = None,
    min_size: int = 1,
    max_size: int = 5,
    **kwargs: Any,
) -> tuple[PluginRegistry, Callable[[], Awaitable[None]]]:
    """Return ``(registry, close)`` for ``mssql://…`` or ``sqlserver://…`` DSNs."""
    from recql_mssql import open_registry
    from recql_mssql.db import create_pool

    pool = await create_pool(dsn, min_size=min_size, max_size=max_size)
    registry = await open_registry(catalog=catalog, pool=pool, **kwargs)

    async def close() -> None:
        await pool.close()

    return registry, close
