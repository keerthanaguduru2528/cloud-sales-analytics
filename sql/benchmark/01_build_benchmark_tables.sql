-- =============================================================================
-- BENCHMARK - build two IDENTICAL-CONTENT tables that differ only in physical layout
-- -----------------------------------------------------------------------------
-- !! SYNTHETIC: real order lines replicated {copies}x (copy_id = 1..{copies}).
-- !! For performance/cost measurement ONLY. Never used for business reporting.
--
-- Why replicate: the real dataset (~15 MB) is billed at BigQuery's 10 MB-per-table
-- minimum on every query, so no optimisation can show a difference. Replication
-- keeps the real value distribution (months, markets, categories) at a scale
-- where partition pruning and clustering become measurable.
--
--   bench_sales_flat       : no partitioning, no clustering   (baseline)
--   bench_sales_optimized  : integer-range partitioned by order_month (ADR-005),
--                            clustered by market, category, sub_category
--
-- {copies} and {location} are filled in by benchmark/run_benchmark.py.
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS sales_benchmark
OPTIONS (
  location = '{location}',
  description = 'SYNTHETIC benchmark tables (replicated real rows). Performance testing only.'
);

CREATE OR REPLACE TABLE sales_benchmark.bench_sales_flat
OPTIONS (description = 'SYNTHETIC BENCHMARK: real order lines replicated {copies}x. '
                       'Baseline layout: no partitioning, no clustering.')
AS
SELECT
  copy_id,
  e.sales_line_id,
  e.order_id,
  e.order_date,
  e.order_month,
  e.market,
  e.region,
  e.country,
  e.category,
  e.sub_category,
  e.product_name,
  e.customer_id,
  e.segment,
  e.quantity,
  e.sales,
  e.discount,
  e.profit
FROM sales_analytics.mart_sales_enriched AS e
CROSS JOIN UNNEST(GENERATE_ARRAY(1, {copies})) AS copy_id;

CREATE OR REPLACE TABLE sales_benchmark.bench_sales_optimized
PARTITION BY RANGE_BUCKET(order_month, GENERATE_ARRAY(201101, 201601, 1))
CLUSTER BY market, category, sub_category
OPTIONS (description = 'SYNTHETIC BENCHMARK: same rows as bench_sales_flat. '
                       'Optimised layout: partitioned by order_month, clustered by market, category, sub_category.')
AS
SELECT * FROM sales_benchmark.bench_sales_flat;
