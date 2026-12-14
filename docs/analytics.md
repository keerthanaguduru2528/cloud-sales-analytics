# Analytics Layer

## Marts (`sales_analytics`, rebuilt by `pipeline/run_pipeline.py`, stage `marts`)

| Mart | Grain | Used by | Key columns |
|---|---|---|---|
| `mart_sales_enriched` | order line | all dashboard pages (main source) | every dimension attribute + measures; partitioned by `order_month`, clustered by `order_date, market, category, sub_category` |
| `mart_kpi_monthly` | month | Executive Overview | revenue, profit, orders, AOV, margin, MoM, YoY, running total, YTD, 3-month moving average |
| `mart_product_yearly` | product × year (full grid) | Product Analytics | revenue, profit, units, YoY change, `RANK` in year, `DENSE_RANK` in category, lifetime revenue |
| `mart_region_yearly` | market + region × year | Regional Analytics | revenue, margin, AOV, YoY, share of year, rank |
| `mart_customer_metrics` | customer | Customer Analytics | orders, revenue, AOV, historical CLV, repeat flag, recency, RFM scores and segment |
| `mart_customer_monthly` | month | Customer Analytics | new vs returning customers and revenue, returning share, cumulative customers |

Every mart is reconciled against `fact_sales` by `tests/analytics_tests.sql` (row counts,
exact revenue/profit totals, complete grids, shares summing to 1, each customer "new" once).

## The 15 analytical queries (`sql/analytics/queries/`)

Each file starts with: business question, techniques, step-by-step explanation, expected
output, and optimisation notes. Run them all with `python pipeline/run_queries.py`.
Measured results land in `reports/query_results/` (`SUMMARY.md` + one CSV per query).

| # | Query | Business question | Main techniques |
|---|---|---|---|
| 1 | `q01_revenue_by_month` | Monthly revenue and margin | INNER JOIN, GROUP BY, partition-pruning filter |
| 2 | `q02_revenue_by_region` | Revenue by market/region | JOIN, `SUM(SUM()) OVER ()` share |
| 3 | `q03_top_10_products` | Top 10 products | CTE, aggregate-then-join, LIMIT |
| 4 | `q04_monthly_sales_growth` | Month-over-month growth | `LAG`, `SAFE_DIVIDE`, CASE |
| 5 | `q05_yoy_revenue` | Year-over-year by month | self LEFT JOIN on year − 1 |
| 6 | `q06_customer_lifetime_value` | Most valuable customers | multi-level CTEs, date functions |
| 7 | `q07_average_order_value` | AOV by year and segment | `COUNT(DISTINCT)`, AOV vs line average |
| 8 | `q08_product_ranking` | Top sellers per sub-category | `ROW_NUMBER` vs `RANK` vs `DENSE_RANK`, `QUALIFY` |
| 9 | `q09_running_total_revenue` | Cumulative and YTD revenue | `SUM() OVER` with ROWS frames |
| 10 | `q10_moving_average_sales` | Smoothed daily trend | date spine LEFT JOIN, 7/30-day moving averages |
| 11 | `q11_revenue_contribution` | Pareto 80/20 by sub-category | scalar subquery, cumulative share |
| 12 | `q12_repeat_customers` | Repeat rate and time to 2nd order | `ROW_NUMBER`, `LEAD`, `APPROX_QUANTILES` |
| 13 | `q13_regional_performance` | Growing / declining / loss-making regions | gap-safe `LAG`, `RANK`, CASE tiers |
| 14 | `q14_category_profit` | Profit by category and discount band | CASE bucketing, conditional aggregation |
| 15 | `q15_declining_products` | Products down two years running | CROSS JOIN spine, double `LAG`, median subquery |

## Metric definitions (used consistently everywhere)

| Metric | Definition |
|---|---|
| Revenue | `SUM(sales)`; source sales are net of discount |
| Orders | `COUNT(DISTINCT order_id)` |
| AOV | Revenue ÷ Orders (never `AVG(sales)`, which is the average *line*) |
| Profit margin | `SUM(profit) ÷ SUM(sales)` (ratio of sums, never average of ratios) |
| MoM / YoY growth | (current − previous) ÷ previous; NULL when no previous period |
| New customer (month) | first-ever order falls in that month |
| Historical CLV | total revenue (and profit) per customer to date: descriptive, not predictive |
| Recency | days between a customer's last order and the last order date in the data |
