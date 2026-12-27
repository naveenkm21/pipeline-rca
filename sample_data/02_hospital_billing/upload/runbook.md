# Hospital visits and billing pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.visits` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_visits` -> `int_visit_charges` -> `fct_visit_billing` -> `agg_daily_billing`, which feeds the Billing Dashboard.

## Definition
Hospital billing = sum of charge amounts for closed visits.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_visits` keeps only the latest row for each `visit_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_billing` on the previous day.
