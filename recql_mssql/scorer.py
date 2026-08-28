"""Microsoft SQL Server model scorer — warmed LightGBM boosters."""

from __future__ import annotations

import json
from typing import Any

from recql.artifacts import (
    check_feature_spec_compat,
    pins_from_deployment,
    resolve_version,
)
from recql.catalog.bindings import DataBindings, ModelStoreBinding, default_fixture_bindings
from recql.errors import ExecuteError
from recql.execute.merge import Candidate
from recql.expr import ExpressionScorer
from recql.plugins.base import Scorer
from recql.scoring import click_through_rate_features, load_lgbm_booster, predict_lgbm
from recql_mssql.db import MssqlDb, fetch_one


class LoadedModel:
    __slots__ = ("name", "version", "booster", "feature_spec")

    def __init__(
        self,
        *,
        name: str,
        version: str,
        booster: Any,
        feature_spec: dict[str, Any],
    ) -> None:
        self.name = name
        self.version = version
        self.booster = booster
        self.feature_spec = feature_spec


class MssqlModelScorer(Scorer):
    """ScoreEnsemble: named value_model -> warmed LightGBM; else expression eval."""

    def __init__(
        self,
        db: Any,
        *,
        catalog=None,
        bindings: DataBindings | None = None,
    ) -> None:
        self.db = db if isinstance(db, MssqlDb) else MssqlDb(db)
        self.catalog = catalog
        self.bindings = bindings or (
            catalog.bindings()
            if catalog is not None
            else default_fixture_bindings(backend="mssql")
        )
        self._expr = ExpressionScorer()
        self._loaded: dict[tuple[str, str], LoadedModel] = {}

    def _store(self) -> ModelStoreBinding:
        return self.bindings.models

    def _pinned_version(self, name: str) -> str:
        pins = pins_from_deployment(
            self.catalog.deployment if self.catalog is not None else None
        )
        return resolve_version(name, pins, fallback="v1")

    async def warm(self, names: list[str] | None = None) -> list[str]:
        if names is None:
            names = list(self.catalog.models.keys()) if self.catalog is not None else []
        warmed: list[str] = []
        for name in names:
            version = self._pinned_version(name)
            await self._ensure_loaded(name, version)
            warmed.append(f"{name}@{version}")
        return warmed

    async def _fetch_row(self, name: str, version: str):
        store = self._store()
        sql1 = f"""
            SELECT TOP (1) {store.blob_column} AS blob_data,
                   {store.feature_spec_column} AS feature_spec,
                   version
            FROM {store.from_sql}
            WHERE {store.name_column} = %s AND version = %s
        """
        row = await fetch_one(self.db, sql1, [name, version])
        if row is None:
            sql2 = f"""
                SELECT TOP (1) {store.blob_column} AS blob_data,
                       {store.feature_spec_column} AS feature_spec,
                       version
                FROM {store.from_sql}
                WHERE {store.name_column} = %s
                ORDER BY created_at DESC
            """
            row = await fetch_one(self.db, sql2, [name])
        return row

    async def _ensure_loaded(self, name: str, version: str) -> LoadedModel:
        key = (name, version)
        hit = self._loaded.get(key)
        if hit is not None:
            return hit
        row = await self._fetch_row(name, version)
        if row is None or row.get("blob_data") is None:
            raise ExecuteError(
                f"missing ranking model artifact: {name} version={version}"
            )
        if str(row["version"]) != version:
            raise ExecuteError(
                f"model version pin mismatch for {name}: "
                f"wanted {version}, found {row['version']}"
            )
        spec = row.get("feature_spec") or {}
        if isinstance(spec, str):
            spec = json.loads(spec)
        booster = load_lgbm_booster(bytes(row["blob_data"]))
        loaded = LoadedModel(
            name=name,
            version=version,
            booster=booster,
            feature_spec=dict(spec),
        )
        self._loaded[key] = loaded
        return loaded

    async def score_many(
        self, plan: Any, candidates: list[Candidate], ctx: dict[str, Any]
    ) -> list[float]:
        vm = getattr(plan, "value_model", None) or ""
        if vm and all(c.isalnum() or c == "_" for c in vm):
            version = self._pinned_version(vm)
            model = await self._ensure_loaded(vm, version)
            expected = None
            if self.catalog is not None:
                m = self.catalog.model(vm)
                if m is not None:
                    expected = (m.raw or {}).get("feature_spec")
            check_feature_spec_compat(expected, model.feature_spec)
            feats = [click_through_rate_features(c) for c in candidates]
            return predict_lgbm(model.booster, feats)

        return await self._expr.score_many(plan, candidates, ctx)
