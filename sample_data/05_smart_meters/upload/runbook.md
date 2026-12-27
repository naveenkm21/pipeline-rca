# Smart meter energy readings pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.readings` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_readings` -> `fct_consumption` -> `agg_daily_consumption`, which feeds the Energy Dashboard.

## Definition
Energy consumption is reported in kWh. The source must deliver energy_used in kWh.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_readings` keeps only the latest row for each `reading_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_consumption` on the previous day.
