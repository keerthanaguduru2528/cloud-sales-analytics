-- =============================================================================
-- MART 06 - mart_customer_monthly  (new vs returning customers)
-- -----------------------------------------------------------------------------
-- Grain : one row per order month.
-- New       = customer's first-ever order is in this month.
-- Returning = customer ordered this month AND had ordered in an earlier month.
-- Each customer is "New" in exactly one month (tested in analytics_tests.sql).
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.mart_customer_monthly
OPTIONS (description = 'Monthly new vs returning customers and their revenue.')
AS
WITH first_purchase AS (
  SELECT
    customer_key,
    EXTRACT(YEAR FROM MIN(order_date)) * 100 + EXTRACT(MONTH FROM MIN(order_date)) AS first_order_month
  FROM sales_analytics.fact_sales
  GROUP BY customer_key
),
customer_month AS (
  SELECT
    f.order_month,
    f.customer_key,
    SUM(f.sales)               AS revenue,
    COUNT(DISTINCT f.order_id) AS orders
  FROM sales_analytics.fact_sales AS f
  GROUP BY f.order_month, f.customer_key
),
typed AS (
  SELECT
    cm.*,
    CASE WHEN cm.order_month = fp.first_order_month THEN 'New' ELSE 'Returning' END AS customer_type
  FROM customer_month AS cm
  INNER JOIN first_purchase AS fp USING (customer_key)
)
SELECT
  order_month,
  DATE(DIV(order_month, 100), MOD(order_month, 100), 1)              AS month_start_date,
  COUNT(*)                                                           AS active_customers,
  COUNTIF(customer_type = 'New')                                     AS new_customers,
  COUNTIF(customer_type = 'Returning')                               AS returning_customers,
  SUM(IF(customer_type = 'New', revenue, 0))                         AS new_customer_revenue,
  SUM(IF(customer_type = 'Returning', revenue, 0))                   AS returning_customer_revenue,
  ROUND(SAFE_DIVIDE(COUNTIF(customer_type = 'Returning'), COUNT(*)), 4) AS returning_customer_share,
  SUM(COUNTIF(customer_type = 'New')) OVER (ORDER BY order_month)    AS cumulative_customers
FROM typed
GROUP BY order_month;
