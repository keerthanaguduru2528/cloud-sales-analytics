-- =============================================================================
-- Q01 - Total revenue by month
-- BUSINESS QUESTION  How much did we sell each month, and how profitable was it?
-- TECHNIQUES         INNER JOIN fact -> dim_date, GROUP BY, aggregate functions,
--                    ratio-of-sums KPI, partition-pruning filter.
-- STEP BY STEP
--   1. Filter fact_sales on order_month (the PARTITION column) -> BigQuery reads only
--      the partitions in range.
--   2. Join dim_date to get readable labels (year_month, month_name).
--   3. Aggregate per month: revenue, profit, distinct orders.
--   4. Margin = SUM(profit) / SUM(sales); never AVG of per-line margins.
-- EXPECTED OUTPUT    48 rows (Jan 2011 - Dec 2014), one per month, ordered by month.
-- OPTIMISATION       Only 4 columns of the fact are read (columnar storage). Narrowing
--                    the order_month range (e.g. one year) prunes partitions; check
--                    "bytes processed" before/after in run_queries.py output.
-- =============================================================================
SELECT
  d.year_month,
  d.month_name,
  d.year,
  SUM(f.sales)                                AS revenue,
  SUM(f.profit)                               AS profit,
  COUNT(DISTINCT f.order_id)                  AS orders,
  ROUND(SAFE_DIVIDE(SUM(f.profit), SUM(f.sales)), 4) AS profit_margin
FROM sales_analytics.fact_sales AS f
INNER JOIN sales_analytics.dim_date AS d
  ON f.order_date_key = d.date_key
WHERE f.order_month BETWEEN 201101 AND 201412
GROUP BY d.year_month, d.month_name, d.year
ORDER BY d.year_month;
