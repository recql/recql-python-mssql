"""Microsoft SQL Server 2025 testbed — seeds demo data, exposes ``recql_testbed`` for core suite."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from recql.catalog import load_engine_catalog
from recql.testing import RecqlTestbed, SQL_BACKEND_FEATURES
from recql_mssql.db import create_pool

DSN = os.environ.get(
    "RECQL_MSSQL_DSN",
    "mssql://sa:RecqlTest1234!@127.0.0.1:14333/recql",
)


def _resolve_engine() -> Path:
    if os.environ.get("RECQL_ENGINE"):
        return Path(os.environ["RECQL_ENGINE"])
    local = Path(__file__).resolve().parents[1] / "testdata" / "engine.yaml"
    if local.is_file():
        return local
    pytest.skip("engine.yaml not found — set RECQL_ENGINE")


@pytest.fixture(scope="session")
async def recql_testbed():
    try:
        from examples.generator.catalog import build_demo_catalog
        from examples.generator.mssql.load import load_catalog
    except ImportError:
        pytest.skip("recql-playground required for seeding")

    try:
        pool = await create_pool(DSN, min_size=1, max_size=4)
        conn = await pool.acquire()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
        await pool.release(conn)
    except Exception:
        pytest.skip("Microsoft SQL Server 2025 unavailable — run `make up` in this repo")
        return

    catalog_demo = build_demo_catalog(
        dims=8,
        with_als=True,
        with_lgbm=True,
        max_movies=100,
        max_ratings=4000,
        als_max_users=50,
        als_max_items=150,
        als_steps=5,
    )
    await load_catalog(pool, catalog_demo)

    catalog = load_engine_catalog(_resolve_engine())
    from recql_mssql import open_registry

    registry = await open_registry(catalog=catalog, pool=pool)

    async def closer():
        await pool.close()

    bed = RecqlTestbed(
        backend="mssql",
        registry=registry,
        catalog=catalog,
        dims=8,
        popular_rank_column="derived_popular_rank",
        features=SQL_BACKEND_FEATURES,
    )
    yield bed
    await closer()
