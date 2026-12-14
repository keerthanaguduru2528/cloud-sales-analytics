# Setup Guide (Windows PowerShell, BigQuery sandbox)

All commands run from the repository root. Location: `asia-south1` (Mumbai). No billing account.

## 1. Google Cloud (one-time)
```powershell
gcloud --version                                   # Google Cloud SDK installed
gcloud auth login
gcloud config set project cloud-sales-analytics-zl
gcloud auth application-default login              # ADC for Python: no key files
gcloud auth application-default set-quota-project cloud-sales-analytics-zl
gcloud services enable bigquery.googleapis.com
gcloud billing projects describe cloud-sales-analytics-zl   # billingEnabled: false (sandbox)
bq ls                                              # no error
```

If PowerShell can't find `gcloud` after installing, add it to the user PATH:
```powershell
$bin = "$env:LOCALAPPDATA\Google\Cloud SDK\google-cloud-sdk\bin"
[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","User") + ";$bin", "User")
```

## 2. Python environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
Copy-Item .env.example .env           # set GCP_PROJECT_ID
pytest -q                             # expect: 11 passed
```

## 3. Validate → load
```powershell
python ingestion/validate_data.py data/raw_local/global_superstore.csv --sample-out data/sample/global_superstore_sample.csv --sample-size 500
python ingestion/load_to_bigquery.py data/raw_local/global_superstore.csv --dry-run
python ingestion/load_to_bigquery.py data/raw_local/global_superstore.csv
bq ls
bq show --format=prettyjson cloud-sales-analytics-zl:sales_raw.raw_global_superstore
bq query --use_legacy_sql=false "SELECT _ingest_date, COUNT(*) AS rows FROM sales_raw.raw_global_superstore GROUP BY 1"
bq query --use_legacy_sql=false "SELECT ingest_date, row_count_file, row_count_loaded, reconciled FROM sales_dq.ingestion_log ORDER BY loaded_at DESC"
```

## 4. Run the SQL pipeline (staging + data quality + tests)
```powershell
python pipeline/run_pipeline.py --list     # show the plan
python pipeline/run_pipeline.py            # run everything
```
Verify:
```powershell
bq query --use_legacy_sql=false "SELECT COUNT(*) AS clean FROM sales_staging.stg_sales"
bq query --use_legacy_sql=false "SELECT row_id, order_id, dq_reasons_text, sales FROM sales_staging.stg_sales_rejected"
bq query --use_legacy_sql=false "SELECT rule_id, severity, violations, status FROM sales_dq.dq_results_latest ORDER BY status, rule_id"
bq query --use_legacy_sql=false "SELECT step_order, sql_file, status, duration_s, bytes_processed FROM sales_dq.pipeline_runs ORDER BY started_at DESC LIMIT 5"
```

## 5. Verify the star schema
```powershell
bq query --use_legacy_sql=false "SELECT 'fact_sales' t, COUNT(*) n FROM sales_analytics.fact_sales UNION ALL SELECT 'dim_date', COUNT(*) FROM sales_analytics.dim_date UNION ALL SELECT 'dim_customer', COUNT(*) FROM sales_analytics.dim_customer UNION ALL SELECT 'dim_product', COUNT(*) FROM sales_analytics.dim_product UNION ALL SELECT 'dim_region', COUNT(*) FROM sales_analytics.dim_region"
bq query --use_legacy_sql=false "SELECT partition_id, total_rows FROM sales_analytics.INFORMATION_SCHEMA.PARTITIONS WHERE table_name = 'fact_sales' ORDER BY partition_id LIMIT 6"
```

## 6. Analytics marts and queries
```powershell
python pipeline/run_pipeline.py                 # 20 steps incl. marts + reconciliation tests
python pipeline/run_queries.py                  # 15 queries -> reports/query_results/
Get-Content reports\query_results\SUMMARY.md
```

## 7. Automation (GitHub Actions, keyless)
```powershell
python infra/setup_github_access.py --repo OWNER/cloud-sales-analytics --dry-run
python infra/setup_github_access.py --repo OWNER/cloud-sales-analytics
```
Then in GitHub → Settings → Secrets and variables → Actions:
- **Variables:** `GCP_PROJECT_ID`, `BQ_LOCATION`, `WIF_PROVIDER`, `WIF_SERVICE_ACCOUNT` (printed by the script)
- **Secrets:** `KAGGLE_USERNAME` + `KAGGLE_KEY` (or `KAGGLE_API_TOKEN`)

Run it: Actions → *Weekly sales pipeline* → *Run workflow*. Details: [automation.md](automation.md).

## 8. Optimisation benchmark
```powershell
python benchmark/run_benchmark.py      # ~3-5 min; writes docs/benchmark_results.md
```
See [optimization.md](optimization.md) and [security_and_cost.md](security_and_cost.md).

## Appendix: production path (requires billing, not deployed)
```bash
gcloud storage buckets create gs://${PROJECT_ID}-sales-lake --location=asia-south1 \
  --default-storage-class=STANDARD --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://${PROJECT_ID}-sales-lake --versioning \
  --lifecycle-file=config/gcs_lifecycle.json
python ingestion/upload_to_gcs.py data/raw_local/global_superstore.csv
```
