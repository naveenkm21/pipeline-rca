# Airline ticket sales pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.bookings` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
`stg_bookings` -> `int_booking_routes` -> `fct_ticket_sales` -> `agg_daily_ticket_sales`, which feeds the Ticket Sales Dashboard.

## Definition
Ticket sales = sum of ticket prices for confirmed bookings.

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `stg_bookings` keeps only the latest row for each `booking_id`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `agg_daily_ticket_sales` on the previous day.
