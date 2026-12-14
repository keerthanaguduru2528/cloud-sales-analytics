-- =============================================================================
-- DATA QUALITY 01 - Rule catalogue
-- -----------------------------------------------------------------------------
-- Single source of truth for every check: what it tests, how serious it is, and
-- what happens on failure. Rules are data, not code: adding a rule = adding a row.
--
-- check_level : ROW   -> evaluated per line; failing lines are QUARANTINED
--               TABLE -> evaluated once per run on the whole dataset
-- severity    : BLOCKING -> a FAIL stops the pipeline before analytics tables refresh
--               WARNING  -> a FAIL is reported/alerted; the pipeline continues
-- max_fail_pct: tolerated share of failing rows before a ROW rule is marked FAIL.
--               A few bad lines are normal (they go to quarantine); a spike means
--               something upstream broke.
-- =============================================================================

CREATE OR REPLACE TABLE sales_dq.dq_rules
OPTIONS (description = 'Catalogue of data-quality rules applied by the pipeline.')
AS
SELECT *
FROM UNNEST([
  STRUCT<rule_id STRING, check_level STRING, column_name STRING, description STRING,
         severity STRING, action STRING, max_fail_pct FLOAT64>

  -- ---------- Row-level rules (reason codes used in stg_sales_validated) ----------
  ('INVALID_ROW_ID',        'ROW', 'row_id',      'row_id is not a valid integer',                 'WARNING',  'QUARANTINE', 1.0),
  ('MISSING_ORDER_ID',      'ROW', 'order_id',    'order_id is missing',                           'WARNING',  'QUARANTINE', 1.0),
  ('MISSING_CUSTOMER_ID',   'ROW', 'customer_id', 'customer_id is missing',                        'WARNING',  'QUARANTINE', 1.0),
  ('MISSING_PRODUCT_ID',    'ROW', 'product_id',  'product_id is missing',                         'WARNING',  'QUARANTINE', 1.0),
  ('INVALID_ORDER_DATE',    'ROW', 'order_date',  'order_date missing or unparseable',             'WARNING',  'QUARANTINE', 1.0),
  ('INVALID_SHIP_DATE',     'ROW', 'ship_date',   'ship_date missing or unparseable',              'WARNING',  'QUARANTINE', 1.0),
  ('SHIP_BEFORE_ORDER',     'ROW', 'ship_date',   'ship_date is earlier than order_date',          'WARNING',  'QUARANTINE', 1.0),
  ('FUTURE_ORDER_DATE',     'ROW', 'order_date',  'order_date is in the future',                   'WARNING',  'QUARANTINE', 1.0),
  ('NON_POSITIVE_QUANTITY', 'ROW', 'quantity',    'quantity missing, non-numeric or <= 0',         'WARNING',  'QUARANTINE', 1.0),
  ('INVALID_SALES',         'ROW', 'sales',       'sales missing or non-numeric',                  'WARNING',  'QUARANTINE', 1.0),
  ('NON_POSITIVE_SALES',    'ROW', 'sales',       'sales <= 0',                                    'WARNING',  'QUARANTINE', 1.0),
  ('INVALID_DISCOUNT',      'ROW', 'discount',    'discount missing or outside 0..1',              'WARNING',  'QUARANTINE', 1.0),
  ('INVALID_PROFIT',        'ROW', 'profit',      'profit missing or non-numeric (negative is valid)', 'WARNING', 'QUARANTINE', 1.0),
  ('DUPLICATE_LINE',        'ROW', '*',           'identical to an earlier line on every business column', 'WARNING', 'QUARANTINE', 1.0),

  -- ---------- Table-level rules ----------
  ('MIN_ROW_COUNT',         'TABLE', '*',       'latest raw snapshot has >= 1,000 rows (guards against empty/truncated loads)', 'BLOCKING', 'FAIL_PIPELINE', 0.0),
  ('ROW_COUNT_RECONCILES',  'TABLE', '*',       'raw rows = clean rows + quarantined rows',         'BLOCKING', 'FAIL_PIPELINE', 0.0),
  ('SALES_TOTAL_RECONCILES','TABLE', 'sales',   'SUM(sales) raw = SUM(sales) validated (all rows)', 'BLOCKING', 'FAIL_PIPELINE', 0.0),
  ('ROW_ID_UNIQUE_IN_CLEAN','TABLE', 'row_id',  'row_id is unique in stg_sales',                     'BLOCKING', 'FAIL_PIPELINE', 0.0),
  ('QUARANTINE_RATE',       'TABLE', '*',       'share of quarantined rows <= 5%',                   'BLOCKING', 'FAIL_PIPELINE', 5.0),
  ('ACCEPTED_CATEGORY',     'TABLE', 'category',       'category in expected set',                  'WARNING',  'ALERT', 0.0),
  ('ACCEPTED_SEGMENT',      'TABLE', 'segment',        'segment in expected set',                   'WARNING',  'ALERT', 0.0),
  ('ACCEPTED_SHIP_MODE',    'TABLE', 'ship_mode',      'ship_mode in expected set',                 'WARNING',  'ALERT', 0.0),
  ('ACCEPTED_ORDER_PRIORITY','TABLE','order_priority', 'order_priority in expected set',            'WARNING',  'ALERT', 0.0),
  ('ACCEPTED_MARKET',       'TABLE', 'market',         'market in expected set',                    'WARNING',  'ALERT', 0.0),
  ('DATA_FRESHNESS',        'TABLE', '_loaded_at',     'latest load is <= 192 hours old (weekly schedule + 1 day)', 'WARNING', 'ALERT', 0.0)
]);
