-- =============================================================================
-- SQL TESTS - analytics marts reconcile with fact_sales
-- -----------------------------------------------------------------------------
-- A dashboard number is only trustworthy if every mart adds up to the fact table.
-- Each mart is checked for completeness (row counts) and for exact totals.
-- =============================================================================

-- 1. Enriched lines: one row per fact row, identical totals (no join loss/fan-out).
ASSERT (
  SELECT e.n = f.n AND e.s = f.s AND e.p = f.p
  FROM (SELECT COUNT(*) n, SUM(sales) s, SUM(profit) p FROM sales_analytics.mart_sales_enriched) e,
       (SELECT COUNT(*) n, SUM(sales) s, SUM(profit) p FROM sales_analytics.fact_sales)          f
) AS 'mart_sales_enriched does not reconcile with fact_sales';

-- 2. Monthly KPIs: revenue, profit, units reconcile; month spine has no gaps.
ASSERT (
  SELECT k.s = f.s AND k.p = f.p AND k.q = f.q
  FROM (SELECT SUM(revenue) s, SUM(profit) p, SUM(units) q FROM sales_analytics.mart_kpi_monthly) k,
       (SELECT SUM(sales) s, SUM(profit) p, SUM(quantity) q FROM sales_analytics.fact_sales)     f
) AS 'mart_kpi_monthly totals do not reconcile';
ASSERT (
  SELECT COUNT(*) = DATE_DIFF(MAX(month_start_date), MIN(month_start_date), MONTH) + 1
  FROM sales_analytics.mart_kpi_monthly
) AS 'mart_kpi_monthly month spine has gaps';
ASSERT (
  SELECT LOGICAL_AND(running_total_revenue = (SELECT SUM(revenue) FROM sales_analytics.mart_kpi_monthly))
  FROM sales_analytics.mart_kpi_monthly
  WHERE month_start_date = (SELECT MAX(month_start_date) FROM sales_analytics.mart_kpi_monthly)
) AS 'running total does not end at total revenue';

-- 3. Product x year: full grid and exact revenue.
ASSERT (
  SELECT COUNT(*) = (SELECT COUNT(*) FROM sales_analytics.dim_product)
                  * (SELECT COUNT(DISTINCT EXTRACT(YEAR FROM order_date)) FROM sales_analytics.fact_sales)
  FROM sales_analytics.mart_product_yearly
) AS 'mart_product_yearly is not a complete product x year grid';
ASSERT (
  (SELECT SUM(revenue) FROM sales_analytics.mart_product_yearly)
  = (SELECT SUM(sales) FROM sales_analytics.fact_sales)
) AS 'mart_product_yearly revenue does not reconcile';

-- 4. Region x year: exact revenue; shares sum to 1 per year.
ASSERT (
  (SELECT SUM(revenue) FROM sales_analytics.mart_region_yearly)
  = (SELECT SUM(sales) FROM sales_analytics.fact_sales)
) AS 'mart_region_yearly revenue does not reconcile';
ASSERT NOT EXISTS (
  SELECT year FROM sales_analytics.mart_region_yearly
  GROUP BY year HAVING ABS(SUM(share_of_year_revenue) - 1) > 0.001
) AS 'regional revenue shares do not sum to 1 per year';

-- 5. Customer metrics: one row per customer; revenue and order counts reconcile.
ASSERT (
  (SELECT COUNT(*) FROM sales_analytics.mart_customer_metrics)
  = (SELECT COUNT(*) FROM sales_analytics.dim_customer)
) AS 'mart_customer_metrics row count differs from dim_customer';
ASSERT (
  SELECT m.s = f.s AND m.o = f.o
  FROM (SELECT SUM(revenue) s, SUM(orders) o FROM sales_analytics.mart_customer_metrics) m,
       (SELECT SUM(sales) s, COUNT(DISTINCT CONCAT(CAST(customer_key AS STRING), '|', order_id)) o
        FROM sales_analytics.fact_sales) f
) AS 'mart_customer_metrics revenue/orders do not reconcile';
ASSERT NOT EXISTS (
  SELECT 1 FROM sales_analytics.mart_customer_metrics
  WHERE r_score NOT BETWEEN 1 AND 5 OR f_score NOT BETWEEN 1 AND 5 OR m_score NOT BETWEEN 1 AND 5
     OR rfm_segment IS NULL
) AS 'RFM scores outside 1-5 or missing segment';

-- 6. New vs returning: every customer is "new" exactly once; revenue reconciles.
ASSERT (
  (SELECT SUM(new_customers) FROM sales_analytics.mart_customer_monthly)
  = (SELECT COUNT(*) FROM sales_analytics.dim_customer)
) AS 'Each customer must be counted as new exactly once';
ASSERT (
  (SELECT SUM(new_customer_revenue + returning_customer_revenue) FROM sales_analytics.mart_customer_monthly)
  = (SELECT SUM(sales) FROM sales_analytics.fact_sales)
) AS 'mart_customer_monthly revenue does not reconcile';
