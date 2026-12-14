-- =============================================================================
-- Q04 - Monthly sales growth (month over month)
-- BUSINESS QUESTION  Is revenue growing or shrinking from one month to the next?
-- TECHNIQUES         CTE, LAG() window function, SAFE_DIVIDE, CASE.
-- STEP BY STEP
--   1. CTE monthly: revenue per order_month.
--   2. LAG(revenue) OVER (ORDER BY order_month) fetches the previous month's revenue
--      onto the current row - no self-join needed.
--   3. Growth = (current - previous) / previous. SAFE_DIVIDE returns NULL instead of
--      a division-by-zero error (first month has no previous month).
--   4. CASE labels each month Growth / Decline / Flat for quick scanning.
-- EXPECTED OUTPUT    48 rows; the first month has NULL growth. Seasonal patterns
--                    (which months rise or fall) become visible here; Phase 8 charts them.
-- OPTIMISATION       One scan of two columns; the window runs on 48 aggregated rows,
--                    not on 51k lines.
-- =============================================================================
WITH monthly AS (
  SELECT
    order_month,
    SUM(sales) AS revenue
  FROM sales_analytics.fact_sales
  GROUP BY order_month
)
SELECT
  order_month,
  revenue,
  LAG(revenue) OVER (ORDER BY order_month)                                   AS prev_month_revenue,
  ROUND(SAFE_DIVIDE(revenue - LAG(revenue) OVER (ORDER BY order_month),
                    LAG(revenue) OVER (ORDER BY order_month)), 4)            AS mom_growth,
  CASE
    WHEN LAG(revenue) OVER (ORDER BY order_month) IS NULL       THEN 'n/a'
    WHEN revenue > LAG(revenue) OVER (ORDER BY order_month)     THEN 'Growth'
    WHEN revenue < LAG(revenue) OVER (ORDER BY order_month)     THEN 'Decline'
    ELSE 'Flat'
  END                                                                        AS trend
FROM monthly
ORDER BY order_month;
