-- =============================================================================
-- SQL TESTS - star schema integrity
-- -----------------------------------------------------------------------------
-- BigQuery does not enforce PRIMARY/FOREIGN KEY constraints, so these assertions
-- are what actually guarantees them. Any failure stops the pipeline run.
-- =============================================================================

-- 1. Completeness: every clean staging line is in the fact, once.
ASSERT (SELECT COUNT(*) FROM sales_analytics.fact_sales)
     = (SELECT COUNT(*) FROM sales_staging.stg_sales)
  AS 'fact_sales row count differs from stg_sales';

-- 2. Measures are preserved exactly (no join fan-out, no lost rows).
ASSERT (
  SELECT f.s = st.s AND f.p = st.p AND f.q = st.q
  FROM (SELECT SUM(sales) s, SUM(profit) p, SUM(quantity) q FROM sales_analytics.fact_sales) AS f,
       (SELECT SUM(sales) s, SUM(profit) p, SUM(quantity) q FROM sales_staging.stg_sales)     AS st
) AS 'fact_sales totals (sales/profit/quantity) differ from stg_sales';

-- 3. Primary keys are unique and not null.
ASSERT (SELECT COUNT(*) = COUNT(DISTINCT sales_line_id) AND COUNTIF(sales_line_id IS NULL) = 0
        FROM sales_analytics.fact_sales)   AS 'fact_sales PK not unique';
ASSERT (SELECT COUNT(*) = COUNT(DISTINCT date_key)     FROM sales_analytics.dim_date)     AS 'dim_date PK not unique';
ASSERT (SELECT COUNT(*) = COUNT(DISTINCT customer_key) FROM sales_analytics.dim_customer) AS 'dim_customer PK not unique';
ASSERT (SELECT COUNT(*) = COUNT(DISTINCT product_key)  FROM sales_analytics.dim_product)  AS 'dim_product PK not unique (hash collision?)';
ASSERT (SELECT COUNT(*) = COUNT(DISTINCT region_key)   FROM sales_analytics.dim_region)   AS 'dim_region PK not unique (hash collision?)';

-- 4. Referential integrity: no orphan foreign keys.
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales f
  LEFT JOIN sales_analytics.dim_date d ON f.order_date_key = d.date_key
  WHERE d.date_key IS NULL) AS 'Orphan order_date_key in fact_sales';
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales f
  LEFT JOIN sales_analytics.dim_date d ON f.ship_date_key = d.date_key
  WHERE d.date_key IS NULL) AS 'Orphan ship_date_key in fact_sales (dim_date range too short?)';
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales f
  LEFT JOIN sales_analytics.dim_customer c USING (customer_key)
  WHERE c.customer_key IS NULL) AS 'Orphan customer_key in fact_sales';
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales f
  LEFT JOIN sales_analytics.dim_product p USING (product_key)
  WHERE p.product_key IS NULL) AS 'Orphan product_key in fact_sales';
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales f
  LEFT JOIN sales_analytics.dim_region r USING (region_key)
  WHERE r.region_key IS NULL) AS 'Orphan region_key in fact_sales';

-- 5. dim_date is gap-free.
ASSERT (SELECT COUNT(*) = DATE_DIFF(MAX(full_date), MIN(full_date), DAY) + 1
        FROM sales_analytics.dim_date) AS 'dim_date has gaps';

-- 6. Partition column is consistent and every row is inside the partition range.
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.fact_sales
  WHERE order_month != EXTRACT(YEAR FROM order_date) * 100 + EXTRACT(MONTH FROM order_date)
     OR order_month NOT BETWEEN 201101 AND 201600
) AS 'order_month inconsistent or outside partition range (rows in __UNPARTITIONED__)';

-- 7. ADR-002 holds: products are distinct by ID+name, which yields more products than IDs.
ASSERT (SELECT COUNT(*) FROM sales_analytics.dim_product)
     = (SELECT COUNT(DISTINCT product_nk) FROM sales_staging.stg_sales)
  AS 'dim_product row count differs from distinct product_nk';

-- 8. Every dimension row is used by at least one fact row (no phantom members).
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.dim_customer c
  WHERE NOT EXISTS (SELECT 1 FROM sales_analytics.fact_sales f WHERE f.customer_key = c.customer_key)
) AS 'dim_customer contains customers with no sales';
