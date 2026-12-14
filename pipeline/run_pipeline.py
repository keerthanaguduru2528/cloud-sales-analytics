#!/usr/bin/env python3
"""
run_pipeline.py - Execute the SQL pipeline in dependency order, with logging and a DQ gate.

Why a runner (instead of BigQuery scheduled queries)
---------------------------------------------------
The BigQuery sandbox has no Data Transfer Service, so scheduled queries are not
available. This runner is the orchestration layer: it runs on a laptop today and
unchanged in GitHub Actions later (Phase 7).

What it does
------------
1. Runs each SQL file in PIPELINE order. Order = dependency order; the first
   failure stops the run, so nothing downstream is built on broken inputs.
2. Records every step (status, duration, bytes processed/billed, job id, error)
   in sales_dq.pipeline_runs.
3. After the DQ step, appends the run's results to sales_dq.dq_results_history
   and FAILS the run if any BLOCKING rule failed (the DQ gate).
4. Runs the SQL assertion tests.

History tables are written with LOAD jobs (WRITE_APPEND), not INSERT: the
sandbox does not support DML.

Usage:
  python pipeline/run_pipeline.py                 # full run
  python pipeline/run_pipeline.py --steps staging # one stage
  python pipeline/run_pipeline.py --list          # show the plan only
Exit codes: 0 = success, 1 = step failed, 2 = DQ gate failed, 3 = config error.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER_PROJECTS = {"", "your-project-id"}

# (stage, sql file) in dependency order.
PIPELINE: list[tuple[str, str]] = [
    ("staging", "sql/staging/01_stg_sales_validated.sql"),
    ("staging", "sql/staging/02_stg_views.sql"),
    ("dq",      "sql/data_quality/01_dq_rules.sql"),
    ("dq",      "sql/data_quality/02_dq_results.sql"),
    ("dq",      "sql/data_quality/03_monitoring.sql"),
    # ---- DQ gate runs here: the model is only rebuilt from data that passed ----
    ("model",   "sql/transformations/00_key_functions.sql"),
    ("model",   "sql/transformations/01_dim_date.sql"),
    ("model",   "sql/transformations/02_dim_customer.sql"),
    ("model",   "sql/transformations/03_dim_product.sql"),
    ("model",   "sql/transformations/04_dim_region.sql"),
    ("model",   "sql/transformations/05_fact_sales.sql"),
    ("model",   "sql/transformations/06_constraints.sql"),
    # ---- model integrity is proven BEFORE marts are built on top of it ----
    ("model",   "tests/star_schema_tests.sql"),
    ("marts",   "sql/analytics/marts/01_mart_sales_enriched.sql"),
    ("marts",   "sql/analytics/marts/02_mart_kpi_monthly.sql"),
    ("marts",   "sql/analytics/marts/03_mart_product_yearly.sql"),
    ("marts",   "sql/analytics/marts/04_mart_region_yearly.sql"),
    ("marts",   "sql/analytics/marts/05_mart_customer_metrics.sql"),
    ("marts",   "sql/analytics/marts/06_mart_customer_monthly.sql"),
    ("tests",   "tests/data_quality_tests.sql"),
    ("tests",   "tests/analytics_tests.sql"),
]
STAGES = ["staging", "dq", "model", "marts", "tests"]

PIPELINE_RUNS_SCHEMA = [
    ("run_id", "STRING"), ("step_order", "INT64"), ("stage", "STRING"),
    ("sql_file", "STRING"), ("status", "STRING"), ("started_at", "TIMESTAMP"),
    ("finished_at", "TIMESTAMP"), ("duration_s", "FLOAT64"),
    ("bytes_processed", "INT64"), ("bytes_billed", "INT64"),
    ("job_id", "STRING"), ("error", "STRING"),
]
DQ_HISTORY_SCHEMA = [
    ("run_id", "STRING"), ("dq_run_id", "STRING"), ("evaluated_at", "TIMESTAMP"),
    ("rule_id", "STRING"), ("check_level", "STRING"), ("column_name", "STRING"),
    ("severity", "STRING"), ("action", "STRING"), ("rows_checked", "INT64"),
    ("violations", "INT64"), ("fail_pct", "FLOAT64"), ("max_fail_pct", "FLOAT64"),
    ("status", "STRING"), ("observed", "STRING"), ("description", "STRING"),
]


# Cost guard: every query job from this client is capped. A query that would bill
# more than MAX_BYTES_BILLED is rejected by BigQuery BEFORE it runs (costs nothing).
DEFAULT_MAX_BYTES_BILLED = 1_000_000_000  # 1 GB; override with env MAX_BYTES_BILLED


def max_bytes_billed() -> int:
    return int(os.getenv("MAX_BYTES_BILLED", DEFAULT_MAX_BYTES_BILLED))

def load_env_file(path: Path = REPO_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def select_steps(stages: list[str]) -> list[tuple[int, str, str]]:
    return [(i, s, f) for i, (s, f) in enumerate(PIPELINE, start=1) if s in stages]


def ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")


def jsonable(value):
    """Convert BigQuery row values to JSON-safe values for load_table_from_json."""
    if isinstance(value, datetime):
        return ts(value.astimezone(timezone.utc))
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def append_rows(client, table_id: str, rows: list[dict], schema) -> None:
    from google.cloud import bigquery
    if not rows:
        return
    cfg = bigquery.LoadJobConfig(
        schema=[bigquery.SchemaField(n, t) for n, t in schema],
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        create_disposition=bigquery.CreateDisposition.CREATE_IF_NEEDED,
    )
    client.load_table_from_json(rows, table_id, job_config=cfg).result()


def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--location", default=os.getenv("BQ_LOCATION", "asia-south1"))
    ap.add_argument("--steps", default=",".join(STAGES),
                    help=f"Comma-separated stages to run, from: {','.join(STAGES)}")
    ap.add_argument("--list", action="store_true", help="Print the plan and exit")
    args = ap.parse_args()

    stages = [s.strip() for s in args.steps.split(",") if s.strip()]
    unknown = [s for s in stages if s not in STAGES]
    if unknown:
        print(f"ERROR: unknown stage(s) {unknown}. Choose from {STAGES}.", file=sys.stderr)
        return 3
    steps = select_steps(stages)
    missing = [f for _, _, f in steps if not (REPO_ROOT / f).is_file()]
    if missing:
        print(f"ERROR: SQL file(s) not found: {missing}", file=sys.stderr)
        return 3

    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    print(f"Run      : {run_id}")
    print(f"Project  : {args.project}   Location: {args.location}")
    for order, stage, f in steps:
        print(f"  {order}. [{stage:7}] {f}")
    if args.list:
        return 0
    if (args.project or "") in PLACEHOLDER_PROJECTS:
        print("ERROR: GCP_PROJECT_ID is missing or still the placeholder. Edit .env.",
              file=sys.stderr)
        return 3

    from google.cloud import bigquery

    client = bigquery.Client(
        project=args.project, location=args.location,
        default_query_job_config=bigquery.QueryJobConfig(
            maximum_bytes_billed=max_bytes_billed()))
    log: list[dict] = []
    exit_code = 0

    try:
        for order, stage, f in steps:
            sql = (REPO_ROOT / f).read_text(encoding="utf-8")
            started = datetime.now(timezone.utc)
            t0 = time.perf_counter()
            entry = {"run_id": run_id, "step_order": order, "stage": stage, "sql_file": f,
                     "started_at": ts(started), "bytes_processed": None,
                     "bytes_billed": None, "job_id": None, "error": None}
            print(f"\n>> {order}. {f}")
            job = None
            try:
                job = client.query(sql)
                job.result()
                entry.update(status="SUCCESS", job_id=job.job_id,
                             bytes_processed=job.total_bytes_processed,
                             bytes_billed=job.total_bytes_billed)
                mb = (job.total_bytes_processed or 0) / 1_000_000
                print(f"  OK  {time.perf_counter() - t0:.1f}s   {mb:.2f} MB processed")
            except Exception as e:  # noqa: BLE001 - record any failure, then stop
                entry.update(status="FAILED", error=str(e)[:2000],
                             job_id=getattr(job, "job_id", None))
                print(f"  FAILED: {e}", file=sys.stderr)
                exit_code = 1
            finally:
                entry["finished_at"] = ts(datetime.now(timezone.utc))
                entry["duration_s"] = round(time.perf_counter() - t0, 3)
                log.append(entry)
            if exit_code:
                print("\nStopping: downstream steps depend on this one.", file=sys.stderr)
                break

            # ---- DQ gate: right after results are computed
            if f.endswith("02_dq_results.sql"):
                rows = [dict(r.items()) for r in client.query(
                    "SELECT * FROM sales_dq.dq_results_latest "
                    "ORDER BY check_level DESC, rule_id").result()]
                append_rows(client, f"{args.project}.sales_dq.dq_results_history",
                            [{"run_id": run_id, **{k: jsonable(v) for k, v in r.items()}}
                             for r in rows], DQ_HISTORY_SCHEMA)
                print(f"\n  {'RULE':26} {'SEVERITY':9} {'VIOLATIONS':>10}  STATUS")
                for r in rows:
                    print(f"  {r['rule_id']:26} {r['severity']:9} {r['violations']:>10}  "
                          f"{r['status']}")
                blocking = [r["rule_id"] for r in rows
                            if r["severity"] == "BLOCKING" and r["status"] == "FAIL"]
                if blocking:
                    print(f"\nDQ GATE FAILED (BLOCKING): {blocking}", file=sys.stderr)
                    exit_code = 2
                    break
                print("  DQ gate passed")
    finally:
        try:
            append_rows(client, f"{args.project}.sales_dq.pipeline_runs", log,
                        PIPELINE_RUNS_SCHEMA)
            print(f"\nLogged {len(log)} step(s) to sales_dq.pipeline_runs")
        except Exception as e:  # noqa: BLE001 - logging must never hide the real result
            print(f"WARNING: could not write pipeline_runs: {e}", file=sys.stderr)

    print(f"\nRESULT: {'SUCCESS' if exit_code == 0 else 'FAILED'} (exit {exit_code})")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
