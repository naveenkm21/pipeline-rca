# Supermarket units sold pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.basket_lines` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_basket_lines` -> `fct_sold_lines` -> `agg_daily_units`, which feeds the Store Dashboard.

## Definition
Units sold = the sum of quantity over sold basket lines (one line can contain several units).

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_basket_lines` keeps only the latest row for each `line_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_units` on the previous day.
