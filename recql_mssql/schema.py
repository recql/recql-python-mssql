"""Microsoft SQL Server operational tables from ``PaginationKvBinding`` (no fixed names)."""

from __future__ import annotations

from typing import Any

from recql.catalog.bindings import PaginationKvBinding
from recql_mssql.db import MssqlDb, execute


def pagination_seen_ddl(kv: PaginationKvBinding | None = None) -> str:
    b = kv or PaginationKvBinding()
    return f"""
    IF OBJECT_ID('{b.from_sql}', 'U') IS NULL
    CREATE TABLE [{b.from_sql}] (
        [{b.key_column}] VARCHAR(512) NOT NULL,
        [{b.item_id_column}] VARCHAR(128) NOT NULL,
        [{b.expires_at_column}] DATETIME2 NOT NULL,
        PRIMARY KEY ([{b.key_column}], [{b.item_id_column}])
    );
    """



ARTIFACT_REGISTRY_DDL = """
IF OBJECT_ID('artifact_registry', 'U') IS NULL
CREATE TABLE artifact_registry (
    kind VARCHAR(32) NOT NULL,
    name VARCHAR(128) NOT NULL,
    version VARCHAR(64) NOT NULL,
    dims INT,
    config_hash VARCHAR(64),
    feature_spec NVARCHAR(MAX),
    created_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY (kind, name, version)
);
"""


async def ensure_operational_tables(db: Any, *, kv: PaginationKvBinding | None = None) -> None:
    """Create RecQL operational tables when bindings allow."""
    handle = db if isinstance(db, MssqlDb) else MssqlDb(db)
    binding = kv or PaginationKvBinding()
    if binding.ensure_table:
        await execute(handle, pagination_seen_ddl(binding))
    await execute(handle, ARTIFACT_REGISTRY_DDL)
