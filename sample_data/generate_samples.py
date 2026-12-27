"""Generate upload-ready SYNTHETIC datasets from eight different domains.

Every dataset is a small dbt-style pipeline with one injected fault (or, for the control, none):
raw and model tables as CSV, manifest, test results, git history, OpenLineage events, logs, schema
snapshots and a runbook. Nothing here is real company, patient or customer data.

    backend\\.venv\\Scripts\\python sample_data\\generate_samples.py

Writes sample_data/<dataset>/upload/* (the files to upload) and sample_data/samples.json (incident text
and the injected fault, which are deliberately kept OUT of the upload folder). Output is deterministic.
"""
from __future__ import annotations

import csv
import datetime as dt
import difflib
import hashlib
import json
import random
import re
import shutil
import sys
import uuid
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
from app.graph.sql_analysis import compile_dbt_sql  # noqa: E402

HISTORY_DAYS = 21


def dedup(key: str) -> str:
    return f"qualify row_number() over (partition by {key} order by _loaded_at desc) = 1\n"


def ref(m: str) -> str:
    return "{{ ref('" + m + "') }}"


def src(t: str) -> str:
    return "{{ source('raw', '" + t + "') }}"


# ============================================================================ the eight domains
# event: main raw table. value: numeric column(s) that feed the metric. row(): domain columns of one event.
# models: ordered (key, display name, type, sql). fault: what is injected, and where.

def domains() -> list[dict]:
    return [
        # ------------------------------------------------------------------ 1. filter change
        dict(
            id="01_food_delivery", project="food_delivery", title="Food delivery orders", date=dt.date(2026, 12, 4), seed=101,
            event="orders", pk="order_id", ts="ordered_at", per_day=430, value=["basket_value"],
            row=lambda r: dict(restaurant_id=f"R{r.randrange(180):03d}", basket_value=round(r.uniform(9, 62), 2),
                               voucher_value=r.choice([0, 0, 0, 2, 5]), city_zone=r.choices(["centre", "suburb", "campus"], [46, 32, 22])[0],
                               order_status=r.choices(["delivered", "cancelled", "refunded"], [90, 7, 3])[0]),
            dims={"restaurants": ("restaurant_id", 180, "R{:03d}", lambda r: dict(cuisine=r.choice(["indian", "italian", "thai", "burger"]),
                                                                                partner_tier=r.choice(["gold", "silver"])))},
            side=("courier_shifts", "shift_id", "hours_worked"),
            models=[
                ("stg_orders", "Cleaned Orders", "staging", f"""select
    order_id,
    restaurant_id,
    cast(ordered_at as date) as event_date,
    basket_value,
    voucher_value,
    city_zone,
    lower(trim(order_status)) as order_status
from {src('orders')}
{dedup('order_id')}"""),
                ("dim_restaurants", "Restaurant Dimension", "staging", f"""select
    restaurant_id,
    cuisine,
    partner_tier
from {src('restaurants')}
"""),
                ("fct_order_value", "Order Value", "transformation", f"""select
    o.order_id,
    o.event_date,
    o.restaurant_id,
    r.cuisine,
    o.city_zone,
    o.basket_value - o.voucher_value as order_value
from {ref('stg_orders')} as o
left join {ref('dim_restaurants')} as r
    on o.restaurant_id = r.restaurant_id
where o.order_status = 'delivered'
"""),
                ("agg_daily_food_sales", "Daily Food Sales", "aggregate", f"""select
    event_date,
    sum(order_value) as food_sales,
    count(*) as delivered_orders
from {ref('fct_order_value')}
group by event_date
"""),
            ],
            metric=("Food Sales", "food_sales", ["food sales", "delivery sales", "order value"]), dashboard="food_sales_dashboard",
            old_change=("fct_order_value", "    r.cuisine,\n", "", "fct_order_value: add cuisine to the fact table"),
            fault=dict(type="filter_change", asset="fct_order_value", old="where o.order_status = 'delivered'\n",
                       new="where o.order_status = 'delivered'\n    and o.city_zone <> 'campus'\n",
                       message="fct_order_value: tidy up pilot zone handling"),
            context="The operations team reports normal order volumes and no outage.",
            definition="Food sales = basket value minus vouchers for delivered orders, in every city zone (centre, suburb and campus).",
        ),
        # ------------------------------------------------------------------ 2. missing data
        dict(
            id="02_hospital_billing", project="hospital_billing", title="Hospital visits and billing", date=dt.date(2026, 11, 18), seed=202,
            event="visits", pk="visit_id", ts="checked_in_at", per_day=360, value=["charge_amount"],
            row=lambda r: dict(department_id=f"DEP{r.randrange(12):02d}", insurer_id=f"INS{r.randrange(8):02d}",
                               charge_amount=round(r.uniform(40, 620), 2), visit_type=r.choices(["outpatient", "emergency", "inpatient"], [68, 21, 11])[0],
                               visit_status=r.choices(["closed", "open", "voided"], [91, 6, 3])[0]),
            dims={"departments": ("department_id", 12, "DEP{:02d}", lambda r: dict(department_name=r.choice(["cardiology", "radiology", "paediatrics", "surgery"]))),
                  "insurers": ("insurer_id", 8, "INS{:02d}", lambda r: dict(coverage_rate=r.choice([0.7, 0.8, 0.9])))},
            side=("staff_rota", "rota_id", "staff_hours"),
            models=[
                ("stg_visits", "Cleaned Visits", "staging", f"""select
    visit_id,
    department_id,
    insurer_id,
    cast(checked_in_at as date) as event_date,
    charge_amount,
    visit_type,
    lower(trim(visit_status)) as visit_status
from {src('visits')}
{dedup('visit_id')}"""),
                ("dim_departments", "Department Dimension", "staging", f"select\n    department_id,\n    department_name\nfrom {src('departments')}\n"),
                ("dim_insurers", "Insurer Dimension", "staging", f"select\n    insurer_id,\n    coverage_rate\nfrom {src('insurers')}\n"),
                ("int_visit_charges", "Visit Charges with Coverage", "transformation", f"""select
    v.visit_id,
    v.event_date,
    v.department_id,
    v.charge_amount,
    i.coverage_rate,
    v.visit_type
from {ref('stg_visits')} as v
left join {ref('dim_insurers')} as i
    on v.insurer_id = i.insurer_id
where v.visit_status = 'closed'
"""),
                ("fct_visit_billing", "Visit Billing", "transformation", f"""select
    c.visit_id,
    c.event_date,
    d.department_name,
    c.visit_type,
    c.charge_amount as billed_amount
from {ref('int_visit_charges')} as c
left join {ref('dim_departments')} as d
    on c.department_id = d.department_id
"""),
                ("agg_daily_billing", "Daily Billing", "aggregate", f"""select
    event_date,
    sum(billed_amount) as total_billed,
    count(*) as billed_visits
from {ref('fct_visit_billing')}
group by event_date
"""),
            ],
            metric=("Hospital Billing", "total_billed", ["billing", "billed amount", "hospital charges"]), dashboard="billing_dashboard",
            old_change=("fct_visit_billing", "    c.visit_type,\n", "", "fct_visit_billing: expose visit type"),
            fault=dict(type="missing_data", asset="raw_visits", lost=[2, 4]),
            context="Reception says the wards were as busy as on any other day.",
            definition="Hospital billing = sum of charge amounts for closed visits.",
        ),
        # ------------------------------------------------------------------ 3. duplicate records
        dict(
            id="03_video_streaming", project="video_streaming", title="Video streaming watch time", date=dt.date(2026, 12, 12), seed=303,
            event="plays", pk="play_id", ts="started_at", per_day=520, value=["minutes_watched"],
            row=lambda r: dict(video_id=f"V{r.randrange(240):03d}", minutes_watched=round(r.uniform(3, 95), 1),
                               device=r.choices(["tv", "phone", "web"], [44, 38, 18])[0],
                               play_status=r.choices(["finished", "partial", "errored"], [55, 41, 4])[0]),
            dims={"videos": ("video_id", 240, "V{:03d}", lambda r: dict(genre=r.choice(["drama", "comedy", "sport", "documentary"])))},
            side=("ad_impressions", "impression_id", "impression_count"),
            models=[
                ("stg_plays", "Cleaned Plays", "staging", f"""select
    play_id,
    video_id,
    cast(started_at as date) as event_date,
    minutes_watched,
    device,
    lower(trim(play_status)) as play_status
from {src('plays')}
{dedup('play_id')}"""),
                ("dim_videos", "Video Dimension", "staging", f"select\n    video_id,\n    genre\nfrom {src('videos')}\n"),
                ("fct_play_sessions", "Play Sessions", "transformation", f"""select
    p.play_id,
    p.event_date,
    p.device,
    v.genre,
    p.minutes_watched
from {ref('stg_plays')} as p
left join {ref('dim_videos')} as v
    on p.video_id = v.video_id
where p.play_status <> 'errored'
"""),
                ("agg_daily_watch_time", "Daily Watch Time", "aggregate", f"""select
    event_date,
    sum(minutes_watched) as watch_minutes,
    count(*) as play_count
from {ref('fct_play_sessions')}
group by event_date
"""),
            ],
            metric=("Watch Time", "watch_minutes", ["watch time", "minutes watched", "viewing time"]), dashboard="audience_dashboard",
            old_change=("fct_play_sessions", "    v.genre,\n", "", "fct_play_sessions: add genre"),
            fault=dict(type="duplicate_records", asset="stg_plays", old=dedup("play_id"), new="",
                       message="stg_plays: simplify model, window function was slow"),
            context="There was no big premiere or live event that day.",
            definition="Watch time = minutes watched across all plays that did not error, counting each play once.",
        ),
        # ------------------------------------------------------------------ 4. join change
        dict(
            id="04_ride_hailing", project="ride_hailing", title="Ride hailing fares", date=dt.date(2026, 11, 26), seed=404,
            event="trips", pk="trip_id", ts="requested_at", per_day=460, value=["fare_amount"],
            row=lambda r: dict(driver_id=f"D{r.randrange(600):04d}", fare_amount=round(r.uniform(4, 48), 2),
                               ride_class=r.choices(["economy", "comfort", "xl"], [70, 21, 9])[0],
                               trip_status=r.choices(["completed", "cancelled"], [88, 12])[0]),
            dims={"drivers": ("driver_id", 600, "D{:04d}", lambda r: dict(home_city=r.choice(["Leeds", "York", "Hull"]),
                                                                        rating=None if r.random() < 0.29 else round(r.uniform(3.6, 5), 2)))},
            side=("fuel_prices", "price_id", "price_per_litre"),
            models=[
                ("stg_trips", "Cleaned Trips", "staging", f"""select
    trip_id,
    driver_id,
    cast(requested_at as date) as event_date,
    fare_amount,
    ride_class,
    lower(trim(trip_status)) as trip_status
from {src('trips')}
{dedup('trip_id')}"""),
                ("dim_rated_drivers", "Rated Drivers", "staging", f"""-- new drivers have no rating yet and are not in this table
select
    driver_id,
    home_city,
    rating
from {src('drivers')}
where rating is not null
"""),
                ("fct_trip_fares", "Trip Fares", "transformation", f"""select
    t.trip_id,
    t.event_date,
    t.ride_class,
    d.home_city,
    d.rating,
    t.fare_amount
from {ref('stg_trips')} as t
left join {ref('dim_rated_drivers')} as d
    on t.driver_id = d.driver_id
where t.trip_status = 'completed'
"""),
                ("agg_daily_fares", "Daily Fares", "aggregate", f"""select
    event_date,
    sum(fare_amount) as total_fares,
    count(*) as completed_trips
from {ref('fct_trip_fares')}
group by event_date
"""),
            ],
            metric=("Ride Fares", "total_fares", ["fares", "fare income", "trip fares"]), dashboard="fares_dashboard",
            old_change=("fct_trip_fares", "    d.rating,\n", "", "fct_trip_fares: include driver rating"),
            fault=dict(type="join_change", asset="fct_trip_fares", old="left join", new="inner join",
                       message="fct_trip_fares: speed up driver lookup"),
            context="The app was up all day and drivers did not report fewer rides.",
            definition="Ride fares = fare amounts of all completed trips, including trips by new drivers without a rating.",
        ),
        # ------------------------------------------------------------------ 5. unit / schema change
        dict(
            id="05_smart_meters", project="smart_meters", title="Smart meter energy readings", date=dt.date(2026, 12, 8), seed=505,
            event="readings", pk="reading_id", ts="read_at", per_day=400, value=["energy_used"],
            row=lambda r: dict(meter_id=f"M{r.randrange(400):04d}", energy_used=round(r.uniform(2, 19), 3),
                               tariff=r.choice(["day", "night", "flat"]), reading_status=r.choices(["valid", "estimated", "rejected"], [90, 7, 3])[0]),
            dims={"meters": ("meter_id", 400, "M{:04d}", lambda r: dict(region=r.choice(["north", "south", "east", "west"])))},
            side=("weather", "observation_id", "avg_temperature"),
            models=[
                ("stg_readings", "Cleaned Readings", "staging", f"""select
    reading_id,
    meter_id,
    cast(read_at as date) as event_date,
    energy_used,
    tariff,
    lower(trim(reading_status)) as reading_status
from {src('readings')}
{dedup('reading_id')}"""),
                ("dim_meters", "Meter Dimension", "staging", f"select\n    meter_id,\n    region\nfrom {src('meters')}\n"),
                ("fct_consumption", "Consumption", "transformation", f"""select
    r.reading_id,
    r.event_date,
    m.region,
    r.tariff,
    r.energy_used as energy_kwh
from {ref('stg_readings')} as r
left join {ref('dim_meters')} as m
    on r.meter_id = m.meter_id
where r.reading_status <> 'rejected'
"""),
                ("agg_daily_consumption", "Daily Consumption", "aggregate", f"""select
    event_date,
    sum(energy_kwh) as total_kwh,
    count(*) as reading_count
from {ref('fct_consumption')}
group by event_date
"""),
            ],
            metric=("Energy Consumption", "total_kwh", ["energy consumption", "electricity use", "consumption"]), dashboard="energy_dashboard",
            old_change=("fct_consumption", "    r.tariff,\n", "", "fct_consumption: add tariff"),
            fault=dict(type="schema_change", asset="raw_readings", factor=1000, from_type="double", to_type="bigint",
                       note="column energy_used: type double -> bigint (unit Wh); no transformation configured"),
            context="The weather was normal and the grid operator saw no change in load.",
            definition="Energy consumption is reported in kWh. The source must deliver energy_used in kWh.",
        ),
        # ------------------------------------------------------------------ 6. pipeline failure
        dict(
            id="06_airline_tickets", project="airline_tickets", title="Airline ticket sales", date=dt.date(2026, 11, 30), seed=606,
            event="bookings", pk="booking_id", ts="booked_at", per_day=340, value=["ticket_price"],
            row=lambda r: dict(route_id=f"RT{r.randrange(40):02d}", fare_class_id=f"FC{r.randrange(5):02d}", ticket_price=round(r.uniform(45, 690), 2),
                               sales_channel=r.choices(["web", "agent", "app"], [52, 20, 28])[0],
                               booking_status=r.choices(["confirmed", "cancelled"], [92, 8])[0]),
            dims={"routes": ("route_id", 40, "RT{:02d}", lambda r: dict(origin=r.choice(["LHR", "DXB", "SIN"]), destination=r.choice(["JFK", "MAA", "SYD"]))),
                  "fare_classes": ("fare_class_id", 5, "FC{:02d}", lambda r: dict(cabin=r.choice(["economy", "business"])))},
            side=("crew_roster", "roster_id", "crew_hours"),
            models=[
                ("stg_bookings", "Cleaned Bookings", "staging", f"""select
    booking_id,
    route_id,
    fare_class_id,
    cast(booked_at as date) as event_date,
    ticket_price,
    sales_channel,
    lower(trim(booking_status)) as booking_status
from {src('bookings')}
{dedup('booking_id')}"""),
                ("dim_routes", "Route Dimension", "staging", f"select\n    route_id,\n    origin,\n    destination\nfrom {src('routes')}\n"),
                ("dim_fare_classes", "Fare Class Dimension", "staging", f"select\n    fare_class_id,\n    cabin\nfrom {src('fare_classes')}\n"),
                ("int_booking_routes", "Bookings with Route", "transformation", f"""select
    b.booking_id,
    b.event_date,
    b.fare_class_id,
    r.origin,
    r.destination,
    b.ticket_price
from {ref('stg_bookings')} as b
left join {ref('dim_routes')} as r
    on b.route_id = r.route_id
where b.booking_status = 'confirmed'
"""),
                ("fct_ticket_sales", "Ticket Sales", "transformation", f"""select
    b.booking_id,
    b.event_date,
    b.origin,
    b.destination,
    f.cabin,
    b.ticket_price
from {ref('int_booking_routes')} as b
left join {ref('dim_fare_classes')} as f
    on b.fare_class_id = f.fare_class_id
"""),
                ("agg_daily_ticket_sales", "Daily Ticket Sales", "aggregate", f"""select
    event_date,
    sum(ticket_price) as ticket_sales,
    count(*) as tickets_sold
from {ref('fct_ticket_sales')}
group by event_date
"""),
            ],
            metric=("Ticket Sales", "ticket_sales", ["ticket sales", "tickets", "booking sales"]), dashboard="ticket_sales_dashboard",
            old_change=("fct_ticket_sales", "    f.cabin,\n", "", "fct_ticket_sales: add cabin"),
            fault=dict(type="pipeline_failure", asset="agg_daily_ticket_sales",
                       error="Out of Memory Error: failed to allocate data of size 512.0 MiB (7.1 GiB/7.1 GiB used)"),
            context="",
            definition="Ticket sales = sum of ticket prices for confirmed bookings.",
        ),
        # ------------------------------------------------------------------ 7. aggregation change
        dict(
            id="07_supermarket_units", project="supermarket_units", title="Supermarket units sold", date=dt.date(2026, 12, 15), seed=707,
            event="basket_lines", pk="line_id", ts="scanned_at", per_day=480, value=["quantity"],
            row=lambda r: dict(product_id=f"P{r.randrange(300):03d}", quantity=r.choices([1, 2, 3, 4, 6], [38, 27, 16, 11, 8])[0],
                               store_code=f"S{r.randrange(9):02d}", line_status=r.choices(["sold", "voided"], [96, 4])[0]),
            dims={"products": ("product_id", 300, "P{:03d}", lambda r: dict(category=r.choice(["dairy", "bakery", "produce", "frozen"])))},
            side=("supplier_deliveries", "delivery_id", "pallets"),
            models=[
                ("stg_basket_lines", "Cleaned Basket Lines", "staging", f"""select
    line_id,
    product_id,
    cast(scanned_at as date) as event_date,
    quantity,
    store_code,
    lower(trim(line_status)) as line_status
from {src('basket_lines')}
{dedup('line_id')}"""),
                ("dim_products", "Product Dimension", "staging", f"select\n    product_id,\n    category\nfrom {src('products')}\n"),
                ("fct_sold_lines", "Sold Lines", "transformation", f"""select
    b.line_id,
    b.event_date,
    b.store_code,
    p.category,
    b.quantity
from {ref('stg_basket_lines')} as b
left join {ref('dim_products')} as p
    on b.product_id = p.product_id
where b.line_status = 'sold'
"""),
                ("agg_daily_units", "Daily Units", "aggregate", f"""select
    event_date,
    sum(quantity) as units_sold,
    count(distinct store_code) as store_count
from {ref('fct_sold_lines')}
group by event_date
"""),
            ],
            metric=("Units Sold", "units_sold", ["units sold", "items sold", "unit sales"]), dashboard="store_dashboard",
            old_change=("fct_sold_lines", "    p.category,\n", "", "fct_sold_lines: add product category"),
            fault=dict(type="aggregation_change", asset="agg_daily_units", old="sum(quantity) as units_sold", new="count(quantity) as units_sold",
                       message="agg_daily_units: refactor measures for consistency"),
            context="Store managers say tills were as busy as usual.",
            definition="Units sold = the sum of quantity over sold basket lines (one line can contain several units).",
        ),
        # ------------------------------------------------------------------ 8. control: nothing is broken
        dict(
            id="08_online_courses", project="online_courses", title="Online course sales (control: nothing is broken)", date=dt.date(2026, 12, 21), seed=808,
            event="enrolments", pk="enrolment_id", ts="enrolled_at", per_day=390, value=["price_paid"],
            row=lambda r: dict(course_id=f"C{r.randrange(90):03d}", price_paid=round(r.uniform(12, 180), 2),
                               plan=r.choices(["single", "bundle"], [77, 23])[0],
                               enrolment_status=r.choices(["paid", "pending", "refunded"], [89, 7, 4])[0]),
            dims={"courses": ("course_id", 90, "C{:03d}", lambda r: dict(subject=r.choice(["python", "design", "finance", "languages"])))},
            side=("support_tickets", "ticket_id", "ticket_count"),
            models=[
                ("stg_enrolments", "Cleaned Enrolments", "staging", f"""select
    enrolment_id,
    course_id,
    cast(enrolled_at as date) as event_date,
    price_paid,
    plan,
    lower(trim(enrolment_status)) as enrolment_status
from {src('enrolments')}
{dedup('enrolment_id')}"""),
                ("dim_courses", "Course Dimension", "staging", f"select\n    course_id,\n    subject\nfrom {src('courses')}\n"),
                ("fct_course_sales", "Course Sales", "transformation", f"""select
    e.enrolment_id,
    e.event_date,
    e.plan,
    c.subject,
    e.price_paid
from {ref('stg_enrolments')} as e
left join {ref('dim_courses')} as c
    on e.course_id = c.course_id
where e.enrolment_status = 'paid'
"""),
                ("agg_daily_course_sales", "Daily Course Sales", "aggregate", f"""select
    event_date,
    sum(price_paid) as course_sales,
    count(*) as paid_enrolments
from {ref('fct_course_sales')}
group by event_date
"""),
            ],
            metric=("Course Sales", "course_sales", ["course sales", "enrolment sales"]), dashboard="course_sales_dashboard",
            old_change=("fct_course_sales", "    c.subject,\n", "", "fct_course_sales: add subject"),
            fault=dict(type="no_technical_fault", asset=None, volume=0.72, neutral=("fct_course_sales", "where e.enrolment_status = 'paid'", "where (e.enrolment_status = 'paid')"),
                       message="fct_course_sales: style fix, add parentheses"),
            context="Please check whether the pipeline is broken.",
            definition="Course sales = price paid for enrolments with status paid.",
        ),
    ]


# ============================================================================ helpers

def ts(d: dt.date, h: int, m: int = 0, s: int = 0) -> str:
    return dt.datetime(d.year, d.month, d.day, h, m, s).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()


def replace_once(sql: str, old: str, new: str) -> str:
    if sql.count(old) != 1:
        raise ValueError(f"expected exactly one {old!r} in the model SQL")
    return sql.replace(old, new)


def write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(["" if r[c] is None else r[c].isoformat(sep=" ") if isinstance(r[c], dt.datetime) else r[c] for c in header])


def dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=1), encoding="utf-8", newline="\n")


def text(path: Path, s: str) -> None:
    path.write_text(s, encoding="utf-8", newline="\n")


def model_path(key: str) -> str:
    return f"models/{'staging' if key.startswith(('stg_', 'dim_')) else 'marts'}/{key}.sql"


def deps(sql: str) -> list[tuple[str, str]]:
    return [("source", t) for t in re.findall(r"source\('raw', '(\w+)'\)", sql)] + [("model", m) for m in re.findall(r"ref\('(\w+)'\)", sql)]


# ============================================================================ builder

def build(spec: dict) -> dict:
    rng = random.Random(spec["seed"])
    out = HERE / spec["id"] / "upload"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    D, project, fault, ft = spec["date"], spec["project"], spec["fault"], spec["fault"]["type"]
    prev = D - dt.timedelta(days=1)
    days = [D - dt.timedelta(days=i) for i in range(HISTORY_DAYS - 1, -1, -1)]
    ev, pk, tcol = spec["event"], spec["pk"], spec["ts"]
    side, side_pk, side_val = spec["side"]

    # ---------------------------------------------------------------- raw tables
    events, n = [], 0
    for d in days:
        count = int(rng.gauss(spec["per_day"], spec["per_day"] * 0.025))
        if ft == "no_technical_fault" and d == D:
            count = int(count * fault["volume"])
        for _ in range(count):
            n += 1
            part = n % 5 + 1
            events.append({pk: f"{ev[:2].upper()}{n:06d}", tcol: dt.datetime(d.year, d.month, d.day, rng.randrange(24), rng.randrange(60), rng.randrange(60)),
                           **spec["row"](rng), "partition_id": part,
                           "_loaded_at": dt.datetime(d.year, d.month, d.day) + dt.timedelta(days=1, hours=1, minutes=part)})
    if ft == "missing_data":
        events = [e for e in events if not (e[tcol].date() == D and e["partition_id"] in fault["lost"])]
    if ft == "duplicate_records":  # two of five files are delivered twice; an earlier re-delivery was absorbed by the de-duplication
        redelivered = {D: (2, 5), D - dt.timedelta(days=3): (2,)}
        events += [{**e, "_loaded_at": e["_loaded_at"] + dt.timedelta(hours=2)} for e in events
                   if e["partition_id"] in redelivered.get(e[tcol].date(), ())]
    if ft == "schema_change":
        for e in events:
            if e[tcol].date() == D:
                for c in spec["value"]:
                    e[c] = round(e[c] * fault["factor"])
    raw = {ev: events}
    for name, (dpk, size, fmt, extra) in spec["dims"].items():
        raw[name] = [{dpk: fmt.format(i), **extra(rng)} for i in range(size)]
    raw[side] = [{side_pk: f"X{i:05d}", "event_date": d.isoformat(), side_val: round(rng.uniform(5, 90), 1)}
                 for i, d in enumerate(d for d in days for _ in range(6))]
    for name, rows in raw.items():
        write_csv(out / f"raw_{name}.csv", list(rows[0]), rows)

    # ---------------------------------------------------------------- code: current SQL, SQL before the incident, history
    cur = {k: sql for k, _, _, sql in spec["models"]}
    side_key = f"stg_{side}"
    side_old = f"select\n    {side_pk},\n    event_date,\n    {side_val}\nfrom {src(side)}\n"
    cur[side_key] = side_old.replace(f"    {side_val}\n", f"    round({side_val}, 0) as {side_val}\n")
    before = {**cur, side_key: side_old}

    def commit(key: str, old: str, new: str, message: str, author: str, when: str) -> dict:
        p = model_path(key)
        diff = "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{p}", f"b/{p}", lineterm=""))
        return {"sha": sha(spec["id"], message, when), "author": author, "date": when, "message": message,
                "files": [{"path": p, "before": old, "after": new, "diff": diff}]}

    ok, ocol, orepl, omsg = spec["old_change"]
    commits = [commit(ok, replace_once(cur[ok], ocol, orepl), cur[ok], omsg, "a.okafor", ts(D - dt.timedelta(days=16), 11, 4)),
               commit(side_key, side_old, cur[side_key], f"{side_key}: round {side_val}", "k.tan", ts(prev, 12, 31))]
    if "message" in fault:
        key, old, new = fault.get("neutral") or (fault["asset"], fault["old"], fault["new"])
        cur[key] = replace_once(cur[key], old, new)
        commits.append(commit(key, before[key], cur[key], fault["message"], "dev.sharma", ts(prev, 16, 48)))
    commits.sort(key=lambda c: c["date"])
    dump(out / "commits.json", {"repository": f"git@example.com:data/{project}.git", "commits": commits})

    # ---------------------------------------------------------------- run the models: old code until the incident date, new code from then on
    con = duckdb.connect(config={"threads": 1})  # one thread: float sums come out identical on every run
    for name in raw:
        con.execute(f"CREATE TABLE raw_{name} AS SELECT * FROM read_csv_auto(?, header=true)", [str(out / f"raw_{name}.csv")])
    order = [k for k, *_ in spec["models"]] + [side_key]
    for key in order:
        old_c, new_c = compile_dbt_sql(before[key]), compile_dbt_sql(cur[key])
        if ft == "pipeline_failure" and key == fault["asset"]:
            con.execute(f"CREATE TABLE {key} AS SELECT * FROM ({old_c}) WHERE event_date < DATE '{D}'")
        elif old_c == new_c or key.startswith("dim_"):
            con.execute(f"CREATE TABLE {key} AS {new_c}")
        else:
            con.execute(f"CREATE TABLE {key} AS SELECT * FROM ({old_c}) WHERE event_date < DATE '{D}' "
                        f"UNION ALL BY NAME SELECT * FROM ({new_c}) WHERE event_date >= DATE '{D}'")
        con.execute(f"COPY (SELECT * FROM {key} ORDER BY ALL) TO '{(out / f'{key}.csv').as_posix()}' (HEADER, DELIMITER ',')")

    def per_day(table: str, col: str) -> dict:
        return dict(con.execute(f"SELECT CAST({col} AS DATE), count(*) FROM {table} GROUP BY 1").fetchall())

    dated = [k for k in order if not k.startswith("dim_")]
    rows = {k: per_day(k, "event_date") for k in dated}
    raw_rows = per_day(f"raw_{ev}", tcol)
    metric_name, metric_col, synonyms = spec["metric"]
    agg = spec["models"][-1][0]
    series = dict(con.execute(f"SELECT event_date, {metric_col} FROM {agg}").fetchall())
    change = None if D not in series else (float(series[D]) / float(series[prev]) - 1) * 100
    stg, val = spec["models"][0][0], spec["value"][0]
    dupes = con.execute(f"SELECT count(*) - count(DISTINCT {pk}) FROM {stg} WHERE event_date = DATE '{D}'").fetchone()[0]
    limit = 10 * float(con.execute(f"SELECT median({val}) FROM {stg}").fetchone()[0])
    out_of_range = con.execute(f"SELECT count(*) FROM {stg} WHERE event_date = DATE '{D}' AND {val} > {limit}").fetchone()[0]
    types = {f"raw_{name}": con.execute(f"SELECT column_name, lower(data_type) FROM information_schema.columns WHERE table_name = 'raw_{name}' "
                                        "ORDER BY ordinal_position").fetchall() for name in raw}
    con.close()

    # ---------------------------------------------------------------- dbt manifest
    metrics = [{"name": metric_name, "column": metric_col, "date_column": "event_date", "aggregation": "sum", "synonyms": synonyms}]
    pks = {ev: pk, side: side_pk, **{name: d[0] for name, d in spec["dims"].items()}}
    sources = {f"source.{project}.raw.{name}": {
        "unique_id": f"source.{project}.raw.{name}", "resource_type": "source", "source_name": "raw", "name": name,
        "description": f"Raw {name.replace('_', ' ')} loaded by the ingestion job",
        "meta": {"display_name": f"Raw {name.replace('_', ' ').title()}", "asset_type": "source", "unique_key": pks[name],
                 "date_column": tcol if name == ev else "event_date" if name == side else None},
        "columns": {c: {"name": c, "data_type": t} for c, t in types[f"raw_{name}"]}} for name in raw}
    nodes = {}
    for key, disp, atype, _ in [*spec["models"], (side_key, f"Cleaned {side.replace('_', ' ').title()}", "staging", "")]:
        nodes[f"model.{project}.{key}"] = {
            "unique_id": f"model.{project}.{key}", "resource_type": "model", "name": key, "alias": key, "original_file_path": model_path(key),
            "raw_code": cur[key], "description": f"{disp} model", "config": {"materialized": "table" if key.startswith("dim_") else "incremental"},
            "meta": {"display_name": disp, "asset_type": atype, "metrics": metrics if key == agg else []},
            "depends_on": {"nodes": [f"source.{project}.raw.{d}" if kind == "source" else f"model.{project}.{d}" for kind, d in deps(cur[key])]}}
    low = raw_rows[D] < 0.8 * raw_rows[prev]
    tests = [(f"unique_{stg}_{pk}", stg, dupes, f"Got {dupes} results, configured to fail if != 0"),
             (f"not_null_{stg}_{val}", stg, 0, ""),
             (f"accepted_range_{stg}_{val}", stg, out_of_range, f"{out_of_range} rows with {val} above {limit:.0f}"),
             (f"expect_row_count_raw_{ev}", f"raw_{ev}", int(low), f"row count {raw_rows[D]} below expected minimum {int(0.8 * raw_rows[prev])}"),
             (f"not_null_{side_key}_{side_pk}", side_key, 2, "Got 2 results, configured to fail if != 0")]
    for name, target, *_ in tests:
        dep = f"source.{project}.raw.{ev}" if target.startswith("raw_") else f"model.{project}.{target}"
        nodes[f"test.{project}.{name}"] = {"resource_type": "test", "name": name, "depends_on": {"nodes": [dep]}}
    dash = spec["dashboard"]
    exposures = {f"exposure.{project}.{dash}": {
        "name": dash, "label": dash.replace("_", " ").title(), "type": "dashboard", "description": f"Daily {metric_name.lower()}",
        "url": f"https://bi.example.com/dashboards/{dash}", "meta": {"metrics": [dict(m, asset=agg) for m in metrics]},
        "depends_on": {"nodes": [f"model.{project}.{agg}"]}}}
    nxt = D + dt.timedelta(days=1)
    dump(out / "manifest.json", {"metadata": {"dbt_version": "1.8.7", "project_name": project, "generated_at": ts(nxt, 2)},
                                 "nodes": nodes, "sources": sources, "exposures": exposures})
    dump(out / "run_results.json", {"metadata": {"dbt_version": "1.8.7", "generated_at": ts(nxt, 2, 30)}, "results": [
        {"unique_id": f"test.{project}.{name}", "asset_key": target, "status": "fail" if fails else "pass", "failures": fails,
         "message": msg if fails else None, "run_at": ts(nxt, 2, 31)} for name, target, fails, msg in tests]})

    # ---------------------------------------------------------------- OpenLineage events, logs
    def ol(state: str, d: dt.date, h: int, m: int, job: str, inputs: list[str], output: str, count: int | None, error: str | None = None) -> dict:
        facets: dict = {"nominalTime": {"nominalStartTime": ts(d, 0)}}
        if error:
            facets["errorMessage"] = {"message": error, "programmingLanguage": "SQL"}
        return {"eventType": state, "eventTime": ts(d + dt.timedelta(days=1), h, m),
                "run": {"runId": str(uuid.UUID(sha(project, job, str(d))[:32])), "facets": facets}, "job": {"namespace": project, "name": job},
                "inputs": [{"namespace": "duckdb://warehouse", "name": i} for i in inputs],
                "outputs": [{"namespace": "duckdb://warehouse", "name": output, "facets": {"outputStatistics": {"rowCount": count}} if count is not None else {}}],
                "producer": "https://github.com/OpenLineage/OpenLineage/tree/1.20.0/integration/dbt"}

    ol_events, ing, dbt = [], [], []
    for d in days[-3:]:
        run_day = d + dt.timedelta(days=1)
        ing.append(f"{run_day} 01:00:01 INFO  ingest job started for raw.{ev} partition_date={d}")
        if ft == "schema_change" and d == D:
            ing.append(f"{run_day} 01:00:02 INFO  source contract for raw.{ev} changed: version 1 -> 2")
            ing.append(f"{run_day} 01:00:02 WARN  {fault['note']}")
        for part in range(1, 6):
            if ft == "missing_data" and d == D and part in fault["lost"]:
                ing.append(f"{run_day} 01:0{part}:12 ERROR partition {part}/5 skipped: upstream object not available after 3 retries")
                continue
            ing.append(f"{run_day} 01:0{part}:10 INFO  loaded partition {part}/5 into raw.{ev}")
            if ft == "duplicate_records" and part in redelivered.get(d, ()):
                ing.append(f"{run_day} 01:0{part}:40 WARN  upstream re-delivered partition file {part} for {d}; reprocessing (mode=append)")
        if ft == "missing_data" and d == D:
            ing.append(f"{run_day} 01:06:00 WARN  continuing with partial load ({5 - len(fault['lost'])}/5 partitions) for raw.{ev}")
        ing.append(f"{run_day} 01:06:30 INFO  ingest job finished for raw.{ev} rows={raw_rows[d]}")
        ing.append(f"{run_day} 01:07:00 WARN  slow response from the API behind raw.{side} (latency=7.9s)")
        dbt.append(f"{run_day} 02:00:00 Running with dbt=1.8.7")
        errors = 0
        for i, key in enumerate(order, 1):
            inputs = [("raw." if kind == "source" else "analytics.") + x for kind, x in deps(cur[key])]
            stamp = f"{run_day} 02:00:{10 + i:02d}"
            if ft == "pipeline_failure" and d == D and key == fault["asset"]:
                errors = 1
                ol_events.append(ol("START", d, 2, 10 + i, f"dbt.{key}", inputs, f"analytics.{key}", None))
                ol_events.append(ol("FAIL", d, 2, 11 + i, f"dbt.{key}", inputs, f"analytics.{key}", None, fault["error"]))
                dbt.append(f"{stamp} {i} of {len(order)} ERROR creating sql incremental model analytics.{key}")
                dbt.append(f"{stamp}   Runtime Error in model {key}: {fault['error']}")
                continue
            count = rows[key].get(d) if key in rows else None
            ol_events.append(ol("COMPLETE", d, 2, 10 + i, f"dbt.{key}", inputs, f"analytics.{key}", count))
            dbt.append(f"{stamp} {i} of {len(order)} OK created sql model analytics.{key}" + (f" [INSERT {count}]" if count is not None else ""))
        dbt.append(f"{run_day} 02:00:40 Completed with {errors} error{'' if errors == 1 else 's'}")
    dump(out / "openlineage_events.json", ol_events)
    text(out / "ingestion.log", "\n".join(ing) + "\n")
    text(out / "dbt_run.log", "\n".join(dbt) + "\n")

    # ---------------------------------------------------------------- schema snapshots (with a harmless new column on the unrelated source)
    snaps = []
    for d in (prev, D):
        cols = [{"name": c, "type": t} for c, t in types[f"raw_{ev}"]]
        if ft == "schema_change":
            for c in cols:
                if c["name"] in spec["value"]:
                    c["type"] = fault["to_type"] if d == D else fault["from_type"]
        extra = [{"name": "source_system", "type": "varchar"}] if d == D else []
        taken = ts(d + dt.timedelta(days=1), 1)
        snaps += [{"asset": f"raw_{ev}", "captured_at": taken, "columns": cols},
                  {"asset": f"raw_{side}", "captured_at": taken, "columns": [{"name": c, "type": t} for c, t in types[f"raw_{side}"]] + extra}]
    dump(out / "schema_snapshots.json", {"snapshots": snaps})

    # ---------------------------------------------------------------- runbook
    chain = [k for k, *_ in spec["models"] if not k.startswith("dim_")]
    text(out / "runbook.md", f"""# {spec['title'].split(' (control')[0]} pipeline runbook

Synthetic example data. It does not describe a real company, person or system.

## Overview
The ingestion job loads `raw.{ev}` at 01:00 UTC in 5 partition files per day. dbt runs at 02:00 UTC and builds
{' -> '.join(f'`{k}`' for k in chain)}, which feeds the {dash.replace('_', ' ').title()}.

## Definition
{spec['definition']}

## Known failure modes
* Partial ingestion: check `ingestion.log` for skipped partitions and the row-count test.
* Re-delivered files: `{stg}` keeps only the latest row for each `{pk}`.
* Source contract changes: check the schema snapshots and the accepted-range test.
* A failed dbt run leaves `{agg}` on the previous day.
""")

    # ---------------------------------------------------------------- incident text
    when, prev_s = f"{D:%b} {D.day}", f"{prev:%b} {prev.day}"
    if change is None:
        title = f"{metric_name} dashboard not updated"
        desc = f"The {metric_name.lower()} dashboard has not updated. There is no figure for {when} and the latest value shown is from {prev_s}."
    else:
        word = "dropped" if change < 0 else "increased"
        title = f"{metric_name} {'down' if change < 0 else 'up'} {abs(change):.0f}% on {when}"
        desc = f"{metric_name} on the dashboard {word} by {abs(change):.0f}% compared with yesterday ({when} vs {prev_s})."
    return {"id": spec["id"], "title": spec["title"], "files": sorted(p.name for p in out.iterdir()),
            "incident": {"title": title, "description": f"{desc} {spec['context']}".strip(), "metric": metric_name,
                         "period_start": prev.isoformat(), "period_end": D.isoformat()},
            "injected_fault": {"category": ft, "asset": fault["asset"]}, "measured_change_pct": None if change is None else round(change, 1)}


if __name__ == "__main__":
    summary = [build(s) for s in domains()]
    dump(HERE / "samples.json", {"note": "Synthetic data. injected_fault is the answer key: do not upload this file.", "datasets": summary})
    for s in summary:
        size = sum(p.stat().st_size for p in (HERE / s["id"] / "upload").iterdir()) / 1024
        print(f"{s['id']:24} {len(s['files'])} files {size:7.0f} KB  change={s['measured_change_pct']}  fault={s['injected_fault']}")
