-- =============================================================================
-- Q08 - Product ranking with RANK() vs DENSE_RANK() (and ROW_NUMBER())
-- BUSINESS QUESTION  Which products sell the most units within each sub-category?
-- TECHNIQUES         CTE, three ranking functions over PARTITION BY, QUALIFY.
-- STEP BY STEP
--   1. CTE: units and revenue per product.
--   2. Rank products within their sub-category by units sold. Units are small
--      integers, so ties are common - exactly where the functions differ:
--        ROW_NUMBER : 1,2,3,4   (ties broken arbitrarily, always unique)
--        RANK       : 1,2,2,4   (ties share a rank, then a gap)
--        DENSE_RANK : 1,2,2,3   (ties share a rank, no gap)
--   3. QUALIFY filters on the window result (keep dense rank <= 3) without a
--      wrapping subquery.
-- EXPECTED OUTPUT    About 3+ rows per sub-category (17 sub-categories); look for
--                    tied units where rank_units jumps but dense_rank_units does not.
-- OPTIMISATION       Window functions run after aggregation, on ~10k product rows.
-- =============================================================================
WITH product_units AS (
  SELECT
    p.sub_category,
    p.product_name,
    SUM(f.quantity) AS units,
    SUM(f.sales)    AS revenue
  FROM sales_analytics.fact_sales AS f
  INNER JOIN sales_analytics.dim_product AS p USING (product_key)
  GROUP BY p.sub_category, p.product_key, p.product_name
)
SELECT
  sub_category,
  product_name,
  units,
  revenue,
  ROW_NUMBER() OVER w AS row_number_units,
  RANK()       OVER w AS rank_units,
  DENSE_RANK() OVER w AS dense_rank_units
FROM product_units
WHERE TRUE   -- BigQuery requires WHERE/GROUP BY/HAVING alongside QUALIFY
QUALIFY DENSE_RANK() OVER w <= 3
WINDOW w AS (PARTITION BY sub_category ORDER BY units DESC)
ORDER BY sub_category, dense_rank_units, revenue DESC;
