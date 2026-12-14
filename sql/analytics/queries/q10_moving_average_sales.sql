-- =============================================================================
-- Q10 - Moving average of sales (7-day and 30-day)
-- BUSINESS QUESTION  What is the underlying sales trend once daily noise is smoothed out?
-- TECHNIQUES         Date spine via LEFT JOIN from dim_date, COALESCE, AVG() OVER
--                    with ROWS frames, subquery for date bounds.
-- STEP BY STEP
--   1. daily_sales CTE: revenue per order_date (days with no orders are missing).
--   2. Start from dim_date (every calendar day) and LEFT JOIN daily sales;
--      COALESCE(...,0) turns missing days into zero-sales days. Without the spine a
--      "7-row" window would span more than 7 calendar days whenever days are missing.
--   3. AVG over the current + 6 previous rows = 7-day moving average; 29 previous
--      rows = 30-day moving average.
-- EXPECTED OUTPUT    One row per day 2011-01-01..2014-12-31 (1,461 rows): daily
--                    revenue plus two smoothed series (the 30-day one is smoother).
-- OPTIMISATION       The spine is filtered with a scalar subquery to the order date
--                    range, so 2015 calendar days (ship dates only) are excluded.
-- =============================================================================
WITH daily_sales AS (
  SELECT order_date, SUM(sales) AS revenue
  FROM sales_analytics.fact_sales
  GROUP BY order_date
),
calendar AS (
  SELECT full_date
  FROM sales_analytics.dim_date
  WHERE full_date BETWEEN (SELECT MIN(order_date) FROM sales_analytics.fact_sales)
                      AND (SELECT MAX(order_date) FROM sales_analytics.fact_sales)
)
SELECT
  c.full_date                                                    AS sales_date,
  COALESCE(ds.revenue, 0)                                        AS revenue,
  ROUND(AVG(COALESCE(ds.revenue, 0)) OVER (ORDER BY c.full_date
        ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 2)            AS moving_avg_7d,
  ROUND(AVG(COALESCE(ds.revenue, 0)) OVER (ORDER BY c.full_date
        ROWS BETWEEN 29 PRECEDING AND CURRENT ROW), 2)           AS moving_avg_30d
FROM calendar AS c
LEFT JOIN daily_sales AS ds
  ON ds.order_date = c.full_date
ORDER BY sales_date;
