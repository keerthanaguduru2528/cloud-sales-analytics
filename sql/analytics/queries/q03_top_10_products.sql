-- =============================================================================
-- Q03 - Top 10 products by revenue
-- BUSINESS QUESTION  Which individual products bring in the most revenue?
-- TECHNIQUES         CTE, INNER JOIN fact -> dim_product, GROUP BY, ORDER BY + LIMIT.
-- STEP BY STEP
--   1. CTE product_revenue aggregates revenue, profit and units per product_key.
--      Grouping by the KEY (not product_id) respects ADR-002: reused product IDs
--      are not merged.
--   2. Join the 10,768-row product dimension AFTER aggregation: we join ~10k
--      aggregated rows instead of 51k line rows.
--   3. Sort by revenue and keep 10.
-- EXPECTED OUTPUT    10 rows: product name, category, sub-category, revenue, profit,
--                    units; highest revenue first.
-- OPTIMISATION       LIMIT does NOT reduce bytes scanned in BigQuery (the whole
--                    column is still read); it only shrinks the result. Aggregating
--                    before joining is what reduces work.
-- =============================================================================
WITH product_revenue AS (
  SELECT
    product_key,
    SUM(sales)    AS revenue,
    SUM(profit)   AS profit,
    SUM(quantity) AS units
  FROM sales_analytics.fact_sales
  GROUP BY product_key
)
SELECT
  p.product_name,
  p.category,
  p.sub_category,
  pr.revenue,
  pr.profit,
  pr.units,
  ROUND(SAFE_DIVIDE(pr.profit, pr.revenue), 4) AS profit_margin
FROM product_revenue AS pr
INNER JOIN sales_analytics.dim_product AS p USING (product_key)
ORDER BY pr.revenue DESC
LIMIT 10;
