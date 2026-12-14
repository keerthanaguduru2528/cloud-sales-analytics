-- =============================================================================
-- Q11 - Revenue contribution percentage (Pareto analysis)
-- BUSINESS QUESTION  Which sub-categories make up most of our revenue? (80/20 check)
-- TECHNIQUES         CTE, scalar subquery for the grand total, cumulative window,
--                    CASE classification.
-- STEP BY STEP
--   1. CTE: revenue per category / sub-category.
--   2. Share = sub-category revenue / grand total. The total comes from a scalar
--      subquery (shown deliberately; SUM() OVER () is the window alternative).
--   3. Cumulative share in descending revenue order.
--   4. CASE: sub-categories inside the first 80% of revenue are the "A" class.
-- EXPECTED OUTPUT    17 rows; contribution_pct sums to 100; cumulative_pct reaches
--                    100 on the last row.
-- OPTIMISATION       The subquery is evaluated once, not per row.
-- =============================================================================
WITH sub_category_revenue AS (
  SELECT
    p.category,
    p.sub_category,
    SUM(f.sales) AS revenue
  FROM sales_analytics.fact_sales AS f
  INNER JOIN sales_analytics.dim_product AS p USING (product_key)
  GROUP BY p.category, p.sub_category
)
SELECT
  category,
  sub_category,
  revenue,
  ROUND(100 * revenue / (SELECT SUM(sales) FROM sales_analytics.fact_sales), 2) AS contribution_pct,
  ROUND(100 * SUM(revenue) OVER (ORDER BY revenue DESC
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
            / SUM(revenue) OVER (), 2)                                        AS cumulative_pct,
  CASE
    WHEN SUM(revenue) OVER (ORDER BY revenue DESC
                            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         - revenue < 0.8 * SUM(revenue) OVER () THEN 'A - top 80%'
    ELSE 'B - remaining 20%'
  END                                                                         AS pareto_class
FROM sub_category_revenue
ORDER BY revenue DESC;
