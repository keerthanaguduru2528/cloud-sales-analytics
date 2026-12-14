#!/usr/bin/env python3
"""
run_benchmark.py - Measure what partitioning, clustering and column selection really save.

Method (reproducible, nothing estimated by hand)
------------------------------------------------
1. Build two tables with IDENTICAL rows (real order lines replicated N times):
   bench_sales_flat (no layout optimisation) and bench_sales_optimized
   (partitioned by order_month, clustered by market, category, sub_category).
2. For every scenario, run a BASELINE and an OPTIMISED query that answer the same
   question. Each query:
     * dry run first  -> BigQuery's own up-front byte ESTIMATE (cost estimation)
     * then executed RUNS times with the query cache OFF; we record bytes processed,
       bytes billed, slot-milliseconds, stage count and server elapsed time, and
       report the MEDIAN time (single timings are noisy).
3. A cost-guard scenario shows maximum_bytes_billed blocking an expensive query.
4. Results -> docs/benchmark_results.md (committed) + reports/benchmark/results.csv.

Usage:
  python benchmark/run_benchmark.py                 # build (40 copies) + measure
  python benchmark/run_benchmark.py --skip-build    # re-measure existing tables
  python benchmark/run_benchmark.py --copies 20     # smaller build
  python benchmark/run_benchmark.py --drop          # delete the benchmark tables
"""
from __future__ import annotations

import argparse
import csv
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_SQL = REPO_ROOT / "sql" / "benchmark" / "01_build_benchmark_tables.sql"
RESULTS_MD = REPO_ROOT / "docs" / "benchmark_results.md"
RESULTS_CSV = REPO_ROOT / "reports" / "benchmark" / "results.csv"
PLACEHOLDER_PROJECTS = {"", "your-project-id"}
USD_PER_TIB = 6.25
FLAT = "sales_benchmark.bench_sales_flat"
OPT = "sales_benchmark.bench_sales_optimized"
GUARD_LIMIT_BYTES = 50 * 1024 * 1024        # 50 MiB cap for the cost-guard demo

# Each scenario answers ONE business question two ways. Same result, different cost.
SCENARIOS = [
    {
        "id": "S1", "title": "Column selection: SELECT * vs only needed columns",
        "technique": "Column pruning (columnar storage)",
        "baseline": ("SELECT * ... LIMIT 1000 (flat)",
                     f"SELECT * FROM {FLAT} LIMIT 1000"),
        "optimized": ("2 columns ... LIMIT 1000 (flat)",
                      f"SELECT order_id, sales FROM {FLAT} LIMIT 1000"),
        "lesson": "LIMIT does not reduce bytes scanned; BigQuery bills per column read. "
                  "Selecting only needed columns is the cheapest optimisation there is.",
    },
    {
        "id": "S2", "title": "Partition pruning: revenue for one month",
        "technique": "Partitioning on order_month",
        "baseline": ("filter order_month = 201412 (flat)",
                     f"SELECT SUM(sales) AS revenue FROM {FLAT} WHERE order_month = 201412"),
        "optimized": ("filter order_month = 201412 (partitioned)",
                      f"SELECT SUM(sales) AS revenue FROM {OPT} WHERE order_month = 201412"),
        "lesson": "With partitioning, BigQuery reads 1 of 48 monthly partitions instead of the "
                  "whole table.",
    },
    {
        "id": "S3", "title": "Filter must hit the partition column",
        "technique": "Partition-aware filtering",
        "baseline": ("filter on order_date (partitioned table)",
                     f"SELECT SUM(sales) AS revenue FROM {OPT} "
                     "WHERE order_date BETWEEN '2014-12-01' AND '2014-12-31'"),
        "optimized": ("filter on order_month (partitioned table)",
                      f"SELECT SUM(sales) AS revenue FROM {OPT} WHERE order_month = 201412"),
        "lesson": "Measured on this data: BigQuery skipped the other months for the order_date "
                  "filter too, most likely via storage metadata (each monthly partition holds only "
                  "that month's dates). That behaviour is not guaranteed; filtering on the "
                  "partition column is the reliable way to get pruning.",
    },
    {
        "id": "S4", "title": "Clustering: one market and category",
        "technique": "Clustering on market, category",
        "baseline": ("market + category filter (flat)",
                     f"SELECT SUM(sales) AS revenue FROM {FLAT} "
                     "WHERE market = 'EU' AND category = 'Technology'"),
        "optimized": ("market + category filter (clustered)",
                      f"SELECT SUM(sales) AS revenue FROM {OPT} "
                      "WHERE market = 'EU' AND category = 'Technology'"),
        "lesson": "Measured on this data: a small saving only. Clustering works inside each "
                  "partition, and monthly partitions here hold ~9 MB, too small to be split into "
                  "many blocks that could be skipped. Google recommends clustering instead of "
                  "partitioning when partitions would be small (roughly < 10 GB each).",
    },
    {
        "id": "S5", "title": "Dashboard query: one year, one market, by category",
        "technique": "Partitioning + clustering together",
        "baseline": ("2014 APAC by category (flat)",
                     f"SELECT category, SUM(sales) AS revenue, SUM(profit) AS profit FROM {FLAT} "
                     "WHERE order_month BETWEEN 201401 AND 201412 AND market = 'APAC' "
                     "GROUP BY category"),
        "optimized": ("2014 APAC by category (partitioned + clustered)",
                      f"SELECT category, SUM(sales) AS revenue, SUM(profit) AS profit FROM {OPT} "
                      "WHERE order_month BETWEEN 201401 AND 201412 AND market = 'APAC' "
                      "GROUP BY category"),
        "lesson": "Typical Looker Studio query: partitions prune by date range, clustering "
                  "prunes by market inside each partition.",
    },
    {
        "id": "S6", "title": "Control: no filter (full aggregation)",
        "technique": "None expected",
        "baseline": ("revenue by category, no filter (flat)",
                     f"SELECT category, SUM(sales) AS revenue FROM {FLAT} GROUP BY category"),
        "optimized": ("revenue by category, no filter (optimised)",
                      f"SELECT category, SUM(sales) AS revenue FROM {OPT} GROUP BY category"),
        "lesson": "Honest control: with no filter, partitioning/clustering cannot skip anything, "
                  "so bytes are the same. Layout optimisations only pay off for filtered queries.",
    },
]
GUARD = {
    "id": "G1", "title": "Cost guard: maximum_bytes_billed",
    "sql": f"SELECT * FROM {FLAT}",
    "lesson": f"A query capped at {GUARD_LIMIT_BYTES // 2**20} MiB is rejected BEFORE it runs, "
              "so it costs nothing. The project's runners apply such a cap to every query.",
}


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested)
# --------------------------------------------------------------------------- #
def render_build_sql(template: str, copies: int, location: str) -> str:
    if not 1 <= copies <= 100:
        raise ValueError("copies must be between 1 and 100")
    if not location.replace("-", "").isalnum():
        raise ValueError(f"invalid location: {location}")
    return template.replace("{copies}", str(copies)).replace("{location}", location)


def reduction(base: float, opt: float) -> str:
    if not base:
        return "n/a"
    return f"{(1 - opt / base) * 100:.1f}%"


def usd(billed_bytes: float) -> float:
    return billed_bytes / 2**40 * USD_PER_TIB


def mb(n: float) -> str:
    return f"{(n or 0) / 1e6:,.2f}"


def render_markdown(meta: dict, results: list[dict], guard: dict) -> str:
    L = [
        "# Benchmark results: partitioning, clustering, column selection",
        "",
        "> **Synthetic benchmark data.** Real order lines replicated "
        f"{meta['copies']}× so that layout effects are measurable. These are performance "
        "measurements, **not business results**.",
        "",
        f"- Generated: {meta['generated']} UTC · Project `{meta['project']}` ({meta['location']})",
        f"- Tables: `{FLAT}` and `{OPT}`: {meta['rows']:,} rows each, "
        f"{meta['flat_mb']} MB vs {meta['opt_mb']} MB logical size",
        f"- Each query: 1 dry run (estimate) + {meta['runs']} execution(s) with cache disabled; "
        "time = median server elapsed time",
        "- Cost = bytes billed × $6.25/TiB (on-demand list price); sandbox usage within the free "
        "tier is not charged",
        "",
        "## Summary",
        "",
        "| # | Scenario | Baseline MB processed | Optimised MB processed | Bytes saved | "
        "Baseline MB billed | Optimised MB billed | Baseline s | Optimised s |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        b, o = r["baseline"], r["optimized"]
        L.append(f"| {r['id']} | {r['title']} | {mb(b['processed'])} | {mb(o['processed'])} | "
                 f"**{reduction(b['processed'], o['processed'])}** | {mb(b['billed'])} | "
                 f"{mb(o['billed'])} | {b['seconds']:.2f} | {o['seconds']:.2f} |")
    L += ["", "## Details", ""]
    for r in results:
        b, o = r["baseline"], r["optimized"]
        L += [
            f"### {r['id']}: {r['title']}",
            f"*Technique:* {r['technique']}",
            "",
            "| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | "
            "Median s | Est. cost USD |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for label, m in (("Baseline: " + r["baseline_label"], b),
                         ("Optimised: " + r["optimized_label"], o)):
            L.append(f"| {label} | {mb(m['estimate'])} | {mb(m['processed'])} | {mb(m['billed'])} "
                     f"| {m['slot_ms']:,} | {m['stages']} | {m['seconds']:.2f} | "
                     f"{usd(m['billed']):.6f} |")
        L += ["", f"**Takeaway:** {r['lesson']}", ""]
    L += [
        f"### {guard['id']}: {guard['title']}",
        f"- Query: `{guard['sql']}` with `maximum_bytes_billed = {GUARD_LIMIT_BYTES:,}`",
        f"- Dry-run estimate: {mb(guard['estimate'])} MB",
        f"- Outcome: **{guard['outcome']}**",
        "",
        f"**Takeaway:** {guard['lesson']}",
        "",
    ]
    return "\n".join(L)


def load_env_file(path: Path = REPO_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# --------------------------------------------------------------------------- #
# Measurement
# --------------------------------------------------------------------------- #
def measure(client, sql: str, runs: int) -> dict:
    from google.cloud import bigquery
    dry = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True,
                                                                use_query_cache=False))
    estimate = dry.total_bytes_processed or 0
    times, last = [], None
    for _ in range(runs):
        t0 = time.perf_counter()
        job = client.query(sql, job_config=bigquery.QueryJobConfig(use_query_cache=False))
        job.result()
        wall = time.perf_counter() - t0
        server = ((job.ended - job.started).total_seconds()
                  if getattr(job, "ended", None) and getattr(job, "started", None) else wall)
        times.append(server)
        last = job
    return {
        "estimate": estimate,
        "processed": last.total_bytes_processed or 0,
        "billed": last.total_bytes_billed or 0,
        "slot_ms": last.slot_millis or 0,
        "stages": len(last.query_plan or []),
        "seconds": statistics.median(times),
    }


def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--location", default=os.getenv("BQ_LOCATION", "asia-south1"))
    ap.add_argument("--copies", type=int, default=40)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--drop", action="store_true", help="Delete the benchmark tables and exit")
    args = ap.parse_args()

    if (args.project or "") in PLACEHOLDER_PROJECTS:
        print("ERROR: GCP_PROJECT_ID missing or placeholder. Edit .env.", file=sys.stderr)
        return 3

    from google.api_core import exceptions as gexc
    from google.cloud import bigquery
    client = bigquery.Client(project=args.project, location=args.location)

    if args.drop:
        for t in (OPT, FLAT):
            client.delete_table(f"{args.project}.{t}", not_found_ok=True)
            print(f"Dropped {t}")
        return 0

    if not args.skip_build:
        print(f"Building benchmark tables ({args.copies} copies)... (about 1 minute)")
        sql = render_build_sql(BUILD_SQL.read_text(encoding="utf-8"), args.copies, args.location)
        client.query(sql).result()
    flat_t = client.get_table(f"{args.project}.{FLAT}")
    opt_t = client.get_table(f"{args.project}.{OPT}")
    source_rows = client.get_table(f"{args.project}.sales_analytics.mart_sales_enriched").num_rows
    copies = round(flat_t.num_rows / source_rows) if source_rows else args.copies
    print(f"Tables: {flat_t.num_rows:,} rows | flat {mb(flat_t.num_bytes)} MB | "
          f"optimised {mb(opt_t.num_bytes)} MB")

    results = []
    for s in SCENARIOS:
        print(f"\n[{s['id']}] {s['title']}")
        row = {"id": s["id"], "title": s["title"], "technique": s["technique"],
               "lesson": s["lesson"], "baseline_label": s["baseline"][0],
               "optimized_label": s["optimized"][0]}
        for variant in ("baseline", "optimized"):
            m = measure(client, s[variant][1], args.runs)
            row[variant] = m
            print(f"  {variant:9} {mb(m['processed']):>10} MB processed | "
                  f"{mb(m['billed']):>10} MB billed | {m['seconds']:.2f}s | est {mb(m['estimate'])} MB")
        print(f"  -> bytes processed reduced by "
              f"{reduction(row['baseline']['processed'], row['optimized']['processed'])}")
        results.append(row)

    print(f"\n[{GUARD['id']}] {GUARD['title']}")
    dry = client.query(GUARD["sql"], job_config=bigquery.QueryJobConfig(
        dry_run=True, use_query_cache=False))
    guard = dict(GUARD, estimate=dry.total_bytes_processed or 0)
    try:
        client.query(GUARD["sql"], job_config=bigquery.QueryJobConfig(
            use_query_cache=False, maximum_bytes_billed=GUARD_LIMIT_BYTES)).result()
        guard["outcome"] = "NOT blocked (query was under the cap)"
    except gexc.GoogleAPICallError as e:
        reason = "bytesBilledLimitExceeded" if "bytesBilledLimitExceeded" in str(e) else type(e).__name__
        guard["outcome"] = f"Blocked before execution ({reason}): 0 bytes billed"
    print(f"  {guard['outcome']}")

    meta = {"generated": f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}", "project": args.project,
            "location": args.location, "copies": copies, "rows": flat_t.num_rows,
            "flat_mb": mb(flat_t.num_bytes), "opt_mb": mb(opt_t.num_bytes), "runs": args.runs}
    RESULTS_MD.write_text(render_markdown(meta, results, guard), encoding="utf-8")
    RESULTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["scenario", "variant", "estimate_bytes", "bytes_processed", "bytes_billed",
                    "slot_ms", "stages", "median_seconds"])
        for r in results:
            for v in ("baseline", "optimized"):
                m = r[v]
                w.writerow([r["id"], v, m["estimate"], m["processed"], m["billed"],
                            m["slot_ms"], m["stages"], f"{m['seconds']:.3f}"])
    print(f"\nWrote {RESULTS_MD} and {RESULTS_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
