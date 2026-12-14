"""Tests for the GitHub Actions workflows and the keyless-access setup script."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "infra"))

import setup_github_access as s  # noqa: E402

yaml = pytest.importorskip("yaml")
PIPELINE = ROOT / ".github/workflows/pipeline.yml"
CI = ROOT / ".github/workflows/ci.yml"


def load(path):
    d = yaml.safe_load(path.read_text())
    d["on"] = d.get("on", d.get(True))     # PyYAML parses the key `on` as boolean True
    return d


# ---------------- workflows ----------------
def test_pipeline_is_scheduled_weekly_and_manually_runnable():
    d = load(PIPELINE)
    assert d["on"]["schedule"][0]["cron"] == "17 1 * * 1"
    assert "workflow_dispatch" in d["on"]


def test_pipeline_uses_keyless_auth_with_minimal_permissions():
    d = load(PIPELINE)
    assert d["permissions"] == {"contents": "read", "id-token": "write"}
    auth = [st for st in d["jobs"]["pipeline"]["steps"]
            if str(st.get("uses", "")).startswith("google-github-actions/auth")]
    assert len(auth) == 1
    assert set(auth[0]["with"]) == {"workload_identity_provider", "service_account"}
    assert "credentials_json" not in PIPELINE.read_text()     # no key-based auth


def test_pipeline_step_order_is_dependency_order():
    runs = [st.get("run", "") for st in load(PIPELINE)["jobs"]["pipeline"]["steps"]]
    order = ["pytest", "validate_data.py", "load_to_bigquery.py", "run_pipeline.py", "run_queries.py"]
    idx = [next(i for i, r in enumerate(runs) if key in r) for key in order]
    assert idx == sorted(idx)


def test_pipeline_never_overlaps_and_always_uploads_reports():
    d = load(PIPELINE)
    assert d["concurrency"]["cancel-in-progress"] is False
    upload = [st for st in d["jobs"]["pipeline"]["steps"]
              if str(st.get("uses", "")).startswith("actions/upload-artifact")]
    assert upload and upload[0]["if"] == "always()"


def test_no_secret_values_committed_in_workflows():
    for wf in (PIPELINE, CI):
        text = wf.read_text()
        assert not re.search(r"KGAT_|AIza|-----BEGIN|\"private_key\"", text)
        for m in re.findall(r"KAGGLE_(?:KEY|API_TOKEN):\s*(.+)", text):
            assert m.startswith("${{ secrets."), m


def test_ci_runs_tests_without_cloud_access():
    d = load(CI)
    assert "id-token" not in d.get("permissions", {})
    assert any("pytest" in st.get("run", "") for st in d["jobs"]["test"]["steps"])


# ---------------- setup script ----------------
def test_attribute_condition_pins_one_repository():
    assert s.attribute_condition("me/repo") == "assertion.repository == 'me/repo'"


def test_principal_and_provider_resource_names():
    assert s.repo_principal("123", "me/repo") == (
        "principalSet://iam.googleapis.com/projects/123/locations/global/"
        "workloadIdentityPools/github-pool/attribute.repository/me/repo")
    assert s.provider_resource("123").endswith("/workloadIdentityPools/github-pool/providers/github-provider")


def test_grants_are_dataset_scoped_not_project_wide():
    sql = s.grant_sql("p", "sales_raw", "sa@p.iam.gserviceaccount.com")
    assert sql == ("GRANT `roles/bigquery.dataEditor` ON SCHEMA `p`.sales_raw "
                   "TO 'serviceAccount:sa@p.iam.gserviceaccount.com'")
    assert set(s.DATASETS) == {"sales_raw", "sales_staging", "sales_dq", "sales_analytics"}


@pytest.mark.parametrize("repo", ["noslash", "a/b/c", "a b/c", ""])
def test_invalid_repo_is_rejected(monkeypatch, repo):
    monkeypatch.setattr(sys, "argv", ["x", "--repo", repo, "--project", "p", "--dry-run"])
    assert s.main() == 2


def test_dry_run_creates_nothing(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["x", "--repo", "me/repo", "--project", "p", "--dry-run"])
    monkeypatch.setattr(s.subprocess, "run", lambda *a, **k: pytest.fail("ran a command in dry-run"))
    assert s.main() == 0
    out = capsys.readouterr().out
    assert "create-oidc github-provider" in out
    assert "'Sales pipeline (GitHub Actions)'" in out          # display is copy-paste safe
    assert "keys create" not in out                            # never creates a key
