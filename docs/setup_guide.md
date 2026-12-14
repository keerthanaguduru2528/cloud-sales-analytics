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

## Appendix: production path (requires billing, not deployed)
```bash
gcloud storage buckets create gs://${PROJECT_ID}-sales-lake --location=asia-south1 \
  --default-storage-class=STANDARD --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://${PROJECT_ID}-sales-lake --versioning \
  --lifecycle-file=config/gcs_lifecycle.json
python ingestion/upload_to_gcs.py data/raw_local/global_superstore.csv
```
