"""Assemble the Microsoft SQL Server PluginRegistry."""

from __future__ import annotations

from typing import Any

from recql.catalog.bindings import DataBindings, bindings_from_catalog, default_fixture_bindings
from recql.encode import get_encoder, warm_encoders_for_catalog
from recql.plugins.base import PluginRegistry
from recql.plugins.mock import MockExpressionFilter, MockScorer
from recql.plugins.sql_common import (
    BoundDbExecutor,
    SqlPrebuiltFilter,
    TemplateCandidateIdsRetriever,
    TemplateColumnOrderRetriever,
    TemplateFilterRetriever,
)
from recql_mssql.db import MssqlDb, fetch_all
from recql_mssql.kv import MssqlKvStore
from recql_mssql.pushdown import assert_pushdown_or_raise, supports_prefilter
from recql_mssql.retrievers import MssqlSimilarityRetriever, MssqlTextSearchRetriever
from recql_mssql.schema import ensure_operational_tables
from recql_mssql.scorer import MssqlModelScorer


def _dims_from_catalog(catalog, *, default: int = 8) -> int:
    if catalog is None:
        return default
    embeddings = getattr(catalog, "embeddings", None) or {}
    for preferred in ("content_embedding", "title_embedding"):
        emb = embeddings.get(preferred)
        if emb is not None and getattr(emb, "dims", None):
            return int(emb.dims)
    for emb in embeddings.values():
        if getattr(emb, "dims", None):
            return int(emb.dims)
    return default


async def mssql_registry(
    handle,
    *,
    catalog=None,
    plugin_cfg: dict[str, Any] | None = None,
    dims: int | None = None,
    bindings: DataBindings | None = None,
    encode_backend: str | None = None,
    warm_models: bool = True,
    **_kwargs: Any,
) -> PluginRegistry:
    """Build MSSQL plugin registry; optionally warm ranking models from catalog."""
    if plugin_cfg is None and catalog is not None:
        from recql.plugins.factory import plugin_config
        plugin_cfg = plugin_config(catalog, "mssql")
    cfg = dict(plugin_cfg or {})
    db = handle if isinstance(handle, MssqlDb) else MssqlDb(handle)
    if dims is None:
        dims = _dims_from_catalog(catalog, default=8)
    if encode_backend is None:
        encode_backend = str(cfg.get("encode_backend") or "fake")

    resolved = bindings or (
        bindings_from_catalog(catalog, backend="mssql")
        if catalog is not None
        else default_fixture_bindings(backend="mssql")
    )
    warmed = warm_encoders_for_catalog(catalog, backend=encode_backend, dims=dims)
    encoder = warmed[0] if warmed else get_encoder(backend=encode_backend, dims=dims, warm=True)

    await ensure_operational_tables(db, kv=resolved.pagination_kv)

    ex = BoundDbExecutor(db, fetch_all)
    col = TemplateColumnOrderRetriever(
        ex,
        default_backend="mssql",
        assert_pushdown=assert_pushdown_or_raise,
        supports_prefilter_fn=supports_prefilter,
    )
    filt = TemplateFilterRetriever(
        ex,
        default_backend="mssql",
        assert_pushdown=None,
        supports_prefilter_fn=lambda _t, _e: True,
        default_where="1=1",
    )
    ids = TemplateCandidateIdsRetriever(
        ex,
        default_backend="mssql",
        supports_prefilter_fn=supports_prefilter,
        emit_missing_ids=True,
    )
    sim = MssqlSimilarityRetriever(db, dims=dims, plugin_cfg=cfg, bindings=resolved)
    text = MssqlTextSearchRetriever(db, dims=dims, encoder=encoder, plugin_cfg=cfg, bindings=resolved)
    model_scorer = MssqlModelScorer(db, catalog=catalog, bindings=resolved)

    registry = PluginRegistry(
        retrievers={
            "column_order": col,
            "filter": filt,
            "candidate_ids": ids,
            "candidate_attributes": filt,
            "text_search": text,
            "similarity": sim,
        },
        scorers={"score_ensemble": model_scorer, "passthrough": MockScorer()},
        reorderers={},
        filters={
            "expression": MockExpressionFilter(),
            "prebuilt": SqlPrebuiltFilter(ex, bindings=resolved, default_backend="mssql"),
            "truncate": MockExpressionFilter(),
        },
        kv=MssqlKvStore(db, binding=resolved.pagination_kv),
    )
    registry._recql_bindings = resolved  # type: ignore[attr-defined]
    registry._recql_catalog = catalog  # type: ignore[attr-defined]
    registry._recql_encoder = encoder  # type: ignore[attr-defined]
    registry._recql_plugin_cfg = cfg  # type: ignore[attr-defined]
    registry._recql_model_scorer = model_scorer  # type: ignore[attr-defined]
    registry._recql_db = db  # type: ignore[attr-defined]
    if warm_models and catalog is not None and catalog.models:
        try:
            await model_scorer.warm()
        except Exception:
            pass
    return registry
