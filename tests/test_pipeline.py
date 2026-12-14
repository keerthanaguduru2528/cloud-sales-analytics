"""Tests for pipeline/run_pipeline.py and the SQL files it runs. Run: pytest -q"""
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import run_pipeline as rp  # noqa: E402


# --------------------------------------------------------------------------- #
# Manifest + SQL syntax
# --------------------------------------------------------------------------- #
def test_manifest_files_exist_and_stages_are_ordered():
    for _, f in rp.PIPELINE:
        assert (ROOT / f).is_file(), f
    stage_positions = [rp.STAGES.index(s) for s, _ in rp.PIPELINE]
    assert stage_positions == sorted(stage_positions)


@pytest.mark.parametrize("sql_file", [f for _, f in rp.PIPELINE if "tests/" not in f])
def test_sql_parses_as_bigquery(sql_file):
    sqlglot = pytest.importorskip("sqlglot")
    statements = sqlglot.parse((ROOT / sql_file).read_text(), read="bigquery")
    assert statements


def test_assertions_parse_as_bigquery():
    sqlglot = pytest.importorskip("sqlglot")
    body = re.sub(r"--[^\n]*", "", (ROOT / "tests/data_quality_tests.sql").read_text())
    asserts = [s.strip() for s in body.split(";") if s.strip()]
    assert len(asserts) >= 8
    for extra in ("tests/star_schema_tests.sql", "tests/analytics_tests.sql"):
        body2 = re.sub(r"--[^\n]*", "", (ROOT / extra).read_text())
        asserts += [s.strip() for s in body2.split(";") if s.strip()]
    for a in asserts:
        m = re.match(r"ASSERT\s+(.*)\s+AS\s+'([^']*)'\s*$", a, re.S)
        assert m, a[:60]
        sqlglot.parse_one("SELECT " + m.group(1), read="bigquery")


def test_reason_codes_in_staging_are_catalogued():
    staging = (ROOT / "sql/staging/01_stg_sales_validated.sql").read_text()
    rules = (ROOT / "sql/data_quality/01_dq_rules.sql").read_text()
    used = set(re.findall(r"'([A-Z_]{5,})',\s+NULL\)", staging))
    catalogued = set(re.findall(r"\('([A-Z_]+)',\s+'ROW'", rules))
    assert used and used == catalogued


def test_staging_never_uses_dml():
    for _, f in rp.PIPELINE:
        sql = re.sub(r"--[^\n]*", "", (ROOT / f).read_text()).upper()
        for kw in ("INSERT ", "UPDATE ", "DELETE ", "MERGE "):
            assert kw not in sql, f"{kw.strip()} in {f}: not allowed in the sandbox"


# --------------------------------------------------------------------------- #
# Runner control flow with a fake BigQuery client
# --------------------------------------------------------------------------- #
class FakeJob:
    def __init__(self, rows=None, fail=None):
        self.job_id = "job-x"
        self.total_bytes_processed = 10_485_760
        self.total_bytes_billed = 10_485_760
        self._rows, self._fail = rows or [], fail

    def result(self):
        if self._fail:
            raise RuntimeError(self._fail)
        return self._rows


class FakeRow(dict):
    def items(self):
        return super().items()


def make_client(dq_rows, fail_on=None):
    appended = {}

    class Client:
        def __init__(self, project=None, location=None, **kwargs):
            Client.kwargs = kwargs
            pass

        def query(self, sql):
            if fail_on and fail_on in sql:
                return FakeJob(fail="boom")
            if sql.startswith("SELECT * FROM sales_dq.dq_results_latest"):
                return FakeJob(rows=[FakeRow(r) for r in dq_rows])
            return FakeJob()

        def load_table_from_json(self, rows, table_id, job_config):
            appended.setdefault(table_id.split(".")[-1], []).extend(rows)
            return FakeJob()

    return Client, appended


def dq_row(rule, severity, status):
    return {"dq_run_id": "d1", "evaluated_at": None, "rule_id": rule, "check_level": "TABLE",
            "column_name": "*", "severity": severity, "action": "x", "rows_checked": 1,
            "violations": 0 if status == "PASS" else 1, "fail_pct": 0.0,
            "max_fail_pct": 0.0, "status": status, "observed": None, "description": ""}


def run(monkeypatch, client_cls, *extra):
    monkeypatch.setattr(sys, "argv", ["x", "--project", "proj", *extra])
    with mock.patch("google.cloud.bigquery.Client", client_cls):
        return rp.main()


def test_full_run_succeeds_and_logs_every_step(monkeypatch):
    client, appended = make_client([dq_row("ROW_COUNT_RECONCILES", "BLOCKING", "PASS"),
                                    dq_row("ACCEPTED_MARKET", "WARNING", "FAIL")])
    assert run(monkeypatch, client) == 0          # WARNING failures don't stop the run
    assert len(appended["pipeline_runs"]) == len(rp.PIPELINE)
    assert {r["status"] for r in appended["pipeline_runs"]} == {"SUCCESS"}
    assert len(appended["dq_results_history"]) == 2


def test_failed_step_stops_downstream_and_is_logged(monkeypatch):
    client, appended = make_client([], fail_on="CREATE OR REPLACE VIEW")
    assert run(monkeypatch, client) == 1
    statuses = [r["status"] for r in appended["pipeline_runs"]]
    assert statuses == ["SUCCESS", "FAILED"]       # nothing after the failure ran
    assert appended["pipeline_runs"][1]["error"] == "boom"


def test_blocking_dq_failure_triggers_gate(monkeypatch):
    client, appended = make_client([dq_row("ROW_COUNT_RECONCILES", "BLOCKING", "FAIL")])
    assert run(monkeypatch, client) == 2
    ran = [r["sql_file"] for r in appended["pipeline_runs"]]
    assert not any(f.startswith(("sql/transformations", "tests/")) for f in ran)  # model not rebuilt


def test_placeholder_project_is_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "--project", "your-project-id"])
    assert rp.main() == 3


def test_unknown_stage_is_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "--project", "p", "--steps", "nope"])
    assert rp.main() == 3


def test_model_runs_after_dq_gate_and_before_tests():
    files = [f for _, f in rp.PIPELINE]
    gate = files.index("sql/data_quality/02_dq_results.sql")
    model = [i for i, f in enumerate(files) if f.startswith("sql/transformations/")]
    assert model and min(model) > gate
    assert max(model) < files.index("tests/star_schema_tests.sql")
    marts = [i for i, f in enumerate(files) if f.startswith("sql/analytics/marts/")]
    assert marts and min(marts) > files.index("tests/star_schema_tests.sql")
    assert [files[i] for i in model] == sorted(files[i] for i in model)  # 00..06 order


def test_fact_is_not_time_unit_partitioned():
    """ADR-005: time-unit partitions on 2011-2014 dates would expire instantly in the sandbox."""
    sql = (ROOT / "sql/transformations/05_fact_sales.sql").read_text()
    assert "PARTITION BY RANGE_BUCKET(order_month" in sql
    assert "PARTITION BY DATE_TRUNC" not in re.sub(r"--[^\n]*", "", sql)


QUERY_FILES = sorted((ROOT / "sql/analytics/queries").glob("q*.sql"))


def test_fifteen_queries_with_documented_headers():
    assert len(QUERY_FILES) == 15
    for f in QUERY_FILES:
        text = f.read_text()
        for section in ("BUSINESS QUESTION", "TECHNIQUES", "STEP BY STEP",
                        "EXPECTED OUTPUT", "OPTIMISATION"):
            assert section in text, f"{f.name} missing {section}"


@pytest.mark.parametrize("query", QUERY_FILES, ids=lambda p: p.stem)
def test_queries_parse_as_bigquery(query):
    sqlglot = pytest.importorskip("sqlglot")
    assert sqlglot.parse(query.read_text(), read="bigquery")


def test_required_techniques_are_covered():
    allsql = " ".join(f.read_text().upper() for f in QUERY_FILES)
    for kw in ("INNER JOIN", "LEFT JOIN", "WITH ", "OVER (", "CASE", "RANK()",
               "DENSE_RANK()", "LAG(", "LEAD(", "ROW_NUMBER()", "QUALIFY",
               "(SELECT", "DATE_DIFF", "EXTRACT(", "SUM(", "COUNT(DISTINCT"):
        assert kw in allsql, f"technique not demonstrated: {kw}"


def test_query_runner_reads_columns_from_result_not_job(monkeypatch, tmp_path):
    """Regression: job.schema is None in google-cloud-bigquery 3.x; schema lives on the result."""
    from types import SimpleNamespace as NS
    sys.path.insert(0, str(ROOT / "pipeline"))
    import run_queries as rq

    class Result(list):
        schema = [NS(name="year_month"), NS(name="revenue")]

    class Job:
        schema = None                      # what the real library returned
        total_bytes_processed = total_bytes_billed = 10_485_760

        def result(self):
            return Result([{"year_month": "2014-01", "revenue": 100}])

    class Client:
        def __init__(self, **kwargs):
            pass

        def query(self, sql, job_config=None):
            return Job()

    monkeypatch.setattr(rq, "OUT_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["x", "--project", "p", "--only", "q01"])
    with mock.patch("google.cloud.bigquery.Client", Client):
        assert rq.main() == 0
    assert (tmp_path / "q01_revenue_by_month.csv").read_text().startswith("year_month,revenue")
    assert "| q01_revenue_by_month | OK | 1 |" in (tmp_path / "SUMMARY.md").read_text()


def test_runner_caps_bytes_billed_on_every_query(monkeypatch):
    client, _ = make_client([dq_row("ROW_COUNT_RECONCILES", "BLOCKING", "PASS")])
    monkeypatch.setenv("MAX_BYTES_BILLED", "123456789")
    assert run(monkeypatch, client) == 0
    assert client.kwargs["default_query_job_config"].maximum_bytes_billed == 123456789
