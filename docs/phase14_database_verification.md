# Phase 14 — Database Migration, Multi-Tenant Isolation & Recovery Verification

**Date:** 2026-12-26  
**Database Engine:** PostgreSQL 16.16 (`Homebrew`, `aarch64-apple-darwin27.2.0`), plus SQLite WAL mode for local tests & Alembic rollback parity.

## 1. Multi-Tenant Composite Schema Upgrade (`0002_tenant_isolation`)

To eliminate cross-tenant AWB collisions (documented as a residual risk in Phase 13), [models.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/models.py) and Alembic migration [0002_tenant_isolation.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/alembic/versions/0002_tenant_isolation.py) upgrade tenant-scoped entities from global `awb`/`ndr_id` primary keys to composite tenant keys:

- `shipments`: Primary key upgraded from `(awb)` to `(tenant_key_hash, awb)` with `server_default='default'`.
- `ndr_events`: Primary key upgraded from `(ndr_id)` to `(tenant_key_hash, ndr_id)`; foreign key `fk_ndr_shipment_tenant` updated to `(tenant_key_hash, awb) -> shipments(tenant_key_hash, awb) ON DELETE CASCADE`.
- `conversations`: Added `tenant_key_hash` (`NOT NULL DEFAULT 'default'`) and composite foreign key `fk_conv_shipment_tenant` `(tenant_key_hash, awb) -> shipments(tenant_key_hash, awb) ON DELETE CASCADE`.
- `writes` & `timeline`: Added `tenant_key_hash` (`NOT NULL DEFAULT 'default'`) and indexes `idx_writes_tenant_awb`, `idx_tl_tenant_awb`.

## 2. Migration & Preservation Evidence

| Environment | Migration Command | Result | Row Preservation Evidence |
| --- | --- | --- | --- |
| Clean Test PostgreSQL (`dellivery_ndr_test`) | `alembic downgrade base && alembic upgrade head` | **PASS** (`0002_tenant_isolation (head)`) | Cleanly drops and reconstructs all tables, composite PKs, FKs, and partial unique indexes |
| Partial Downgrade Round-trip (`dellivery_ndr_test`) | `alembic downgrade 0001_initial_schema && alembic upgrade head` | **PASS** (`0002_tenant_isolation (head)`) | Clean bidirectional schema migration |
| Production Local DB (`dellivery_ndr`) | `alembic upgrade head` | **PASS** (`0002_tenant_isolation (head)`) | Preserved all **`3,820`** existing shipment rows (`SELECT COUNT(*), COUNT(DISTINCT tenant_key_hash) FROM shipments` -> `3820\|1`) |
| SQLite Dialects (`batch_alter_table`) | `alembic upgrade 0001_initial_schema && alembic upgrade head` | **PASS** (`0002_tenant_isolation (head)`) | Batch table rebuild succeeds without data loss |

## 3. Missing Legacy SQLite Snapshot (`./db/ndr.db`)

- Verified `db/` does not exist in the repository (`./db/ndr.db` was removed during the earlier PostgreSQL cutover).
- As required, no synthetic SQLite snapshot was fabricated; `test_sqlite_to_postgres_full_data_parity` in [test_phase4_postgres_and_migration.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/tests/test_phase4_postgres_and_migration.py) skips cleanly (`1 skipped`).
- **Production impact:** None — production state (`3,820` shipments) resides cleanly in PostgreSQL 16.16 at revision `0002_tenant_isolation (head)`.

## 4. Recovery, Concurrency, FK/Unique Constraints & Server Restart

- **PostgreSQL 16.16 Server Restart (`pg_ctl restart`):** Verified `BEFORE=3820 AFTER=3820` rows preserved across full database stop/start.
- **Automated PostgreSQL & Concurrency Tests:**
  - `tests/test_phase4_postgres_and_migration.py`: 4 passed (`test_postgres_alembic_schema_constraints_and_indexes`, `test_postgres_fk_unique_transactions_and_rollback`, `test_postgres_persistence_ordering_ledger_audit_and_reconnect`, `test_postgres_multiprocess_concurrent_confirm`), 1 skipped (`test_sqlite_to_postgres_full_data_parity`).
  - `tests/test_concurrency_and_migrations.py`: 2 passed (`test_multiprocess_begin_immediate_and_concurrent_confirm`, `test_legacy_migration_and_expired_lease_recovery`).
  - `tests/hidden/test_phase14_multitenant.py`: 4 passed (including real PostgreSQL composite `(tenant_key_hash, awb)` isolation).
  - `tests/hidden/test_phase14_adversarial_extra.py::test_eval_endpoints_real_postgres_contract_and_error_sanitization`: passed (durable `/api/eval/*` write persistence verified after `reset_db_handle()` + `init_db()` on PostgreSQL 16).
