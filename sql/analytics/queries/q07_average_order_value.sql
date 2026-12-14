-- =============================================================================
-- Q07 - Average order value (AOV)
-- BUSINESS QUESTION  How much does a typical order bring in, by year and segment?
-- TECHNIQUES         JOINs to two dimensions, COUNT(DISTINCT), ratio of sums.
-- STEP BY STEP
--   1. Join customer (segment) and date (year).
--   2. AOV = SUM(sales) / COUNT(DISTINCT order_id). An order has several lines, so
--      AVG(sales) would give the average LINE value - a different (smaller) number.
--      Both are returned side by side to make the difference visible.
-- EXPECTED OUTPUT    12 rows (4 years x 3 segments). aov >= avg_line_value on every
--                    row (equal only if every order had a single line).
-- OPTIMISATION       COUNT(DISTINCT) is exact in BigQuery; at very large scale
--                    APPROX_COUNT_DISTINCT trades ~1% error for much less memory.
-- =============================================================================
SELECT
  d.year,
  c.segment,
  COUNT(DISTINCT f.order_id)                                AS orders,
  SUM(f.sales)                                              AS revenue,
  ROUND(SAFE_DIVIDE(SUM(f.sales), COUNT(DISTINCT f.order_id)), 2) AS aov,
  ROUND(AVG(f.sales), 2)                                    AS avg_line_value  -- NOT AOV
FROM sales_analytics.fact_sales AS f
INNER JOIN sales_analytics.dim_date     AS d ON f.order_date_key = d.date_key
INNER JOIN sales_analytics.dim_customer AS c ON f.customer_key   = c.customer_key
GROUP BY d.year, c.segment
ORDER BY d.year, c.segment;
