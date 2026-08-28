# recql-mssql

Microsoft SQL Server 2025 backend pack for **RecQL** — vector search via native `VECTOR(N)` / `VECTOR_DISTANCE` and lexical retrieval via Full-Text Search (`CONTAINSTABLE` / `CONTAINS`).

## Features

- **Vector Search**: Native SQL Server 2025 `VECTOR(N)` data type and `VECTOR_DISTANCE('cosine', ...)` function.
- **Full-Text Search**: Full-text catalogs and indexes with `CONTAINSTABLE` ranking.
- **Scoring**: In-database model blob persistence and scoring via LightGBM.
- **KV Store**: Pagination seen-item tracking via T-SQL `MERGE`.
- **Pure Python Driver**: Built on `pymssql` (bundled FreeTDS) with async connection pooling.

## Quickstart

### Run Conformance Tests with Docker (Recommended)

```bash
make test-conformance-docker
```

### Local Development

1. Start SQL Server 2025:
   ```bash
   make up
   ```

2. Run unit tests:
   ```bash
   make test-unit
   ```

3. Run conformance test suite:
   ```bash
   make test-conformance
   ```
