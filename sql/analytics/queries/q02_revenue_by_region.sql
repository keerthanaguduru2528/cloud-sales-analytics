-- =============================================================================
-- Q02 - Revenue by region
-- BUSINESS QUESTION  Which markets and regions generate the most revenue and profit?
-- TECHNIQUES         INNER JOIN fact -> dim_region, GROUP BY on a hierarchy,
--                    window function over an aggregate (SUM(SUM()) OVER ()).
-- STEP BY STEP
--   1. Join each order line to its delivery geography.
--   2. Aggregate revenue and profit per market + region.
--   3. SUM(SUM(f.sales)) OVER () = grand total across all groups, computed after
--      GROUP BY, so each row can show its share without a second query.
-- EXPECTED OUTPUT    One row per market + region combination, highest revenue first,
--                    share_of_revenue summing to 1.0. Expect MORE than 13 rows: the
--                    13 region labels are reused across markets (e.g. 'Central').
-- OPTIMISATION       dim_region is small (~3.8k rows) - BigQuery broadcasts it to
--                    every worker, so the join is cheap.
-- =============================================================================
SELECT
  r.market,
  r.region,
  SUM(f.sales)                                                   AS revenue,
  SUM(f.profit)                                                  AS profit,
  ROUND(SAFE_DIVIDE(SUM(f.profit), SUM(f.sales)), 4)             AS profit_margin,
  ROUND(SAFE_DIVIDE(SUM(f.sales), SUM(SUM(f.sales)) OVER ()), 4) AS share_of_revenue
FROM sales_analytics.fact_sales AS f
INNER JOIN sales_analytics.dim_region AS r
  ON f.region_key = r.region_key
GROUP BY r.market, r.region
ORDER BY revenue DESC;
