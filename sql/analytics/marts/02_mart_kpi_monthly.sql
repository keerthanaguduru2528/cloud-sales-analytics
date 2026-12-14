-- =============================================================================
-- MART 02 - mart_kpi_monthly  (Executive Overview page)
-- -----------------------------------------------------------------------------
-- Grain : one row per calendar month in the order date range (company total).
-- Month spine: months come from dim_date and sales are LEFT JOINed onto them, so a
--   month with zero sales still exists. Without the spine, LAG(revenue, 12) would
--   silently compare against the wrong month whenever a month is missing.
-- KPIs  : AOV and margin are ratios of SUMS (never averages of line ratios).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.mart_kpi_monthly
OPTIONS (description = 'Monthly company KPIs with MoM, YoY, running total, YTD and 3-month moving average.')
AS
WITH month_spine AS (
  SELECT DISTINCT month_start_date, year, month, month_name, year_month, year_month_key
  FROM sales_analytics.dim_date
  WHERE full_date BETWEEN (SELECT MIN(order_date) FROM sales_analytics.fact_sales)
                      AND (SELECT MAX(order_date) FROM sales_analytics.fact_sales)
),
monthly_sales AS (
  SELECT
    order_month                    AS year_month_key,
    SUM(sales)                     AS revenue,
    SUM(profit)                    AS profit,
    SUM(quantity)                  AS units,
    SUM(gross_sales)               AS gross_sales,
    SUM(discount_amount)           AS discount_amount,
    COUNT(DISTINCT order_id)       AS orders,
    COUNT(DISTINCT customer_key)   AS active_customers
  FROM sales_analytics.fact_sales
  GROUP BY order_month
),
filled AS (
  SELECT
    s.month_start_date, s.year, s.month, s.month_name, s.year_month, s.year_month_key,
    COALESCE(m.revenue, 0)          AS revenue,
    COALESCE(m.profit, 0)           AS profit,
    COALESCE(m.units, 0)            AS units,
    COALESCE(m.gross_sales, 0)      AS gross_sales,
    COALESCE(m.discount_amount, 0)  AS discount_amount,
    COALESCE(m.orders, 0)           AS orders,
    COALESCE(m.active_customers, 0) AS active_customers
  FROM month_spine AS s
  LEFT JOIN monthly_sales AS m USING (year_month_key)
)
SELECT
  f.*,
  ROUND(SAFE_DIVIDE(f.revenue, f.orders), 2)                               AS aov,
  ROUND(SAFE_DIVIDE(f.profit, f.revenue), 4)                               AS profit_margin,
  LAG(f.revenue) OVER w                                                    AS prev_month_revenue,
  ROUND(SAFE_DIVIDE(f.revenue - LAG(f.revenue) OVER w, LAG(f.revenue) OVER w), 4)        AS mom_growth,
  LAG(f.revenue, 12) OVER w                                                AS same_month_last_year_revenue,
  ROUND(SAFE_DIVIDE(f.revenue - LAG(f.revenue, 12) OVER w, LAG(f.revenue, 12) OVER w), 4) AS yoy_growth,
  SUM(f.revenue) OVER (ORDER BY f.month_start_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)   AS running_total_revenue,
  SUM(f.revenue) OVER (PARTITION BY f.year ORDER BY f.month_start_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)   AS ytd_revenue,
  ROUND(AVG(f.revenue) OVER (ORDER BY f.month_start_date
                       ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)      AS moving_avg_3m_revenue
FROM filled AS f
WINDOW w AS (ORDER BY f.month_start_date);
