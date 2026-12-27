# Extra sample datasets

Eight **synthetic** pipelines from different domains. None of it is real company, patient or customer data.
Each has one injected fault, except the last, where nothing is broken.

## How to use one

1. Open the app and go to **Pipeline explorer → New pipeline**.
2. Type a name, then add **every file** from that dataset's `upload` folder (Ctrl+A in the file picker). Click **Create**.
3. Go to **New investigation**, choose the pipeline, and paste the title, description and dates below. Leave the metric on "Infer from description".
4. Click **Start investigation**, then compare the result with the answer key at the bottom.

Upload only the `upload` folder. `samples.json` contains the answers.

## Incidents to paste

### Food delivery orders

Folder: `sample_data/01_food_delivery/upload` (16 files)

- **Title:** Food Sales down 18% on Dec 4
- **Description:** Food Sales on the dashboard dropped by 18% compared with yesterday (Dec 4 vs Dec 3). The operations team reports normal order volumes and no outage.
- **Period start:** 2026-12-03
- **Period end:** 2026-12-04

### Hospital visits and billing

Folder: `sample_data/02_hospital_billing/upload` (19 files)

- **Title:** Hospital Billing down 46% on Nov 18
- **Description:** Hospital Billing on the dashboard dropped by 46% compared with yesterday (Nov 18 vs Nov 17). Reception says the wards were as busy as on any other day.
- **Period start:** 2026-11-17
- **Period end:** 2026-11-18

### Video streaming watch time

Folder: `sample_data/03_video_streaming/upload` (16 files)

- **Title:** Watch Time up 54% on Dec 12
- **Description:** Watch Time on the dashboard increased by 54% compared with yesterday (Dec 12 vs Dec 11). There was no big premiere or live event that day.
- **Period start:** 2026-12-11
- **Period end:** 2026-12-12

### Ride hailing fares

Folder: `sample_data/04_ride_hailing/upload` (16 files)

- **Title:** Ride Fares down 26% on Nov 26
- **Description:** Ride Fares on the dashboard dropped by 26% compared with yesterday (Nov 26 vs Nov 25). The app was up all day and drivers did not report fewer rides.
- **Period start:** 2026-11-25
- **Period end:** 2026-11-26

### Smart meter energy readings

Folder: `sample_data/05_smart_meters/upload` (16 files)

- **Title:** Energy Consumption up 101482% on Dec 8
- **Description:** Energy Consumption on the dashboard increased by 101482% compared with yesterday (Dec 8 vs Dec 7). The weather was normal and the grid operator saw no change in load.
- **Period start:** 2026-12-07
- **Period end:** 2026-12-08

### Airline ticket sales

Folder: `sample_data/06_airline_tickets/upload` (19 files)

- **Title:** Ticket Sales dashboard not updated
- **Description:** The ticket sales dashboard has not updated. There is no figure for Nov 30 and the latest value shown is from Nov 29.
- **Period start:** 2026-11-29
- **Period end:** 2026-11-30

### Supermarket units sold

Folder: `sample_data/07_supermarket_units/upload` (16 files)

- **Title:** Units Sold down 55% on Dec 15
- **Description:** Units Sold on the dashboard dropped by 55% compared with yesterday (Dec 15 vs Dec 14). Store managers say tills were as busy as usual.
- **Period start:** 2026-12-14
- **Period end:** 2026-12-15

### Online course sales

Folder: `sample_data/08_online_courses/upload` (16 files)

- **Title:** Course Sales down 28% on Dec 21
- **Description:** Course Sales on the dashboard dropped by 28% compared with yesterday (Dec 21 vs Dec 20). Please check whether the pipeline is broken.
- **Period start:** 2026-12-20
- **Period end:** 2026-12-21

## Answer key

| Dataset | Injected fault | Where | App result on 2026-12-27 |
|---|---|---|---|
| Food delivery orders | filter change | `fct_order_value` | Correct: confirmed |
| Hospital visits and billing | missing data | `raw_visits` | Correct: confirmed |
| Video streaming watch time | duplicate records | `stg_plays` | Correct: confirmed |
| Ride hailing fares | join change | `fct_trip_fares` | Correct: confirmed |
| Smart meter energy readings | schema change | `raw_readings` | Correct: confirmed |
| Airline ticket sales | pipeline failure | `agg_daily_ticket_sales` | Correct: confirmed |
| Supermarket units sold | aggregation change | `agg_daily_units` | Correct: confirmed |
| Online course sales | none (sales really fell) | - | Correct: inconclusive, no fault claimed |

Tested through the app's API in full mode, with BGE embeddings and no LLM: all 8 as expected. These datasets
were written for demonstration, so this is not an accuracy measurement and is separate from `docs/EVALUATION.md`.

**Smart meters** needs the source-path fix in `backend/app/agents/dependency_discovery.py`. Before it, the app traced the lookup
table `raw_meters` instead of `raw_readings` and reported the cause as inconclusive. If you use Docker, rebuild first:
`docker compose up -d --build`.

## Regenerate

The files are deterministic. To rebuild them, or after editing a domain in `generate_samples.py`, run this from the project root:

    backend\.venv\Scripts\python sample_data\generate_samples.py
