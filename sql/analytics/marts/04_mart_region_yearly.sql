-- =============================================================================
-- MART 04 - mart_region_yearly  (Regional Analytics page)
-- -----------------------------------------------------------------------------
-- Grain : one row per market + region per order year.
-- YoY   : LAG is only trusted when the previous row really is the previous year
--         (IF(LAG(year) = year - 1, ...)). This guards against gaps without
--         needing a full spine.
-- Share : each region's share of that year's total revenue (window SUM over year).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.mart_region_yearly
OPTIONS (description = 'Market/region x year performance: revenue, margin, YoY, share, rank.')
AS
WITH region_year AS (
  SELECT
    r.market,
    r.region,
    EXTRACT(YEAR FROM f.order_date)  AS year,
    SUM(f.sales)                     AS revenue,
    SUM(f.profit)                    AS profit,
    SUM(f.quantity)                  AS units,
    COUNT(DISTINCT f.order_id)       AS orders,
    COUNT(DISTINCT f.customer_key)   AS customers
  FROM sales_analytics.fact_sales AS f
  INNER JOIN sales_analytics.dim_region AS r USING (region_key)
  GROUP BY r.market, r.region, year
),
with_prev AS (
  SELECT
    ry.*,
    IF(LAG(ry.year) OVER w = ry.year - 1, LAG(ry.revenue) OVER w, NULL) AS prev_year_revenue
  FROM region_year AS ry
  WINDOW w AS (PARTITION BY ry.market, ry.region ORDER BY ry.year)
)
SELECT
  wp.*,
  ROUND(SAFE_DIVIDE(wp.profit, wp.revenue), 4)                                 AS profit_margin,
  ROUND(SAFE_DIVIDE(wp.revenue, wp.orders), 2)                                 AS aov,
  ROUND(SAFE_DIVIDE(wp.revenue - wp.prev_year_revenue, wp.prev_year_revenue), 4) AS yoy_growth,
  ROUND(SAFE_DIVIDE(wp.revenue, SUM(wp.revenue) OVER (PARTITION BY wp.year)), 4) AS share_of_year_revenue,
  RANK() OVER (PARTITION BY wp.year ORDER BY wp.revenue DESC)                  AS revenue_rank_in_year
FROM with_prev AS wp;
