-- =============================================================================
-- MODEL 03 - dim_product
-- -----------------------------------------------------------------------------
-- Grain : one row per product_nk = product_id|product_name (ADR-002). The source
--         reuses some product_ids for different products, so product_id alone
--         would merge unrelated products' revenue.
-- shared_product_id = TRUE marks products whose source ID is reused, keeping the
-- data issue visible to analysts instead of silently fixed.
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.dim_product
OPTIONS (description = 'Product dimension (SCD1). PK: product_key. NK: product_id|product_name.')
AS
WITH per_product AS (
  SELECT
    product_nk,
    ANY_VALUE(product_id)   AS product_id,
    ANY_VALUE(product_name) AS product_name,
    ARRAY_AGG(STRUCT(category, sub_category)
              ORDER BY order_date DESC, row_id DESC LIMIT 1)[OFFSET(0)] AS latest
  FROM sales_staging.stg_sales
  GROUP BY product_nk
)
SELECT
  sales_analytics.product_key(product_nk)              AS product_key,
  product_nk,
  product_id,
  product_name,
  latest.category                                      AS category,
  latest.sub_category                                  AS sub_category,
  COUNT(*) OVER (PARTITION BY product_id) > 1          AS shared_product_id
FROM per_product;
