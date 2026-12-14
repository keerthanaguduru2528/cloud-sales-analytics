-- =============================================================================
-- MART 03 - mart_product_yearly  (Product Analytics page)
-- -----------------------------------------------------------------------------
-- Grain : one row per product (product_nk, ADR-002) per order year.
-- Spine : every product x every year (CROSS JOIN). A product with no sales in a
--         year gets revenue 0 instead of a missing row, so "stopped selling" shows
--         up as a decline instead of disappearing from the analysis.
-- Ranks : RANK() leaves gaps after ties (1,1,3); DENSE_RANK() does not (1,1,2).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.mart_product_yearly
CLUSTER BY year, category, sub_category
OPTIONS (description = 'Product x year performance with YoY change and rankings.')
AS
WITH years AS (
  SELECT DISTINCT EXTRACT(YEAR FROM order_date) AS year
  FROM sales_analytics.fact_sales
),
product_year_sales AS (
  SELECT
    product_key,
    EXTRACT(YEAR FROM order_date) AS year,
    SUM(sales)                    AS revenue,
    SUM(profit)                   AS profit,
    SUM(quantity)                 AS units,
    COUNT(DISTINCT order_id)      AS orders
  FROM sales_analytics.fact_sales
  GROUP BY product_key, year
),
filled AS (
  SELECT
    p.product_key, p.product_nk, p.product_id, p.product_name,
    p.category, p.sub_category, p.shared_product_id,
    y.year,
    COALESCE(s.revenue, 0) AS revenue,
    COALESCE(s.profit, 0)  AS profit,
    COALESCE(s.units, 0)   AS units,
    COALESCE(s.orders, 0)  AS orders
  FROM sales_analytics.dim_product AS p
  CROSS JOIN years AS y
  LEFT JOIN product_year_sales AS s
    ON s.product_key = p.product_key AND s.year = y.year
)
SELECT
  f.*,
  ROUND(SAFE_DIVIDE(f.profit, f.revenue), 4)                                    AS profit_margin,
  LAG(f.revenue) OVER w                                                         AS prev_year_revenue,
  f.revenue - LAG(f.revenue) OVER w                                             AS yoy_change,
  ROUND(SAFE_DIVIDE(f.revenue - LAG(f.revenue) OVER w, LAG(f.revenue) OVER w), 4) AS yoy_growth,
  RANK()       OVER (PARTITION BY f.year ORDER BY f.revenue DESC)               AS revenue_rank_in_year,
  DENSE_RANK() OVER (PARTITION BY f.year, f.category ORDER BY f.revenue DESC)   AS revenue_dense_rank_in_category,
  SUM(f.revenue) OVER (PARTITION BY f.product_key)                              AS lifetime_revenue
FROM filled AS f
WINDOW w AS (PARTITION BY f.product_key ORDER BY f.year);
