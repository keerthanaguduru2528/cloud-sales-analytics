-- =============================================================================
-- Q12 - Repeat customer analysis
-- BUSINESS QUESTION  What share of customers come back, how fast, and are they worth more?
-- TECHNIQUES         CTEs, ROW_NUMBER() to sequence orders, LEAD() for time to next
--                    order, conditional aggregation (COUNTIF / AVG(IF ...)).
-- STEP BY STEP
--   1. orders CTE: one row per customer order, numbered 1..n by date (ROW_NUMBER).
--   2. LEAD(order_date) gives each order's NEXT order date -> days to the 2nd order
--      when order_seq = 1.
--   3. per_customer: order count, revenue, days from first to second order.
--   4. Summarise by segment: repeat rate, revenue per repeat vs one-time customer,
--      median days to second order (APPROX_QUANTILES).
-- EXPECTED OUTPUT    3 rows (Consumer, Corporate, Home Office) with customer counts,
--                    repeat rate, revenue per customer type, and days to 2nd order.
-- OPTIMISATION       Window functions partitioned by customer_key run in parallel
--                    per customer.
-- =============================================================================
WITH orders AS (
  SELECT
    customer_key,
    order_id,
    MIN(order_date) AS order_date,
    SUM(sales)      AS order_revenue
  FROM sales_analytics.fact_sales
  GROUP BY customer_key, order_id
),
sequenced AS (
  SELECT
    o.*,
    ROW_NUMBER() OVER (PARTITION BY o.customer_key ORDER BY o.order_date, o.order_id) AS order_seq,
    LEAD(o.order_date) OVER (PARTITION BY o.customer_key ORDER BY o.order_date, o.order_id) AS next_order_date
  FROM orders AS o
),
per_customer AS (
  SELECT
    customer_key,
    COUNT(*)                                                         AS orders,
    SUM(order_revenue)                                               AS revenue,
    MAX(IF(order_seq = 1, DATE_DIFF(next_order_date, order_date, DAY), NULL)) AS days_to_second_order
  FROM sequenced
  GROUP BY customer_key
)
SELECT
  c.segment,
  COUNT(*)                                                    AS customers,
  COUNTIF(pc.orders > 1)                                      AS repeat_customers,
  ROUND(SAFE_DIVIDE(COUNTIF(pc.orders > 1), COUNT(*)), 4)     AS repeat_rate,
  ROUND(AVG(IF(pc.orders > 1,  pc.revenue, NULL)), 2)         AS avg_revenue_repeat_customer,
  ROUND(AVG(IF(pc.orders = 1,  pc.revenue, NULL)), 2)         AS avg_revenue_one_time_customer,
  APPROX_QUANTILES(pc.days_to_second_order, 100)[OFFSET(50)]  AS median_days_to_second_order
FROM per_customer AS pc
INNER JOIN sales_analytics.dim_customer AS c USING (customer_key)
GROUP BY c.segment
ORDER BY customers DESC;
