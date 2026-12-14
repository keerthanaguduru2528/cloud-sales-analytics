-- =============================================================================
-- STAGING 02 - Public staging contract: clean rows and quarantined rows
-- -----------------------------------------------------------------------------
-- Views, not tables: they cost no storage (sandbox: 10 GiB lifetime limit) and
-- can never drift out of sync with stg_sales_validated.
--   stg_sales           -> only rows that passed every rule (input to Phase 5 model)
--   stg_sales_rejected  -> quarantined rows, with reasons and original raw values
-- Invariant (tested): COUNT(stg_sales) + COUNT(stg_sales_rejected) = raw snapshot rows
-- =============================================================================

CREATE OR REPLACE VIEW sales_staging.stg_sales
OPTIONS (description = 'Clean, typed sales lines that passed every data-quality rule.')
AS
SELECT
  row_id, order_id, order_date, ship_date, ship_mode, order_priority,
  customer_id, customer_name, segment,
  city, state, country, market, region,
  product_id, product_name, product_nk, category, sub_category,
  sales, quantity, discount, profit, shipping_cost,
  line_hash, _ingest_date, _source_file, _loaded_at
FROM sales_staging.stg_sales_validated
WHERE is_valid;

CREATE OR REPLACE VIEW sales_staging.stg_sales_rejected
OPTIONS (description = 'Quarantined source lines: failed one or more DQ rules. Never deleted.')
AS
SELECT
  row_id,
  order_id,
  dq_reasons,
  ARRAY_TO_STRING(dq_reasons, ', ') AS dq_reasons_text,
  sales,
  quantity,
  order_date,
  raw_record,
  _ingest_date,
  _source_file,
  _loaded_at
FROM sales_staging.stg_sales_validated
WHERE NOT is_valid;
