-- =============================================================================
-- SQL TESTS - transformation correctness for the staging layer
-- -----------------------------------------------------------------------------
-- Each ASSERT fails the whole script (and the pipeline run) with its message if
-- the condition is false. These test the TRANSFORMATION LOGIC, complementing
-- sales_dq.dq_results_latest, which tests the DATA.
-- Run by: python pipeline/run_pipeline.py   (step "tests")
-- =============================================================================

-- 1. Nothing lost: every raw row lands in exactly one of clean / quarantine.
ASSERT (
  SELECT COUNT(*) FROM sales_raw.raw_global_superstore
  WHERE _ingest_date = (SELECT MAX(_ingest_date) FROM sales_raw.raw_global_superstore)
) = (
  (SELECT COUNT(*) FROM sales_staging.stg_sales)
  + (SELECT COUNT(*) FROM sales_staging.stg_sales_rejected)
) AS 'Row count mismatch: raw <> clean + quarantined';

-- 2. Clean rows are fully typed: no NULLs in keys, dates or measures.
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_staging.stg_sales
  WHERE row_id IS NULL OR order_id IS NULL OR customer_id IS NULL OR product_id IS NULL
     OR order_date IS NULL OR ship_date IS NULL
     OR sales IS NULL OR quantity IS NULL OR discount IS NULL OR profit IS NULL
) AS 'stg_sales contains NULL keys, dates or measures';

-- 3. Business rules hold on every clean row.
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_staging.stg_sales
  WHERE sales <= 0 OR quantity <= 0 OR discount NOT BETWEEN 0 AND 1
     OR ship_date < order_date
) AS 'stg_sales violates a business rule';

-- 4. Every quarantined row has at least one reason and its original values.
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_staging.stg_sales_rejected
  WHERE ARRAY_LENGTH(dq_reasons) = 0 OR raw_record IS NULL
) AS 'Quarantined row without reason code or raw_record';

-- 5. Every reason code used in staging exists in the rule catalogue.
ASSERT NOT EXISTS (
  SELECT reason
  FROM sales_staging.stg_sales_validated, UNNEST(dq_reasons) AS reason
  WHERE reason NOT IN (SELECT rule_id FROM sales_dq.dq_rules)
) AS 'Reason code missing from sales_dq.dq_rules';

-- 6. Negative profit is legitimate and must NOT be quarantined.
ASSERT (
  SELECT COUNTIF(profit < 0) FROM sales_staging.stg_sales
) > 0 AS 'Loss-making lines were wrongly removed from stg_sales';

-- 7. Dates are within the dataset's known span (guards against wrong parse formats,
--    e.g. day/month swapped).
ASSERT (
  SELECT MIN(order_date) >= DATE '2011-01-01' AND MAX(order_date) <= DATE '2014-12-31'
  FROM sales_staging.stg_sales
) AS 'order_date outside 2011-2014: check date parsing';

-- 8. Every DQ rule produced a result this run.
ASSERT (SELECT COUNT(*) FROM sales_dq.dq_results_latest)
     = (SELECT COUNT(*) FROM sales_dq.dq_rules)
  AS 'dq_results_latest is missing rules';
