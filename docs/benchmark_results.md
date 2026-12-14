# Benchmark results: partitioning, clustering, column selection

> **Synthetic benchmark data.** Real order lines replicated 40× so that layout effects are measurable. These are performance measurements, **not business results**.

- Generated: 2026-12-14 14:30 UTC · Project `cloud-sales-analytics-zl` (asia-south1)
- Tables: `sales_benchmark.bench_sales_flat` and `sales_benchmark.bench_sales_optimized`: 2,051,560 rows each, 425.24 MB vs 425.24 MB logical size
- Each query: 1 dry run (estimate) + 3 execution(s) with cache disabled; time = median server elapsed time
- Cost = bytes billed × $6.25/TiB (on-demand list price); sandbox usage within the free tier is not charged

## Summary

| # | Scenario | Baseline MB processed | Optimised MB processed | Bytes saved | Baseline MB billed | Optimised MB billed | Baseline s | Optimised s |
|---|---|---|---|---|---|---|---|---|
| S1 | Column selection: SELECT * vs only needed columns | 425.24 | 64.77 | **84.8%** | 425.72 | 65.01 | 0.25 | 0.23 |
| S2 | Partition pruning: revenue for one month | 49.24 | 2.07 | **95.8%** | 49.28 | 10.49 | 0.18 | 0.16 |
| S3 | Filter must hit the partition column | 2.07 | 2.07 | **0.0%** | 10.49 | 10.49 | 0.19 | 0.21 |
| S4 | Clustering: one market and category | 74.82 | 72.45 | **3.2%** | 75.50 | 73.40 | 0.22 | 0.25 |
| S5 | Dashboard query: one year, one market, by category | 124.06 | 38.58 | **68.9%** | 124.78 | 38.80 | 0.20 | 0.18 |
| S6 | Control: no filter (full aggregation) | 63.30 | 63.30 | **0.0%** | 63.96 | 63.96 | 0.18 | 0.22 |

## Details

### S1: Column selection: SELECT * vs only needed columns
*Technique:* Column pruning (columnar storage)

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: SELECT * ... LIMIT 1000 (flat) | 425.24 | 425.24 | 425.72 | 414 | 1 | 0.25 | 0.002420 |
| Optimised: 2 columns ... LIMIT 1000 (flat) | 64.77 | 64.77 | 65.01 | 169 | 1 | 0.23 | 0.000370 |

**Takeaway:** LIMIT does not reduce bytes scanned; BigQuery bills per column read. Selecting only needed columns is the cheapest optimisation there is.

### S2: Partition pruning: revenue for one month
*Technique:* Partitioning on order_month

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: filter order_month = 201412 (flat) | 49.24 | 49.24 | 49.28 | 147 | 1 | 0.18 | 0.000280 |
| Optimised: filter order_month = 201412 (partitioned) | 2.07 | 2.07 | 10.49 | 14 | 1 | 0.16 | 0.000060 |

**Takeaway:** With partitioning, BigQuery reads 1 of 48 monthly partitions instead of the whole table.

### S3: Filter must hit the partition column
*Technique:* Partition-aware filtering

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: filter on order_date (partitioned table) | 49.24 | 2.07 | 10.49 | 28 | 1 | 0.19 | 0.000060 |
| Optimised: filter on order_month (partitioned table) | 2.07 | 2.07 | 10.49 | 16 | 1 | 0.21 | 0.000060 |

**Takeaway:** Measured on this data: BigQuery skipped the other months for the order_date filter too, most likely via storage metadata (each monthly partition holds only that month's dates). That behaviour is not guaranteed; filtering on the partition column is the reliable way to get pruning.

### S4: Clustering: one market and category
*Technique:* Clustering on market, category

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: market + category filter (flat) | 74.82 | 74.82 | 75.50 | 446 | 1 | 0.22 | 0.000429 |
| Optimised: market + category filter (clustered) | 74.82 | 72.45 | 73.40 | 391 | 1 | 0.25 | 0.000417 |

**Takeaway:** Measured on this data: a small saving only. Clustering works inside each partition, and monthly partitions here hold ~9 MB, too small to be split into many blocks that could be skipped. Google recommends clustering instead of partitioning when partitions would be small (roughly < 10 GB each).

### S5: Dashboard query: one year, one market, by category
*Technique:* Partitioning + clustering together

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: 2014 APAC by category (flat) | 124.06 | 124.06 | 124.78 | 279 | 1 | 0.20 | 0.000709 |
| Optimised: 2014 APAC by category (partitioned + clustered) | 42.41 | 38.58 | 38.80 | 120 | 1 | 0.18 | 0.000221 |

**Takeaway:** Typical Looker Studio query: partitions prune by date range, clustering prunes by market inside each partition.

### S6: Control: no filter (full aggregation)
*Technique:* None expected

| Variant | Dry-run estimate MB | MB processed | MB billed | Slot ms | Stages | Median s | Est. cost USD |
|---|---|---|---|---|---|---|---|
| Baseline: revenue by category, no filter (flat) | 63.30 | 63.30 | 63.96 | 254 | 1 | 0.18 | 0.000364 |
| Optimised: revenue by category, no filter (optimised) | 63.30 | 63.30 | 63.96 | 231 | 1 | 0.22 | 0.000364 |

**Takeaway:** Honest control: with no filter, partitioning/clustering cannot skip anything, so bytes are the same. Layout optimisations only pay off for filtered queries.

### G1: Cost guard: maximum_bytes_billed
- Query: `SELECT * FROM sales_benchmark.bench_sales_flat` with `maximum_bytes_billed = 52,428,800`
- Dry-run estimate: 425.24 MB
- Outcome: **Blocked before execution (bytesBilledLimitExceeded): 0 bytes billed**

**Takeaway:** A query capped at 50 MiB is rejected BEFORE it runs, so it costs nothing. The project's runners apply such a cap to every query.
