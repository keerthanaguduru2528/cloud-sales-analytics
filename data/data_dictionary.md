# Data Dictionary: Global Superstore (raw source)

**Source:** Kaggle, Global Superstore dataset (fictional retailer, orders 2011–2014).
**Grain:** one row = one product line within one customer order.
**Landing contract:** CSV with header row, validated by `ingestion/validate_data.py`, loaded
with values unchanged (all STRING) into `sales_raw.raw_global_superstore`, partitioned by
`_ingest_date`, plus lineage columns `_ingest_date, _source_file, _source_sha256, _loaded_at`.

> The *Profiling results* columns are filled from `reports/global_superstore_profile.md`
> after running `ingestion/validate_data.py` on the real file. Values are measured, not assumed.

| Canonical column | Target type | Business meaning | Expected DQ rule | Profiling result (nulls / distinct) |
|---|---|---|---|---|
| row_id | INT64 | Source line number (not a business key) | Unique | |
| order_id | STRING | Order identifier | Not null | |
| order_date | DATE | Date the order was placed | Parseable; not in future | |
| ship_date | DATE | Date the order shipped | Parseable; ≥ order_date | |
| ship_mode | STRING | Shipping service level | Consistent labels | |
| customer_id | STRING | Customer identifier | Not null | |
| customer_name | STRING | Customer full name | One name per ID (checked) | |
| segment | STRING | Consumer / Corporate / Home Office | Consistent labels | |
| city / state / country | STRING | Delivery geography | Not null | |
| postal_code | STRING | Postal code | Mostly null outside the US; expected | |
| market | STRING | Commercial market (e.g. APAC, EU) | Consistent labels | |
| region | STRING | Sales region within market | Consistent labels | |
| product_id | STRING | Product identifier | Not null; one name per ID (checked) | |
| category / sub_category | STRING | Product hierarchy | Consistent labels | |
| product_name | STRING | Product description | Not null | |
| sales | NUMERIC | Line revenue after discount | > 0 | |
| quantity | INT64 | Units sold | > 0 | |
| discount | NUMERIC | Discount fraction (0.2 = 20%) | Between 0 and 1 | |
| profit | NUMERIC | Line profit; **negative = legitimate loss** | Numeric (sign not checked) | |
| shipping_cost | NUMERIC | Shipping cost for the line | ≥ 0 | |
| order_priority | STRING | Low / Medium / High / Critical | Consistent labels | |

## Measured facts (fill after profiling)

- Row count:
- Order date range:
- Date format detected:
- File encoding:
- Extra columns in this copy:
- Product IDs mapping to >1 name:
- Customer IDs mapping to >1 name:
