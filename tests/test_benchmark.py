"""Tests for benchmark/run_benchmark.py (fake BigQuery; no cloud access)."""
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmark"))

import run_benchmark as rb  # noqa: E402


def test_build_sql_is_labelled_synthetic_and_parameterised():
    sql = rb.render_build_sql(rb.BUILD_SQL.read_text(), 40, "asia-south1")
    assert "{copies}" not in sql and "{location}" not in sql
    assert "GENERATE_ARRAY(1, 40)" in sql and "location = 'asia-south1'" in sql
    assert sql.count("SYNTHETIC") >= 3
    assert "PARTITION BY RANGE_BUCKET(order_month" in sql      # ADR-005, sandbox-safe


@pytest.mark.parametrize("copies", [0, 101, -5])
def test_copies_are_bounded(copies):
    with pytest.raises(ValueError):
        rb.render_build_sql("x", copies, "asia-south1")


def test_location_is_validated():
    with pytest.raises(ValueError):
        rb.render_build_sql("x", 10, "asia-south1'; DROP")


def test_scenarios_compare_like_for_like():
    for s in rb.SCENARIOS:
        assert {"baseline", "optimized", "lesson", "technique"} <= set(s)
        if s["id"] not in ("S1", "S3"):        # S1/S3 vary the QUERY on one table
            assert rb.FLAT in s["baseline"][1] and rb.OPT in s["optimized"][1]
    assert any(s["id"] == "S6" for s in rb.SCENARIOS)   # honest no-filter control


def test_reduction_and_cost_helpers():
    assert rb.reduction(100, 25) == "75.0%"
    assert rb.reduction(0, 5) == "n/a"
    assert rb.usd(2**40) == pytest.approx(6.25)


# ---------------- end-to-end with a fake client ----------------
TABLE_BYTES = 300_000_000


class FakeJob:
    def __init__(self, processed, dry=False):
        self.total_bytes_processed = processed
        self.total_bytes_billed = max(processed, 10 * 2**20)
        self.slot_millis = 1234
        self.query_plan = [1, 2, 3]
        self.started = datetime(2026, 1, 1)
        self.ended = self.started + timedelta(seconds=1.5)

    def result(self):
        return []


def fake_bytes(sql):
    pruned = rb.OPT in sql and "order_month" in sql and "WHERE" in sql
    if "SELECT *" in sql:
        return TABLE_BYTES
    return TABLE_BYTES // 48 if pruned else TABLE_BYTES // 10


class FakeClient:
    def __init__(self, project=None, location=None, **kw):
        self.ran = []

    def query(self, sql, job_config=None):
        self.ran.append(sql)
        if job_config is not None and getattr(job_config, "maximum_bytes_billed", None):
            from google.api_core import exceptions as gexc
            raise gexc.BadRequest("Query exceeded limit for bytes billed: bytesBilledLimitExceeded")
        return FakeJob(fake_bytes(sql))

    def get_table(self, table_id):
        rows = 51_289 if table_id.endswith("mart_sales_enriched") else 51_289 * 40
        return NS(num_rows=rows, num_bytes=TABLE_BYTES, description="")

    def delete_table(self, table_id, not_found_ok=False):
        pass


def test_end_to_end_writes_measured_report(monkeypatch, tmp_path):
    monkeypatch.setattr(rb, "RESULTS_MD", tmp_path / "benchmark_results.md")
    monkeypatch.setattr(rb, "RESULTS_CSV", tmp_path / "results.csv")
    monkeypatch.setattr(sys, "argv", ["x", "--project", "p", "--runs", "2"])
    with mock.patch("google.cloud.bigquery.Client", FakeClient):
        assert rb.main() == 0
    md = (tmp_path / "benchmark_results.md").read_text(encoding="utf-8")
    assert "Synthetic benchmark data" in md and "not business results" in md
    assert "40×" in md                                    # copies derived from row counts
    for s in rb.SCENARIOS:
        assert f"| {s['id']} |" in md
    assert "Blocked before execution (bytesBilledLimitExceeded)" in md
    csv_lines = (tmp_path / "results.csv").read_text(encoding="utf-8").strip().splitlines()
    assert len(csv_lines) == 1 + 2 * len(rb.SCENARIOS)


def test_placeholder_project_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "--project", "your-project-id"])
    assert rb.main() == 3
