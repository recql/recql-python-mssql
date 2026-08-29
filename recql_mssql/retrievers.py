"""Microsoft SQL Server 2025 retrievers — similarity and full-text search."""

from __future__ import annotations

import re
from typing import Any

from recql.catalog.bindings import DataBindings
from recql.catalog.query_templates import QueryRenderer
from recql.encode import encode_query
from recql.errors import ExecuteError
from recql.execute.merge import Candidate, RetrieveBag
from recql.language import ast as A
from recql.plugins.base import RetrieveRequest, Retriever
from recql.plugins.sql_common import (
    attrs_dict,
    bindings_for_request,
    resolve_param,
)
from recql_mssql.db import MssqlDb, as_float_vector, fetch_all, fetch_one, vec_literal
from recql_mssql.lexical import to_tsql_fts_query
from recql_mssql.pushdown import assert_pushdown_or_raise, supports_prefilter

_attrs = attrs_dict
_resolve_param = resolve_param


def _fix_structural(s: dict[str, Any]) -> dict[str, Any]:
    out = dict(s)
    for k, v in list(out.items()):
        if isinstance(v, str):
            out[k] = re.sub(r"\bTRUE\b", "1=1", v, flags=re.IGNORECASE)
    return out


def _bindings(req: RetrieveRequest) -> DataBindings:
    return bindings_for_request(req, default_backend="mssql")


def _db(handle: Any) -> MssqlDb:
    return handle if isinstance(handle, MssqlDb) else MssqlDb(handle)


class MssqlSimilarityRetriever(Retriever):
    def __init__(
        self,
        db: Any,
        *,
        dims: int = 8,
        plugin_cfg: dict[str, Any] | None = None,
        bindings: DataBindings | None = None,
    ) -> None:
        self.db = _db(db)
        self.dims = dims
        self.plugin_cfg = plugin_cfg or {}
        self.bindings = bindings

    def supports_prefilter(self, expr: A.Expr | str | None) -> bool:
        return supports_prefilter("similarity", expr)

    async def retrieve(self, req: RetrieveRequest) -> RetrieveBag:
        step = req.step
        name = getattr(step, "name", None) or "similarity"
        limit = int(getattr(step, "limit", 100) or 100)
        where = getattr(step, "where", None)
        if where is not None:
            assert_pushdown_or_raise("similarity", where)
        bindings = self.bindings or _bindings(req)
        renderer = QueryRenderer(bindings)
        items = bindings.entity(req.entity_type)
        emb_ref = getattr(step, "embedding_ref", None) or "als"
        enc = getattr(step, "query_encoder", None)
        etype = getattr(enc, "type", None) if enc is not None else None

        qvec: str | None = None
        if etype == "precomputed_user":
            uid = str(_resolve_param(enc.input_user_id, req.params or {}))
            emb = bindings.embedding_store_for(str(emb_ref), "user")
            emb_name = str(emb_ref) if emb.name_column else None
            lookup_structural, lookup_binds = renderer.embedding_structural(
                emb,
                embedding_name=emb_name,
                entity_type="user" if emb.entity_type_column else None,
            )
            sql, args = renderer.render(
                "embedding_lookup",
                structural=_fix_structural(lookup_structural),
                binds={"entity_id": uid, **lookup_binds},
                store=emb,
            )
            row = await fetch_one(self.db, sql, args)
            if row is None:
                return RetrieveBag(name=str(name), candidates=[])
            qvec = vec_literal(as_float_vector(row["embedding"]))
        elif etype == "precomputed_item":
            iid = str(_resolve_param(enc.input_item_id, req.params or {}))
            emb = bindings.embedding_store_for(str(emb_ref), "item")
            emb_name = str(emb_ref) if emb.name_column else None
            lookup_structural, lookup_binds = renderer.embedding_structural(
                emb,
                embedding_name=emb_name,
                entity_type="item" if emb.entity_type_column else None,
            )
            sql, args = renderer.render(
                "embedding_lookup",
                structural=_fix_structural(lookup_structural),
                binds={"entity_id": iid, **lookup_binds},
                store=emb,
            )
            row = await fetch_one(self.db, sql, args)
            if row is None:
                return RetrieveBag(name=str(name), candidates=[])
            qvec = vec_literal(as_float_vector(row["embedding"]))
        else:
            raise ExecuteError(f"encoder type {etype} not implemented yet")

        search_emb = bindings.embedding_store_for(str(emb_ref), req.entity_type)
        search_name = str(emb_ref) if search_emb.name_column else None
        search_structural, search_binds = renderer.embedding_structural(
            search_emb,
            embedding_name=search_name,
            entity_type=req.entity_type if search_emb.entity_type_column else None,
        )
        sql, args = renderer.render(
            "embedding_similarity_search",
            structural=_fix_structural({
                **renderer.entity_structural(items),
                **search_structural,
                "vector_dims": self.dims,
            }),
            binds={"query_vector": qvec, "limit": limit, **search_binds},
            store=search_emb,
        )
        rows = await fetch_all(self.db, sql, args)
        return RetrieveBag(
            name=str(name),
            candidates=[
                Candidate(
                    id=str(r["entity_id"]),
                    retrieval_score=float(r.get("score") or 0.0),
                    attributes=_attrs(r.get("attrs")),
                )
                for r in rows
            ],
        )


class MssqlTextSearchRetriever(Retriever):
    def __init__(
        self,
        db: Any,
        *,
        dims: int = 8,
        encoder=None,
        plugin_cfg: dict[str, Any] | None = None,
        bindings: DataBindings | None = None,
    ) -> None:
        self.db = _db(db)
        self.dims = dims
        self.encoder = encoder
        self.plugin_cfg = plugin_cfg or {}
        self.bindings = bindings

    def supports_prefilter(self, expr: A.Expr | str | None) -> bool:
        return supports_prefilter("text_search", expr)

    async def retrieve(self, req: RetrieveRequest) -> RetrieveBag:
        step = req.step
        name = getattr(step, "name", None) or "text_search"
        limit = int(getattr(step, "limit", 100) or 100)
        where = getattr(step, "where", None)
        if where is not None:
            assert_pushdown_or_raise("text_search", where)
        bindings = self.bindings or _bindings(req)
        renderer = QueryRenderer(bindings)
        items = bindings.entity(req.entity_type)
        q = _resolve_param(getattr(step, "input_text_query", ""), req.params or {})
        mode = step.mode
        mtype = getattr(mode, "type", None) or (
            mode.get("type") if isinstance(mode, dict) else None
        )

        if mtype == "vector":
            ref = getattr(mode, "text_embedding_ref", None) or (
                mode.get("text_embedding_ref") if isinstance(mode, dict) else None
            )
            ref = ref or "content_embedding"
            emb = bindings.embedding_store_for(str(ref), req.entity_type)
            qvec = vec_literal(encode_query(str(q), encoder=self.encoder))
            emb_structural, emb_binds = renderer.embedding_structural(
                emb,
                embedding_name=str(ref) if emb.name_column else None,
                entity_type=req.entity_type if emb.entity_type_column else None,
            )
            sql, args = renderer.render(
                "embedding_vector_search",
                structural=_fix_structural({
                    **renderer.entity_structural(items),
                    **emb_structural,
                    "vector_dims": self.dims,
                }),
                binds={"query_vector": qvec, "limit": limit, **emb_binds},
                store=emb,
            )
        else:
            # Full-text search with CONTAINSTABLE, falling back to LIKE if needed
            fts_query = to_tsql_fts_query(str(q))
            structural = {**renderer.entity_structural(items)}
            try:
                sql, args = renderer.render(
                    "lexical_fulltext",
                    structural=structural,
                    binds={"query_text": fts_query, "limit": limit},
                    entity=items,
                )
                if where:
                    sql = sql.replace("ORDER BY", f"WHERE ({where})\nORDER BY", 1)
                rows = await fetch_all(self.db, sql, args)
                if rows:
                    return RetrieveBag(
                        name=str(name),
                        candidates=[
                            Candidate(
                                id=str(r["entity_id"]),
                                retrieval_score=float(r.get("score") or 0.0),
                                attributes=_attrs(r.get("attrs")),
                            )
                            for r in rows
                        ],
                    )
            except Exception:
                pass

            # Fallback
            sql, args = renderer.render(
                "lexical_like_fallback",
                structural=structural,
                binds={"query_text": f"%{str(q)}%", "limit": limit},
                entity=items,
            )
            if where:
                sql = sql.replace("ORDER BY", f"AND ({where})\nORDER BY", 1)

        rows = await fetch_all(self.db, sql, args)
        return RetrieveBag(
            name=str(name),
            candidates=[
                Candidate(
                    id=str(r["entity_id"]),
                    retrieval_score=float(r.get("score") or 0.0),
                    attributes=_attrs(r.get("attrs")),
                )
                for r in rows
            ],
        )
