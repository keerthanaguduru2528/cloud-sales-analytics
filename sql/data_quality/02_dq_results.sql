-- =============================================================================
-- DATA QUALITY 02 - Evaluate every rule for this run
-- -----------------------------------------------------------------------------
-- Target : sales_dq.dq_results_latest (one row per rule, rebuilt every run)
-- History: the pipeline runner appends these rows to sales_dq.dq_results_history
--          with a load job (the sandbox does not allow INSERT).
-- Status : ROW rules   -> FAIL if fail_pct > max_fail_pct
--          TABLE rules -> FAIL if violations > 0 (QUARANTINE_RATE uses its pct limit)
-- =============================================================================

-- Resolve the newest snapshot ONCE into a variable. A constant filter lets
-- BigQuery prune partitions; a filter built from a subquery may not.
DECLARE latest_ingest_date DATE DEFAULT (
  SELECT MAX(_ingest_date) FROM sales_raw.raw_global_superstore
);

CREATE OR REPLACE TABLE sales_dq.dq_results_latest
OPTIONS (description = 'Result of every data-quality rule for the most recent pipeline run.')
AS
WITH
raw_snapshot AS (
  SELECT
    COUNT(*)                                AS row_count,
    SUM(SAFE_CAST(TRIM(sales) AS NUMERIC))  AS sales_total,
    MAX(_loaded_at)                         AS last_loaded_at
  FROM sales_raw.raw_global_superstore
  WHERE _ingest_date = latest_ingest_date
),
validated AS (
  SELECT
    COUNT(*)                 AS row_count,
    COUNTIF(is_valid)        AS clean_count,
    COUNTIF(NOT is_valid)    AS rejected_count,
    SUM(sales)               AS sales_total
  FROM sales_staging.stg_sales_validated
),
clean AS (
  SELECT
    COUNT(*)                 AS row_count,
    COUNT(DISTINCT row_id)   AS distinct_row_ids,
    COUNTIF(category       NOT IN ('Furniture', 'Office Supplies', 'Technology'))        AS bad_category,
    COUNTIF(segment        NOT IN ('Consumer', 'Corporate', 'Home Office'))              AS bad_segment,
    COUNTIF(ship_mode      NOT IN ('First Class', 'Second Class', 'Standard Class', 'Same Day')) AS bad_ship_mode,
    COUNTIF(order_priority NOT IN ('Critical', 'High', 'Medium', 'Low'))                 AS bad_priority,
    COUNTIF(market         NOT IN ('Africa', 'APAC', 'Canada', 'EMEA', 'EU', 'LATAM', 'US')) AS bad_market
  FROM sales_staging.stg_sales
),

-- ---------- Row-level rules: count lines carrying each reason code ----------
row_failures AS (
  SELECT reason AS rule_id, COUNT(*) AS violations
  FROM sales_staging.stg_sales_validated, UNNEST(dq_reasons) AS reason
  GROUP BY reason
),
row_results AS (
  SELECT
    r.rule_id,
    v.row_count                         AS rows_checked,
    COALESCE(f.violations, 0)           AS violations,
    CAST(NULL AS STRING)                AS observed
  FROM sales_dq.dq_rules AS r
  CROSS JOIN validated AS v
  LEFT JOIN row_failures AS f USING (rule_id)
  WHERE r.check_level = 'ROW'
),

-- ---------- Table-level rules ----------
table_results AS (
  SELECT 'ROW_COUNT_RECONCILES' AS rule_id, raw.row_count AS rows_checked,
         ABS(raw.row_count - (c.row_count + v.rejected_count)) AS violations,
         FORMAT('raw=%d clean=%d quarantined=%d', raw.row_count, c.row_count, v.rejected_count) AS observed
  FROM raw_snapshot AS raw, clean AS c, validated AS v

  UNION ALL
  -- An expired or truncated raw partition must never silently rebuild empty marts.
  SELECT 'MIN_ROW_COUNT', raw.row_count, IF(raw.row_count >= 1000, 0, 1),
         FORMAT('%d rows in latest raw snapshot', raw.row_count)
  FROM raw_snapshot AS raw

  UNION ALL
  SELECT 'SALES_TOTAL_RECONCILES', raw.row_count,
         IF(ABS(COALESCE(raw.sales_total, 0) - COALESCE(v.sales_total, 0)) < 0.01, 0, 1),
         FORMAT('raw=%s validated=%s', CAST(raw.sales_total AS STRING), CAST(v.sales_total AS STRING))
  FROM raw_snapshot AS raw, validated AS v

  UNION ALL
  SELECT 'ROW_ID_UNIQUE_IN_CLEAN', c.row_count, c.row_count - c.distinct_row_ids,
         FORMAT('rows=%d distinct_row_ids=%d', c.row_count, c.distinct_row_ids)
  FROM clean AS c

  UNION ALL
  SELECT 'QUARANTINE_RATE', v.row_count, v.rejected_count,
         FORMAT('%.4f%% quarantined', SAFE_DIVIDE(v.rejected_count, v.row_count) * 100)
  FROM validated AS v

  UNION ALL SELECT 'ACCEPTED_CATEGORY',       c.row_count, c.bad_category, NULL FROM clean AS c
  UNION ALL SELECT 'ACCEPTED_SEGMENT',        c.row_count, c.bad_segment,  NULL FROM clean AS c
  UNION ALL SELECT 'ACCEPTED_SHIP_MODE',      c.row_count, c.bad_ship_mode, NULL FROM clean AS c
  UNION ALL SELECT 'ACCEPTED_ORDER_PRIORITY', c.row_count, c.bad_priority, NULL FROM clean AS c
  UNION ALL SELECT 'ACCEPTED_MARKET',         c.row_count, c.bad_market,   NULL FROM clean AS c

  UNION ALL
  SELECT 'DATA_FRESHNESS', 1,
         IF(TIMESTAMP_DIFF(CURRENT_TIMESTAMP(), raw.last_loaded_at, HOUR) > 192, 1, 0),
         FORMAT('%d hours since last load', TIMESTAMP_DIFF(CURRENT_TIMESTAMP(), raw.last_loaded_at, HOUR))
  FROM raw_snapshot AS raw
),

all_results AS (
  SELECT * FROM row_results
  UNION ALL
  SELECT * FROM table_results
)

SELECT
  GENERATE_UUID()                                            AS dq_run_id,
  CURRENT_TIMESTAMP()                                        AS evaluated_at,
  r.rule_id,
  r.check_level,
  r.column_name,
  r.severity,
  r.action,
  a.rows_checked,
  a.violations,
  ROUND(SAFE_DIVIDE(a.violations, a.rows_checked) * 100, 4)  AS fail_pct,
  r.max_fail_pct,
  CASE
    WHEN r.check_level = 'ROW' OR r.rule_id = 'QUARANTINE_RATE'
      THEN IF(COALESCE(SAFE_DIVIDE(a.violations, a.rows_checked) * 100, 0) <= r.max_fail_pct, 'PASS', 'FAIL')
    ELSE IF(a.violations = 0, 'PASS', 'FAIL')
  END                                                        AS status,
  a.observed,
  r.description
FROM sales_dq.dq_rules AS r
JOIN all_results AS a USING (rule_id);
