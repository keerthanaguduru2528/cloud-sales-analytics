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
