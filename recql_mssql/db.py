"""Shared Microsoft SQL Server connection handle and pool."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from typing import Any, AsyncIterator
from urllib.parse import unquote, urlparse


class MssqlConnectionPool:
    """Async connection pool over pymssql."""

    def __init__(
        self,
        *,
        server: str,
        port: int = 1433,
        user: str = "sa",
        password: str = "",
        database: str = "recql",
        min_size: int = 1,
        max_size: int = 5,
        **extra: Any,
    ) -> None:
        self.server = server
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.min_size = min_size
        self.max_size = max_size
        self.extra = extra
        self._pool: asyncio.Queue[Any] = asyncio.Queue(maxsize=max_size)
        self._created = 0
        self._lock = asyncio.Lock()
        self._closed = False

    def _create_conn(self) -> Any:
        import pymssql

        try:
            return pymssql.connect(
                server=self.server,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
                autocommit=True,
                **self.extra,
            )
        except Exception:
            try:
                master_conn = pymssql.connect(
                    server=self.server,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    database="master",
                    autocommit=True,
                    **self.extra,
                )
                cur = master_conn.cursor()
                cur.execute(
                    f"IF DB_ID('{self.database}') IS NULL CREATE DATABASE [{self.database}];"
                )
                cur.close()
                master_conn.close()
                return pymssql.connect(
                    server=self.server,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    database=self.database,
                    autocommit=True,
                    **self.extra,
                )
            except Exception:
                raise

    async def acquire(self) -> Any:
        if self._closed:
            raise RuntimeError("MssqlConnectionPool is closed")
        async with self._lock:
            if not self._pool.empty():
                return await self._pool.get()
            if self._created < self.max_size:
                conn = await asyncio.to_thread(self._create_conn)
                self._created += 1
                return conn
        return await self._pool.get()

    async def release(self, conn: Any) -> None:
        if self._closed:
            await asyncio.to_thread(conn.close)
            return
        try:
            self._pool.put_nowait(conn)
        except asyncio.QueueFull:
            await asyncio.to_thread(conn.close)

    async def close(self) -> None:
        self._closed = True
        while not self._pool.empty():
            conn = self._pool.get_nowait()
            await asyncio.to_thread(conn.close)


class MssqlDb:
    def __init__(self, pool: Any) -> None:
        self.pool = pool
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        if hasattr(self.pool, "acquire") and hasattr(self.pool, "release"):
            conn = await self.pool.acquire()
            try:
                yield conn
            finally:
                await self.pool.release(conn)
        else:
            async with self._lock:
                yield self.pool


def _sync_fetch_all(conn: Any, sql: str, binds: list[Any] | None = None) -> list[dict[str, Any]]:
    cursor = conn.cursor(as_dict=True)
    try:
        if binds:
            cursor.execute(sql, tuple(binds))
        else:
            cursor.execute(sql)
        rows = cursor.fetchall()
        return [dict(r) for r in (rows or [])]
    finally:
        cursor.close()


def _sync_execute(
    conn: Any, sql: str, binds: list[Any] | None = None, *, commit: bool = True
) -> None:
    cursor = conn.cursor()
    try:
        if binds:
            cursor.execute(sql, tuple(binds))
        else:
            cursor.execute(sql)
        if commit and hasattr(conn, "commit"):
            conn.commit()
    finally:
        cursor.close()


async def fetch_all(db: MssqlDb, sql: str, binds: list[Any] | None = None) -> list[dict[str, Any]]:
    async with db.connection() as conn:
        return await asyncio.to_thread(_sync_fetch_all, conn, sql, binds)


async def fetch_one(db: MssqlDb, sql: str, binds: list[Any] | None = None) -> dict[str, Any] | None:
    rows = await fetch_all(db, sql, binds)
    return rows[0] if rows else None


async def execute(
    db: MssqlDb, sql: str, binds: list[Any] | None = None, *, commit: bool = True
) -> None:
    async with db.connection() as conn:
        await asyncio.to_thread(_sync_execute, conn, sql, binds, commit=commit)


def parse_mssql_dsn(dsn: str) -> dict[str, Any]:
    """Parse ``mssql://user:pass@host:1433/db`` or ``sqlserver://…``."""
    raw = dsn
    for prefix in ("mssql://", "sqlserver://", "tsql://"):
        if raw.lower().startswith(prefix):
            raw = "mssql://" + raw[len(prefix) :]
            break
    if "://" not in raw:
        raw = "mssql://" + raw
    parsed = urlparse(raw)
    return {
        "server": parsed.hostname or "127.0.0.1",
        "port": int(parsed.port or 1433),
        "user": unquote(parsed.username or "sa"),
        "password": unquote(parsed.password or "RecqlTest1234!"),
        "database": (parsed.path or "/recql").lstrip("/") or "recql",
    }


def vec_literal(vector: list[float] | Any) -> str:
    """SQL Server 2025 VECTOR literal: ``[0.1, 0.2, ...]``."""
    if isinstance(vector, str):
        return vector
    vals = list(vector)
    return "[" + ", ".join(str(float(x)) for x in vals) + "]"


def as_float_vector(value: Any) -> list[float]:
    """Normalize VECTOR / JSON string / list to list[float]."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="ignore")
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                return [float(x) for x in json.loads(s)]
            except Exception:
                s = s[1:-1]
        return [float(x) for x in s.split(",") if x.strip()]
    if hasattr(value, "tolist"):
        return [float(x) for x in value.tolist()]
    return [float(x) for x in value]


async def create_pool(dsn: str, *, min_size: int = 1, max_size: int = 5) -> MssqlConnectionPool:
    kwargs = parse_mssql_dsn(dsn)
    pool = MssqlConnectionPool(min_size=min_size, max_size=max_size, **kwargs)
    return pool
