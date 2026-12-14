-- =============================================================================
-- Q05 - Year-over-year revenue comparison
-- BUSINESS QUESTION  Is each month better or worse than the same month last year?
-- TECHNIQUES         CTE, self LEFT JOIN on (month, year - 1), date functions.
-- STEP BY STEP
--   1. CTE monthly: revenue per (year, month).
--   2. LEFT JOIN the CTE to itself where cur.month = prev.month AND
--      prev.year = cur.year - 1. LEFT keeps 2011 rows, which have no prior year.
--   3. Compute absolute and % change.
--   (Alternative: LAG(revenue, 12). The self-join is shown here because it stays
--    correct even if some month had no sales.)
-- EXPECTED OUTPUT    48 rows; 2011 rows have NULL prior-year values; 2012-2014 show
--                    YoY change for each month.
-- OPTIMISATION       The self-join is on a 48-row CTE, not on the fact table.
-- =============================================================================
WITH monthly AS (
  SELECT
    EXTRACT(YEAR FROM order_date)  AS year,
    EXTRACT(MONTH FROM order_date) AS month,
    SUM(sales)                     AS revenue
  FROM sales_analytics.fact_sales
  GROUP BY year, month
)
SELECT
  cur.year,
  cur.month,
  cur.revenue                                                  AS revenue,
  prev.revenue                                                 AS revenue_last_year,
  cur.revenue - prev.revenue                                   AS yoy_change,
  ROUND(SAFE_DIVIDE(cur.revenue - prev.revenue, prev.revenue), 4) AS yoy_growth
FROM monthly AS cur
LEFT JOIN monthly AS prev
  ON prev.month = cur.month
 AND prev.year  = cur.year - 1
ORDER BY cur.year, cur.month;
