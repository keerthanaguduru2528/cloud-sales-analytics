-- =============================================================================
-- MODEL 00 - Surrogate-key functions (single source of truth)
-- -----------------------------------------------------------------------------
-- Surrogate keys are deterministic hashes of natural keys (FARM_FINGERPRINT ->
-- INT64). Consequences:
--   * The same customer/product/place always gets the same key on every rebuild,
--     so dashboards and saved queries never break after a refresh.
--   * The fact table computes its foreign keys directly from staging columns,
--     with no lookup joins: dimensions and fact could even be built in parallel.
--   * Collisions are astronomically unlikely at this scale (64-bit hash, ~10^4
--     keys); a uniqueness test in tests/star_schema_tests.sql guards it anyway.
-- Persistent UDFs (CREATE FUNCTION is DDL -> allowed in the sandbox).
-- =============================================================================

CREATE OR REPLACE FUNCTION sales_analytics.date_key(d DATE)
RETURNS INT64
AS (CAST(FORMAT_DATE('%Y%m%d', d) AS INT64))
OPTIONS (description = 'YYYYMMDD integer key for dim_date, e.g. 2014-06-18 -> 20140618');

CREATE OR REPLACE FUNCTION sales_analytics.customer_key(customer_id STRING)
RETURNS INT64
AS (FARM_FINGERPRINT(CONCAT('customer|', customer_id)))
OPTIONS (description = 'Surrogate key for dim_customer (natural key: customer_id)');

CREATE OR REPLACE FUNCTION sales_analytics.product_key(product_nk STRING)
RETURNS INT64
AS (FARM_FINGERPRINT(CONCAT('product|', product_nk)))
OPTIONS (description = 'Surrogate key for dim_product (natural key: product_id|product_name, ADR-002)');

CREATE OR REPLACE FUNCTION sales_analytics.region_key(
  market STRING, region STRING, country STRING, state STRING, city STRING)
RETURNS INT64
AS (FARM_FINGERPRINT(CONCAT('region|',
      ARRAY_TO_STRING([market, region, country, state, city], '|', '<null>'))))
OPTIONS (description = 'Surrogate key for dim_region (natural key: full geography path)');
