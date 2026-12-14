-- =============================================================================
-- MODEL 02 - dim_customer
-- -----------------------------------------------------------------------------
-- Grain       : one row per customer_id (profiling: each ID has exactly one name).
-- History     : SCD Type 1 - attributes reflect the customer's most recent order.
--               segment_changed flags customers whose segment varied over time,
--               so the simplification is visible rather than hidden.
-- Not here    : lifetime value / order counts. Those are measures and live in
--               the analytics marts (Phase 5), computed from fact_sales.
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.dim_customer
OPTIONS (description = 'Customer dimension (SCD1). PK: customer_key. NK: customer_id.')
AS
WITH per_customer AS (
  SELECT
    customer_id,
    ARRAY_AGG(STRUCT(customer_name, segment)
              ORDER BY order_date DESC, row_id DESC LIMIT 1)[OFFSET(0)] AS latest,
    COUNT(DISTINCT segment)  AS segment_versions,
    MIN(order_date)          AS first_order_date,
    MAX(order_date)          AS last_order_date
  FROM sales_staging.stg_sales
  GROUP BY customer_id
)
SELECT
  sales_analytics.customer_key(customer_id) AS customer_key,
  customer_id,
  latest.customer_name                      AS customer_name,
  latest.segment                            AS segment,
  first_order_date,
  last_order_date,
  segment_versions > 1                      AS segment_changed
FROM per_customer;
