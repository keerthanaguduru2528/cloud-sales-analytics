-- =============================================================================
-- MART 01 - mart_sales_enriched  (main Looker Studio data source)
-- -----------------------------------------------------------------------------
-- Grain   : one row per order line (same as fact_sales), with every dimension
--           attribute joined in. Looker Studio then needs no joins of its own.
-- Why denormalise here: BI tools issue many small queries per page load. One
--           wide, partitioned + clustered table is faster and cheaper than the
--           BI tool re-joining five tables on every chart.
-- Joins   : INNER JOIN is safe because star_schema_tests.sql proved there are no
--           orphan keys before this step runs (an orphan would silently drop a row;
--           analytics_tests.sql re-checks the row count).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.mart_sales_enriched
PARTITION BY RANGE_BUCKET(order_month, GENERATE_ARRAY(201101, 201601, 1))
CLUSTER BY order_date, market, category, sub_category
OPTIONS (description = 'Order lines with all dimension attributes. Main dashboard source. '
                       'Partitioned by order_month (YYYYMM), clustered for dashboard filters.')
AS
SELECT
  -- line + order
  f.sales_line_id,
  f.order_id,
  f.order_date,
  f.order_month,
  od.year                     AS order_year,
  od.quarter                  AS order_quarter,
  od.year_quarter,
  od.year_month,
  od.month                    AS order_month_number,
  od.month_name,
  od.day_name,
  od.is_weekend,
  sd.full_date                AS ship_date,
  f.days_to_ship,
  f.ship_mode,
  f.order_priority,

  -- customer
  c.customer_id,
  c.customer_name,
  c.segment,
  c.first_order_date          AS customer_first_order_date,
  f.order_date = c.first_order_date AS is_customer_first_purchase,

  -- product
  p.product_id,
  p.product_name,
  p.product_nk,
  p.category,
  p.sub_category,

  -- geography
  r.market,
  r.region,
  r.country,
  r.state,
  r.city,

  -- measures
  f.quantity,
  f.sales,
  f.profit,
  f.discount,
  f.shipping_cost,
  f.gross_sales,
  f.discount_amount,
  f.is_loss
FROM sales_analytics.fact_sales        AS f
INNER JOIN sales_analytics.dim_date     AS od ON f.order_date_key = od.date_key
INNER JOIN sales_analytics.dim_date     AS sd ON f.ship_date_key  = sd.date_key
INNER JOIN sales_analytics.dim_customer AS c  ON f.customer_key   = c.customer_key
INNER JOIN sales_analytics.dim_product  AS p  ON f.product_key    = p.product_key
INNER JOIN sales_analytics.dim_region   AS r  ON f.region_key     = r.region_key;
