# Security and Cost Controls

## Identities and access (least privilege)

| Identity | Used by | Permissions | Scope |
|---|---|---|---|
| Your Google account (Owner) | local development, one-time setup | Owner | project |
| `sales-pipeline@…` service account | GitHub Actions weekly run | `roles/bigquery.jobUser` | project: can **run jobs only**, no data access by itself |
| | | `roles/bigquery.dataEditor` | **only** `sales_raw`, `sales_staging`, `sales_dq`, `sales_analytics` |
| GitHub Actions workflow | `keerthanaguduru2528/cloud-sales-analytics` only | `roles/iam.workloadIdentityUser` on the service account | one repository (attribute condition) |

The pipeline identity **cannot**: read or change other datasets, change IAM, create
service-account keys, create new datasets, or touch billing.

## Credential management

- **No service-account keys exist.** GitHub Actions authenticates with **Workload Identity
  Federation**: GitHub issues a signed OIDC token per run, and Google exchanges it for a
  short-lived access token (about 1 hour) only if the token comes from this repository.
- **Local development** uses Application Default Credentials
  (`gcloud auth application-default login`): your own short-lived user credentials, stored
  outside the repository.
- **Secrets** (Kaggle API token) live in **GitHub Secrets**: encrypted, write-only, masked
  in logs. Non-sensitive identifiers (project ID, provider name) are **GitHub Variables**.
- **Repository hygiene:** `.gitignore` blocks `.env`, `*.json` key patterns,
  `gha-creds-*.json`, raw data and reports. Verified with
  `git ls-files | Select-String "\.env$|credentials|raw_local"` (no output).
- **Token rotation:** the Kaggle token is named for its purpose
  (`github-actions-sales-pipeline`) so it can be revoked and replaced without affecting
  anything else. A token that is ever exposed is revoked immediately.

## Cost controls

| Control | Where | Effect |
|---|---|---|
| **`maximum_bytes_billed`** (default 1 GB, env `MAX_BYTES_BILLED`) | every BigQuery client in `run_pipeline.py`, `run_queries.py`, `load_to_bigquery.py` | A runaway query is rejected **before** it runs: 0 bytes billed (benchmark G1 demonstrates it) |
| Dry-run estimates | `benchmark/run_benchmark.py`; console query editor | Cost known before execution |
| Partitioning, clustering, column selection | fact, marts, all SQL | Fewer bytes scanned (see optimization.md) |
| Pre-aggregated marts | dashboard sources | Dashboard charts query small tables |
| Weekly (not daily) schedule | `.github/workflows/pipeline.yml` | ~4 runs/month, each a few hundred MB processed at most |
| Sandbox hard limits | Google Cloud | No billing account means no charges are possible: 1 TiB queries/month, 10 GiB storage |

## Storage optimisation

- Staging outputs are **views**, not copies; only `stg_sales_validated` is materialised.
- Raw data is stored once per weekly load and partitioned by `_ingest_date`. In the sandbox
  each partition expires after 60 days, so storage stays bounded at about 9 weekly snapshots.
- Benchmark tables are separate and removable (`run_benchmark.py --drop`).
- With billing enabled: tables untouched for 90 days move to **long-term storage**
  (about half the price, automatically); set `partition_expiration_days` on raw data;
  consider physical (compressed) storage billing for large datasets.

## Budgets and billing alerts

- **Sandbox (current):** there is no billing account, so nothing can be charged; the free-tier
  limits are hard caps. Budgets do not apply.
- **With billing (production path):** create a budget under **Billing → Budgets & alerts**
  with alerts at 50%, 90% and 100% to email; add a BigQuery **custom quota**
  ("Query usage per day") as a hard daily cap; keep `maximum_bytes_billed` on every job.
