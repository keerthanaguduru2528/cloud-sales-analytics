#!/usr/bin/env python3
"""
validate_data.py - Validate and profile a raw sales CSV BEFORE it lands in Cloud Storage.

Design principle
----------------
Only *structural* problems block ingestion (missing columns, malformed CSV rows,
empty file). Row-level data problems (bad dates, negative quantities, duplicates...)
are REPORTED here but NOT fixed or deleted: the raw layer must keep the source
exactly as received, and those rows are quarantined later in the BigQuery staging
layer with a reason code.

Outputs (written to --report-dir):
  <stem>_validation_report.json   machine-readable; consumed by upload_to_gcs.py
  <stem>_profile.md               human-readable profile; feeds data/data_dictionary.md

Exit codes: 0 = PASS (no blocking failures), 1 = FAIL, 2 = usage / IO error.

Usage:
  python ingestion/validate_data.py data/raw_local/global_superstore.csv
  python ingestion/validate_data.py data/raw_local/global_superstore.csv \
      --sample-out data/sample/global_superstore_sample.csv --sample-size 500
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

# --------------------------------------------------------------------------- #
# Data contract
# --------------------------------------------------------------------------- #
# Canonical (snake_case) names. Source headers are normalised to these.
REQUIRED_COLUMNS = [
    "order_id", "order_date", "ship_date", "ship_mode",
    "customer_id", "customer_name", "segment",
    "city", "state", "country", "market", "region",
    "product_id", "category", "sub_category", "product_name",
    "sales", "quantity", "discount", "profit",
]
OPTIONAL_COLUMNS = ["row_id", "postal_code", "shipping_cost", "order_priority"]

# Known header variants across Kaggle copies -> canonical name.
COLUMN_ALIASES = {
    "subcategory": "sub_category",
    "rowid": "row_id",
    "orderid": "order_id",
    "orderdate": "order_date",
    "shipdate": "ship_date",
    "shipmode": "ship_mode",
    "customerid": "customer_id",
    "customername": "customer_name",
    "productid": "product_id",
    "productname": "product_name",
    "postalcode": "postal_code",
    "shippingcost": "shipping_cost",
    "orderpriority": "order_priority",
}

ID_COLUMNS = ["order_id", "customer_id", "product_id"]
DATE_COLUMNS = ["order_date", "ship_date"]
NUMERIC_COLUMNS = ["sales", "quantity", "discount", "profit", "shipping_cost"]
CATEGORICAL_COLUMNS = ["ship_mode", "segment", "market", "region", "category",
                       "sub_category", "order_priority"]

# Formats seen in different copies of the dataset. Best match is auto-selected.
CANDIDATE_DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S.%f",   # 2014-06-18 00:00:00.000  (fatihilhan Kaggle copy)
    "%Y-%m-%d %H:%M:%S",      # 2014-06-18 00:00:00
    "%Y-%m-%d",
    "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y",
    "%m/%d/%Y %H:%M",
]
# Below this share of parseable values the FORMAT is wrong (a contract problem),
# not individual rows -> block ingestion instead of quarantining every row.
MIN_DATE_PARSE_RATE = 0.95
NULL_TOKENS = {"", "na", "n/a", "null", "none", "nan", "-"}
ENCODINGS_TO_TRY = ["utf-8-sig", "cp1252", "latin-1"]  # latin-1 never fails -> last


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def normalise_header(name: str) -> str:
    """'Sub-Category ' -> 'sub_category', 'Row ID' -> 'row_id'."""
    n = name.strip().lower()
    n = re.sub(r"[^\w]+", "_", n)
    n = re.sub(r"_+", "_", n).strip("_")
    return COLUMN_ALIASES.get(n.replace("_", ""), n)


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decode(raw: bytes) -> tuple[str, str]:
    for enc in ENCODINGS_TO_TRY:
        try:
            return raw.decode(enc), ("utf-8" if enc == "utf-8-sig" else enc)
        except UnicodeDecodeError:
            continue
    raise RuntimeError("unreachable: latin-1 decodes any byte sequence")


def check(name, severity, failed_rows, detail="", sample=None):
    """One check result. severity: BLOCKING | WARNING | INFO."""
    return {
        "check": name,
        "severity": severity,
        "status": "PASS" if failed_rows == 0 else "FAIL",
        "failed_rows": int(failed_rows),
        "detail": detail,
        "sample": (sample or [])[:5],
    }


def detect_date_format(series: pd.Series) -> dict:
    values = series.dropna()
    if values.empty:
        return {"format": None, "parse_rate": 0.0, "unparseable": 0}
    best = None
    for fmt in CANDIDATE_DATE_FORMATS:
        parsed = pd.to_datetime(values, format=fmt, errors="coerce")
        rate = float(parsed.notna().mean())
        if best is None or rate > best["parse_rate"]:
            best = {"format": fmt, "parse_rate": round(rate, 6),
                    "unparseable": int(parsed.isna().sum())}
    return best


def infer_type(series: pd.Series) -> str:
    s = series.dropna()
    if s.empty:
        return "EMPTY"
    if pd.to_numeric(s, errors="coerce").notna().all():
        return "INT64" if s.str.fullmatch(r"-?\d+").all() else "NUMERIC"
    if detect_date_format(s)["parse_rate"] == 1.0:
        return "DATE"
    return "STRING"


# --------------------------------------------------------------------------- #
# Core
# --------------------------------------------------------------------------- #
def validate(path: Path) -> tuple[dict, pd.DataFrame | None]:
    raw = path.read_bytes()
    report = {
        "source_file": path.name,
        "validated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "size_bytes": len(raw),
        "sha256": sha256_of(raw),
        "checks": [],
    }
    checks = report["checks"]

    checks.append(check("file_not_empty", "BLOCKING", 0 if raw.strip() else 1,
                        "File has content"))
    if not raw.strip():
        report["status"] = "FAIL"
        return report, None

    text, encoding = decode(raw)
    report["encoding"] = encoding
    checks.append(check("encoding_is_utf8", "WARNING", 0 if encoding == "utf-8" else 1,
                        f"Detected {encoding}; upload_to_gcs.py transcodes to UTF-8"))

    # --- Structural: every row must have the same number of fields as the header
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]
    bad = [i + 1 for i, r in enumerate(rows[1:], start=1) if r and len(r) != len(header)]
    checks.append(check("consistent_field_count", "BLOCKING", len(bad),
                        f"Header has {len(header)} fields", [f"line {n}" for n in bad]))

    normalised = [normalise_header(h) for h in header]
    report["columns_original"] = header
    report["columns_normalised"] = normalised
    dupes = sorted({c for c in normalised if normalised.count(c) > 1})
    checks.append(check("unique_column_names", "BLOCKING", len(dupes), "", dupes))

    missing = [c for c in REQUIRED_COLUMNS if c not in normalised]
    checks.append(check("required_columns_present", "BLOCKING", len(missing),
                        "Missing required columns", missing))
    extra = [c for c in normalised if c not in REQUIRED_COLUMNS + OPTIONAL_COLUMNS]
    report["extra_columns"] = extra  # informational: kept in raw, ignored downstream

    if bad or dupes:
        report["status"] = "FAIL"
        return report, None

    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    df.columns = normalised
    df = df.apply(lambda s: s.str.strip())
    df = df.mask(df.apply(lambda s: s.str.lower().isin(NULL_TOKENS)))  # -> NaN
    report["row_count"] = int(len(df))
    report["column_count"] = int(df.shape[1])
    checks.append(check("has_data_rows", "BLOCKING", 0 if len(df) else 1))

    if missing:
        report["status"] = "FAIL"
        return report, df

    # --- Row-level checks (reported, NOT blocking -> quarantined in staging)
    for c in ID_COLUMNS:
        n = df[c].isna()
        checks.append(check(f"{c}_not_null", "WARNING", n.sum(),
                            sample=df.index[n].tolist()))

    report["date_formats"] = {}
    parsed = {}
    for c in DATE_COLUMNS:
        info = detect_date_format(df[c])
        report["date_formats"][c] = info
        checks.append(check(f"{c}_format_recognised", "BLOCKING",
                            0 if info["parse_rate"] >= MIN_DATE_PARSE_RATE else 1,
                            f"Best format {info['format']} parses {info['parse_rate']:.1%} "
                            f"(minimum {MIN_DATE_PARSE_RATE:.0%})",
                            df[c].dropna().head(5).tolist()))
        parsed[c] = pd.to_datetime(df[c], format=info["format"], errors="coerce")
        bad_dates = df[c].notna() & parsed[c].isna()
        checks.append(check(f"{c}_parseable", "WARNING", bad_dates.sum(),
                            f"Best format {info['format']}",
                            df.loc[bad_dates, c].tolist()))
        missing_dates = df[c].isna()
        checks.append(check(f"{c}_not_null", "WARNING", missing_dates.sum()))

    ship_before = parsed["ship_date"] < parsed["order_date"]
    checks.append(check("ship_date_not_before_order_date", "WARNING", ship_before.sum(),
                        sample=df.loc[ship_before, "order_id"].tolist()))
    for c in DATE_COLUMNS:
        future = parsed[c] > pd.Timestamp.now()
        checks.append(check(f"{c}_not_in_future", "WARNING", future.sum()))

    nums = {}
    for c in [c for c in NUMERIC_COLUMNS if c in df.columns]:
        nums[c] = pd.to_numeric(df[c], errors="coerce")
        non_num = df[c].notna() & nums[c].isna()
        checks.append(check(f"{c}_is_numeric", "WARNING", non_num.sum(),
                            sample=df.loc[non_num, c].tolist()))

    checks.append(check("quantity_positive", "WARNING", (nums["quantity"] <= 0).sum()))
    checks.append(check("sales_positive", "WARNING", (nums["sales"] <= 0).sum()))
    checks.append(check("discount_between_0_and_1", "WARNING",
                        ((nums["discount"] < 0) | (nums["discount"] > 1)).sum()))
    # Negative profit is a legitimate loss-making sale -> INFO, never an error.
    report["negative_profit_rows"] = int((nums["profit"] < 0).sum())

    # Duplicates
    business_cols = [c for c in df.columns if c != "row_id"]
    full_dupes = df.duplicated(subset=business_cols, keep="first")
    checks.append(check("no_exact_duplicate_lines", "WARNING", full_dupes.sum(),
                        "Identical on every column except row_id",
                        df.loc[full_dupes, "order_id"].tolist()))
    if "row_id" in df.columns:
        checks.append(check("row_id_unique", "WARNING",
                            df["row_id"].duplicated().sum()))
    line_dupes = df.duplicated(subset=["order_id", "product_id"], keep=False)
    checks.append(check("order_product_line_unique", "INFO", line_dupes.sum(),
                        "Same product twice in one order: may be legitimate; decided in staging"))

    # Identifier consistency (INFO: drives dimension design decisions)
    for key, attr in [("product_id", "product_name"), ("customer_id", "customer_name")]:
        multi = df.groupby(key)[attr].nunique()
        multi = multi[multi > 1]
        checks.append(check(f"{key}_maps_to_single_{attr}", "INFO", len(multi),
                            f"{len(multi)} {key}s map to >1 {attr}",
                            multi.index.tolist()))

    # Category-label consistency: 'Technology' vs ' technology'
    for c in [c for c in CATEGORICAL_COLUMNS if c in df.columns]:
        raw_n = df[c].nunique()
        norm_n = df[c].str.lower().str.replace(r"\s+", " ", regex=True).nunique()
        checks.append(check(f"{c}_labels_consistent", "WARNING", raw_n - norm_n,
                            f"{raw_n} raw labels vs {norm_n} after case/space normalising"))

    # --- Column profile
    report["profile"] = {
        c: {
            "inferred_type": infer_type(df[c]),
            "null_count": int(df[c].isna().sum()),
            "null_pct": round(float(df[c].isna().mean()) * 100, 2),
            "distinct_count": int(df[c].nunique()),
            "top_values": df[c].value_counts().head(5).to_dict(),
        }
        for c in df.columns
    }
    if len(df):
        report["date_range"] = {
            c: [str(parsed[c].min().date()) if parsed[c].notna().any() else None,
                str(parsed[c].max().date()) if parsed[c].notna().any() else None]
            for c in DATE_COLUMNS
        }
        report["totals"] = {c: round(float(nums[c].sum()), 2) for c in nums}

    blocking_failed = any(ch["severity"] == "BLOCKING" and ch["status"] == "FAIL"
                          for ch in checks)
    report["status"] = "FAIL" if blocking_failed else "PASS"
    return report, df


def to_markdown(report: dict) -> str:
    out = [f"# Profile: {report['source_file']}", "",
           f"- Status: **{report['status']}**",
           f"- Rows: {report.get('row_count', 'n/a')} | Columns: {report.get('column_count', 'n/a')}",
           f"- Encoding: {report.get('encoding')} | SHA-256: `{report['sha256'][:16]}…`",
           f"- Date formats: {json.dumps(report.get('date_formats', {}))}",
           f"- Date range: {json.dumps(report.get('date_range', {}))}",
           f"- Negative-profit rows (legitimate losses): {report.get('negative_profit_rows')}",
           f"- Extra columns (kept in raw, ignored downstream): {report.get('extra_columns')}",
           "", "## Checks", "", "| Check | Severity | Status | Failed rows | Detail |",
           "|---|---|---|---|---|"]
    for c in report["checks"]:
        out.append(f"| {c['check']} | {c['severity']} | {c['status']} | "
                   f"{c['failed_rows']} | {c['detail']} |")
    if "profile" in report:
        out += ["", "## Column profile", "",
                "| Column | Inferred type | Nulls | Null % | Distinct |", "|---|---|---|---|---|"]
        for col, p in report["profile"].items():
            out.append(f"| {col} | {p['inferred_type']} | {p['null_count']} | "
                       f"{p['null_pct']} | {p['distinct_count']} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_path", type=Path)
    ap.add_argument("--report-dir", type=Path, default=Path("reports"))
    ap.add_argument("--sample-out", type=Path,
                    help="Write a random sample (original values) for data/sample/")
    ap.add_argument("--sample-size", type=int, default=500)
    args = ap.parse_args()

    if not args.csv_path.is_file():
        print(f"ERROR: file not found: {args.csv_path}", file=sys.stderr)
        return 2

    report, df = validate(args.csv_path)
    args.report_dir.mkdir(parents=True, exist_ok=True)
    stem = args.csv_path.stem
    json_path = args.report_dir / f"{stem}_validation_report.json"
    md_path = args.report_dir / f"{stem}_profile.md"
    json_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    md_path.write_text(to_markdown(report), encoding="utf-8")

    if args.sample_out and df is not None and len(df):
        args.sample_out.parent.mkdir(parents=True, exist_ok=True)
        original = pd.read_csv(args.csv_path, dtype=str, keep_default_na=False,
                               encoding=report["encoding"])
        original.sample(n=min(args.sample_size, len(original)), random_state=42) \
                .to_csv(args.sample_out, index=False, encoding="utf-8")
        print(f"Sample written: {args.sample_out}")

    print(f"\nStatus : {report['status']}")
    print(f"Rows   : {report.get('row_count', 'n/a')}   Encoding: {report.get('encoding')}")
    for c in report["checks"]:
        if c["status"] == "FAIL":
            print(f"  [{c['severity']:8}] {c['check']}: {c['failed_rows']}  {c['detail']}")
    print(f"\nReport : {json_path}\nProfile: {md_path}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
