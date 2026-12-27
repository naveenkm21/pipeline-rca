# Video streaming watch time pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.plays` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_plays` -> `fct_play_sessions` -> `agg_daily_watch_time`, which feeds the Audience Dashboard.

## Definition
Watch time = minutes watched across all plays that did not error, counting each play once.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_plays` keeps only the latest row for each `play_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_watch_time` on the previous day.
