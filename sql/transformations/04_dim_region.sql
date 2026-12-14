-- =============================================================================
-- MODEL 04 - dim_region (delivery geography)
-- -----------------------------------------------------------------------------
-- Grain     : one row per distinct market > region > country > state > city path.
--             City names repeat across states/countries, so the key is the full path.
-- Hierarchy : market (7) > region (13) > country > state > city - supports drill-down
--             in the dashboard.
-- =============================================================================

CREATE OR REPLACE TABLE sales_analytics.dim_region
OPTIONS (description = 'Geography dimension. PK: region_key. NK: market|region|country|state|city.')
AS
SELECT
  sales_analytics.region_key(market, region, country, state, city) AS region_key,
  market,
  region,
  country,
  state,
  city
FROM (
  SELECT DISTINCT market, region, country, state, city
  FROM sales_staging.stg_sales
);
