#!/usr/bin/env python3
"""
upload_to_gcs.py - Land a VALIDATED sales CSV in the raw zone of Cloud Storage.

STATUS: PRODUCTION PATH - DESIGNED, NOT DEPLOYED. Creating Cloud Storage buckets
requires a billing account; this project runs on the BigQuery sandbox, so the active
ingestion path is load_to_bigquery.py. See architecture/architecture.md (ADR-001).
The script is unit-tested and mock-tested but has not run against a real bucket.

Guarantees
----------
* Gate     : refuses to upload unless validate_data.py reported PASS for this exact
             file (SHA-256 must match - the file can't change after validation).
* Immutable: raw objects are never overwritten. Re-running with identical content
             is a no-op (idempotent); different content for the same ingest date
             is rejected - land it under a new --ingest-date instead.
* Integrity: CRC32C checksum is validated by GCS on upload; size re-checked after.
* Lineage  : source checksum, encoding, row count and validation time are stored
             as object metadata.
* Security : uses Application Default Credentials. No key files, ever.

Object layout (Hive-style partition -> BigQuery external table can read ingest_date):
  gs://<bucket>/raw/<source>/ingest_date=YYYY-MM-DD/<source>_YYYYMMDD.csv
  gs://<bucket>/ingestion_reports/<source>/ingest_date=YYYY-MM-DD/<report>.json

Usage:
  python ingestion/upload_to_gcs.py data/raw_local/global_superstore.csv --dry-run
  python ingestion/upload_to_gcs.py data/raw_local/global_superstore.csv
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date
from pathlib import Path

EXIT_OK, EXIT_GATE, EXIT_CONFLICT, EXIT_GCP = 0, 1, 2, 3


def object_name(source: str, ingest_date: date) -> str:
    return (f"raw/{source}/ingest_date={ingest_date.isoformat()}/"
            f"{source}_{ingest_date:%Y%m%d}.csv")


def report_object_name(source: str, ingest_date: date, report_file: str) -> str:
    return f"ingestion_reports/{source}/ingest_date={ingest_date.isoformat()}/{report_file}"


def load_env_file(path: Path = Path(".env")) -> None:
    """Minimal .env loader (KEY=VALUE lines) so no extra dependency is needed."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def build_payload(csv_path: Path, report: dict) -> bytes:
    raw = csv_path.read_bytes()
    enc = report.get("encoding", "utf-8")
    if enc == "utf-8":
        return raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw  # strip BOM
    # Lossless transcode: BigQuery reads UTF-8 by default; landing contract = UTF-8.
    return raw.decode(enc).encode("utf-8")


def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_path", type=Path)
    ap.add_argument("--report", type=Path,
                    help="Validation report JSON (default: reports/<stem>_validation_report.json)")
    ap.add_argument("--bucket", default=os.getenv("GCS_BUCKET"))
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--source", default="global_superstore")
    ap.add_argument("--ingest-date", type=date.fromisoformat, default=date.today(),
                    help="YYYY-MM-DD (default: today)")
    ap.add_argument("--dry-run", action="store_true", help="Show the plan, touch nothing")
    args = ap.parse_args()

    # ---- Gate 1: validation report must exist, PASS, and match this exact file
    report_path = args.report or Path("reports") / f"{args.csv_path.stem}_validation_report.json"
    if not args.csv_path.is_file():
        print(f"ERROR: file not found: {args.csv_path}", file=sys.stderr)
        return EXIT_GATE
    if not report_path.is_file():
        print(f"ERROR: no validation report at {report_path}. "
              f"Run validate_data.py first.", file=sys.stderr)
        return EXIT_GATE
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("status") != "PASS":
        print("ERROR: validation status is not PASS - fix blocking issues first.",
              file=sys.stderr)
        return EXIT_GATE
    file_sha = hashlib.sha256(args.csv_path.read_bytes()).hexdigest()
    if file_sha != report.get("sha256"):
        print("ERROR: file changed since validation (SHA-256 mismatch). Re-validate.",
              file=sys.stderr)
        return EXIT_GATE

    payload = build_payload(args.csv_path, report)
    payload_sha = hashlib.sha256(payload).hexdigest()
    target = object_name(args.source, args.ingest_date)
    report_target = report_object_name(args.source, args.ingest_date, report_path.name)
    metadata = {
        "source_system": args.source,
        "source_filename": args.csv_path.name,
        "source_sha256": file_sha,
        "source_encoding": report.get("encoding", "utf-8"),
        "uploaded_sha256": payload_sha,
        "row_count": str(report.get("row_count")),
        "validated_at_utc": report.get("validated_at_utc", ""),
        "ingest_date": args.ingest_date.isoformat(),
    }

    print(f"Bucket  : {args.bucket}")
    print(f"Object  : {target}")
    print(f"Report  : {report_target}")
    print(f"Bytes   : {len(payload):,}  (source encoding: {metadata['source_encoding']})")
    print(f"Rows    : {metadata['row_count']}")
    if args.dry_run:
        print("\nDRY RUN - nothing uploaded.")
        return EXIT_OK
    if not args.bucket:
        print("ERROR: no bucket. Set GCS_BUCKET in .env or pass --bucket.", file=sys.stderr)
        return EXIT_GATE

    # Imported here so --dry-run works without GCP libraries or credentials.
    from google.api_core import exceptions as gexc
    from google.cloud import storage

    try:
        client = storage.Client(project=args.project)
        bucket = client.bucket(args.bucket)
        blob = bucket.blob(target)

        # ---- Gate 2: immutability / idempotency
        if blob.exists():
            blob.reload()
            if (blob.metadata or {}).get("uploaded_sha256") == payload_sha:
                print(f"\nAlready landed with identical content: gs://{args.bucket}/{target}"
                      "\nNothing to do (idempotent re-run).")
                return EXIT_OK
            print(f"\nERROR: gs://{args.bucket}/{target} exists with DIFFERENT content. "
                  "Raw objects are immutable - use a new --ingest-date.", file=sys.stderr)
            return EXIT_CONFLICT

        blob.metadata = metadata
        # if_generation_match=0 -> fail if someone created the object meanwhile (race-safe)
        blob.upload_from_string(payload, content_type="text/csv",
                                if_generation_match=0, checksum="crc32c")

        # ---- Post-upload verification
        blob.reload()
        if blob.size != len(payload):
            print(f"ERROR: size mismatch after upload ({blob.size} != {len(payload)})",
                  file=sys.stderr)
            return EXIT_GCP

        bucket.blob(report_target).upload_from_filename(
            str(report_path), content_type="application/json")

    except gexc.PreconditionFailed:
        print("ERROR: object was created by another process during upload.", file=sys.stderr)
        return EXIT_CONFLICT
    except gexc.NotFound:
        print(f"ERROR: bucket '{args.bucket}' not found (check name / project).",
              file=sys.stderr)
        return EXIT_GCP
    except gexc.Forbidden as e:
        print(f"ERROR: permission denied - {e.message}\n"
              "Hint: run `gcloud auth application-default login` and check IAM.",
              file=sys.stderr)
        return EXIT_GCP

    print(f"\nUploaded : gs://{args.bucket}/{target}")
    print(f"Size     : {blob.size:,} bytes | CRC32C {blob.crc32c} | generation {blob.generation}")
    print(f"Report   : gs://{args.bucket}/{report_target}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
