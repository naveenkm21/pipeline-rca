"""Suite L: the problems of suite C inside a large warehouse of about 300 tables.

    python -m app.evaluation.cli --modes full --scenarios suite:L

The fault, its figure and its right answer are those of suite C. Added around it:
  * two more layers between every source and the first model, and three more reports that read the affected tables
  * 28 other departments with their own sources, models, tests, logs, code changes and dashboards. As in a real company, not all of them are fine:
    some tests have been failing for weeks, models are changed on the incident day, one model fails that night and one load is incomplete.
    None of this can reach the reported figure, because nothing connects the departments.
Problems without code history have none for the other departments either, so that the missing history does not point at the answer.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import re
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

import duckdb

from app.evaluation import suite_c
from app.evaluation.scenarios import ScenarioBundle, ScenarioSpec, _sha, _ts
from app.evaluation.suite_c import HISTORY, Model, Pipe
from app.graph.sql_analysis import analyze_sql, compile_dbt_sql

# department: event, party, group of parties, measured value
DEPARTMENTS = [
    ("payroll", "payslips", "employees", "divisions", "gross_pay"), ("recruiting", "applications", "candidates", "openings", "expected_salary"),
    ("travel", "trips", "travellers", "cost_centers", "trip_cost"), ("fleet", "refuels", "vehicles", "depots", "litres"),
    ("procurement", "purchase_orders", "suppliers", "categories", "order_value"), ("warehouse", "stock_moves", "bins", "zones", "units_moved"),
    ("support", "tickets", "agents", "queues", "handling_minutes"), ("marketing", "campaign_clicks", "campaigns", "channels", "click_cost"),
    ("webshop", "web_orders", "shoppers", "countries", "basket_value"), ("returns", "return_requests", "return_reasons", "reason_groups", "refund_value"),
    ("subscriptions", "renewals", "subscriptions", "tiers", "renewal_value"), ("events", "registrations", "attendees", "venues", "ticket_price"),
    ("training", "course_bookings", "learners", "courses", "course_price"), ("facilities", "work_orders", "buildings", "districts", "repair_cost"),
    ("security", "badge_scans", "badges", "gates", "scan_seconds"), ("insurance", "claims", "policies", "products", "claim_value"),
    ("treasury", "transfers", "bank_accounts", "banks", "transfer_value"), ("production", "batches", "machines", "plants", "batch_weight"),
    ("quality", "inspections", "inspectors", "labs", "defect_rate"), ("catering", "meals", "canteens", "regions_served", "meal_price"),
    ("rental", "bookings", "apartments", "cities", "booking_value"), ("parking", "parking_stays", "car_parks", "operators", "stay_price"),
    ("research", "experiments", "projects", "programmes", "compute_hours"), ("legal", "case_hours", "lawyers", "practices", "billed_hours"),
    ("advertising", "impressions", "adverts", "advertisers", "impression_cost"), ("grants", "payouts", "grant_holders", "funds", "payout_value"),
    ("streaming", "plays", "listeners", "markets", "seconds_played"), ("restaurants", "table_orders", "dining_tables", "restaurants", "bill_value")]


def _singular(word: str) -> str:
    return re.sub(r"ies$", "y", word) if word.endswith("ies") else re.sub(r"s$", "", word)


def catalog(hidden: bool | None = None) -> list[ScenarioSpec]:
    return [replace(s, id="l" + s.id[1:], suite=s.suite.replace("C", "L", 1)) for s in suite_c.catalog(hidden)]


# ============================================================================ the affected pipeline, with more layers

def deepen(pipe: Pipe) -> Pipe:
    models: dict[str, Model] = {}
    for t in pipe.types:
        name = t.removeprefix("raw_")
        date = pipe.dates.get(t)
        models[f"base_{name}"] = Model("staging", f"{name.replace('_', ' ').capitalize()} as delivered.", f"select *\nfrom {{{{ source('raw', '{name}') }}}}", date)
        models[f"prep_{name}"] = Model("staging", f"{name.replace('_', ' ').capitalize()}, prepared for the models.", f"select *\nfrom {{{{ ref('base_{name}') }}}}", date)
    for m, d in pipe.models.items():
        models[m] = replace(d, sql=re.sub(r"\{\{ source\('raw', '(\w+)'\) \}\}", r"{{ ref('prep_\1') }}", d.sql))
    parent = sorted(t for t in analyze_sql(pipe.models[pipe.asset].sql).tables)[0]
    word = pipe.metric.lower().replace(" ", "_")
    models[f"rpt_{word}_overview"] = Model("aggregate", f"{pipe.metric} for the management overview.", f"select *\nfrom {{{{ ref('{pipe.asset}') }}}}", pipe.models[pipe.asset].date)
    models[f"rpt_{word}_export"] = Model("aggregate", f"{pipe.metric} for the finance export.", f"select *\nfrom {{{{ ref('{pipe.asset}') }}}}", pipe.models[pipe.asset].date)
    models[f"rpt_{parent.split('_', 1)[1]}_detail"] = Model("aggregate", "Single rows for the audit.", f"select *\nfrom {{{{ ref('{parent}') }}}}", pipe.models[parent].date)
    return replace(pipe, models=models)


@contextmanager
def _use(pipe: Pipe):
    old = suite_c.PIPES[pipe.name]
    suite_c.PIPES[pipe.name] = pipe
    try:
        yield
    finally:
        suite_c.PIPES[pipe.name] = old


# ============================================================================ the other departments

def _department(row: tuple) -> dict:
    area, event, party, group, value = row
    e, p, g = _singular(event), _singular(party), _singular(group)
    ref, src = "{{{{ ref('{}') }}}}".format, "{{{{ source('raw', '{}') }}}}".format
    raw = {f"raw_{event}": {f"{e}_id": "INTEGER", f"{p}_id": "INTEGER", "created_at": "TIMESTAMP", value: "DOUBLE", "state": "VARCHAR"},
           f"raw_{party}": {f"{p}_id": "INTEGER", f"{g}_id": "INTEGER", f"{p}_name": "VARCHAR"},
           f"raw_{group}": {f"{g}_id": "INTEGER", f"{g}_name": "VARCHAR"}}
    models = {
        f"stg_{event}": ("staging", f"{event.replace('_', ' ').capitalize()} that were not cancelled.",
                         f"select\n    {e}_id,\n    {p}_id,\n    cast(created_at as date) as created_date,\n    {value}\nfrom {src(event)}\nwhere state <> 'cancelled'"),
        f"stg_{party}": ("staging", f"{party.replace('_', ' ').capitalize()}, one row each.", f"select\n    {p}_id,\n    {g}_id,\n    {p}_name\nfrom {src(party)}"),
        f"dim_{party}": ("transformation", f"{party.replace('_', ' ').capitalize()} with their {g.replace('_', ' ')}.",
                         f"select\n    a.{p}_id,\n    a.{p}_name,\n    b.{g}_name\nfrom {ref('stg_' + party)} a\nleft join {src(group)} b on a.{g}_id = b.{g}_id"),
        f"fct_{event}": ("transformation", f"One row per {e.replace('_', ' ')} with its {g.replace('_', ' ')}.",
                         f"select\n    f.{e}_id,\n    f.created_date,\n    d.{g}_name,\n    f.{value}\nfrom {ref('stg_' + event)} f\nleft join {ref('dim_' + party)} d on f.{p}_id = d.{p}_id"),
        f"agg_daily_{event}": ("aggregate", f"{event.replace('_', ' ').capitalize()} per day.",
                               f"select\n    created_date,\n    sum({value}) as total_{value},\n    count(*) as {event}\nfrom {ref('fct_' + event)}\ngroup by created_date"),
        f"rpt_{event}_by_{g}": ("aggregate", f"{event.replace('_', ' ').capitalize()} per {g.replace('_', ' ')}.",
                                f"select\n    {g}_name,\n    sum({value}) as total_{value}\nfrom {ref('fct_' + event)}\ngroup by {g}_name"),
        f"rpt_{event}_weekly": ("aggregate", f"{event.replace('_', ' ').capitalize()} per week.",
                                f"select\n    date_trunc('week', created_date) as week,\n    sum(total_{value}) as total_{value}\nfrom {ref('agg_daily_' + event)}\ngroup by 1")}
    return {"area": area, "event": event, "value": value, "e": e, "p": p, "g": g, "raw": raw, "models": models,
            "metric": f"{area.capitalize()} {value.replace('_', ' ').title()}", "party": party, "group": group}


def _add_department(con, d: dict, day: dt.date, rng: random.Random, trouble: str | None, history: bool) -> dict:
    """Builds the tables and returns the artifacts of one department."""
    e, p, g, event, value = d["e"], d["p"], d["g"], d["event"], d["value"]
    seed, usual, parties, groups, base = rng.randint(1, 10**6), rng.randint(25, 60), rng.randint(15, 60), rng.randint(3, 6), rng.choice([2, 15, 120, 900])
    first = day - dt.timedelta(days=HISTORY - 1)
    rows, i = [], rng.randint(1, 90) * 1000
    for k in range(HISTORY):
        for _ in range(round(usual * rng.uniform(0.94, 1.06))):
            i += 1
            t = suite_c._stamp(rng, first + dt.timedelta(days=k))
            who = "NULL" if trouble == "old_test" and rng.random() < 0.02 else rng.randint(1, parties)
            rows.append(f"({i},{who},TIMESTAMP '{t}',{round(base * rng.uniform(0.5, 1.5), 2)},'{'cancelled' if rng.random() < 0.07 else 'done'}')")
    offered = sum(f"TIMESTAMP '{day}" in r for r in rows)
    if trouble == "lost_rows":
        rows = [r for r in rows if f"TIMESTAMP '{day}" not in r or rng.random() > 0.35]
    written = sum(f"TIMESTAMP '{day}" in r for r in rows)
    names = list(d["raw"])
    for t, cols in d["raw"].items():
        con.execute(f"CREATE TABLE {t} ({', '.join(f'{c} {k}' for c, k in cols.items())})")
    con.execute(f"INSERT INTO {names[0]} VALUES {','.join(rows)}")
    con.execute(f"INSERT INTO {names[1]} SELECT i, (i + {seed}) % {groups} + 1, '{p}_' || i FROM range(1, {parties + 1}) t(i)")
    con.execute(f"INSERT INTO {names[2]} SELECT i, '{g}_' || i FROM range(1, {groups + 1}) t(i)")
    after = {m: s + "\n" for m, (_, _, s) in d["models"].items()}
    before, commits = dict(after), []

    def commit(model: str, old: str, new: str, back: int, message: str) -> None:
        commits.append({"sha": _sha(d["area"], str(seed), model, message)[:40], "author": rng.choice(["A. Novak", "J. Lind", "S. Okoye"]),
                        "date": _ts(day - dt.timedelta(days=back), 15, 20), "message": message, "files": [{"path": f"models/{model}.sql", "before": old, "after": new}]})
    if history:
        m = rng.choice(list(after))
        commit(m, "-- owner: data team\n" + after[m], after[m], rng.randint(4, 12), f"Remove old comment from {m}")
        if trouble == "changed":  # a change on the incident day that matters in this department only
            m = f"stg_{event}"
            before[m], after[m] = after[m], after[m].rstrip("\n") + f"\n  and {value} < {round(base * 1.3, 1)}\n"
            commit(m, before[m], after[m], 0, f"Update {m}")
    failed = f"fct_{event}" if trouble == "failed_model" else None
    errors: dict[str, str] = {}
    for m, s in after.items():
        up = analyze_sql(s).tables
        if m == failed:
            errors[m] = "Out of Memory Error: failed to allocate data of size 512.0 MiB"
        elif up & set(errors):
            errors[m] = "skipped"
        con.execute(f"CREATE TABLE {m} AS {compile_dbt_sql(s)}")
        date = "created_date" if m.startswith(("stg_" + event, "fct_", "agg_")) else None
        if m in errors and date:
            con.execute(f"DELETE FROM {m} WHERE {date} >= DATE '{day}'")
        elif date and before[m] != s:  # the change counts from the incident day on
            con.execute(f"INSERT INTO {m} SELECT * FROM ({compile_dbt_sql(before[m])}) WHERE {date} < DATE '{day}' AND {e}_id NOT IN (SELECT {e}_id FROM {m})")
    tests = [(f"unique_fct_{event}_{e}_id", f"fct_{event}", f"select {e}_id from fct_{event} group by 1 having count(*) > 1"),
             (f"not_null_fct_{event}_{g}_name", f"fct_{event}", f"select 1 from fct_{event} where {g}_name is null")]
    results = [(n, a, con.execute(f"SELECT COUNT(*) FROM ({q})").fetchone()[0]) for n, a, q in tests]
    return {"commits": commits, "errors": errors, "failed": failed, "tests": results, "after": after,
            "load": {names[0]: (offered, written), names[1]: (parties, parties), names[2]: (groups, groups)}}


def _surround(out: Path, pipe: Pipe, seed: int) -> None:
    """Adds the departments to the warehouse and to every file, in an order that does not show what was there first."""
    rng, D, proj, night = random.Random(seed * 7919 + 17), pipe.day, pipe.name, pipe.day + dt.timedelta(days=1)
    read = lambda n: json.loads((out / n).read_text(encoding="utf-8"))  # noqa: E731
    manifest, results, events = read("dbt_project/target/manifest.json"), read("dbt_project/target/run_results.json"), read("lineage/openlineage_events.json")
    history = (out / "git" / "commits.json").exists()
    commits = read("git/commits.json")["commits"] if history else []
    run_log = (out / "logs" / "dbt_run.log").read_text(encoding="utf-8").splitlines()[1:]
    load_log = (out / "logs" / "loader.log").read_text(encoding="utf-8").splitlines()
    docs = [(out / "docs" / "overview.md").read_text(encoding="utf-8")]
    departments = [_department(r) for r in DEPARTMENTS]
    kinds = ["failed_model", "lost_rows"] + ["old_test"] * 5 + ["changed"] * 6
    trouble = dict(zip(rng.sample(range(len(departments)), len(kinds)), kinds))
    taken = {*pipe.types, *pipe.models}
    stamp = lambda h, m: _ts(night, h, m, rng.randint(0, 59))[:19].replace("T", " ")  # noqa: E731
    with duckdb.connect(str(out / "warehouse.duckdb")) as con:
        for i, d in enumerate(departments):
            if taken & {*d["raw"], *d["models"]}:
                raise ValueError(f"table names of {d['area']} are already used: {taken & {*d['raw'], *d['models']}}")
            taken |= {*d["raw"], *d["models"]}
            a = _add_department(con, d, D, rng, trouble.get(i), history)
            uid = {t: f"source.{proj}.raw.{t.removeprefix('raw_')}" for t in d["raw"]} | {m: f"model.{proj}.{m}" for m in d["models"]}
            agg = f"agg_daily_{d['event']}"
            metric = {"name": d["metric"], "column": f"total_{d['value']}", "asset": agg, "date_column": "created_date"}
            for t, cols in d["raw"].items():
                manifest["sources"][uid[t]] = {"resource_type": "source", "source_name": "raw", "name": t.removeprefix("raw_"), "description": "",
                                               "columns": {c: {"name": c, "data_type": k.lower()} for c, k in cols.items()}}
            for m, (kind, text, _) in d["models"].items():
                ups = sorted(analyze_sql(a["after"][m]).tables)
                dated = m.startswith((f"stg_{d['event']}", "fct_", "agg_"))
                manifest["nodes"][uid[m]] = {"resource_type": "model", "name": m, "original_file_path": f"models/{m}.sql", "raw_code": a["after"][m], "description": text,
                                             "config": {"materialized": "incremental" if dated else "table"},
                                             "meta": {"asset_type": kind, "metrics": [metric] if m == agg else []}, "depends_on": {"nodes": [uid[u] for u in ups]}}
                (out / "dbt_project" / "models" / f"{m}.sql").write_text(a["after"][m], encoding="utf-8")
                err, when = a["errors"].get(m), stamp(2, rng.randint(10, 40))
                run_log.append(f"{when} ERROR model {m}: {err}" if m == a["failed"] else f"{when} WARN  model {m} skipped because an upstream model was not built" if err else f"{when} INFO  model {m} built")
                if err != "skipped":
                    events.append({"eventType": "FAIL" if m == a["failed"] else "COMPLETE", "eventTime": when.replace(" ", "T") + "Z", "job": {"namespace": proj, "name": f"{proj}.{m}"},
                                   "run": {"runId": _sha(proj, m)[:32], "facets": {"errorMessage": {"message": err}} if err else {}},
                                   "inputs": [{"name": u} for u in ups], "outputs": [{"name": m}]})
            manifest["exposures"][f"exposure.{proj}.{d['area']}_dashboard"] = {"name": f"{d['area']}_dashboard", "type": "dashboard", "meta": {"metrics": [metric]},
                                                                               "depends_on": {"nodes": [uid[agg]]}}
            for n, asset, k in a["tests"]:
                manifest["nodes"][f"test.{proj}.{n}"] = {"resource_type": "test", "name": n, "depends_on": {"nodes": [uid[asset]]}}
                results["results"].append({"unique_id": f"test.{proj}.{n}", "status": "fail" if k else "pass", "failures": k, "asset_key": asset, "run_at": _ts(night, 3, 5),
                                           "message": f"Got {k} results, configured to fail if != 0" if k else None})
            commits += a["commits"]
            load_log += [f"{stamp(1, rng.randint(5, 25))} INFO  {t}: {o} rows in source, {w} rows written" for t, (o, w) in a["load"].items()]
            docs.append(f"# {d['area'].title()} pipeline\n\n{d['metric']} is shown on `{d['area']}_dashboard` and comes from `{agg}.total_{d['value']}`.\n\n"
                        + "\n".join(f"* `{m}`: {t}" for m, (_, t, _) in d["models"].items()) + "\n")
    small = out / "small.duckdb"  # 300 small tables take 79 MB with the usual block size and 6 MB with this one
    with duckdb.connect(":memory:") as con:
        con.execute(f"ATTACH '{(out / 'warehouse.duckdb').as_posix()}' AS a (READ_ONLY); ATTACH '{small.as_posix()}' AS b (BLOCK_SIZE 16384); COPY FROM DATABASE a TO b")
    small.replace(out / "warehouse.duckdb")
    n_models = sum(n["resource_type"] == "model" for n in manifest["nodes"].values())
    for part in ("nodes", "sources", "exposures"):
        manifest[part] = dict(sorted(manifest[part].items()))
    results["results"].sort(key=lambda r: r["unique_id"])
    save = lambda n, c: (out / n).write_text(c if isinstance(c, str) else json.dumps(c, indent=1), encoding="utf-8")  # noqa: E731
    save("dbt_project/target/manifest.json", manifest)
    save("dbt_project/target/run_results.json", results)
    save("lineage/openlineage_events.json", sorted(events, key=lambda x: x["eventTime"]))
    save("logs/dbt_run.log", "\n".join([f"{_ts(night, 2, 0)[:19].replace('T', ' ')} INFO  running {n_models} models", *sorted(run_log)]) + "\n")
    save("logs/loader.log", "\n".join(sorted(load_log)) + "\n")
    save("docs/overview.md", "\n".join(sorted(docs)))
    if history:
        save("git/commits.json", {"commits": sorted(commits, key=lambda c: (c["date"], c["sha"]))})


def build(spec: ScenarioSpec, out: Path) -> ScenarioBundle:
    small = replace(spec, id="c" + spec.id[1:], suite=spec.suite.replace("L", "C", 1))
    pipe = deepen(suite_c.PIPES[spec.variant["pipe"]])
    with _use(pipe):
        sb = suite_c.build(small, out)
    _surround(out, pipe, spec.seed)
    sb.spec = spec
    sb.ground_truth.scenario_id = spec.id
    (out / "ground_truth.json").write_text(json.dumps(asdict(sb.ground_truth), indent=1), encoding="utf-8")
    return sb
