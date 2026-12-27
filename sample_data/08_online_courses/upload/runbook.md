# Online course sales pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.enrolments` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_enrolments` -> `fct_course_sales` -> `agg_daily_course_sales`, which feeds the Course Sales Dashboard.

## Definition
Course sales = price paid for enrolments with status paid.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_enrolments` keeps only the latest row for each `enrolment_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_course_sales` on the previous day.
