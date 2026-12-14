# Automation, Monitoring and Reliability

## Overview

```
GitHub Actions (Mondays 01:17 UTC, or manual "Run workflow")
  │  OIDC token ──► Workload Identity Federation ──► short-lived token as sales-pipeline SA
  ├─ pytest (unit tests)
  ├─ Kaggle download ─► validate_data.py (gate) ─► load_to_bigquery.py (reconciled, idempotent)
  ├─ run_pipeline.py: staging ─► DQ ─► DQ GATE ─► model ─► model tests ─► marts ─► tests
  ├─ run_queries.py  (15 queries, measured cost)
  └─ job summary + reports artifact (always)
```

## Design decisions

| Concern | Implementation | Why |
|---|---|---|
| **Scheduling frequency** | Weekly (`17 1 * * 1`) + manual trigger | Source data is static history, so daily runs add cost and no value. Weekly also re-loads raw data before the sandbox's 60-day partition expiry. Minute 17 avoids top-of-hour scheduling delays. |
| **Scheduler choice** | GitHub Actions | BigQuery scheduled queries need the Data Transfer Service, which the sandbox does not provide (ADR-004). |
| **Authentication** | Workload Identity Federation (`google-github-actions/auth`) | No service-account key exists anywhere. Each run gets a short-lived token, and only workflows from this exact repository are accepted (attribute condition). |
| **Least privilege** | `bigquery.jobUser` on the project; `bigquery.dataEditor` on 4 datasets only | The pipeline identity cannot touch other datasets, change IAM, or create keys. |
| **Dependency management** | `PIPELINE` order in `run_pipeline.py`; first failure stops the run | Nothing downstream is built on a failed upstream step. |
| **Quality gate** | BLOCKING DQ rules stop the run before the model/marts | Bad or missing data never overwrites the last good dashboard tables. |
| **Empty-load protection** | `MIN_ROW_COUNT` BLOCKING rule (≥ 1,000 raw rows) | If raw data expired or a download was truncated, staging is empty, so the gate stops the run and marts keep their last good state. |
| **Idempotency** | Partition `WRITE_TRUNCATE` loads; `CREATE OR REPLACE` everywhere | A failed or repeated run can simply be re-run: no duplicates, no manual cleanup. |
| **Overlap protection** | `concurrency: sales-pipeline` | Two runs can never write the same tables at once. |
| **Failure handling** | Non-zero exit codes fail the job; GitHub emails the owner; reports uploaded with `if: always()` | Failures are loud, and the evidence (DQ results, query summary) is kept for 30 days. |
| **Secrets** | Kaggle token in GitHub *secrets*; non-sensitive IDs in GitHub *variables*; `.env` git-ignored | Nothing sensitive is in the repository. |

## Monitoring and logging

| Where | What | How to check |
|---|---|---|
| `sales_dq.ingestion_log` | every load: rows in file vs loaded, sales totals, reconciled flag | `SELECT * FROM sales_dq.ingestion_log ORDER BY loaded_at DESC` |
| `sales_dq.pipeline_runs` | every step: status, duration, bytes processed/billed, error | `SELECT * FROM sales_dq.v_pipeline_runs ORDER BY started_at DESC` |
| `sales_dq.dq_results_history` | every DQ rule result for every run | trend of violations per rule |
| `sales_dq.v_data_freshness` | hours since last reconciled load; FRESH / STALE vs 192 h SLA | dashboard health tile (Phase 8) |
| GitHub Actions | run logs, job summary, `pipeline-reports-*` artifact | repo → Actions tab |

## Data freshness

- **SLA:** data is at most 192 hours (one week + one day) old.
- **Enforced** by the `DATA_FRESHNESS` DQ rule (WARNING) and shown by `v_data_freshness`.
- A missed weekly run turns the status to **STALE**, visible on the dashboard, without
  breaking anything.

## Failure runbook

| Symptom | Likely cause | Action |
|---|---|---|
| Auth step fails: `Permission 'iam.serviceAccounts.getAccessToken' denied` | Repo name in the WIF condition differs from the real repo | Re-run `infra/setup_github_access.py --repo OWNER/NAME` with the exact name |
| Kaggle step fails: 401/403 | Kaggle token missing/expired | Create a new token on Kaggle; update the GitHub secret |
| `validate_data.py` exits 1 | Source file structure changed | Read the uploaded report artifact; adjust the data contract |
| `DQ GATE FAILED (BLOCKING)` | Data problem (e.g. `MIN_ROW_COUNT`, reconciliation) | Query `sales_dq.dq_results_latest`; marts still hold the last good data |
| A SQL step fails | SQL or permission error | `SELECT * FROM sales_dq.v_pipeline_runs` → `failure_message`; fix, then re-run (idempotent) |
