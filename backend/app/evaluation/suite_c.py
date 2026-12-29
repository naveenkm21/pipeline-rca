"""Suite C: 104 test problems on six pipelines of different shape, 22 of them with nothing broken.

    python -m app.evaluation.cli --modes full --scenarios suite:C                      # development pipelines only
    python -m app.evaluation.cli --modes full --scenarios suite:C-hidden

Every problem starts from a healthy pipeline that is really built in DuckDB. One fault is applied to a source table or to
the SQL of one model, everything downstream is rebuilt, and the data-quality tests are really executed.

  sudden   the fault starts on the incident day and earlier days keep their correct values (an incremental pipeline)
  whole    everything was rebuilt with the fault, so there is no healthy period to compare with

`history` says whether the code history is available. `build` refuses a problem whose fault cannot be noticed.
HIDDEN pipelines are for judging improvements: read their totals, not the individual answers.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import duckdb
import networkx as nx

from app.evaluation.scenarios import GroundTruth, ScenarioBundle, ScenarioSpec, _bulk_load, _sha, _ts
from app.graph.sql_analysis import analyze_sql, compile_dbt_sql

HISTORY = 21
HIDDEN = ("loans", "energy", "invoicing")
Rows = dict[str, list[dict]]


@dataclass
class Model:
    kind: str
    description: str
    sql: str
    date: str | None = None


@dataclass
class Pipe:
    name: str
    day: dt.date
    metric: str
    asset: str
    column: str
    raw: Callable[[random.Random, list[dt.date], float], Rows]
    types: dict[str, dict[str, str]]  # table -> column -> type
    dates: dict[str, str]  # source table -> its date column
    models: dict[str, Model]
    tests: list[tuple[str, str, str]]  # name, tested asset, query that returns the violating rows
    dashboard: str = ""


@dataclass
class Fault:
    id: str
    category: str
    root: str | None
    how: str  # sql | raw | fail | healthy
    args: tuple = ()
    sudden: bool = True
    history: bool = True
    extra: tuple | None = None  # second source-table change that is harmless on its own
    title: str = ""


# ============================================================================ source data

def _stamp(rng: random.Random, d: dt.date) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day, rng.randint(7, 21), rng.randint(0, 59), rng.randint(0, 59))


def _per_day(rng: random.Random, days: list[dt.date], usual: int, last: float):
    for d in days:
        for _ in range(round(usual * rng.uniform(0.96, 1.04) * (last if d == days[-1] else 1))):
            yield d


def _telecom(rng, days, last) -> Rows:
    calls = [{"call_id": 50000 + i, "subscriber_id": rng.randint(1, 60), "started_at": _stamp(rng, d), "seconds": rng.randint(20, 600),
              "status": "dropped" if rng.random() < 0.08 else "completed"} for i, d in enumerate(_per_day(rng, days, 90, last))]
    msgs = [{"message_id": 900000 + i, "subscriber_id": rng.randint(1, 60), "sent_at": _stamp(rng, d), "parts": rng.randint(1, 4)}
            for i, d in enumerate(_per_day(rng, days, 110, last))]
    return {"raw_calls": calls, "raw_messages": msgs,
            "raw_subscribers": [{"subscriber_id": i, "plan_id": i % 4 + 1, "region": ["north", "south", "east"][i % 3]} for i in range(1, 61)],
            "raw_plans": [{"plan_id": i, "plan_name": n, "price_per_minute": p, "price_per_message": q}
                          for i, n, p, q in [(1, "basic", 0.12, 0.20), (2, "family", 0.10, 0.18), (3, "business", 0.09, 0.15), (4, "prepaid", 0.14, 0.25)]]}


def _loans(rng, days, last) -> Rows:
    pay = []
    for i, d in enumerate(_per_day(rng, days, 100, last)):
        kind = rng.choices(["payment", "fee", "refund"], [70, 18, 12])[0]
        t = _stamp(rng, d)
        pay.append({"repayment_id": 7000 + i, "loan_id": 300 + rng.randint(1, 80), "paid_at": t, "amount_cents": rng.randint(4000, 60000),
                    "kind": kind, "loaded_at": t + dt.timedelta(hours=3)})
    return {"raw_repayments": pay,
            "raw_loans": [{"loan_id": 300 + i, "borrower_id": 320 + i, "branch_id": i % 5 + 1, "principal": rng.randint(20, 400) * 100} for i in range(1, 81)],
            "raw_branches": [{"branch_id": i, "branch_name": n} for i, n in enumerate(["Harbour", "Station", "Market", "Hill", "Airport"], 1)]}


def _shipments(rng, days, last) -> Rows:
    ships, events = [], []
    for i, d in enumerate(_per_day(rng, days, 80, last)):
        t, sid = _stamp(rng, d), 20000 + i
        ships.append({"shipment_id": sid, "carrier_id": rng.randint(1, 5), "shipped_at": t, "weight_grams": rng.randint(200, 9000), "fee": round(rng.uniform(4, 40), 2)})
        for k, s in enumerate(["created", rng.choices(["delivered", "in_transit", "cancelled"], [50, 28, 22])[0]]):
            events.append({"event_id": sid * 10 + k, "shipment_id": sid, "status": s, "event_at": t + dt.timedelta(minutes=5 + 90 * k)})
    return {"raw_shipments": ships, "raw_shipment_events": events,
            "raw_carriers": [{"carrier_id": i, "carrier_name": n, "surcharge_pct": p} for i, n, p in
                             [(1, "Rapid", 10), (2, "BlueVan", 5), (3, "Northline", 12), (4, "CityBike", 0), (5, "Overland", 8)]]}


def _energy(rng, days, last) -> Rows:
    reads = [{"reading_id": 40000 + i, "meter_id": 100 + rng.randint(1, 40), "read_at": _stamp(rng, d), "kwh": round(rng.uniform(5, 50) , 2),
              "quality": "estimated" if rng.random() < 0.25 else "ok"} for i, d in enumerate(_per_day(rng, days, 120, last))]
    return {"raw_meter_readings": reads, "raw_meters": [{"meter_id": 100 + i, "site_id": 90 + (i % 16) + 1} for i in range(1, 41)],
            "raw_sites": [{"site_id": 90 + i, "site_name": f"Site {i:02d}", "tariff_id": i % 3 + 1} for i in range(1, 17)],
            "raw_tariffs": [{"tariff_id": 1, "price_per_kwh": 0.21}, {"tariff_id": 2, "price_per_kwh": 0.26}, {"tariff_id": 3, "price_per_kwh": 0.32}]}


def _library(rng, days, last) -> Rows:
    outs = []
    for i, d in enumerate(_per_day(rng, days, 70, last)):
        t = _stamp(rng, d)
        back = t + dt.timedelta(days=rng.randint(2, 30)) if rng.random() < 0.8 else None
        outs.append({"checkout_id": 60000 + i, "member_id": rng.randint(1, 90), "title_id": rng.randint(1, 200), "out_at": t, "returned_at": back,
                     "fine": round(rng.uniform(0.5, 6), 2) if rng.random() < 0.6 else 0.0})
    return {"raw_checkouts": outs,
            "raw_members": [{"member_id": i, "branch_id": i % 4 + 1, "joined_on": days[0] - dt.timedelta(days=rng.randint(10, 900))} for i in range(1, 91)],
            "raw_library_branches": [{"branch_id": i, "branch_name": n} for i, n in enumerate(["Central", "Riverside", "Oakwood", "Campus"], 1)],
            "raw_titles": [{"title_id": i, "genre": ["fiction", "history", "science", "children"][i % 4]} for i in range(1, 201)]}


def _invoicing(rng, days, last) -> Rows:
    days = [d for d in days if d.weekday() < 5]
    inv = [{"invoice_id": 80000 + i, "account_id": rng.randint(1, 50), "issued_on": d, "net_amount": (n := round(rng.uniform(80, 900), 2)),
            "tax_amount": round(n * 0.2, 2), "currency": rng.choices(["EUR", "USD", "GBP"], [40, 35, 25])[0],
            "state": "draft" if rng.random() < 0.15 else "final"} for i, d in enumerate(_per_day(rng, days, 90, last))]
    base = {"EUR": 1.0, "USD": 0.80, "GBP": 1.25}
    return {"raw_invoices": inv,
            "raw_fx_rates": [{"rate_date": d, "currency": c, "rate_to_eur": 1.0 if c == "EUR" else round(b * rng.uniform(0.99, 1.01), 4)} for d in days for c, b in base.items()],
            "raw_accounts": [{"account_id": i, "country": ["DE", "US", "GB", "FR"][i % 4], "segment": ["small", "large"][i % 2]} for i in range(1, 51)]}


# ============================================================================ pipelines

PIPES: dict[str, Pipe] = {p.name: p for p in [
    Pipe("telecom", dt.date(2026, 11, 12), "Usage Charges", "agg_daily_usage", "usage_charges", _telecom,
         {"raw_calls": {"call_id": "INTEGER", "subscriber_id": "INTEGER", "started_at": "TIMESTAMP", "seconds": "INTEGER", "status": "VARCHAR"},
          "raw_messages": {"message_id": "INTEGER", "subscriber_id": "INTEGER", "sent_at": "TIMESTAMP", "parts": "INTEGER"},
          "raw_subscribers": {"subscriber_id": "INTEGER", "plan_id": "INTEGER", "region": "VARCHAR"},
          "raw_plans": {"plan_id": "INTEGER", "plan_name": "VARCHAR", "price_per_minute": "DOUBLE", "price_per_message": "DOUBLE"}},
         {"raw_calls": "started_at", "raw_messages": "sent_at"},
         {"stg_calls": Model("staging", "Completed calls with their length in minutes.", """select
    call_id,
    subscriber_id,
    cast(started_at as date) as usage_date,
    seconds / 60.0 as minutes
from {{ source('raw', 'calls') }}
where status = 'completed'""", "usage_date"),
          "stg_messages": Model("staging", "Text messages, one row per message.", """select
    message_id,
    subscriber_id,
    cast(sent_at as date) as usage_date,
    parts
from {{ source('raw', 'messages') }}""", "usage_date"),
          "dim_subscribers": Model("transformation", "Subscribers with the prices of their plan.", """select
    s.subscriber_id,
    s.region,
    p.price_per_minute,
    p.price_per_message
from {{ source('raw', 'subscribers') }} s
left join {{ source('raw', 'plans') }} p on s.plan_id = p.plan_id"""),
          "int_usage_events": Model("transformation", "Calls and messages in one list.", """select 'call' as kind, call_id as event_id, subscriber_id, usage_date, minutes as quantity
from {{ ref('stg_calls') }}
union all
select 'message' as kind, message_id as event_id, subscriber_id, usage_date, parts as quantity
from {{ ref('stg_messages') }}""", "usage_date"),
          "fct_usage": Model("transformation", "One row per billable event with its charge.", """select
    e.event_id,
    e.kind,
    e.usage_date,
    d.region,
    case when e.kind = 'call' then e.quantity * d.price_per_minute else e.quantity * d.price_per_message end as charge
from {{ ref('int_usage_events') }} e
left join {{ ref('dim_subscribers') }} d on e.subscriber_id = d.subscriber_id""", "usage_date"),
          "agg_daily_usage": Model("aggregate", "Charges and number of events per day.", """select
    usage_date,
    sum(charge) as usage_charges,
    count(*) as events
from {{ ref('fct_usage') }}
group by usage_date""", "usage_date")},
         [("unique_fct_usage_event_id", "fct_usage", "select event_id from fct_usage group by 1 having count(*) > 1"),
          ("not_null_fct_usage_charge", "fct_usage", "select 1 from fct_usage where charge is null")], "billing_dashboard"),

    Pipe("loans", dt.date(2026, 11, 18), "Loan Collections", "agg_daily_collections", "collected", _loans,
         {"raw_repayments": {"repayment_id": "INTEGER", "loan_id": "INTEGER", "paid_at": "TIMESTAMP", "amount_cents": "BIGINT", "kind": "VARCHAR", "loaded_at": "TIMESTAMP"},
          "raw_loans": {"loan_id": "INTEGER", "borrower_id": "INTEGER", "branch_id": "INTEGER", "principal": "INTEGER"},
          "raw_branches": {"branch_id": "INTEGER", "branch_name": "VARCHAR"}},
         {"raw_repayments": "paid_at"},
         {"stg_repayments": Model("staging", "Repayments in dollars, latest delivery only. Refunds count as negative.", """select
    repayment_id,
    loan_id,
    cast(paid_at as date) as paid_date,
    kind,
    case when kind = 'refund' then -amount_cents / 100.0 else amount_cents / 100.0 end as amount
from {{ source('raw', 'repayments') }}
where kind in ('payment', 'fee', 'refund')
qualify row_number() over (partition by repayment_id order by loaded_at desc) = 1""", "paid_date"),
          "dim_loans": Model("transformation", "Loans with the branch that manages them.", """select
    l.loan_id,
    l.borrower_id,
    b.branch_name
from {{ source('raw', 'loans') }} l
left join {{ source('raw', 'branches') }} b on l.branch_id = b.branch_id"""),
          "fct_collections": Model("transformation", "One row per repayment with its branch.", """select
    r.repayment_id,
    r.paid_date,
    r.kind,
    d.branch_name,
    r.amount
from {{ ref('stg_repayments') }} r
join {{ ref('dim_loans') }} d on r.loan_id = d.loan_id""", "paid_date"),
          "agg_daily_collections": Model("aggregate", "Money collected per day: payments and fees minus refunds.", """select
    paid_date,
    sum(amount) as collected,
    count(*) as repayments
from {{ ref('fct_collections') }}
group by paid_date""", "paid_date")},
         [("unique_fct_collections_repayment_id", "fct_collections", "select repayment_id from fct_collections group by 1 having count(*) > 1"),
          ("not_null_stg_repayments_loan_id", "stg_repayments", "select 1 from stg_repayments where loan_id is null")], "collections_dashboard"),

    Pipe("shipments", dt.date(2026, 11, 25), "Delivery Fees", "agg_daily_fees", "delivery_fees", _shipments,
         {"raw_shipments": {"shipment_id": "INTEGER", "carrier_id": "INTEGER", "shipped_at": "TIMESTAMP", "weight_grams": "INTEGER", "fee": "DOUBLE"},
          "raw_shipment_events": {"event_id": "INTEGER", "shipment_id": "INTEGER", "status": "VARCHAR", "event_at": "TIMESTAMP"},
          "raw_carriers": {"carrier_id": "INTEGER", "carrier_name": "VARCHAR", "surcharge_pct": "INTEGER"}},
         {"raw_shipments": "shipped_at", "raw_shipment_events": "event_at"},
         {"stg_latest_status": Model("staging", "The latest status of every shipment.", """select
    shipment_id,
    status,
    cast(event_at as date) as status_date
from {{ source('raw', 'shipment_events') }}
qualify row_number() over (partition by shipment_id order by event_at desc) = 1""", "status_date"),
          "stg_shipments": Model("staging", "Shipments, one row each.", """select
    shipment_id,
    carrier_id,
    cast(shipped_at as date) as ship_date,
    weight_grams / 1000.0 as weight_kg,
    fee
from {{ source('raw', 'shipments') }}""", "ship_date"),
          "stg_carriers": Model("staging", "Carriers and their fuel surcharge in percent.", """select
    carrier_id,
    carrier_name,
    surcharge_pct
from {{ source('raw', 'carriers') }}"""),
          "fct_deliveries": Model("transformation", "Shipments that were not cancelled, with the fee including the surcharge.", """with active as (
    select shipment_id, status from {{ ref('stg_latest_status') }} where status <> 'cancelled'
)
select
    s.shipment_id,
    s.ship_date,
    c.carrier_name,
    a.status,
    s.weight_kg,
    s.fee * (1 + c.surcharge_pct / 100.0) as total_fee
from {{ ref('stg_shipments') }} s
join active a on s.shipment_id = a.shipment_id
left join {{ ref('stg_carriers') }} c on s.carrier_id = c.carrier_id""", "ship_date"),
          "agg_daily_fees": Model("aggregate", "Delivery fees per shipping day.", """select
    ship_date,
    sum(total_fee) as delivery_fees,
    count(*) as shipments
from {{ ref('fct_deliveries') }}
group by ship_date""", "ship_date")},
         [("unique_fct_deliveries_shipment_id", "fct_deliveries", "select shipment_id from fct_deliveries group by 1 having count(*) > 1"),
          ("not_null_fct_deliveries_carrier_name", "fct_deliveries", "select 1 from fct_deliveries where carrier_name is null")], "logistics_dashboard"),

    Pipe("energy", dt.date(2026, 12, 3), "Energy Cost", "agg_daily_energy_cost", "energy_cost", _energy,
         {"raw_meter_readings": {"reading_id": "INTEGER", "meter_id": "INTEGER", "read_at": "TIMESTAMP", "kwh": "DOUBLE", "quality": "VARCHAR"},
          "raw_meters": {"meter_id": "INTEGER", "site_id": "INTEGER"}, "raw_sites": {"site_id": "INTEGER", "site_name": "VARCHAR", "tariff_id": "INTEGER"},
          "raw_tariffs": {"tariff_id": "INTEGER", "price_per_kwh": "DOUBLE"}},
         {"raw_meter_readings": "read_at"},
         {"stg_readings": Model("staging", "Meter readings, measured and estimated.", """select
    reading_id,
    meter_id,
    cast(read_at as date) as reading_date,
    kwh
from {{ source('raw', 'meter_readings') }}
where quality in ('ok', 'estimated')""", "reading_date"),
          "dim_meter_prices": Model("transformation", "Every meter with its site and the price of that site.", """select
    m.meter_id,
    s.site_id,
    s.site_name,
    t.price_per_kwh
from {{ source('raw', 'meters') }} m
left join {{ source('raw', 'sites') }} s on m.site_id = s.site_id
left join {{ source('raw', 'tariffs') }} t on s.tariff_id = t.tariff_id"""),
          "fct_energy_cost": Model("transformation", "One row per reading with its cost.", """select
    r.reading_id,
    r.reading_date,
    d.site_name,
    r.kwh,
    r.kwh * d.price_per_kwh as cost
from {{ ref('stg_readings') }} r
left join {{ ref('dim_meter_prices') }} d on r.meter_id = d.meter_id""", "reading_date"),
          "agg_daily_energy_cost": Model("aggregate", "Energy cost of all sites per day.", """select
    reading_date,
    sum(cost) as energy_cost,
    sum(kwh) as total_kwh
from {{ ref('fct_energy_cost') }}
group by reading_date""", "reading_date")},
         [("unique_fct_energy_cost_reading_id", "fct_energy_cost", "select reading_id from fct_energy_cost group by 1 having count(*) > 1"),
          ("not_null_fct_energy_cost_site_name", "fct_energy_cost", "select 1 from fct_energy_cost where site_name is null")], "energy_dashboard"),

    Pipe("library", dt.date(2026, 11, 20), "Library Fines", "rpt_branch_activity", "fines", _library,
         {"raw_checkouts": {"checkout_id": "INTEGER", "member_id": "INTEGER", "title_id": "INTEGER", "out_at": "TIMESTAMP", "returned_at": "TIMESTAMP", "fine": "DOUBLE"},
          "raw_members": {"member_id": "INTEGER", "branch_id": "INTEGER", "joined_on": "DATE"},
          "raw_library_branches": {"branch_id": "INTEGER", "branch_name": "VARCHAR"}, "raw_titles": {"title_id": "INTEGER", "genre": "VARCHAR"}},
         {"raw_checkouts": "out_at"},
         {"stg_checkouts": Model("staging", "All checkouts, returned or not.", """select
    checkout_id,
    member_id,
    title_id,
    cast(out_at as date) as out_date,
    cast(returned_at as date) as returned_date,
    fine
from {{ source('raw', 'checkouts') }}""", "out_date"),
          "dim_members": Model("transformation", "Members with their home branch.", """select
    m.member_id,
    b.branch_name
from {{ source('raw', 'members') }} m
join {{ source('raw', 'library_branches') }} b on m.branch_id = b.branch_id"""),
          "fct_checkouts": Model("transformation", "One row per checkout with branch and genre.", """select
    c.checkout_id,
    c.out_date,
    m.branch_name,
    t.genre,
    c.fine
from {{ ref('stg_checkouts') }} c
left join {{ ref('dim_members') }} m on c.member_id = m.member_id
left join {{ source('raw', 'titles') }} t on c.title_id = t.title_id""", "out_date"),
          "rpt_branch_activity": Model("aggregate", "Checkouts and fines per branch, all dates together.", """select
    branch_name,
    count(*) as checkouts,
    sum(fine) as fines
from {{ ref('fct_checkouts') }}
where branch_name is not null
group by branch_name""")},
         [("unique_fct_checkouts_checkout_id", "fct_checkouts", "select checkout_id from fct_checkouts group by 1 having count(*) > 1"),
          ("not_null_fct_checkouts_branch_name", "fct_checkouts", "select 1 from fct_checkouts where branch_name is null")], "library_report"),

    Pipe("invoicing", dt.date(2026, 11, 26), "Invoiced Amount", "agg_daily_invoiced", "invoiced_eur", _invoicing,
         {"raw_invoices": {"invoice_id": "INTEGER", "account_id": "INTEGER", "issued_on": "DATE", "net_amount": "DOUBLE", "tax_amount": "DOUBLE", "currency": "VARCHAR", "state": "VARCHAR"},
          "raw_fx_rates": {"rate_date": "DATE", "currency": "VARCHAR", "rate_to_eur": "DOUBLE"},
          "raw_accounts": {"account_id": "INTEGER", "country": "VARCHAR", "segment": "VARCHAR"}},
         {"raw_invoices": "issued_on", "raw_fx_rates": "rate_date"},
         {"stg_invoices": Model("staging", "Final invoices. Drafts are left out. Amounts are net of tax.", """select
    invoice_id,
    account_id,
    issued_on,
    currency,
    net_amount as amount
from {{ source('raw', 'invoices') }}
where state <> 'draft'""", "issued_on"),
          "stg_fx_rates": Model("staging", "Exchange rate to euro per currency and day.", """select
    rate_date,
    currency,
    rate_to_eur
from {{ source('raw', 'fx_rates') }}""", "rate_date"),
          "fct_invoices": Model("transformation", "One row per invoice, converted to euro with the rate of its day.", """select
    i.invoice_id,
    i.issued_on,
    a.country,
    a.segment,
    i.amount * f.rate_to_eur as amount_eur
from {{ ref('stg_invoices') }} i
join {{ ref('stg_fx_rates') }} f on i.currency = f.currency and i.issued_on = f.rate_date
left join {{ source('raw', 'accounts') }} a on i.account_id = a.account_id""", "issued_on"),
          "agg_daily_invoiced": Model("aggregate", "Invoiced amount in euro per working day.", """select
    issued_on,
    sum(amount_eur) as invoiced_eur,
    count(*) as invoices
from {{ ref('fct_invoices') }}
group by issued_on""", "issued_on")},
         [("unique_fct_invoices_invoice_id", "fct_invoices", "select invoice_id from fct_invoices group by 1 having count(*) > 1"),
          ("not_null_stg_invoices_currency", "stg_invoices", "select 1 from stg_invoices where currency is null")], "finance_dashboard"),
]}


# ============================================================================ faults

def _sql(id, cat, root, old, new, title, sudden=True, history=True, extra=None):
    return Fault(id, cat, root, "sql", (old, new), sudden, history, extra, title)


def _raw(id, cat, root, *args, title="", sudden=True, history=True):
    return Fault(id, cat, root, "raw", args, sudden, history, None, title)


def _common(agg: str, whole_only: bool = False) -> list[Fault]:
    refactor = Fault("healthy_refactor", "no_technical_fault", None, "healthy", ("refactor",), title="Nothing broken: harmless code clean-up the same day")
    calm = Fault("healthy_calm", "no_technical_fault", None, "healthy", ("calm",), history=False, title="Nothing broken: the figure is normal")
    if whole_only:
        return [refactor, calm]
    return [Fault("run_failed", "pipeline_failure", agg, "fail", title="The last run of the final model failed"), refactor, calm,
            Fault("healthy_decline", "no_technical_fault", None, "healthy", ("decline",), title="Nothing broken: business really went down"),
            Fault("healthy_rise", "no_technical_fault", None, "healthy", ("rise",), history=False, title="Nothing broken: business really went up")]


FAULTS: dict[str, list[Fault]] = {
    "telecom": [
        _sql("long_calls_removed", "filter_change", "stg_calls", "where status = 'completed'", "where status = 'completed' and seconds < 420", "A new condition removes long calls"),
        _sql("wrong_subscriber_key", "join_change", "fct_usage", "on e.subscriber_id = d.subscriber_id", "on e.quantity = d.subscriber_id", "Usage is joined to subscribers on the wrong column", False, False),
        _sql("average_charge", "aggregation_change", "agg_daily_usage", "sum(charge)", "avg(charge)", "Average instead of sum", False, False),
        _sql("minutes_as_hours", "transformation_logic", "stg_calls", "seconds / 60.0", "seconds / 3600.0", "Seconds converted to hours instead of minutes"),
        _sql("prices_swapped", "transformation_logic", "fct_usage", "e.kind = 'call'", "e.kind = 'message'", "Call price used for messages and the reverse", False, False),
        _sql("messages_lost", "transformation_logic", "int_usage_events", "\nunion all\nselect 'message' as kind, message_id as event_id, subscriber_id, usage_date, parts as quantity\nfrom {{ ref('stg_messages') }}", "", "Messages are no longer part of the combined list"),
        _sql("price_renamed", "schema_change", "dim_subscribers", "p.price_per_minute", "p.price_per_minute as minute_price", "A column was renamed and the next model cannot be built", True, False),
        _raw("partial_load", "missing_data", "raw_calls", "drop", 0.45, title="Part of the calls of the day was not loaded"),
        _raw("milliseconds", "schema_change", "raw_calls", "scale", "seconds", 1000, title="The source sends milliseconds instead of seconds", history=False),
        _raw("loaded_twice", "duplicate_records", "raw_messages", "repeat", 0.8, title="Messages were delivered twice", history=False),
        _raw("subscriber_empty", "data_quality", "raw_calls", "blank", "subscriber_id", 0.35, title="Calls arrive without a subscriber", sudden=False, history=False),
        _raw("plan_missing", "missing_data", "raw_plans", "remove", "plan_id", 2, title="One plan is missing from the price list"),
        _raw("plan_twice", "duplicate_records", "raw_plans", "double", "plan_id", 4, title="One plan is in the price list twice", sudden=False, history=False)],
    "loans": [
        _sql("fees_removed", "filter_change", "stg_repayments", "where kind in ('payment', 'fee', 'refund')", "where kind in ('payment', 'refund')", "Fees are no longer counted"),
        _sql("wrong_loan_key", "join_change", "fct_collections", "on r.loan_id = d.loan_id", "on r.loan_id = d.borrower_id", "Repayments are joined to the borrower number", False, False),
        _sql("largest_only", "aggregation_change", "agg_daily_collections", "sum(amount)", "max(amount)", "Largest repayment instead of the sum"),
        _sql("refund_sign", "transformation_logic", "stg_repayments", "then -amount_cents / 100.0", "then amount_cents / 100.0", "Refunds are added instead of subtracted"),
        _sql("cents_divisor", "transformation_logic", "stg_repayments", "else amount_cents / 100.0", "else amount_cents / 1000.0", "Wrong divisor when converting cents", False, False),
        _sql("dedup_removed", "duplicate_records", "stg_repayments", "\nqualify row_number() over (partition by repayment_id order by loaded_at desc) = 1", "", "De-duplication removed while a file was delivered twice", extra=("raw_repayments", "repeat", 0.4)),
        _sql("branch_renamed", "schema_change", "dim_loans", "b.branch_name", "b.branch_name as branch", "A column was renamed and the next model cannot be built", True, False),
        _raw("partial_load", "missing_data", "raw_repayments", "drop", 0.4, title="Part of the repayments of the day was not loaded", history=False),
        _raw("dollars", "schema_change", "raw_repayments", "scale", "amount_cents", 0.01, title="The source sends dollars instead of cents"),
        _raw("kind_recoded", "data_quality", "raw_repayments", "recode", "kind", "payment", "PMT", title="The source uses a new code for payments", history=False),
        _raw("loan_empty", "data_quality", "raw_repayments", "blank", "loan_id", 0.3, title="Repayments arrive without a loan number", sudden=False, history=False),
        _raw("loans_missing", "missing_data", "raw_loans", "remove", "branch_id", 3, title="The loans of one branch are missing"),
        _raw("test_records", "data_quality", "raw_repayments", "junk", "amount_cents", 9_000_000, title="Test records with huge amounts were left in", history=False)],
    "shipments": [
        _sql("only_delivered", "filter_change", "fct_deliveries", "where status <> 'cancelled'", "where status = 'delivered'", "Shipments on their way are no longer counted"),
        _sql("wrong_carrier_key", "join_change", "fct_deliveries", "on s.carrier_id = c.carrier_id", "on s.weight_kg = c.carrier_id", "Shipments are joined to carriers on the wrong column", False, False),
        _sql("average_fee", "aggregation_change", "agg_daily_fees", "sum(total_fee)", "avg(total_fee)", "Average instead of sum"),
        _sql("first_status", "transformation_logic", "stg_latest_status", "order by event_at desc", "order by event_at asc", "The first status is used instead of the latest", False, False),
        _sql("surcharge_divisor", "transformation_logic", "fct_deliveries", "c.surcharge_pct / 100.0", "c.surcharge_pct / 10.0", "The surcharge is ten times too high"),
        _sql("status_dedup_removed", "duplicate_records", "stg_latest_status", "\nqualify row_number() over (partition by shipment_id order by event_at desc) = 1", "", "All status rows are kept instead of the latest"),
        _sql("surcharge_renamed", "schema_change", "stg_carriers", "surcharge_pct", "surcharge_pct as fuel_pct", "A column was renamed and the next model cannot be built", True, False),
        _raw("partial_load", "missing_data", "raw_shipments", "drop", 0.5, title="Part of the shipments of the day was not loaded", history=False),
        _raw("events_late", "missing_data", "raw_shipment_events", "drop", 0.4, title="Part of the status events of the day is missing"),
        _raw("fee_in_cents", "schema_change", "raw_shipments", "scale", "fee", 100, title="The source sends the fee in cents"),
        _raw("cancel_recoded", "data_quality", "raw_shipment_events", "recode", "status", "cancelled", "canceled", title="The source spells the cancelled status differently", history=False),
        _raw("carrier_empty", "data_quality", "raw_shipments", "blank", "carrier_id", 0.3, title="Shipments arrive without a carrier", sudden=False, history=False),
        _raw("carrier_twice", "duplicate_records", "raw_carriers", "double", "carrier_id", 3, title="One carrier is in the list twice", sudden=False, history=False)],
    "energy": [
        _sql("estimates_removed", "filter_change", "stg_readings", "where quality in ('ok', 'estimated')", "where quality = 'ok'", "Estimated readings are no longer counted", False, False),
        _sql("wrong_meter_key", "join_change", "fct_energy_cost", "on r.meter_id = d.meter_id", "on r.meter_id = d.site_id", "Readings are joined to the site number"),
        _sql("largest_only", "aggregation_change", "agg_daily_energy_cost", "sum(cost)", "max(cost)", "Largest cost instead of the sum", False, False),
        _sql("price_divisor", "transformation_logic", "fct_energy_cost", "r.kwh * d.price_per_kwh as cost", "r.kwh * d.price_per_kwh / 100 as cost", "The cost is divided by 100"),
        _sql("price_not_used", "transformation_logic", "fct_energy_cost", "r.kwh * d.price_per_kwh as cost", "r.kwh as cost", "The price is left out of the cost", False, False),
        _sql("price_renamed", "schema_change", "dim_meter_prices", "t.price_per_kwh", "t.price_per_kwh as unit_price", "A column was renamed and the next model cannot be built", True, False),
        _raw("partial_load", "missing_data", "raw_meter_readings", "drop", 0.5, title="Part of the readings of the day was not loaded"),
        _raw("watt_hours", "schema_change", "raw_meter_readings", "scale", "kwh", 1000, title="The source sends watt-hours", history=False),
        _raw("loaded_twice", "duplicate_records", "raw_meter_readings", "repeat", 0.6, title="Readings were delivered twice"),
        _raw("meter_empty", "data_quality", "raw_meter_readings", "blank", "meter_id", 0.3, title="Readings arrive without a meter", sudden=False, history=False),
        _raw("tariff_missing", "missing_data", "raw_tariffs", "remove", "tariff_id", 2, title="One tariff is missing", history=False),
        _raw("site_twice", "duplicate_records", "raw_sites", "double", "tariff_id", 1, title="Some sites are listed twice"),
        _raw("test_records", "data_quality", "raw_meter_readings", "junk", "kwh", 9000, title="Test readings with huge values were left in")],
    "library": [
        _sql("open_loans_removed", "filter_change", "stg_checkouts", "from {{ source('raw', 'checkouts') }}", "from {{ source('raw', 'checkouts') }}\nwhere returned_at is not null", "Books that are still out are no longer counted", False),
        _sql("wrong_member_key", "join_change", "fct_checkouts", "on c.member_id = m.member_id", "on c.title_id = m.member_id", "Checkouts are joined to members on the title number", False, False),
        _sql("average_fine", "aggregation_change", "rpt_branch_activity", "sum(fine)", "avg(fine)", "Average instead of sum", False),
        _sql("fine_divisor", "transformation_logic", "stg_checkouts", "    fine\n", "    fine / 100.0 as fine\n", "Fines are divided by 100", False, False),
        _sql("wrong_branch_key", "join_change", "dim_members", "on m.branch_id = b.branch_id", "on m.member_id = b.branch_id", "Members are joined to branches on their own number", False),
        _sql("branch_renamed", "schema_change", "dim_members", "b.branch_name", "b.branch_name as home_branch", "A column was renamed and the next model cannot be built", False, False),
        _raw("days_missing", "missing_data", "raw_checkouts", "gap", 6, title="Six days of checkouts are missing", sudden=False),
        _raw("fine_in_cents", "schema_change", "raw_checkouts", "scale", "fine", 100, title="The source sends fines in cents", sudden=False, history=False),
        _raw("loaded_twice", "duplicate_records", "raw_checkouts", "repeat", 0.15, title="Some checkouts were delivered twice", sudden=False, history=False),
        _raw("member_empty", "data_quality", "raw_checkouts", "blank", "member_id", 0.25, title="Checkouts arrive without a member", sudden=False, history=False),
        _raw("members_missing", "missing_data", "raw_members", "remove", "branch_id", 2, title="The members of one branch are missing", sudden=False, history=False),
        _raw("branch_twice", "duplicate_records", "raw_library_branches", "double", "branch_id", 1, title="One branch is in the list twice", sudden=False)],
    "invoicing": [
        _sql("drafts_counted", "filter_change", "stg_invoices", "\nwhere state <> 'draft'", "", "Draft invoices are counted as well"),
        _sql("euro_only", "filter_change", "stg_invoices", "where state <> 'draft'", "where state <> 'draft' and currency = 'EUR'", "Only invoices in euro are kept", False, False),
        _sql("rate_day_ignored", "join_change", "fct_invoices", " and i.issued_on = f.rate_date", "", "The day is missing from the exchange rate join"),
        _sql("average_amount", "aggregation_change", "agg_daily_invoiced", "sum(amount_eur)", "avg(amount_eur)", "Average instead of sum", False, False),
        _sql("tax_included", "transformation_logic", "stg_invoices", "net_amount as amount", "net_amount + tax_amount as amount", "Tax is included in the amount", False, False),
        _sql("rate_on_top", "transformation_logic", "fct_invoices", "i.amount * f.rate_to_eur", "i.amount * (1 + f.rate_to_eur)", "The exchange rate is added on top of the amount, like a surcharge"),
        _sql("rate_renamed", "schema_change", "stg_fx_rates", "    rate_to_eur\n", "    rate_to_eur as eur_rate\n", "A column was renamed and the next model cannot be built", True, False),
        _raw("partial_load", "missing_data", "raw_invoices", "drop", 0.4, title="Part of the invoices of the day was not loaded", history=False),
        _raw("amount_in_cents", "schema_change", "raw_invoices", "scale", "net_amount", 100, title="The source sends amounts in cents"),
        _raw("loaded_twice", "duplicate_records", "raw_invoices", "repeat", 0.5, title="Invoices were delivered twice", history=False),
        _raw("currency_recoded", "data_quality", "raw_invoices", "recode", "currency", "USD", "usd", title="The source writes one currency in lower case"),
        _raw("currency_empty", "data_quality", "raw_invoices", "blank", "currency", 0.3, title="Invoices arrive without a currency", sudden=False, history=False),
        _raw("rate_missing", "missing_data", "raw_fx_rates", "remove", "currency", "USD", title="The exchange rate of one currency is missing", history=False)],
}
REFACTOR = {"telecom": ("stg_messages", "    parts\n", "    parts as parts\n"), "loans": ("dim_loans", "l.loan_id,\n    l.borrower_id", "l.loan_id as loan_id,\n    l.borrower_id as borrower_id"),
            "shipments": ("stg_shipments", "weight_grams / 1000.0", "(weight_grams / 1000.0)"), "energy": ("stg_readings", "quality in ('ok', 'estimated')", "quality in ('estimated', 'ok')"),
            "library": ("stg_checkouts", "    title_id,\n", "    title_id as title_id,\n"), "invoicing": ("stg_fx_rates", "    currency,\n", "    currency as currency,\n")}
for _p, _pipe in PIPES.items():
    FAULTS[_p] += _common(_pipe.asset, whole_only=_p == "library")


def catalog(hidden: bool | None = None) -> list[ScenarioSpec]:
    out = []
    for i, (p, faults) in enumerate(FAULTS.items()):
        for j, f in enumerate(faults):
            if hidden is None or (p in HIDDEN) == hidden:
                out.append(ScenarioSpec(f"c_{p}_{f.id}", f.category, 1000 + 100 * i + j, f.title, {"pipe": p, "fault": f.id},
                                        suite="C-hidden" if p in HIDDEN else "C"))
    return out


# ============================================================================ applying a fault to source rows

def _change(rows: Rows, table: str, op: str, args: tuple, ts: str | None, day: dt.date | None, rng: random.Random) -> None:
    data = rows[table]
    hit = [r for r in data if ts is None or day is None or str(r[ts])[:10] == day.isoformat()]
    some = lambda share: rng.sample(hit, round(len(hit) * share))  # noqa: E731
    if op == "drop":
        gone = {id(r) for r in some(args[0])}
        rows[table] = [r for r in data if id(r) not in gone]
    elif op == "gap":
        days = sorted({str(r[ts])[:10] for r in data})[5:5 + args[0]]
        rows[table] = [r for r in data if str(r[ts])[:10] not in days]
    elif op == "scale":
        for r in hit:
            v = r[args[0]] * args[1]
            r[args[0]] = round(v) if isinstance(r[args[0]], int) else round(v, 4)
    elif op == "repeat":
        again = [dict(r) for r in some(args[0])]
        for r in again:
            if "loaded_at" in r:
                r["loaded_at"] += dt.timedelta(hours=1)
        data += again
    elif op == "blank":
        for r in some(args[1]):
            r[args[0]] = None
    elif op == "recode":
        for r in hit:
            if r[args[0]] == args[1]:
                r[args[0]] = args[2]
    elif op == "remove":
        rows[table] = [r for r in data if not (r in hit and r[args[0]] == args[1])]
    elif op == "double":
        data += [dict(r) for r in hit if r[args[0]] == args[1]]
    elif op == "junk":
        first = next(iter(data[0]))
        top = max(r[first] for r in data)
        data += [{**r, first: top + 1 + i, args[0]: args[1]} for i, r in enumerate(some(0.05))]
    else:
        raise ValueError(op)


# ============================================================================ building a problem

def _load(con, out: Path, schema: str, pipe: Pipe, rows: Rows) -> None:
    con.execute(f"CREATE SCHEMA {schema}; SET schema = '{schema}'")
    for t, cols in pipe.types.items():
        con.execute(f"CREATE TABLE {t} ({', '.join(f'{c} {k}' for c, k in cols.items())})")
        tmp = f"_{schema}_{t}"
        con.execute(f"CREATE TEMP TABLE {tmp} AS SELECT * FROM {t}")
        _bulk_load(con, out, tmp, [[r[c] for c in cols] for r in rows[t]])
        con.execute(f"INSERT INTO {t} SELECT * FROM {tmp}; DROP TABLE {tmp}")


def _build_models(con, schema: str, sql: dict[str, str]) -> dict[str, str]:
    """Build in order. Returns the error of each model that could not be built."""
    con.execute(f"SET schema = '{schema}'")
    errors: dict[str, str] = {}
    for name, text in sql.items():
        if analyze_sql(text).tables & set(errors):
            errors[name] = "skipped"
            continue
        try:
            con.execute(f"CREATE TABLE {name} AS {compile_dbt_sql(text)}")
        except duckdb.Error as e:
            errors[name] = str(e).split("\n")[0]
    return errors


def build(spec: ScenarioSpec, out: Path) -> ScenarioBundle:
    pipe = PIPES[spec.variant["pipe"]]
    fault = next(f for f in FAULTS[pipe.name] if f.id == spec.variant["fault"])
    rng, D = random.Random(spec.seed), pipe.day
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    days = [D - dt.timedelta(days=i) for i in range(HISTORY - 1, -1, -1)]
    last = {"decline": 0.62, "rise": 1.45}.get(fault.args[0] if fault.how == "healthy" else "", 1.0)
    good = pipe.raw(rng, days, last)
    bad = {t: [dict(r) for r in rs] for t, rs in good.items()}
    start = D if fault.sudden else None
    if fault.extra:  # a repeated delivery that the healthy pipeline absorbs
        t, op, *args = fault.extra
        _change(bad, t, op, tuple(args), pipe.dates.get(t), start, rng)
    if fault.how == "raw":
        _change(bad, fault.root, fault.args[0], fault.args[1:], pipe.dates.get(fault.root), start, rng)
    before = {m: d.sql + "\n" for m, d in pipe.models.items()}
    after = dict(before)
    changed = fault.root if fault.how == "sql" else None
    if fault.how == "sql":
        old, new = fault.args
    elif fault.args == ("refactor",):
        changed, old, new = REFACTOR[pipe.name]
    if changed:
        if before[changed].count(old) != 1:
            raise ValueError(f"{spec.id}: the text to replace occurs {before[changed].count(old)} times")
        after[changed] = before[changed].replace(old, new)

    path = out / "warehouse.duckdb"
    with duckdb.connect(":memory:") as con:
        _load(con, out, "good", pipe, good)
        if _build_models(con, "good", before):
            raise ValueError(f"{spec.id}: the healthy pipeline does not build")
        _load(con, out, "bad", pipe, bad)
        errors = _build_models(con, "bad", after)
        if fault.how == "fail":
            errors[pipe.asset] = "Out of Memory Error: failed to allocate data of size 512.0 MiB"
        if (fault.category == "schema_change" and fault.how == "sql" or fault.how == "fail") != bool(errors):
            raise ValueError(f"{spec.id}: unexpected build result {errors}")
        con.execute(f"ATTACH '{path.as_posix()}' AS w")
        for t in [*pipe.types, *pipe.models]:
            date = pipe.models[t].date if t in pipe.models else pipe.dates.get(t)
            if t in errors and date:  # not rebuilt: the table still holds the result of the previous run
                con.execute(f"CREATE TABLE w.{t} AS SELECT * FROM good.{t} WHERE CAST({date} AS DATE) < DATE '{D}'")
            elif t in errors:  # a report without dates: what the previous run made of the tables of that run
                con.execute(f"USE w; CREATE TABLE {t} AS {compile_dbt_sql(before[t])}; USE memory")
            elif start and date and t in pipe.models:
                con.execute(f"CREATE TABLE w.{t} AS SELECT * FROM good.{t} WHERE {date} < DATE '{D}' UNION ALL BY NAME SELECT * FROM bad.{t} WHERE {date} >= DATE '{D}'")
            else:
                con.execute(f"CREATE TABLE w.{t} AS SELECT * FROM bad.{t}")
        date = pipe.models[pipe.asset].date
        day_sql = f" WHERE {date} = DATE '{D}'" if date and start else ""
        good_v, now_v = (con.execute(f"SELECT SUM({pipe.column}) FROM {s}.{pipe.asset}{day_sql}").fetchone()[0] for s in ("good", "w"))
        prev = con.execute(f"SELECT {pipe.column} FROM w.{pipe.asset} WHERE {date} < DATE '{D}' ORDER BY {date} DESC LIMIT 1").fetchone()[0] if date and start else good_v
        con.execute("USE w")
        tests = [(n, a, con.execute(f"SELECT COUNT(*) FROM ({q})").fetchone()[0]) for n, a, q in pipe.tests]
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}" + (f" WHERE CAST({d} AS DATE) = DATE '{D}'" if (d := pipe.dates.get(t)) else "")).fetchone()[0] for t in pipe.types}
        offered = dict(counts)  # what the source had. Only a load that lost rows differs; otherwise it would look exactly like a quiet day
        if fault.how == "raw" and fault.args[0] == "drop":
            offered[fault.root] = con.execute(f"SELECT COUNT(*) FROM memory.good.{fault.root} WHERE CAST({pipe.dates[fault.root]} AS DATE) = DATE '{D}'").fetchone()[0]
        con.execute("USE memory; DETACH w")

    # the gate: a fault must be noticeable, a healthy case must show nothing but real business
    effect = abs(((now_v or 0) - good_v) / good_v)
    failing = [(n, a, k) for n, a, k in tests if k]
    if fault.root and effect < 0.08 and not failing and not errors:
        raise ValueError(f"{spec.id}: the fault cannot be noticed (effect {effect:.1%})")
    if not fault.root and (effect > 1e-9 or failing):
        raise ValueError(f"{spec.id}: the healthy case is not healthy")
    change = None if now_v is None or errors else round((now_v / prev - 1) * 100, 1)

    evidence = _write_artifacts(out, pipe, fault, before, after, changed, errors, tests, counts, offered, rng)
    g = nx.DiGraph([(u, m) for m, s in after.items() for u in analyze_sql(s).tables])
    g.add_edge(pipe.asset, pipe.dashboard)
    route = nx.shortest_path(g, fault.root, pipe.dashboard) if fault.root else []
    gt = GroundTruth(spec.id, fault.category, fault.root, fault.category, route, evidence, pipe.metric, D.isoformat(), change or 0.0,
                     f"{fault.title}. {'Starts on the incident day' if fault.sudden else 'Affects all data'}; code history {'available' if fault.history else 'not available'}.")
    incident = _incident(pipe, fault, change, bool(errors), rng)
    (out / "ground_truth.json").write_text(json.dumps(asdict(gt), indent=1), encoding="utf-8")
    (out / "incident.json").write_text(json.dumps(incident, indent=1), encoding="utf-8")
    return ScenarioBundle(spec, out, path, [], gt, incident)


def _incident(pipe: Pipe, fault: Fault, change: float | None, stale: bool, rng: random.Random) -> dict:
    """What a business user would write. Only the measured figure is used, never the cause."""
    m, when = pipe.metric, f"{pipe.day:%b} {pipe.day.day}"
    dated = fault.sudden and pipe.models[pipe.asset].date is not None
    if stale:
        title, text = f"{m} not updated", f"{m} was not updated: the report still shows the figures of the previous run, without {when}."
    elif fault.args == ("calm",) or change is None or abs(change) < 1:
        title, text = f"Is {m} correct?", f"A colleague thinks that {m} looks odd. Please check whether something is wrong."
    elif dated:
        word = rng.choice(["dropped", "fell"] if change < 0 else ["rose", "increased"])
        title = f"{m} {'down' if change < 0 else 'up'} {abs(change):.0f}% on {when}"
        text = f"{m} {word} by {abs(change):.0f}% on {when} compared with the day before. Nobody in the business can explain it."
    else:
        side = "lower" if change < 0 else "higher"
        size = f"about {abs(change):.0f}% {side} than"
        if change < -99.4:  # nobody writes "100% lower" or "103% lower"
            size = "almost zero, far below" if change >= -100 else "negative, far below"
        title, text = f"{m} too {'low' if change < 0 else 'high'}", f"{m} in the report is {size} the figures finance keeps on its own."
    return {"title": title, "description": text, "metric": m, "period_start": (pipe.day - dt.timedelta(days=1)).isoformat() if dated else None,
            "period_end": pipe.day.isoformat()}  # always given: without a date a method would compare with the day the test is run


def _write_artifacts(out: Path, pipe: Pipe, fault: Fault, before: dict, after: dict, changed: str | None, errors: dict, tests: list,
                     counts: dict, offered: dict, rng: random.Random) -> list[str]:
    """dbt manifest, SQL files, test results, OpenLineage events, logs, docs and (if available) commits. Returns the relevant evidence ids."""
    D, proj, night = pipe.day, pipe.name, pipe.day + dt.timedelta(days=1)
    evidence: list[str] = []

    def save(name: str, content) -> None:
        f = out / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content if isinstance(content, str) else json.dumps(content, indent=1), encoding="utf-8")

    uid = {t: f"source.{proj}.raw.{t.removeprefix('raw_')}" for t in pipe.types} | {m: f"model.{proj}.{m}" for m in pipe.models}
    deps = {m: sorted(analyze_sql(s).tables) for m, s in after.items()}
    metric = {"name": pipe.metric, "column": pipe.column, "asset": pipe.asset, **({"date_column": d} if (d := pipe.models[pipe.asset].date) else {})}
    nodes = {uid[m]: {"resource_type": "model", "name": m, "original_file_path": f"models/{m}.sql", "raw_code": after[m], "description": d.description,
                      "config": {"materialized": "incremental" if d.date else "table"},
                      "meta": {"asset_type": d.kind, "metrics": [metric] if m == pipe.asset else []}, "depends_on": {"nodes": [uid[u] for u in deps[m]]}}
             for m, d in pipe.models.items()}
    nodes |= {f"test.{proj}.{n}": {"resource_type": "test", "name": n, "depends_on": {"nodes": [uid[a]]}} for n, a, _ in tests}
    sources = {uid[t]: {"resource_type": "source", "source_name": "raw", "name": t.removeprefix("raw_"), "description": "",
                        "columns": {c: {"name": c, "data_type": k.lower()} for c, k in cols.items()}} for t, cols in pipe.types.items()}
    save("dbt_project/target/manifest.json", {"metadata": {"project_name": proj}, "nodes": nodes, "sources": sources, "exposures": {
        f"exposure.{proj}.{pipe.dashboard}": {"name": pipe.dashboard, "type": "dashboard", "meta": {"metrics": [metric]}, "depends_on": {"nodes": [uid[pipe.asset]]}}}})
    for m, s in after.items():
        save(f"dbt_project/models/{m}.sql", s)
    save("dbt_project/target/run_results.json", {"results": [
        {"unique_id": f"test.{proj}.{n}", "status": "fail" if k else "pass", "failures": k, "asset_key": a, "run_at": _ts(night, 3, 5),
         "message": f"Got {k} results, configured to fail if != 0" if k else None} for n, a, k in tests]})
    evidence += [f"dq:{n}" for n, _, k in tests if k]

    first = next((m for m, e in errors.items() if e != "skipped"), None)
    events = [{"eventType": "FAIL" if m == first else "COMPLETE", "eventTime": _ts(night, 2, 10 + i),
               "job": {"namespace": proj, "name": f"{proj}.{m}"},
               "run": {"runId": _sha(proj, m)[:32], "facets": {"errorMessage": {"message": errors[m]}} if m == first else {}},
               "inputs": [{"name": u} for u in deps[m]], "outputs": [{"name": m}]} for i, m in enumerate(pipe.models) if errors.get(m) != "skipped"]
    save("lineage/openlineage_events.json", events)
    log = [f"{_ts(night, 2, 0)[:19].replace('T', ' ')} INFO  running {len(pipe.models)} models"]
    for i, m in enumerate(pipe.models):
        t = _ts(night, 2, 10 + i)[:19].replace("T", " ")
        log.append(f"{t} ERROR model {m}: {errors[m]}" if m == first else f"{t} WARN  model {m} skipped because an upstream model was not built" if m in errors else f"{t} INFO  model {m} built")
    save("logs/dbt_run.log", "\n".join(log) + "\n")
    if first:
        evidence += [f"run:{first}", "log:dbt_run.log"]
    # the loader reports row counts only; nobody writes the cause of a problem into a log
    if counts != offered:
        evidence.append("log:loader.log")
    save("logs/loader.log", "\n".join(f"{_ts(night, 1, 5 + i)[:19].replace('T', ' ')} INFO  {t}: {offered[t]} rows in source, {n} rows written" for i, (t, n) in enumerate(counts.items())) + "\n")
    save("docs/overview.md", f"# {proj.title()} pipeline\n\n{pipe.metric} is shown on `{pipe.dashboard}` and comes from `{pipe.asset}.{pipe.column}`.\n\n"
         + "\n".join(f"* `{m}`: {d.description}" for m, d in pipe.models.items()) + "\n")

    if fault.history:
        commits = []

        def commit(model: str, old: str, new: str, back: int, message: str) -> str:
            sha = _sha(proj, fault.id, model, message)[:40]
            when = D - dt.timedelta(days=back)
            commits.append({"sha": sha, "author": rng.choice(["A. Novak", "J. Lind", "S. Okoye"]), "date": _ts(when, 15, 20), "message": message,
                            "files": [{"path": f"models/{model}.sql", "before": old, "after": new}]})
            return sha
        other = rng.choice([m for m in pipe.models if m != changed])
        commit(other, "-- owner: data team\n" + after[other], after[other], rng.randint(4, 12), f"Remove old comment from {other}")
        if changed:
            sha = commit(changed, before[changed], after[changed], 0 if fault.sudden else 1, f"Update {changed}")
            if fault.root:
                evidence.append(f"commit:{sha}")
        save("git/commits.json", {"commits": commits})
    return evidence
