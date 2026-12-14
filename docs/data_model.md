# Data Model: Star Schema (`sales_analytics`)

```mermaid
erDiagram
    fact_sales }o--|| dim_date     : "order_date_key"
    fact_sales }o--|| dim_date     : "ship_date_key"
    fact_sales }o--|| dim_customer : "customer_key"
    fact_sales }o--|| dim_product  : "product_key"
    fact_sales }o--|| dim_region   : "region_key"

    fact_sales {
        INT64 sales_line_id PK "source row_id"
        STRING order_id "degenerate dimension"
        DATE order_date "cluster key 1"
        INT64 order_month "partition key (YYYYMM)"
        INT64 order_date_key FK
        INT64 ship_date_key FK
        INT64 customer_key FK
        INT64 product_key FK
        INT64 region_key FK
        STRING ship_mode
        STRING order_priority
        INT64 quantity
        NUMERIC sales
        NUMERIC discount
        NUMERIC profit
        NUMERIC shipping_cost
        NUMERIC gross_sales
        NUMERIC discount_amount
        INT64 days_to_ship
        BOOL is_loss
    }
    dim_date {
        INT64 date_key PK "YYYYMMDD"
        DATE full_date
        INT64 year
        INT64 quarter
        INT64 month
        STRING year_month
        INT64 iso_week
        BOOL is_weekend
        DATE same_date_last_year
    }
    dim_customer {
        INT64 customer_key PK
        STRING customer_id "natural key"
        STRING customer_name
        STRING segment
        DATE first_order_date
        DATE last_order_date
        BOOL segment_changed
    }
    dim_product {
        INT64 product_key PK
        STRING product_nk "product_id|product_name"
        STRING product_id
        STRING product_name
        STRING category
        STRING sub_category
        BOOL shared_product_id
    }
    dim_region {
        INT64 region_key PK
        STRING market
        STRING region
        STRING country
        STRING state
        STRING city
    }
```

## Grain and keys

| Table | Grain | Primary key | Natural key | Build |
|---|---|---|---|---|
| `fact_sales` | one order line | `sales_line_id` | source `row_id` | `05_fact_sales.sql` |
| `dim_date` | one calendar day, 2011-01-01 → 2015-12-31, gap-free | `date_key` (YYYYMMDD) | date | `01_dim_date.sql` |
| `dim_customer` | one customer | `customer_key` | `customer_id` | `02_dim_customer.sql` |
| `dim_product` | one product | `product_key` | `product_id` + `product_name` (ADR-002) | `03_dim_product.sql` |
| `dim_region` | one delivery location | `region_key` | market › region › country › state › city | `04_dim_region.sql` |

* **Surrogate keys** are `FARM_FINGERPRINT` hashes of natural keys, defined once as UDFs
  (`00_key_functions.sql`). They are stable across rebuilds, and the fact computes its
  foreign keys without lookup joins.
* **Constraints** are declared `NOT ENFORCED` (`06_constraints.sql`) and **verified** by
  `tests/star_schema_tests.sql`: uniqueness, no orphans, completeness, totals.
* **Why the grain is the order line, not order + product:** 76 source lines repeat a
  product within one order with different values. Both are real sales.
* **Dimension history:** SCD Type 1 (latest attributes). Changes are flagged
  (`segment_changed`, `shared_product_id`) rather than hidden.
* **Additive measures only** are stored. Margin %, AOV and growth are computed from sums
  at query time.

## Physical design of `fact_sales` (ADR-005)

| Setting | Value | Why |
|---|---|---|
| Partitioning | `RANGE_BUCKET(order_month, GENERATE_ARRAY(201101, 201601, 1))` | Monthly partitions. Integer-range, because the sandbox expires time-unit partitions 60 days after their date value. |
| Clustering | `order_date, region_key, product_key` | Date-range filters, then the dashboard's region/product filters |
| Production alternative | `PARTITION BY DATE_TRUNC(order_date, MONTH)` | With billing enabled there is no forced partition expiration |

Queries get partition pruning by filtering on `order_month`
(e.g. `WHERE order_month BETWEEN 201401 AND 201412`). Filters on `order_date` benefit
from clustering (block pruning).
