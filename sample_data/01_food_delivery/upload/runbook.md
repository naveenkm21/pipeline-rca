# Food delivery orders pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.orders` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_orders` -> `fct_order_value` -> `agg_daily_food_sales`, which feeds the Food Sales Dashboard.

## Definition
Food sales = basket value minus vouchers for delivered orders, in every city zone (centre, suburb and campus).

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_orders` keeps only the latest row for each `order_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_food_sales` on the previous day.
