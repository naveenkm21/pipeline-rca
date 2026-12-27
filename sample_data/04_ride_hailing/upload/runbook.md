# Ride hailing fares pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.trips` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_trips` -> `fct_trip_fares` -> `agg_daily_fares`, which feeds the Fares Dashboard.

## Definition
Ride fares = fare amounts of all completed trips, including trips by new drivers without a rating.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_trips` keeps only the latest row for each `trip_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_fares` on the previous day.
