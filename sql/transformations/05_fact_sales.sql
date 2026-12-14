-- =============================================================================
-- MODEL 05 - fact_sales
-- -----------------------------------------------------------------------------
-- Grain   : one row per order line (source row_id). NOT order+product: profiling
--           found 76 lines where the same product appears twice in one order.
-- Keys    : foreign keys are computed with the shared key functions - no lookups.
-- Measures: additive (sales, quantity, profit, shipping_cost, gross_sales,
--           discount_amount). Ratios such as margin % are computed at query time
--           from sums, never stored per line (averaging line ratios is wrong).
-- Degenerate dimensions: order_id, ship_mode, order_priority (low cardinality,
--           no attributes of their own -> no separate dimension tables).
--
-- PARTITIONING (ADR-005)
--   Integer-range partitioning on order_month (YYYYMM), not time-unit partitioning
--   on order_date. In the BigQuery sandbox, time-unit partitions expire 60 days
--   after their DATE VALUE; with 2011-2014 order dates every partition would be
--   deleted on write. Partition expiration does not apply to integer-range
--   partitions. Production (billing) alternative: PARTITION BY DATE_TRUNC(order_date, MONTH).
--   Range 201101..201600: rows outside it would land in __UNPARTITIONED__ (tested).
-- CLUSTERING
--   order_date first (fine-grained pruning for date-range filters inside a month
--   partition), then region_key and product_key (the dashboard's main filters).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.fact_sales
PARTITION BY RANGE_BUCKET(order_month, GENERATE_ARRAY(201101, 201601, 1))
CLUSTER BY order_date, region_key, product_key
OPTIONS (description = 'Sales fact, one row per order line. PK: sales_line_id. '
                       'Partitioned by order_month (YYYYMM), clustered by order_date, region_key, product_key.')
AS
SELECT
  -- identifiers
  s.row_id                                                        AS sales_line_id,
  s.order_id,

  -- partition / date columns
  s.order_date,
  EXTRACT(YEAR FROM s.order_date) * 100 + EXTRACT(MONTH FROM s.order_date) AS order_month,

  -- foreign keys
  sales_analytics.date_key(s.order_date)                          AS order_date_key,
  sales_analytics.date_key(s.ship_date)                           AS ship_date_key,
  sales_analytics.customer_key(s.customer_id)                     AS customer_key,
  sales_analytics.product_key(s.product_nk)                       AS product_key,
  sales_analytics.region_key(s.market, s.region, s.country, s.state, s.city) AS region_key,

  -- degenerate dimensions
  s.ship_mode,
  s.order_priority,

  -- additive measures
  s.quantity,
  s.sales,
  s.discount,
  s.profit,
  s.shipping_cost,
  ROUND(SAFE_DIVIDE(s.sales, 1 - s.discount), 2)                  AS gross_sales,
  ROUND(SAFE_DIVIDE(s.sales, 1 - s.discount) - s.sales, 2)        AS discount_amount,

  -- line-level attributes
  DATE_DIFF(s.ship_date, s.order_date, DAY)                       AS days_to_ship,
  s.profit < 0                                                    AS is_loss,

  -- lineage
  s._ingest_date,
  s._loaded_at
FROM sales_staging.stg_sales AS s;
