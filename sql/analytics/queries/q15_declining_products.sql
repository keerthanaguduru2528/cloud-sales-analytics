-- =============================================================================
-- Q15 - Identification of declining products
-- BUSINESS QUESTION  Which established products have lost revenue two years in a row?
-- TECHNIQUES         Product x year spine (CROSS JOIN + LEFT JOIN), LAG() twice,
--                    scalar subquery threshold, HAVING-style filtering via WHERE on
--                    a CTE, CASE severity.
-- STEP BY STEP
--   1. Build a product x year grid so a year with ZERO sales still appears (a
--      product that stopped selling is the most severe decline, not a missing row).
--   2. LAG(revenue, 1) and LAG(revenue, 2) bring the two previous years onto each row.
--   3. Keep the latest year where revenue < last year < the year before
--      (two consecutive declines).
--   4. Noise filter: only products whose revenue two years ago was at least the
--      median product-year revenue (scalar subquery with APPROX_QUANTILES), so tiny
--      sellers do not dominate the list.
--   5. CASE grades severity by total decline.
-- EXPECTED OUTPUT    A list of products (often dozens) with revenue for the last
--                    three years, decline %, and severity, biggest decline first.
-- OPTIMISATION       mart_product_yearly materialises the spine + YoY for the
--                    dashboard; this query is the standalone version.
-- =============================================================================
WITH years AS (
  SELECT DISTINCT EXTRACT(YEAR FROM order_date) AS year FROM sales_analytics.fact_sales
),
product_year AS (
  SELECT product_key, EXTRACT(YEAR FROM order_date) AS year, SUM(sales) AS revenue
  FROM sales_analytics.fact_sales
  GROUP BY product_key, year
),
grid AS (
  SELECT p.product_key, y.year, COALESCE(py.revenue, 0) AS revenue
  FROM sales_analytics.dim_product AS p
  CROSS JOIN years AS y
  LEFT JOIN product_year AS py
    ON py.product_key = p.product_key AND py.year = y.year
),
trend AS (
  SELECT
    product_key,
    year,
    revenue,
    LAG(revenue, 1) OVER (PARTITION BY product_key ORDER BY year) AS revenue_1y_ago,
    LAG(revenue, 2) OVER (PARTITION BY product_key ORDER BY year) AS revenue_2y_ago
  FROM grid
)
SELECT
  p.product_name,
  p.category,
  p.sub_category,
  t.revenue_2y_ago,
  t.revenue_1y_ago,
  t.revenue                                                         AS revenue_latest_year,
  ROUND(SAFE_DIVIDE(t.revenue - t.revenue_2y_ago, t.revenue_2y_ago), 4) AS two_year_change,
  CASE
    WHEN t.revenue = 0                                                       THEN 'Stopped selling'
    WHEN SAFE_DIVIDE(t.revenue - t.revenue_2y_ago, t.revenue_2y_ago) <= -0.5 THEN 'Severe decline'
    ELSE 'Moderate decline'
  END                                                               AS severity
FROM trend AS t
INNER JOIN sales_analytics.dim_product AS p USING (product_key)
WHERE t.year = (SELECT MAX(year) FROM years)
  AND t.revenue < t.revenue_1y_ago
  AND t.revenue_1y_ago < t.revenue_2y_ago
  AND t.revenue_2y_ago >= (
        SELECT APPROX_QUANTILES(revenue, 2)[OFFSET(1)]   -- median product-year revenue
        FROM product_year)
ORDER BY two_year_change, t.revenue_2y_ago DESC;
