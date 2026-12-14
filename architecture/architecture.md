# Architecture

## Deployed architecture (BigQuery sandbox, zero cost)

```
Kaggle CSV ──▶ validate_data.py ──▶ load_to_bigquery.py ──▶ BigQuery (asia-south1)
 (local         profile + gate        load job, partition      sales_raw        all-STRING + lineage
  landing        SHA-256, report       WRITE_TRUNCATE,           │
  zone)                                reconcile, log            ▼
                                                              sales_staging    typed, deduped, quarantine
                                                                 │
                                                                 ▼
                                                              sales_analytics  star schema + marts
                                                              sales_dq         ingestion log, DQ results
                                                                 │
                         GitHub Actions (weekly rebuild) ────────┘──▶ Looker Studio
```

## Architecture Decision Records

### ADR-001: Run on the BigQuery sandbox (no billing account)
**Status:** Accepted, 2026-12-14

**Context.** Linking a billing account required a card/UPI autopay mandate. The project
owner chose not to link billing. Without billing:
- Cloud Storage buckets cannot be created.
- BigQuery DML (INSERT/UPDATE/MERGE), streaming and the Data Transfer Service
  (which runs scheduled queries) are unavailable.
- Tables, views and partitions expire after 60 days; storage has a 10 GiB lifetime limit.

**Decision.**
| Original design | Sandbox implementation |
|---|---|
| GCS raw landing zone | Local landing zone + validated **load job** into a partitioned raw table |
| BigQuery external tables over GCS | Native raw table (all STRING) with lineage columns |
| INSERT / MERGE | `CREATE OR REPLACE TABLE … AS SELECT` (DDL) and load jobs with WRITE_APPEND/WRITE_TRUNCATE |
| Scheduled queries | Scheduled **GitHub Actions** workflow running the SQL pipeline |
| Permanent tables | Full idempotent rebuild script; each rebuild resets the 60-day expiry |

**Consequences.**
- Zero cost, no payment method required.
- The GCS path (`ingestion/upload_to_gcs.py`) is kept as the documented production design,
  explicitly marked *not deployed*.
- The performance benchmark table is capped at a few hundred MB, built once, because of
  the 10 GiB lifetime storage limit.

**Moving to production** would require linking billing, creating the bucket
(see `docs/setup_guide.md`, appendix), and switching raw ingestion to GCS + external tables.

### ADR-002: Identify products by `product_id` + `product_name`
**Status:** Accepted, 2026-12-14

**Context.** Profiling found 457 `product_id` values that map to more than one
`product_name`. The source system reused IDs for different products.

**Decision.** Staging builds `product_nk = product_id || '|' || product_name`. The
product dimension (Phase 5) is keyed on this natural key; `product_id` stays as an
attribute for traceability.

**Consequences.** Product-level revenue is never merged across different products
that happen to share an ID. "Top 10 products" is computed on `product_nk`.

### ADR-003: Quarantine instead of delete; staging contract as views
**Status:** Accepted, 2026-12-14

**Decision.** `stg_sales_validated` keeps every source row with `dq_reasons` and
`is_valid`. Two views form the contract: `stg_sales` (valid rows) and
`stg_sales_rejected` (quarantined rows with reason codes and original raw values).

**Why views.** No extra storage (the sandbox has a 10 GiB lifetime limit) and the
two outputs can never drift apart. Invariant, enforced by a SQL test:
`raw rows = clean rows + quarantined rows`.

### ADR-004: Python runner as orchestrator
**Status:** Accepted, 2026-12-14

**Context.** Scheduled queries need the Data Transfer Service (unavailable in the sandbox).

**Decision.** `pipeline/run_pipeline.py` runs SQL files in dependency order, stops at the
first failure, logs every step to `sales_dq.pipeline_runs`, appends DQ results to
`sales_dq.dq_results_history`, and fails the run if a BLOCKING rule fails.
Phase 7 schedules this same runner in GitHub Actions.

### ADR-005: Integer-range partitioning for `fact_sales`
**Status:** Accepted, 2026-12-14

**Context.** Without billing, time-unit partitions expire 60 days after the partition's
date *value*, and writing rows into partitions already older than that expires them
immediately. Orders are dated 2011-2014, so `PARTITION BY order_date` would delete every row.

**Decision.** Partition on `order_month` (INT64, YYYYMM) with `RANGE_BUCKET`; cluster on
`order_date, region_key, product_key`. A test asserts no row falls outside the range.

**Consequences.** Monthly pruning needs filters on `order_month`; `order_date` filters use
clustering. With billing, switch to `PARTITION BY DATE_TRUNC(order_date, MONTH)`.
