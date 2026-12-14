-- =============================================================================
-- DATA QUALITY 03 - Monitoring: run history and data freshness
-- -----------------------------------------------------------------------------
-- Log tables are written by Python with load jobs. CREATE TABLE IF NOT EXISTS
-- makes this file safe on a brand-new project, before any log row exists.
-- Columns must match pipeline/run_pipeline.py (PIPELINE_RUNS_SCHEMA) and
-- ingestion/load_to_bigquery.py (INGESTION_LOG_SCHEMA).
--
-- v_pipeline_runs  : one row per pipeline run (status, steps, failures, bytes)
-- v_data_freshness : one row - is the data current? (feeds a dashboard health tile)
-- =============================================================================

CREATE TABLE IF NOT EXISTS sales_dq.pipeline_runs (
  run_id STRING, step_order INT64, stage STRING, sql_file STRING, status STRING,
  started_at TIMESTAMP, finished_at TIMESTAMP, duration_s FLOAT64,
  bytes_processed INT64, bytes_billed INT64, job_id STRING, error STRING
);

CREATE TABLE IF NOT EXISTS sales_dq.ingestion_log (
  ingest_date DATE, source_file STRING, source_sha256 STRING, source_encoding STRING,
  validation_status STRING, warnings_failed INT64, row_count_file INT64,
  row_count_loaded INT64, sales_total_file FLOAT64, sales_total_loaded FLOAT64,
  reconciled BOOL, load_job_id STRING, loaded_at TIMESTAMP, validation_checks_json STRING
);

CREATE OR REPLACE VIEW sales_dq.v_pipeline_runs
OPTIONS (description = 'One row per pipeline run: status, duration, failed step, bytes processed.')
AS
SELECT
  run_id,
  MIN(started_at)                                        AS started_at,
  MAX(finished_at)                                       AS finished_at,
  ROUND(SUM(duration_s), 1)                              AS total_duration_s,
  COUNT(*)                                               AS steps_run,
  COUNTIF(status = 'FAILED')                             AS steps_failed,
  IF(COUNTIF(status = 'FAILED') = 0, 'SUCCESS', 'FAILED') AS run_status,
  ANY_VALUE(IF(status = 'FAILED', sql_file, NULL))       AS failed_step,
  ANY_VALUE(IF(status = 'FAILED', error, NULL))          AS failure_message,
  SUM(bytes_processed)                                   AS bytes_processed,
  SUM(bytes_billed)                                      AS bytes_billed
FROM sales_dq.pipeline_runs
GROUP BY run_id;

CREATE OR REPLACE VIEW sales_dq.v_data_freshness
OPTIONS (description = 'Data freshness status: last ingestion, last successful run, SLA check.')
AS
WITH last_ingest AS (
  SELECT MAX(loaded_at) AS last_loaded_at
  FROM sales_dq.ingestion_log
  WHERE reconciled
),
last_success AS (
  SELECT MAX(finished_at) AS last_successful_run_at
  FROM sales_dq.v_pipeline_runs
  WHERE run_status = 'SUCCESS'
)
SELECT
  li.last_loaded_at,
  ls.last_successful_run_at,
  TIMESTAMP_DIFF(CURRENT_TIMESTAMP(), li.last_loaded_at, HOUR) AS hours_since_last_load,
  192                                                          AS freshness_sla_hours,  -- weekly + 1 day
  CASE
    WHEN li.last_loaded_at IS NULL                                              THEN 'NO DATA'
    WHEN TIMESTAMP_DIFF(CURRENT_TIMESTAMP(), li.last_loaded_at, HOUR) <= 192    THEN 'FRESH'
    ELSE 'STALE'
  END                                                          AS freshness_status
FROM last_ingest AS li
CROSS JOIN last_success AS ls;
