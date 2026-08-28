"""RecQL Microsoft SQL Server 2025 backend plugin."""

from __future__ import annotations

from typing import Any

from recql.catalog import EngineCatalog
from recql.plugins.base import PluginRegistry
from recql_mssql.registry import mssql_registry

__version__ = "0.1.0"


async def open_registry(
    *,
    catalog: EngineCatalog | None = None,
    pool: Any = None,
    dims: int | None = None,
    plugin_cfg: dict[str, Any] | None = None,
    **kwargs: Any,
) -> PluginRegistry:
    """Build PluginRegistry for SQL Server 2025."""
    return await mssql_registry(
        pool,
        catalog=catalog,
        dims=dims,
        plugin_cfg=plugin_cfg,
        **kwargs,
    )


__all__ = ["open_registry", "__version__"]
