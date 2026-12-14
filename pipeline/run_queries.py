#!/usr/bin/env python3
"""
run_queries.py - Run the 15 analytical queries and save their REAL results.

For each sql/analytics/queries/qNN_*.sql it records rows returned, bytes processed,
bytes billed and duration, prints a preview, and writes:
  reports/query_results/qNN_<name>.csv   full result
  reports/query_results/SUMMARY.md       one table of all queries + cost metrics

These measured numbers are what the README and the optimisation phase quote:
nothing is estimated or invented.

Usage:
  python pipeline/run_queries.py              # all 15
  python pipeline/run_queries.py --only q03   # one query
  python pipeline/run_queries.py --preview 10 # show 10 rows per query
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
QUERY_DIR = REPO_ROOT / "sql" / "analytics" / "queries"
OUT_DIR = REPO_ROOT / "reports" / "query_results"
PLACEHOLDER_PROJECTS = {"", "your-project-id"}
# BigQuery on-demand list price per TiB (verify current pricing for your region).
USD_PER_TIB = 6.25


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


def business_question(sql: str) -> str:
    for line in sql.splitlines():
        if "BUSINESS QUESTION" in line:
            return line.split("BUSINESS QUESTION", 1)[1].strip()
    return ""


def fmt(v) -> str:
    return "" if v is None else str(v)


def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--location", default=os.getenv("BQ_LOCATION", "asia-south1"))
    ap.add_argument("--only", help="Run a single query, e.g. q03")
    ap.add_argument("--preview", type=int, default=5)
    args = ap.parse_args()

    files = sorted(QUERY_DIR.glob("q*.sql"))
    if args.only:
        files = [f for f in files if f.name.startswith(args.only)]
    if not files:
        print("ERROR: no query files matched.", file=sys.stderr)
        return 3
    if (args.project or "") in PLACEHOLDER_PROJECTS:
        print("ERROR: GCP_PROJECT_ID is missing or still the placeholder. Edit .env.",
              file=sys.stderr)
        return 3

    from google.cloud import bigquery
    client = bigquery.Client(
        project=args.project, location=args.location,
        default_query_job_config=bigquery.QueryJobConfig(
            maximum_bytes_billed=max_bytes_billed()))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary, failures = [], 0

    for f in files:
        sql = f.read_text(encoding="utf-8")
        print(f"\n=== {f.stem} ===\n{business_question(sql)}")
        t0 = time.perf_counter()
        try:
            # Cache disabled so bytes/time reflect real work, not a cached result.
            job = client.query(sql, job_config=bigquery.QueryJobConfig(use_query_cache=False))
            result = job.result()
            # Column names come from the RESULT, not the job: job.schema can be None
            # depending on the client library version / query path.
            cols = [field.name for field in (result.schema or [])]
            rows = list(result)
        except Exception as e:  # noqa: BLE001
            print(f"  FAILED: {e}", file=sys.stderr)
            summary.append((f.stem, "FAILED", 0, 0, 0, 0.0))
            failures += 1
            continue
        secs = time.perf_counter() - t0

        with open(OUT_DIR / f"{f.stem}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            w.writerows([[fmt(r[c]) for c in cols] for r in rows])

        widths = [max(len(c), *(len(fmt(r[c])[:24]) for r in rows[:args.preview])) if rows
                  else len(c) for c in cols]
        print("  " + " | ".join(c.ljust(wd) for c, wd in zip(cols, widths)))
        for r in rows[:args.preview]:
            print("  " + " | ".join(fmt(r[c])[:24].ljust(wd) for c, wd in zip(cols, widths)))
        processed = job.total_bytes_processed or 0
        billed = job.total_bytes_billed or 0
        print(f"  -> {len(rows)} rows | {processed / 1e6:.2f} MB processed | "
              f"{billed / 1e6:.2f} MB billed | {secs:.1f}s")
        summary.append((f.stem, "OK", len(rows), processed, billed, secs))

    lines = [
        "# Analytical query results",
        "",
        f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC against `{args.project}` "
        f"({args.location}). Query cache disabled. Measured, not estimated.",
        "",
        "| Query | Status | Rows | MB processed | MB billed | Seconds | Est. cost (USD) |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, status, n, processed, billed, secs in summary:
        cost = billed / 2**40 * USD_PER_TIB
        lines.append(f"| {name} | {status} | {n} | {processed / 1e6:.2f} | {billed / 1e6:.2f} "
                     f"| {secs:.1f} | {cost:.6f} |")
    lines += ["", f"Cost uses the on-demand list price of ${USD_PER_TIB}/TiB billed. In the "
              "BigQuery sandbox, usage within the free 1 TiB/month is not charged."]
    (OUT_DIR / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nResults: {OUT_DIR}\\  (SUMMARY.md + one CSV per query)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
