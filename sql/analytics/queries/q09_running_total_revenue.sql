-- =============================================================================
-- Q09 - Running total of revenue (cumulative and year-to-date)
-- BUSINESS QUESTION  How is revenue accumulating over time, overall and within each year?
-- TECHNIQUES         CTE, SUM() OVER with explicit window frames, PARTITION BY.
-- STEP BY STEP
--   1. CTE: revenue per month.
--   2. Cumulative total: SUM over all months up to the current one
--      (ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW).
--   3. YTD: the same frame, but PARTITION BY year so it resets every January.
--   The explicit ROWS frame matters: the default RANGE frame would treat rows with
--   equal ORDER BY values as one block.
-- EXPECTED OUTPUT    48 rows; running_total ends at total revenue; ytd_revenue in
--                    each December equals that year's revenue.
-- OPTIMISATION       Window over 48 rows; negligible cost after the aggregation.
-- =============================================================================
WITH monthly AS (
  SELECT
    DIV(order_month, 100) AS year,
    order_month,
    SUM(sales)            AS revenue
  FROM sales_analytics.fact_sales
  GROUP BY year, order_month
)
SELECT
  year,
  order_month,
  revenue,
  SUM(revenue) OVER (ORDER BY order_month
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)                     AS running_total_revenue,
  SUM(revenue) OVER (PARTITION BY year ORDER BY order_month
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)                     AS ytd_revenue
FROM monthly
ORDER BY order_month;
