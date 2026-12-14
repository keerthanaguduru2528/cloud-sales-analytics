-- =============================================================================
-- Q06 - Customer lifetime value (historical)
-- BUSINESS QUESTION  Who are our most valuable customers over their whole history?
-- TECHNIQUES         Multi-step CTEs, two-level aggregation (lines -> orders ->
--                    customers), date functions, INNER JOIN to dim_customer.
-- STEP BY STEP
--   1. orders CTE: collapse lines to one row per (customer, order).
--   2. per_customer CTE: revenue, profit, order count, first/last order date.
--   3. Historical CLV = total revenue to date. Also: AOV, tenure in years, and
--      average annual revenue (tenure floored at 1 year to avoid inflating
--      very new customers).
--   4. Join names/segment and return the top 20.
-- EXPECTED OUTPUT    20 rows, highest CLV first, with orders, AOV, tenure and
--                    annual value per customer.
-- OPTIMISATION       mart_customer_metrics precomputes these columns; the dashboard
--                    reads the mart instead of re-running this logic.
-- NOTE               Descriptive CLV (what a customer HAS spent), not a predictive
--                    model of future spend.
-- =============================================================================
WITH orders AS (
  SELECT
    customer_key,
    order_id,
    MIN(order_date) AS order_date,
    SUM(sales)      AS order_revenue,
    SUM(profit)     AS order_profit
  FROM sales_analytics.fact_sales
  GROUP BY customer_key, order_id
),
per_customer AS (
  SELECT
    customer_key,
    COUNT(*)           AS orders,
    SUM(order_revenue) AS lifetime_revenue,
    SUM(order_profit)  AS lifetime_profit,
    MIN(order_date)    AS first_order_date,
    MAX(order_date)    AS last_order_date
  FROM orders
  GROUP BY customer_key
)
SELECT
  c.customer_id,
  c.customer_name,
  c.segment,
  pc.orders,
  pc.lifetime_revenue                                                   AS clv_revenue,
  pc.lifetime_profit                                                    AS clv_profit,
  ROUND(SAFE_DIVIDE(pc.lifetime_revenue, pc.orders), 2)                 AS aov,
  ROUND(DATE_DIFF(pc.last_order_date, pc.first_order_date, DAY) / 365.25, 2) AS tenure_years,
  ROUND(SAFE_DIVIDE(pc.lifetime_revenue,
        GREATEST(DATE_DIFF(pc.last_order_date, pc.first_order_date, DAY) / 365.25, 1)), 2) AS avg_annual_revenue
FROM per_customer AS pc
INNER JOIN sales_analytics.dim_customer AS c USING (customer_key)
ORDER BY clv_revenue DESC
LIMIT 20;
