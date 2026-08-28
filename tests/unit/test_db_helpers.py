"""MSSQL-specific helpers (DSN / vector formatting / lexical FTS query)."""

from __future__ import annotations

from recql_mssql.db import as_float_vector, parse_mssql_dsn, vec_literal
from recql_mssql.lexical import to_tsql_fts_query


def test_parse_mssql_dsn():
    kw = parse_mssql_dsn("mssql://sa:RecqlTest1234!@127.0.0.1:14333/recql")
    assert kw["server"] == "127.0.0.1"
    assert kw["port"] == 14333
    assert kw["user"] == "sa"
    assert kw["password"] == "RecqlTest1234!"
    assert kw["database"] == "recql"


def test_parse_mssql_dsn_default_db():
    kw = parse_mssql_dsn("mssql://sa:pass@localhost:1433")
    assert kw["database"] == "recql"


def test_vec_literal():
    v = [0.1, 0.25, -0.5]
    lit = vec_literal(v)
    assert lit == "[0.1, 0.25, -0.5]"


def test_as_float_vector():
    assert as_float_vector("[1.0, 2.0, 3.0]") == [1.0, 2.0, 3.0]
    assert as_float_vector([1, 2, 3]) == [1.0, 2.0, 3.0]


def test_to_tsql_fts_query():
    q = to_tsql_fts_query("Toy Story")
    assert '"Toy*"' in q
    assert '"Story*"' in q
    assert "OR" in q
