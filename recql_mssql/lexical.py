"""Full-text search query normalization for SQL Server CONTAINSTABLE."""

from __future__ import annotations

import re


def to_tsql_fts_query(text: str) -> str:
    """Format raw search query into SQL Server CONTAINSTABLE query syntax."""
    cleaned = re.sub(r"[^\w\s]", " ", str(text or ""))
    words = [w for w in cleaned.split() if w]
    if not words:
        return '""'
    terms = [f'"{w}*"' for w in words]
    return " OR ".join(terms)
