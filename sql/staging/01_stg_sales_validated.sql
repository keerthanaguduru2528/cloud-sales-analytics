-- =============================================================================
-- STAGING 01 - Type, standardise and validate the latest raw snapshot
-- -----------------------------------------------------------------------------
-- Source : sales_raw.raw_global_superstore   (all STRING, partitioned by _ingest_date)
-- Target : sales_staging.stg_sales_validated (every source row + DQ verdict)
-- Grain  : one row per source line (row_id)
--
-- Design decisions
--   * Each ingest is a FULL snapshot of the source, so staging reads only the
--     newest _ingest_date partition. The date is resolved into a variable first so
--     the filter is a constant and BigQuery prunes the other partitions.
--   * Every row is kept. Rows that break a rule get one or more reason codes in
--     dq_reasons and is_valid = FALSE. Nothing is silently deleted; the views in
--     02_stg_views.sql split valid rows from quarantined ones.
--   * SAFE_ functions turn unparseable values into NULL instead of failing the
--     whole job; the NULL is then caught by a rule and quarantined.
--   * Sandbox-compatible: CREATE OR REPLACE TABLE ... AS SELECT (DDL, not DML).
--     Re-running fully rebuilds the table -> idempotent.
-- =============================================================================

-- Resolve the newest snapshot ONCE into a variable. A constant filter lets
-- BigQuery prune partitions; a filter built from a subquery may not.
DECLARE latest_ingest_date DATE DEFAULT (
  SELECT MAX(_ingest_date) FROM sales_raw.raw_global_superstore
);

-- Accepts every date layout seen across Kaggle copies of the dataset.
CREATE TEMP FUNCTION parse_source_date(s STRING) AS (
  COALESCE(
    DATE(SAFE.PARSE_TIMESTAMP('%Y-%m-%d %H:%M:%E*S', TRIM(s))),  -- 2014-06-18 00:00:00.000
    SAFE.PARSE_DATE('%Y-%m-%d', TRIM(s)),                        -- 2014-06-18
    SAFE.PARSE_DATE('%d-%m-%Y', TRIM(s)),                        -- 18-06-2014
    SAFE.PARSE_DATE('%m/%d/%Y', TRIM(s))                         -- 6/18/2014
  )
);

-- Trim, collapse internal whitespace, and turn empty strings into NULL.
CREATE TEMP FUNCTION clean_text(s STRING) AS (
  NULLIF(REGEXP_REPLACE(TRIM(s), r'\s+', ' '), '')
);

CREATE OR REPLACE TABLE sales_staging.stg_sales_validated
OPTIONS (
  description = 'Latest raw snapshot, typed and validated. One row per source line. '
                'is_valid/dq_reasons drive the stg_sales and stg_sales_rejected views.'
)
AS
WITH latest_snapshot AS (
  SELECT *
  FROM sales_raw.raw_global_superstore
  WHERE _ingest_date = latest_ingest_date
),

typed AS (
  SELECT
    -- keys
    SAFE_CAST(TRIM(r.row_id) AS INT64)          AS row_id,
    clean_text(r.order_id)                      AS order_id,
    clean_text(r.customer_id)                   AS customer_id,
    clean_text(r.product_id)                    AS product_id,

    -- dates
    parse_source_date(r.order_date)             AS order_date,
    parse_source_date(r.ship_date)              AS ship_date,

    -- descriptive attributes
    clean_text(r.ship_mode)                     AS ship_mode,
    clean_text(r.order_priority)                AS order_priority,
    clean_text(r.customer_name)                 AS customer_name,
    clean_text(r.segment)                       AS segment,
    clean_text(r.city)                          AS city,
    clean_text(r.state)                         AS state,
    clean_text(r.country)                       AS country,
    clean_text(r.market)                        AS market,
    clean_text(r.region)                        AS region,
    clean_text(r.category)                      AS category,
    clean_text(r.sub_category)                  AS sub_category,
    clean_text(r.product_name)                  AS product_name,

    -- measures (NUMERIC = exact decimal arithmetic for money)
    SAFE_CAST(TRIM(r.sales) AS NUMERIC)         AS sales,
    SAFE_CAST(TRIM(r.quantity) AS INT64)        AS quantity,
    SAFE_CAST(TRIM(r.discount) AS NUMERIC)      AS discount,
    SAFE_CAST(TRIM(r.profit) AS NUMERIC)        AS profit,
    SAFE_CAST(TRIM(r.shipping_cost) AS NUMERIC) AS shipping_cost,

    -- lineage
    r._ingest_date,
    r._source_file,
    r._loaded_at,

    -- original values, kept only so quarantined rows can be inspected as received
    TO_JSON_STRING(r)                           AS raw_record
  FROM latest_snapshot AS r
),

keyed AS (
  SELECT
    t.*,
    -- ADR-002: product_id is reused for different products in this dataset
    -- (457 IDs map to >1 name), so a product is identified by ID + name.
    CONCAT(t.product_id, '|', t.product_name) AS product_nk,

    -- Hash of every business column (row_id excluded) -> exact-duplicate detection.
    FARM_FINGERPRINT(TO_JSON_STRING(STRUCT(
      t.order_id, t.order_date, t.ship_date, t.ship_mode, t.order_priority,
      t.customer_id, t.customer_name, t.segment, t.city, t.state, t.country,
      t.market, t.region, t.product_id, t.product_name, t.category,
      t.sub_category, t.sales, t.quantity, t.discount, t.profit, t.shipping_cost
    ))) AS line_hash
  FROM typed AS t
),

ranked AS (
  SELECT
    k.*,
    ROW_NUMBER() OVER (PARTITION BY k.line_hash ORDER BY k.row_id) AS duplicate_rank
  FROM keyed AS k
),

validated AS (
  SELECT
    x.*,
    -- One reason code per broken rule. Codes are catalogued in sales_dq.dq_rules.
    ARRAY(
      SELECT reason
      FROM UNNEST([
        IF(x.row_id IS NULL,                         'INVALID_ROW_ID',        NULL),
        IF(x.order_id IS NULL,                       'MISSING_ORDER_ID',      NULL),
        IF(x.customer_id IS NULL,                    'MISSING_CUSTOMER_ID',   NULL),
        IF(x.product_id IS NULL,                     'MISSING_PRODUCT_ID',    NULL),
        IF(x.order_date IS NULL,                     'INVALID_ORDER_DATE',    NULL),
        IF(x.ship_date IS NULL,                      'INVALID_SHIP_DATE',     NULL),
        IF(x.ship_date < x.order_date,               'SHIP_BEFORE_ORDER',     NULL),
        IF(x.order_date > CURRENT_DATE(),            'FUTURE_ORDER_DATE',     NULL),
        IF(x.quantity IS NULL OR x.quantity <= 0,    'NON_POSITIVE_QUANTITY', NULL),
        IF(x.sales IS NULL,                          'INVALID_SALES',         NULL),
        IF(x.sales <= 0,                             'NON_POSITIVE_SALES',    NULL),
        IF(x.discount IS NULL
           OR x.discount < 0 OR x.discount > 1,      'INVALID_DISCOUNT',      NULL),
        IF(x.profit IS NULL,                         'INVALID_PROFIT',        NULL),
        IF(x.duplicate_rank > 1,                     'DUPLICATE_LINE',        NULL)
      ]) AS reason
      WHERE reason IS NOT NULL
    ) AS dq_reasons
  FROM ranked AS x
)

SELECT
  v.* EXCEPT (raw_record, dq_reasons),
  v.dq_reasons,
  ARRAY_LENGTH(v.dq_reasons) = 0                                    AS is_valid,
  IF(ARRAY_LENGTH(v.dq_reasons) = 0, NULL, v.raw_record)            AS raw_record
FROM validated AS v;
