#!/usr/bin/env python3
"""
load_to_bigquery.py - Load a VALIDATED sales CSV into the BigQuery raw layer.

This is the active ingestion path for the BigQuery SANDBOX build (no billing ->
no Cloud Storage). It uses only features the sandbox supports: dataset/table DDL
and LOAD JOBS. It never uses DML (INSERT/MERGE) or streaming inserts.

Guarantees
----------
* Gate        : loads only if validate_data.py reported PASS for this exact file
                (SHA-256 must match the report).
* Raw fidelity: every source column is loaded as STRING, values untouched. Typing
                happens in staging, where failures are tracked, not here.
* Lineage     : _ingest_date, _source_file, _source_sha256, _loaded_at appended.
* Idempotent  : table is partitioned by _ingest_date and each load WRITE_TRUNCATEs
                only its own partition (table$YYYYMMDD). Re-running a date replaces
                that date's data - never duplicates it.
* Reconciled  : after loading, row count and SUM(sales) in BigQuery are compared
                with the validation report (ingestion-accuracy test).
* Logged      : one row per run appended to sales_dq.ingestion_log (via a load job).
* Security    : Application Default Credentials only. No key files.

Usage:
  python ingestion/load_to_bigquery.py data/raw_local/global_superstore.csv --dry-run
  python ingestion/load_to_bigquery.py data/raw_local/global_superstore.csv
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

EXIT_OK, EXIT_GATE, EXIT_SCHEMA, EXIT_GCP, EXIT_RECONCILE = 0, 1, 2, 3, 4

LAYER_DATASETS = {
    "sales_raw": "Raw layer: source data as received (all STRING) + lineage columns",
    "sales_staging": "Staging layer: typed, cleaned, deduplicated data + quarantine",
    "sales_analytics": "Analytics layer: star schema and reporting marts",
    "sales_dq": "Data quality results, ingestion log and pipeline run history",
}
LINEAGE_COLUMNS = [("_ingest_date", "DATE"), ("_source_file", "STRING"),
                   ("_source_sha256", "STRING"), ("_loaded_at", "TIMESTAMP")]
VALID_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,299}$")


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested, no GCP needed)
# --------------------------------------------------------------------------- #
def load_env_file(path: Path = Path(".env")) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def bq_safe_columns(columns: list[str]) -> list[str]:
    """Keep valid names; replace anything BigQuery would reject with extra_col_<n>."""
    return [c if VALID_NAME.match(c) else f"extra_col_{i}" for i, c in enumerate(columns)]


def raw_table_name(source: str) -> str:
    return f"raw_{source}"


def partition_decorator(table_id: str, ingest_date: date) -> str:
    return f"{table_id}${ingest_date:%Y%m%d}"


def build_payload(csv_path: Path, report: dict, columns: list[str],
                  ingest_date: date, loaded_at: datetime) -> tuple[bytes, int]:
    """Original values as strings + lineage columns, re-serialised as UTF-8 CSV."""
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False,
                     encoding=report.get("encoding", "utf-8"))
    df.columns = columns
    df["_ingest_date"] = ingest_date.isoformat()
    df["_source_file"] = csv_path.name
    df["_source_sha256"] = report["sha256"]
    df["_loaded_at"] = loaded_at.strftime("%Y-%m-%d %H:%M:%S")  # UTC
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8"), len(df)


def build_raw_schema(columns: list[str]):
    from google.cloud import bigquery
    return ([bigquery.SchemaField(c, "STRING") for c in columns]
            + [bigquery.SchemaField(n, t, mode="REQUIRED") for n, t in LINEAGE_COLUMNS])


def build_raw_table(table_id: str, schema):
    from google.cloud import bigquery
    table = bigquery.Table(table_id, schema=schema)
    table.time_partitioning = bigquery.TimePartitioning(
        type_=bigquery.TimePartitioningType.DAY, field="_ingest_date")
    table.description = "Raw Global Superstore lines exactly as received. Do not edit."
    return table


def build_load_config(schema):
    from google.cloud import bigquery
    return bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.CSV,
        skip_leading_rows=1,
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,  # this partition only
        allow_quoted_newlines=True,
        encoding="UTF-8",
        max_bad_records=0,  # structural problems were already blocked upstream
    )


INGESTION_LOG_SCHEMA = [
    ("ingest_date", "DATE"), ("source_file", "STRING"), ("source_sha256", "STRING"),
    ("source_encoding", "STRING"), ("validation_status", "STRING"),
    ("warnings_failed", "INT64"), ("row_count_file", "INT64"),
    ("row_count_loaded", "INT64"), ("sales_total_file", "FLOAT64"),
    ("sales_total_loaded", "FLOAT64"), ("reconciled", "BOOL"),
    ("load_job_id", "STRING"), ("loaded_at", "TIMESTAMP"),
    ("validation_checks_json", "STRING"),
]


# Cost guard: every query job from this client is capped. A query that would bill
# more than MAX_BYTES_BILLED is rejected by BigQuery BEFORE it runs (costs nothing).
DEFAULT_MAX_BYTES_BILLED = 1_000_000_000  # 1 GB; override with env MAX_BYTES_BILLED


def max_bytes_billed() -> int:
    return int(os.getenv("MAX_BYTES_BILLED", DEFAULT_MAX_BYTES_BILLED))

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_path", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--location", default=os.getenv("BQ_LOCATION", "asia-south1"))
    ap.add_argument("--source", default="global_superstore")
    ap.add_argument("--ingest-date", type=date.fromisoformat, default=date.today())
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    # ---- Gate: report exists, PASS, and matches this exact file
    report_path = args.report or Path("reports") / f"{args.csv_path.stem}_validation_report.json"
    if not args.csv_path.is_file():
        print(f"ERROR: file not found: {args.csv_path}", file=sys.stderr)
        return EXIT_GATE
    if not report_path.is_file():
        print(f"ERROR: no validation report at {report_path}. Run validate_data.py first.",
              file=sys.stderr)
        return EXIT_GATE
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("status") != "PASS":
        print("ERROR: validation status is not PASS.", file=sys.stderr)
        return EXIT_GATE
    if hashlib.sha256(args.csv_path.read_bytes()).hexdigest() != report.get("sha256"):
        print("ERROR: file changed since validation (SHA-256 mismatch). Re-validate.",
              file=sys.stderr)
        return EXIT_GATE

    columns = bq_safe_columns(report["columns_normalised"])
    renamed = {o: n for o, n in zip(report["columns_normalised"], columns) if o != n}
    loaded_at = datetime.now(timezone.utc)
    payload, n_rows = build_payload(args.csv_path, report, columns, args.ingest_date, loaded_at)
    table_id = f"{args.project}.sales_raw.{raw_table_name(args.source)}"
    target = partition_decorator(table_id, args.ingest_date)

    print(f"Project  : {args.project}   Location: {args.location}")
    print(f"Target   : {target}")
    print(f"Rows     : {n_rows:,}   Payload: {len(payload):,} bytes (UTF-8)")
    print(f"Columns  : {len(columns)} source (STRING) + {len(LINEAGE_COLUMNS)} lineage")
    if renamed:
        print(f"Renamed  : {renamed}")
    if args.dry_run:
        print("\nDRY RUN - nothing created or loaded.")
        return EXIT_OK
    if (args.project or "") in {"", "your-project-id"}:
        print("ERROR: GCP_PROJECT_ID is missing or still the placeholder. Edit .env.",
              file=sys.stderr)
        return EXIT_GATE

    from google.api_core import exceptions as gexc
    from google.cloud import bigquery

    try:
        client = bigquery.Client(
            project=args.project, location=args.location,
            default_query_job_config=bigquery.QueryJobConfig(
                maximum_bytes_billed=max_bytes_billed()))

        # 1. Layer datasets (idempotent). A dataset's location can never change.
        #    get first, create only if missing: the scheduled pipeline's service
        #    account has dataset-level access only, not project-wide create rights.
        for name, desc in LAYER_DATASETS.items():
            try:
                ds = client.get_dataset(f"{args.project}.{name}")
            except gexc.NotFound:
                ds = bigquery.Dataset(f"{args.project}.{name}")
                ds.location, ds.description = args.location, desc
                ds = client.create_dataset(ds)
            if ds.location.lower() != args.location.lower():
                print(f"ERROR: dataset {name} exists in {ds.location}, not {args.location}.",
                      file=sys.stderr)
                return EXIT_SCHEMA

        # 2. Raw table (idempotent) + schema-drift guard
        schema = build_raw_schema(columns)
        client.create_table(build_raw_table(table_id, schema), exists_ok=True)
        existing = [f.name for f in client.get_table(table_id).schema]
        expected = [f.name for f in schema]
        if existing != expected:
            print("ERROR: schema drift - the source columns differ from the existing raw "
                  f"table.\n  existing: {existing}\n  incoming: {expected}", file=sys.stderr)
            return EXIT_SCHEMA

        # 3. Load this ingest date's partition (replaces it on re-run)
        job = client.load_table_from_file(io.BytesIO(payload), target,
                                          job_config=build_load_config(schema))
        job.result()
        print(f"\nLoaded   : {job.output_rows:,} rows  (job {job.job_id})")

        # 4. Reconcile against the validation report
        q = (f"SELECT COUNT(*) AS n, SUM(SAFE_CAST(sales AS NUMERIC)) AS s "
             f"FROM `{table_id}` WHERE _ingest_date = @d")
        cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("d", "DATE", args.ingest_date)])
        row = list(client.query(q, job_config=cfg).result())[0]
        sales_loaded = float(row.s or 0)
        sales_file = float(report.get("totals", {}).get("sales", 0))
        reconciled = (row.n == report["row_count"]
                      and abs(sales_loaded - sales_file) < 0.01)
        print(f"Rows     : file {report['row_count']:,} | BigQuery {row.n:,}")
        print(f"SUM sales: file {sales_file:,.2f} | BigQuery {sales_loaded:,.2f}")
        print(f"Reconcile: {'PASS' if reconciled else 'FAIL'}")

        # 5. Ingestion log (load job with WRITE_APPEND - not DML, sandbox-safe)
        log_row = {
            "ingest_date": args.ingest_date.isoformat(),
            "source_file": args.csv_path.name,
            "source_sha256": report["sha256"],
            "source_encoding": report.get("encoding"),
            "validation_status": report["status"],
            "warnings_failed": sum(1 for c in report["checks"]
                                   if c["severity"] == "WARNING" and c["status"] == "FAIL"),
            "row_count_file": report["row_count"],
            "row_count_loaded": row.n,
            "sales_total_file": sales_file,
            "sales_total_loaded": sales_loaded,
            "reconciled": reconciled,
            "load_job_id": job.job_id,
            "loaded_at": loaded_at.strftime("%Y-%m-%d %H:%M:%S"),
            "validation_checks_json": json.dumps(report["checks"]),
        }
        log_cfg = bigquery.LoadJobConfig(
            schema=[bigquery.SchemaField(n, t) for n, t in INGESTION_LOG_SCHEMA],
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
            create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED)
        client.load_table_from_json([log_row], f"{args.project}.sales_dq.ingestion_log",
                                    job_config=log_cfg).result()
        print(f"Logged   : {args.project}.sales_dq.ingestion_log")

    except gexc.Forbidden as e:
        print(f"ERROR: permission denied - {e.message}\n"
              "Hint: gcloud auth application-default login", file=sys.stderr)
        return EXIT_GCP
    except gexc.BadRequest as e:
        print(f"ERROR: BigQuery rejected the request - {e.message}", file=sys.stderr)
        for err in getattr(e, "errors", [])[:5]:
            print(f"  {err}", file=sys.stderr)
        return EXIT_GCP

    return EXIT_OK if reconciled else EXIT_RECONCILE


if __name__ == "__main__":
    sys.exit(main())
