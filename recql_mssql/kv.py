"""Microsoft SQL Server pagination KV — table/columns from ``DataBindings.pagination_kv``."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from recql.catalog.bindings import PaginationKvBinding
from recql.plugins.base import KvStore
from recql_mssql.db import MssqlDb, execute, fetch_all


class MssqlKvStore(KvStore):
    def __init__(self, db: Any, *, binding: PaginationKvBinding | None = None) -> None:
        self.db = db if isinstance(db, MssqlDb) else MssqlDb(db)
        self.binding = binding or PaginationKvBinding()
        self._ensured = False

    async def _ensure(self) -> None:
        if self._ensured:
            return
        if self.binding.ensure_table:
            from recql_mssql.schema import pagination_seen_ddl

            await execute(self.db, pagination_seen_ddl(self.binding))
        self._ensured = True

    async def load_seen(self, key: str) -> set[str]:
        await self._ensure()
        b = self.binding
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        sql = f"""
            SELECT [{b.item_id_column}] AS item_id
            FROM [{b.from_sql}]
            WHERE [{b.key_column}] = %s AND [{b.expires_at_column}] > %s
        """
        rows = await fetch_all(self.db, sql, [key, now])
        return {str(r["item_id"]) for r in rows}

    async def remember(self, key: str, ids: list[str], ttl: int) -> None:
        if not ids:
            return
        await self._ensure()
        b = self.binding
        expires = (datetime.now(timezone.utc) + timedelta(seconds=int(ttl))).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        sql = f"""
            MERGE [{b.from_sql}] WITH (HOLDLOCK) AS target
            USING (SELECT %s AS pk_val, %s AS item_val, %s AS exp_val) AS source
            ON (target.[{b.key_column}] = source.pk_val AND target.[{b.item_id_column}] = source.item_val)
            WHEN MATCHED THEN
                UPDATE SET [{b.expires_at_column}] = source.exp_val
            WHEN NOT MATCHED THEN
                INSERT ([{b.key_column}], [{b.item_id_column}], [{b.expires_at_column}])
                VALUES (source.pk_val, source.item_val, source.exp_val);
        """
        for iid in ids:
            await execute(self.db, sql, [key, iid, expires])
