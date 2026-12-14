-- =============================================================================
-- Q13 - Regional sales performance (year over year, ranked, classified)
-- BUSINESS QUESTION  Which regions are growing, which are shrinking, and which are
--                    unprofitable in the latest year?
-- TECHNIQUES         CTEs, LAG() with a gap guard, RANK(), CASE performance tiers,
--                    scalar subquery for the latest year.
-- STEP BY STEP
--   1. CTE: revenue, profit, orders per market/region/year.
--   2. Previous-year revenue with LAG, trusted only if that row is year - 1.
--   3. Keep the latest year only (scalar subquery), rank regions by revenue.
--   4. CASE assigns a tier from growth and margin.
-- EXPECTED OUTPUT    One row per market + region for the latest year (2014), with YoY
--                    growth, margin, rank and a performance tier.
-- OPTIMISATION       mart_region_yearly already stores these columns for the
--                    dashboard; this query shows the logic end to end.
-- =============================================================================
WITH region_year AS (
  SELECT
    r.market,
    r.region,
    EXTRACT(YEAR FROM f.order_date) AS year,
    SUM(f.sales)                    AS revenue,
    SUM(f.profit)                   AS profit,
    COUNT(DISTINCT f.order_id)      AS orders
  FROM sales_analytics.fact_sales AS f
  INNER JOIN sales_analytics.dim_region AS r USING (region_key)
  GROUP BY r.market, r.region, year
),
with_growth AS (
  SELECT
    ry.*,
    IF(LAG(ry.year) OVER w = ry.year - 1, LAG(ry.revenue) OVER w, NULL) AS prev_year_revenue
  FROM region_year AS ry
  WINDOW w AS (PARTITION BY ry.market, ry.region ORDER BY ry.year)
)
SELECT
  market,
  region,
  year,
  revenue,
  prev_year_revenue,
  ROUND(SAFE_DIVIDE(revenue - prev_year_revenue, prev_year_revenue), 4) AS yoy_growth,
  ROUND(SAFE_DIVIDE(profit, revenue), 4)                                AS profit_margin,
  RANK() OVER (ORDER BY revenue DESC)                                   AS revenue_rank,
  CASE
    WHEN profit < 0                                                     THEN 'Loss-making'
    WHEN SAFE_DIVIDE(revenue - prev_year_revenue, prev_year_revenue) >= 0.20 THEN 'High growth'
    WHEN SAFE_DIVIDE(revenue - prev_year_revenue, prev_year_revenue) >= 0    THEN 'Growing'
    ELSE 'Declining'
  END                                                                   AS performance_tier
FROM with_growth
WHERE year = (SELECT MAX(year) FROM region_year)
ORDER BY revenue DESC;
