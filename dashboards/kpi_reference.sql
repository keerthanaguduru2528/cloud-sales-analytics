-- =============================================================================
-- KPI REFERENCE - the numbers the dashboard must show (dashboard consistency test)
-- -----------------------------------------------------------------------------
-- Run:  bq query --use_legacy_sql=false --format=pretty < dashboards/kpi_reference.sql
--   (PowerShell: Get-Content dashboards\kpi_reference.sql -Raw | bq query --use_legacy_sql=false)
-- With the dashboard's date range set to the FULL period (2011-01-01 .. 2014-12-31)
-- and no other filters, each scorecard must match the corresponding value below.
-- Definitions match docs/analytics.md and the Looker Studio calculated fields.
-- =============================================================================
WITH by_year AS (
  SELECT
    CAST(order_year AS STRING)                          AS period,
    order_year                                          AS sort_key,
    SUM(sales)                                          AS revenue,
    SUM(profit)                                         AS profit,
    COUNT(DISTINCT order_id)                            AS orders
  FROM sales_analytics.mart_sales_enriched
  GROUP BY order_year
),
by_year_growth AS (
  SELECT
    *,
    ROUND(SAFE_DIVIDE(revenue - LAG(revenue) OVER (ORDER BY sort_key),
                      LAG(revenue) OVER (ORDER BY sort_key)) * 100, 2) AS yoy_revenue_growth_pct
  FROM by_year
),
all_years AS (
  SELECT
    'ALL (2011-2014)'                                   AS period,
    0                                                   AS sort_key,
    SUM(sales)                                          AS revenue,
    SUM(profit)                                         AS profit,
    COUNT(DISTINCT order_id)                            AS orders,
    CAST(NULL AS FLOAT64)                               AS yoy_revenue_growth_pct
  FROM sales_analytics.mart_sales_enriched
)
SELECT
  period,
  ROUND(revenue, 2)                                AS total_revenue,
  orders                                           AS total_orders,
  ROUND(SAFE_DIVIDE(revenue, orders), 2)           AS average_order_value,
  ROUND(profit, 2)                                 AS total_profit,
  ROUND(SAFE_DIVIDE(profit, revenue) * 100, 2)     AS profit_margin_pct,
  yoy_revenue_growth_pct
FROM (SELECT * FROM all_years UNION ALL SELECT * FROM by_year_growth)
ORDER BY sort_key;
