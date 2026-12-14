-- =============================================================================
-- Q14 - Category-wise profit analysis (and the effect of discounts)
-- BUSINESS QUESTION  Where do we make or lose money, and how do discounts drive losses?
-- TECHNIQUES         JOIN, CASE to bucket discounts, conditional aggregation,
--                    GROUPING by a derived column, ratio-of-sums margins.
-- STEP BY STEP
--   1. Join lines to products for category / sub-category.
--   2. CASE buckets each line's discount: none, 1-20%, 21-40%, >40%.
--   3. For every category x discount band: revenue, profit, margin, and the share of
--      lines sold at a loss (COUNTIF(is_loss) / COUNT(*)).
-- EXPECTED OUTPUT    Up to 12 rows (3 categories x 4 bands). Typical pattern in this
--                    dataset family: margin falls as the discount band rises, with
--                    the highest bands loss-making. Verify against your own output.
-- OPTIMISATION       is_loss and discount are precomputed/stored on the fact, so no
--                    per-query recalculation is needed.
-- =============================================================================
SELECT
  p.category,
  CASE
    WHEN f.discount = 0     THEN '1. No discount'
    WHEN f.discount <= 0.20 THEN '2. 1-20%'
    WHEN f.discount <= 0.40 THEN '3. 21-40%'
    ELSE                         '4. Over 40%'
  END                                                    AS discount_band,
  COUNT(*)                                               AS order_lines,
  SUM(f.sales)                                           AS revenue,
  SUM(f.profit)                                          AS profit,
  ROUND(SAFE_DIVIDE(SUM(f.profit), SUM(f.sales)), 4)     AS profit_margin,
  ROUND(SAFE_DIVIDE(COUNTIF(f.is_loss), COUNT(*)), 4)    AS share_of_loss_lines
FROM sales_analytics.fact_sales AS f
INNER JOIN sales_analytics.dim_product AS p USING (product_key)
GROUP BY p.category, discount_band
ORDER BY p.category, discount_band;
