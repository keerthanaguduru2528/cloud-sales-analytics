# Looker Studio Dashboard: Sales Performance

**Live report:** _add the public link here after publishing_
**Built on:** BigQuery `cloud-sales-analytics-zl` (asia-south1) · refreshed weekly by GitHub Actions

## 1. Data sources

| Data source (in Looker Studio) | BigQuery object | Grain | Affected by report filters? |
|---|---|---|---|
| **Sales (enriched)**: main source | `sales_analytics.mart_sales_enriched` | order line | **Yes**: date, market, region, category, product |
| KPI monthly | `sales_analytics.mart_kpi_monthly` | month | No (company totals) |
| Product yearly | `sales_analytics.mart_product_yearly` | product × year | No (has its own year filter) |
| Region yearly | `sales_analytics.mart_region_yearly` | market+region × year | No |
| Customer metrics | `sales_analytics.mart_customer_metrics` | customer (lifetime) | No |
| Customer monthly | `sales_analytics.mart_customer_monthly` | month | No |
| Data freshness | `sales_dq.v_data_freshness` | 1 row | No |

**Design rule:** Looker Studio filter controls only affect charts built on the same data
source. Every chart that must respond to the filters uses **Sales (enriched)**. Charts on
other sources carry the subtitle *"Company total, not affected by filters"*.

**Connection settings (every source):** Data credentials = **Owner's credentials**, so viewers
need no BigQuery access. Data freshness = **12 hours** (data changes weekly; caching avoids
repeat queries).

## 2. Calculated fields (on **Sales (enriched)**)

Create in *Resource → Manage added data sources → Edit → Add a field*. Ratios are computed
from sums, never averaged per line.

| Field name | Formula | Type |
|---|---|---|
| Revenue | `SUM(sales)` | Number → Currency (USD) |
| Profit | `SUM(profit)` | Number → Currency (USD) |
| Orders | `COUNT_DISTINCT(order_id)` | Number |
| Customers | `COUNT_DISTINCT(customer_id)` | Number |
| Units | `SUM(quantity)` | Number |
| AOV | `SUM(sales) / COUNT_DISTINCT(order_id)` | Number → Currency (USD) |
| Profit Margin | `SUM(profit) / SUM(sales)` | Number → Percent |
| Loss Line Share | `SUM(CASE WHEN is_loss THEN 1 ELSE 0 END) / COUNT(sales_line_id)` | Number → Percent |

Field types to check: `order_date` = **Date (YYYYMMDD)**; `country` = **Geo → Country**;
`order_month` and `order_year` = Number with **no aggregation** (they are labels).

## 3. Report-wide settings

- *File → Report settings → Date range dimension* = `order_date`.
- **Default date range = 1 Jan 2014 – 31 Dec 2014** (custom). The data is historical (2011–2014);
  "Last 28 days" would show nothing. A 2014 default also lets scorecards show YoY vs 2013.
- Filter controls placed on page 1, then **right-click → Make report-level** so they appear
  on every page: **Date range** · **Market** · **Region** · **Category** · **Product**
  (`product_name`, searchable drop-down).
- Theme: one accent colour for revenue, one for profit; red only for losses/negatives.
- Header on each page: title, one-line description, data-freshness tile (top right).

## 4. Pages

### Page 1: Executive Overview
```
┌──────────────────────────────────────────────────────────────────────┐
│ Sales Performance: Executive Overview                    [Freshness] │
│ [Date range] [Market] [Region] [Category] [Product]                  │
├────────────┬────────────┬────────────┬────────────┬────────────┤
│ Revenue    │ Orders     │ AOV        │ Profit     │ Margin     │  ← scorecards, Δ vs previous year
├────────────┴────────────┴────────────┴────────────┴────────────┤
│ Monthly revenue trend (this period vs previous year)               │  ← time series
├──────────────────────────────────┬─────────────────────────────────┤
│ Revenue & profit by year         │ YoY revenue growth by month     │
│ (column chart)                   │ (company total, unfiltered)     │
└──────────────────────────────────┴─────────────────────────────────┘
```
| Chart | Source | Dimension | Metric(s) | Settings |
|---|---|---|---|---|
| 5 scorecards | Sales (enriched) | – | Revenue · Orders · AOV · Profit · Profit Margin | Comparison date range: **Previous year** (shows Δ %) |
| Monthly revenue trend | Sales (enriched) | `order_date` (granularity **Year Month**) | Revenue | Comparison date range: Previous year |
| Revenue & profit by year | Sales (enriched) | `order_year` | Revenue, Profit | Column chart, sort `order_year` asc |
| YoY revenue growth | KPI monthly | `month_start_date` (Year Month) | `yoy_growth` (Percent) | Column chart; subtitle "Company total, not affected by filters" |

### Page 2: Product Analytics
| Chart | Source | Dimension | Metric(s) | Settings |
|---|---|---|---|---|
| Top 10 products | Sales (enriched) | `product_name` | Revenue | Bar, sort Revenue desc, **10 bars** |
| Revenue by category | Sales (enriched) | `category` | Revenue | Donut |
| Profitability by sub-category | Sales (enriched) | `sub_category` | Revenue, Profit, Profit Margin | Table, sort Profit asc (loss-makers first), heatmap on Profit Margin |
| Product performance ranking | Sales (enriched) | `product_name`, `category` | Revenue, Profit, Units, Orders | Table with row numbers, sort Revenue desc, 25 rows/page |
| Declining products | Product yearly | `product_name`, `category` | `prev_year_revenue`, `revenue`, `yoy_change` | Table, filter `year = 2014` AND `yoy_change < 0`, sort `yoy_change` asc; subtitle "2014 vs 2013, not affected by filters" |

### Page 3: Regional Analytics
| Chart | Source | Dimension | Metric(s) | Settings |
|---|---|---|---|---|
| Revenue map | Sales (enriched) | `country` (Geo → Country) | Revenue | Geo chart (filled map) |
| Revenue by market/region | Sales (enriched) | `market`, `region` | Revenue | Bar, sort desc |
| Orders by region | Sales (enriched) | `region` | Orders | Bar |
| Regional performance comparison | Sales (enriched) | `market`, `region` | Revenue, Profit, Profit Margin, Orders, AOV | Table, heatmap on Profit Margin |
| Regional growth (YoY) | Region yearly | `market`, `region` | `yoy_growth` (Percent), `revenue` | Table, filter `year = 2014`, sort `yoy_growth` desc; subtitle "2014 vs 2013, not affected by filters" |

### Page 4: Customer Analytics
| Chart | Source | Dimension | Metric(s) | Settings |
|---|---|---|---|---|
| New vs returning customers | Customer monthly | `month_start_date` (Year Month) | `new_customers`, `returning_customers` | Stacked column; subtitle "not affected by filters" |
| Repeat purchase trend | Customer monthly | `month_start_date` (Year Month) | `returning_customer_share` (Percent) | Line |
| Customer segmentation (RFM) | Customer metrics | `rfm_segment` | Record Count | Donut |
| Revenue by RFM segment | Customer metrics | `rfm_segment` | `revenue` (Sum) | Bar, sort desc |
| Top 20 customers by lifetime value | Customer metrics | `customer_name`, `segment` | `historical_clv_revenue`, `orders`, `aov` | Table, sort CLV desc, 20 rows |
| Revenue by customer segment | Sales (enriched) | `segment` | Revenue, Customers, AOV | Bar (responds to filters) |

## 5. Data-freshness tile
Source **Data freshness** → table chart, no header row, columns `freshness_status`,
`last_loaded_at`; conditional formatting: green if `FRESH`, red if `STALE`/`NO DATA`.

## 6. Consistency test (dashboard vs warehouse)
1. Run `dashboards/kpi_reference.sql` (command in the file header).
2. Set the dashboard date range to **1 Jan 2011 – 31 Dec 2014**, clear all filters.
3. Revenue, Orders, AOV, Profit and Margin scorecards must equal the `ALL (2011-2014)` row.
4. Set the date range to 2014: values must equal the `2014` row, and the scorecard Δ % for
   Revenue must equal `yoy_revenue_growth_pct` for 2014.
5. Record the result (date, pass/fail) below.

| Date | Check | Result |
|---|---|---|
| | Full-period KPIs match `ALL` row | |
| | 2014 KPIs + YoY match `2014` row | |

## 7. Publishing
*Share → Manage access → "Anyone on the internet with the link can view"* (data credentials
stay the owner's). Copy the link into this file and the README. Save one screenshot per page
to `dashboards/screenshots/` (`01_executive.png` … `04_customer.png`).
