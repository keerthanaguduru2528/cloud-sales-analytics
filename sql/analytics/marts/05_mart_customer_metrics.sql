-- =============================================================================
-- MART 05 - mart_customer_metrics  (Customer Analytics page)
-- -----------------------------------------------------------------------------
-- Grain : one row per customer.
-- Analysis date: the LAST ORDER DATE in the data, not today. The data ends in
--   2014; measuring recency against 2026 would make every customer look lost.
-- CLV   : historical CLV = total revenue (and profit) to date. avg_annual_revenue
--   normalises by customer tenure (minimum one year, so a first-month customer is
--   not extrapolated x12). This is descriptive, not a predictive CLV model.
-- RFM   : each customer scored 1-5 on Recency, Frequency, Monetary using NTILE(5)
--   (5 = best), then mapped to named segments with CASE.
-- =============================================================================

DECLARE analysis_date DATE DEFAULT (SELECT MAX(order_date) FROM sales_analytics.fact_sales);

CREATE OR REPLACE TABLE sales_analytics.mart_customer_metrics
CLUSTER BY rfm_segment, segment
OPTIONS (description = 'Customer metrics: orders, revenue, AOV, historical CLV, repeat flag, RFM segment.')
AS
WITH customer_orders AS (            -- one row per customer order
  SELECT
    customer_key,
    order_id,
    MIN(order_date) AS order_date,
    SUM(sales)      AS order_revenue,
    SUM(profit)     AS order_profit
  FROM sales_analytics.fact_sales
  GROUP BY customer_key, order_id
),
sequenced AS (
  SELECT
    co.*,
    LAG(co.order_date) OVER (PARTITION BY co.customer_key ORDER BY co.order_date, co.order_id) AS prev_order_date
  FROM customer_orders AS co
),
per_customer AS (
  SELECT
    customer_key,
    COUNT(*)                                        AS orders,
    SUM(order_revenue)                              AS revenue,
    SUM(order_profit)                               AS profit,
    MIN(order_date)                                 AS first_order_date,
    MAX(order_date)                                 AS last_order_date,
    ROUND(AVG(DATE_DIFF(order_date, prev_order_date, DAY)), 1) AS avg_days_between_orders
  FROM sequenced
  GROUP BY customer_key
),
scored AS (
  SELECT
    pc.*,
    DATE_DIFF(analysis_date, pc.last_order_date, DAY) AS recency_days,
    NTILE(5) OVER (ORDER BY pc.last_order_date)       AS r_score,   -- more recent = higher
    NTILE(5) OVER (ORDER BY pc.orders)                AS f_score,
    NTILE(5) OVER (ORDER BY pc.revenue)               AS m_score
  FROM per_customer AS pc
)
SELECT
  c.customer_key,
  c.customer_id,
  c.customer_name,
  c.segment,
  s.orders,
  s.revenue,
  s.profit,
  ROUND(SAFE_DIVIDE(s.revenue, s.orders), 2)                       AS aov,
  ROUND(SAFE_DIVIDE(s.profit, s.revenue), 4)                       AS profit_margin,
  s.first_order_date,
  s.last_order_date,
  DATE_DIFF(s.last_order_date, s.first_order_date, DAY)            AS tenure_days,
  s.avg_days_between_orders,
  s.recency_days,
  s.orders > 1                                                     AS is_repeat_customer,
  s.revenue                                                        AS historical_clv_revenue,
  s.profit                                                         AS historical_clv_profit,
  ROUND(SAFE_DIVIDE(s.revenue,
        GREATEST(DATE_DIFF(analysis_date, s.first_order_date, DAY), 365) / 365.25), 2) AS avg_annual_revenue,
  s.r_score, s.f_score, s.m_score,
  CONCAT(CAST(s.r_score AS STRING), CAST(s.f_score AS STRING), CAST(s.m_score AS STRING)) AS rfm_code,
  CASE
    WHEN s.r_score >= 4 AND s.f_score >= 4 AND s.m_score >= 4 THEN 'Champions'
    WHEN s.r_score >= 3 AND s.f_score >= 4                    THEN 'Loyal'
    WHEN s.r_score >= 4 AND s.f_score <= 2                    THEN 'New / Promising'
    WHEN s.r_score <= 2 AND s.f_score >= 4                    THEN 'At Risk'
    WHEN s.r_score <= 2 AND s.f_score <= 2                    THEN 'Hibernating'
    ELSE 'Needs Attention'
  END                                                              AS rfm_segment,
  analysis_date
FROM scored AS s
INNER JOIN sales_analytics.dim_customer AS c USING (customer_key);
