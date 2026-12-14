#!/usr/bin/env python3
"""
setup_github_access.py - One-time setup so GitHub Actions can run the pipeline WITHOUT any key.

What it creates (idempotent: safe to run again)
-----------------------------------------------
1. APIs           : iam, iamcredentials, sts (token exchange), cloudresourcemanager
2. Service account: sales-pipeline@<project>.iam.gserviceaccount.com
3. Least privilege:
     project level : roles/bigquery.jobUser    - may RUN jobs; grants no data access by itself
     dataset level : roles/bigquery.dataEditor - ONLY on sales_raw, sales_staging,
                                                 sales_dq, sales_analytics
4. Workload Identity Federation:
     pool "github-pool" + OIDC provider "github-provider" that trusts GitHub's token
     issuer, with an attribute condition that accepts tokens from ONE repository only.
5. Impersonation  : only workflows from that repository may act as the service account.

No service-account key is ever created or downloaded.

Usage (run as yourself, the project owner, after `gcloud auth login` and
`gcloud auth application-default login`):
  python infra/setup_github_access.py --repo YOUR_GITHUB_USERNAME/cloud-sales-analytics --dry-run
  python infra/setup_github_access.py --repo YOUR_GITHUB_USERNAME/cloud-sales-analytics
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SA_NAME = "sales-pipeline"
POOL = "github-pool"
PROVIDER = "github-provider"
ISSUER = "https://token.actions.githubusercontent.com"
DATASETS = ["sales_raw", "sales_staging", "sales_dq", "sales_analytics"]
APIS = ["iam.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com",
        "cloudresourcemanager.googleapis.com"]
REPO_PATTERN = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
PLACEHOLDER_PROJECTS = {"", "your-project-id"}


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested)
# --------------------------------------------------------------------------- #
def service_account_email(project: str) -> str:
    return f"{SA_NAME}@{project}.iam.gserviceaccount.com"


def attribute_mapping() -> str:
    return ("google.subject=assertion.sub,attribute.repository=assertion.repository,"
            "attribute.repository_owner=assertion.repository_owner,attribute.ref=assertion.ref")


def attribute_condition(repo: str) -> str:
    return f"assertion.repository == '{repo}'"


def provider_resource(project_number: str) -> str:
    return (f"projects/{project_number}/locations/global/"
            f"workloadIdentityPools/{POOL}/providers/{PROVIDER}")


def repo_principal(project_number: str, repo: str) -> str:
    return (f"principalSet://iam.googleapis.com/projects/{project_number}/locations/global/"
            f"workloadIdentityPools/{POOL}/attribute.repository/{repo}")


def grant_sql(project: str, dataset: str, sa: str) -> str:
    return (f"GRANT `roles/bigquery.dataEditor` ON SCHEMA `{project}`.{dataset} "
            f"TO 'serviceAccount:{sa}'")


def load_env_file(path: Path = REPO_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# --------------------------------------------------------------------------- #
# gcloud wrapper
# --------------------------------------------------------------------------- #
class Gcloud:
    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self.exe = shutil.which("gcloud") or ("gcloud" if dry_run else None)
        if not self.exe:
            sys.exit("ERROR: gcloud not found on PATH.")

    def run(self, *args: str, capture: bool = False, retries: int = 0) -> str:
        print("  $ " + shlex.join(["gcloud", *args]))
        if self.dry_run:
            return "DRY_RUN"
        for attempt in range(retries + 1):
            proc = subprocess.run([self.exe, *args], capture_output=True, text=True)
            if proc.returncode == 0:
                return proc.stdout.strip()
            if attempt < retries:   # IAM changes can take a few seconds to propagate
                print(f"    retrying in 10s ({proc.stderr.strip().splitlines()[-1:]})")
                time.sleep(10)
        print(proc.stderr, file=sys.stderr)
        raise SystemExit(f"ERROR: gcloud {' '.join(args[:3])} failed (exit {proc.returncode}).")

    def exists(self, *args: str) -> bool:
        if self.dry_run:
            return False
        proc = subprocess.run([self.exe, *args], capture_output=True, text=True)
        return proc.returncode == 0


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    load_env_file()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="GitHub repository as OWNER/NAME")
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT_ID"))
    ap.add_argument("--location", default=os.getenv("BQ_LOCATION", "asia-south1"))
    ap.add_argument("--dry-run", action="store_true", help="Print the commands only")
    args = ap.parse_args()

    if not REPO_PATTERN.match(args.repo):
        print(f"ERROR: --repo must look like OWNER/NAME, got '{args.repo}'", file=sys.stderr)
        return 2
    if (args.project or "") in PLACEHOLDER_PROJECTS:
        print("ERROR: GCP_PROJECT_ID missing or placeholder (.env or --project).", file=sys.stderr)
        return 2

    g = Gcloud(args.dry_run)
    project, repo = args.project, args.repo
    sa = service_account_email(project)

    print(f"\n[1/6] Project number for {project}")
    number = g.run("projects", "describe", project, "--format=value(projectNumber)", capture=True)
    number = "PROJECT_NUMBER" if args.dry_run else number
    print(f"  -> {number}")

    print("\n[2/6] Enable required APIs")
    g.run("services", "enable", *APIS, "--project", project)

    print(f"\n[3/6] Service account {sa}")
    if g.exists("iam", "service-accounts", "describe", sa, "--project", project):
        print("  already exists")
    else:
        g.run("iam", "service-accounts", "create", SA_NAME, "--project", project,
              "--display-name", "Sales pipeline (GitHub Actions)")

    print("\n[4/6] Least-privilege roles")
    g.run("projects", "add-iam-policy-binding", project,
          f"--member=serviceAccount:{sa}", "--role=roles/bigquery.jobUser",
          "--condition=None", "--quiet", retries=3)
    for ds in DATASETS:
        sql = grant_sql(project, ds, sa)
        print(f"  BigQuery: {sql}")
        if args.dry_run:
            continue
        from google.cloud import bigquery
        try:
            bigquery.Client(project=project, location=args.location).query(sql).result()
        except Exception as e:  # noqa: BLE001
            print(f"\n  Could not GRANT on {ds}: {e}\n"
                  f"  Manual fallback: BigQuery console > {ds} > Sharing > Permissions > "
                  f"Add principal {sa} with role 'BigQuery Data Editor'.", file=sys.stderr)
            return 1

    print(f"\n[5/6] Workload Identity pool '{POOL}' and provider '{PROVIDER}'")
    if g.exists("iam", "workload-identity-pools", "describe", POOL,
                "--project", project, "--location", "global"):
        print("  pool already exists")
    else:
        g.run("iam", "workload-identity-pools", "create", POOL, "--project", project,
              "--location", "global", "--display-name", "GitHub Actions")
    provider_args = ["--project", project, "--location", "global",
                     "--workload-identity-pool", POOL,
                     "--attribute-mapping", attribute_mapping(),
                     "--attribute-condition", attribute_condition(repo)]
    if g.exists("iam", "workload-identity-pools", "providers", "describe", PROVIDER,
                "--project", project, "--location", "global", "--workload-identity-pool", POOL):
        print("  provider exists -> updating its repository condition")
        g.run("iam", "workload-identity-pools", "providers", "update-oidc", PROVIDER, *provider_args)
    else:
        g.run("iam", "workload-identity-pools", "providers", "create-oidc", PROVIDER,
              *provider_args, "--issuer-uri", ISSUER, "--display-name", "GitHub OIDC")

    print(f"\n[6/6] Allow only {repo} to impersonate the service account")
    g.run("iam", "service-accounts", "add-iam-policy-binding", sa, "--project", project,
          "--role=roles/iam.workloadIdentityUser",
          f"--member={repo_principal(number, repo)}", retries=3)

    print("\n" + "=" * 72)
    print("Add these as GitHub REPOSITORY VARIABLES (not secrets; none of them is sensitive):")
    print("  GitHub repo > Settings > Secrets and variables > Actions > Variables > New\n")
    for k, v in [("GCP_PROJECT_ID", project), ("BQ_LOCATION", args.location),
                 ("WIF_PROVIDER", provider_resource(number)), ("WIF_SERVICE_ACCOUNT", sa)]:
        print(f"  {k:20} {v}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
