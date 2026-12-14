-- =============================================================================
-- MODEL 01 - dim_date (calendar dimension)
-- -----------------------------------------------------------------------------
-- Grain : one row per calendar day, no gaps.
-- Range : derived from the data: 1 Jan of the first order year to 31 Dec of the
--         year of the LAST order OR ship date. Ship dates run into January 2015,
--         so the calendar covers 2011-2015; otherwise those ship dates would
--         fail to join.
-- Role-playing: the fact joins this table twice (order date, ship date).
-- =============================================================================

DECLARE first_date DATE DEFAULT (
  SELECT DATE_TRUNC(MIN(order_date), YEAR) FROM sales_staging.stg_sales);
DECLARE last_date DATE DEFAULT (
  SELECT LAST_DAY(GREATEST(MAX(order_date), MAX(ship_date)), YEAR) FROM sales_staging.stg_sales);

CREATE OR REPLACE TABLE sales_analytics.dim_date
OPTIONS (description = 'Calendar dimension, one row per day. PK: date_key (YYYYMMDD).')
AS
SELECT
  sales_analytics.date_key(d)                               AS date_key,
  d                                                         AS full_date,
  EXTRACT(YEAR FROM d)                                      AS year,
  EXTRACT(QUARTER FROM d)                                   AS quarter,
  FORMAT('Q%d', EXTRACT(QUARTER FROM d))                    AS quarter_label,
  FORMAT('%d-Q%d', EXTRACT(YEAR FROM d), EXTRACT(QUARTER FROM d)) AS year_quarter,
  EXTRACT(MONTH FROM d)                                     AS month,
  FORMAT_DATE('%B', d)                                      AS month_name,
  FORMAT_DATE('%b', d)                                      AS month_short,
  FORMAT_DATE('%Y-%m', d)                                   AS year_month,
  EXTRACT(YEAR FROM d) * 100 + EXTRACT(MONTH FROM d)        AS year_month_key,
  DATE_TRUNC(d, MONTH)                                      AS month_start_date,
  LAST_DAY(d, MONTH)                                        AS month_end_date,
  EXTRACT(ISOYEAR FROM d)                                   AS iso_year,
  EXTRACT(ISOWEEK FROM d)                                   AS iso_week,
  EXTRACT(DAY FROM d)                                       AS day_of_month,
  EXTRACT(DAYOFYEAR FROM d)                                 AS day_of_year,
  MOD(EXTRACT(DAYOFWEEK FROM d) + 5, 7) + 1                 AS day_of_week_iso,  -- 1 = Mon ... 7 = Sun
  FORMAT_DATE('%A', d)                                      AS day_name,
  EXTRACT(DAYOFWEEK FROM d) IN (1, 7)                       AS is_weekend,
  d = LAST_DAY(d, MONTH)                                    AS is_month_end,
  DATE_SUB(d, INTERVAL 1 YEAR)                              AS same_date_last_year
FROM UNNEST(GENERATE_DATE_ARRAY(first_date, last_date)) AS d;
