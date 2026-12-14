-- =============================================================================
-- MODEL 06 - Primary / foreign key constraints (NOT ENFORCED)
-- -----------------------------------------------------------------------------
-- BigQuery does not enforce these, but declaring them (a) documents the model in
-- the schema itself, and (b) lets the optimizer use them (e.g. join elimination).
-- Because they are not enforced, tests/star_schema_tests.sql VERIFIES them.
-- CREATE OR REPLACE TABLE drops constraints, so they are re-added on every build.
-- =============================================================================

ALTER TABLE sales_analytics.dim_date     ADD PRIMARY KEY (date_key)     NOT ENFORCED;
ALTER TABLE sales_analytics.dim_customer ADD PRIMARY KEY (customer_key) NOT ENFORCED;
ALTER TABLE sales_analytics.dim_product  ADD PRIMARY KEY (product_key)  NOT ENFORCED;
ALTER TABLE sales_analytics.dim_region   ADD PRIMARY KEY (region_key)   NOT ENFORCED;
ALTER TABLE sales_analytics.fact_sales   ADD PRIMARY KEY (sales_line_id) NOT ENFORCED;

ALTER TABLE sales_analytics.fact_sales
  ADD CONSTRAINT fk_fact_order_date FOREIGN KEY (order_date_key)
      REFERENCES sales_analytics.dim_date (date_key) NOT ENFORCED,
  ADD CONSTRAINT fk_fact_ship_date  FOREIGN KEY (ship_date_key)
      REFERENCES sales_analytics.dim_date (date_key) NOT ENFORCED,
  ADD CONSTRAINT fk_fact_customer   FOREIGN KEY (customer_key)
      REFERENCES sales_analytics.dim_customer (customer_key) NOT ENFORCED,
  ADD CONSTRAINT fk_fact_product    FOREIGN KEY (product_key)
      REFERENCES sales_analytics.dim_product (product_key) NOT ENFORCED,
  ADD CONSTRAINT fk_fact_region     FOREIGN KEY (region_key)
      REFERENCES sales_analytics.dim_region (region_key) NOT ENFORCED;
