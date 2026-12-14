# Cloud-Based Sales Reporting & Analytics Platform (Google Cloud)

> 🚧 Work in progress. A full README with architecture diagram, results and dashboard link comes in the final phase.

Automated sales analytics pipeline on **Google BigQuery (raw / staging / analytics layers) → Looker Studio**, with validation gates, data-quality quarantine, automated rebuilds, and measured cost/performance optimisation. Runs entirely on the **BigQuery sandbox at zero cost**; the billing-enabled Cloud Storage path is designed and documented ([ADR-001](architecture/architecture.md)).

| Phase | Status |
|---|---|
| 1. Architecture, requirements, dataset, GCP setup | ✅ |
| 2. Validation & profiling, sandbox ingestion into BigQuery raw layer | ✅ |
| 3. Staging layer, quarantine, data-quality framework, pipeline runner | ✅ |
| 4. Star schema (fact + 4 dimensions), keys, constraints, integrity tests | ✅ |
| 5. Analytics marts (6) + 15 documented analytical queries + reconciliation tests | ✅ |
| 6. Weekly automation (GitHub Actions + keyless WIF auth), monitoring views, CI | ✅ |
| 7. Measured optimisation benchmark, cost guards, security & cost documentation | ✅ |
| 8. Looker Studio dashboard | ⏳ |

Setup: see [docs/setup_guide.md](docs/setup_guide.md).
