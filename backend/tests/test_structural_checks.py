"""Checks that need neither code history nor dates. Half of these are healthy pipelines that only look suspicious."""
import datetime as dt

import duckdb
import pytest

from app.agents.change_investigation import is_overdue, notable_volume_change
from app.agents.context import PipelineContext, null_emitter
from app.agents.hypothesis_testing import _numbers_lost
from app.agents.structural_checks import check_structure
from app.graph.lineage import LineageBuilder
from app.sqlsafety.executor import ReadOnlyExecutor

ORDERS = "SELECT i AS order_id, i % 7 + 1 AS customer_id, DATE '2024-01-01' + CAST(i AS INT) AS order_date, i * 10 AS amount FROM range(1, 41) t(i)"
CUSTOMERS = "SELECT i AS customer_id, 'c' || i AS full_name FROM range(1, 8) t(i)"


@pytest.fixture
def check(tmp_path):
    def go(raw: dict, models: dict, dq=(), failed=(), docs=None, si=None, day=None, measures=None):
        """raw: table -> SQL that creates it. models: name -> SQL, in build order. A model that cannot be built is left out."""
        path = tmp_path / f"w{len(list(tmp_path.iterdir()))}.duckdb"
        lineage = LineageBuilder()
        with duckdb.connect(str(path)) as con:
            for name, sql in {**raw, **models}.items():
                try:
                    con.execute(f'CREATE TABLE "{name}" AS {sql}')
                except duckdb.Error:
                    assert name in dict(failed)
            built = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        for name in raw:
            lineage.add_asset(name, "manual", asset_type="source")
        for name, sql in models.items():
            lineage.add_asset(name, "manual", asset_type="transformation", sql=sql, description=(docs or {}).get(name, ""))
            for up in [*raw, *models]:
                if up != name and f" {up}" in sql:
                    lineage.add_edge(up, name, "manual")
        ctx = PipelineContext(name="t", graph=lineage.build(), executor=ReadOnlyExecutor(path))
        findings = [{"id": f"D{i}", "finding_type": "dq_failure", "asset_key": a, "source": {"ref": t}, "detail": ""} for i, (a, t) in enumerate(dq)]
        findings += [{"id": f"R{i}", "finding_type": "run_failure", "asset_key": a, "source": {}, "detail": m} for i, (a, m) in enumerate(failed)]
        assert built
        out = check_structure(ctx, {"candidate_assets": list(ctx.graph.nodes)}, findings, null_emitter, si, day, measures)
        assert all(r.validation_status == "accepted" and not r.error for r in ctx.executor.records)
        return [(f["asset_key"], f["category_hint"], f["data"]["status"]) for f in out]
    return go


# ---------------------------------------------------------------- failures are followed to where they start

def test_empty_values_are_followed_through_a_cte_and_a_rename(check):
    raw = {"raw_orders": "SELECT * REPLACE (CASE WHEN order_id < 4 THEN NULL ELSE amount END AS amount) FROM (" + ORDERS + ")"}
    models = {"stg_orders": "WITH x AS (SELECT order_id, amount / 100.0 AS total FROM raw_orders) SELECT order_id, total FROM x",
              "fct": "SELECT order_id, total AS paid FROM stg_orders"}
    assert check(raw, models, dq=[("fct", "not_null_fct_paid")]) == [("raw_orders", "data_quality", "confirmed")]


LEFT_JOIN = {"stg_orders": "SELECT order_id, customer_id FROM raw_orders",
             "fct": "SELECT o.order_id, c.full_name FROM stg_orders o LEFT JOIN raw_customers c ON o.customer_id = c.customer_id"}


def test_join_without_partner_is_followed_to_the_empty_key(check):
    raw = {"raw_customers": CUSTOMERS, "raw_orders": "SELECT * REPLACE (CASE WHEN order_id < 6 THEN NULL ELSE customer_id END AS customer_id) FROM (" + ORDERS + ")"}
    assert check(raw, LEFT_JOIN, dq=[("fct", "fct__full_name_not_null")]) == [("raw_orders", "data_quality", "confirmed")]


def test_few_values_used_by_many_rows_mean_that_the_joined_table_lacks_entries(check):
    raw = {"raw_customers": CUSTOMERS + " WHERE i < 6", "raw_orders": ORDERS}
    assert check(raw, LEFT_JOIN, dq=[("fct", "fct__full_name_not_null")]) == [("raw_customers", "missing_data", "confirmed")]


def test_missing_entries_are_followed_to_the_table_that_lost_them(check):
    raw = {"raw_people": "SELECT i AS customer_id, i % 3 AS city_id FROM range(1, 8) t(i)", "raw_cities": "SELECT i AS city_id, 'x' AS city FROM range(1, 3) t(i)", "raw_orders": ORDERS}
    models = {"dim_customers": "SELECT p.customer_id, c.city FROM raw_people p JOIN raw_cities c ON p.city_id = c.city_id",
              "fct": "SELECT o.order_id, d.city FROM raw_orders o LEFT JOIN dim_customers d ON o.customer_id = d.customer_id"}
    assert check(raw, models, dq=[("fct", "not_null_fct_city")]) == [("raw_cities", "missing_data", "confirmed")]


def test_scattered_values_without_partner_are_not_claimed_as_proof(check):
    raw = {"raw_customers": CUSTOMERS, "raw_orders": "SELECT * REPLACE (CASE WHEN order_id < 6 THEN 900 + order_id ELSE customer_id END AS customer_id) FROM (" + ORDERS + ")"}
    assert check(raw, LEFT_JOIN, dq=[("fct", "fct__full_name_not_null")]) == [("fct", "join_change", "inconclusive")]


def test_duplicates_are_followed_through_a_union(check):
    raw = {"raw_a": ORDERS, "raw_b": "SELECT * REPLACE (order_id + 100 AS order_id) FROM (" + ORDERS + ") UNION ALL SELECT 101, 1, DATE '2024-01-02', 5"}
    models = {"fct": "SELECT order_id, amount FROM raw_a UNION ALL SELECT order_id, amount FROM raw_b"}
    assert check(raw, models, dq=[("fct", "unique_fct_order_id")]) == [("raw_b", "duplicate_records", "confirmed")]


def test_duplicates_created_by_a_one_to_many_join_stay_at_the_join(check):
    raw = {"raw_orders": ORDERS, "raw_items": "SELECT i AS item_id, i % 40 + 1 AS order_id FROM range(0, 120) t(i)"}
    models = {"fct": "SELECT o.order_id, i.item_id FROM raw_orders o JOIN raw_items i ON o.order_id = i.order_id"}
    assert check(raw, models, dq=[("fct", "unique_fct_order_id")]) == [("fct", "join_change", "confirmed")]


def test_wrong_join_key_and_missing_condition(check):
    raw = {"raw_orders": ORDERS, "raw_customers": CUSTOMERS}
    wrong = {"fct": "SELECT o.order_id, c.full_name FROM raw_orders o JOIN raw_customers c ON o.order_id = c.customer_id"}
    assert check(raw, wrong) == [("fct", "join_change", "confirmed")]


def test_join_on_the_own_identifier_while_the_reference_is_unused(check):
    raw = {"raw_heroes": "SELECT i AS id, i % 5 + 1 AS team_id, i AS height FROM range(1, 31) t(i)", "raw_teams": "SELECT i AS id, 't' || i AS label FROM range(1, 6) t(i)"}
    sql = "SELECT h.id, t.label FROM raw_heroes h LEFT JOIN raw_teams t ON h.{} = t.id"
    assert check(raw, {"fct": sql.format("id")}) == [("fct", "join_change", "confirmed")]


def test_join_without_condition(check):
    models = {"fct": "SELECT o.order_id, c.full_name FROM raw_orders o CROSS JOIN raw_customers c"}
    assert check({"raw_orders": ORDERS, "raw_customers": CUSTOMERS}, models) == [("fct", "join_change", "confirmed")]


@pytest.mark.parametrize("message", ['Binder Error: Table "s" does not have a column named "amount"', 'ERROR: column s.amount does not exist',
                                     "SQL compilation error: invalid identifier 'S.AMOUNT'"])
def test_failed_build_is_traced_to_the_model_that_renamed_the_column(check, message):
    models = {"stg_orders": "SELECT order_id, amount AS order_amount FROM raw_orders", "fct": "SELECT s.order_id, s.amount FROM stg_orders s"}
    assert check({"raw_orders": ORDERS}, models, failed=[("fct", message)]) == [("stg_orders", "schema_change", "confirmed")]


def test_missing_column_without_a_replacement_is_not_confirmed(check):
    models = {"stg_orders": "SELECT order_id FROM raw_orders", "fct": "SELECT s.order_id, s.discount FROM stg_orders s"}
    found = check({"raw_orders": ORDERS}, models, failed=[("fct", 'Table "s" does not have a column named "discount"')])
    assert found == [("stg_orders", "schema_change", "inconclusive")]


def test_date_filter_that_contradicts_the_description(check):
    models = {"stg_orders": "SELECT * FROM raw_orders WHERE order_date >= DATE '2024-01-15'"}
    assert check({"raw_orders": ORDERS}, models, docs={"stg_orders": "Orders in 2024."}) == [("stg_orders", "filter_change", "confirmed")]
    assert check({"raw_x": ORDERS}, {"stg_x": "SELECT * FROM raw_x WHERE order_date >= DATE '2024-01-15'"}, docs={"stg_x": "Recent orders."}) == []


VISITS = "SELECT i AS visit_id, i % 9 AS ticket_id, TIMESTAMP '2024-01-01' + INTERVAL (i) HOUR AS seen_at, 2.0 AS cost FROM range(0, 480) t(i)"  # 24 rows a day, 20 days
DAY = dt.date(2024, 1, 20)


def test_sort_order_that_contradicts_the_description(check):
    sql = "SELECT * FROM raw_visits QUALIFY ROW_NUMBER() OVER (PARTITION BY ticket_id ORDER BY seen_at {}) = 1"
    for order, text, bad in [("ASC", "The latest visit of a ticket.", True), ("DESC", "The latest visit of a ticket.", False), ("ASC", "First visit.", False),
                             ("DESC", "First visit.", True), ("ASC", "One visit per ticket.", False)]:
        assert check({"raw_visits": VISITS}, {"m": sql.format(order)}, docs={"m": text}) == ([("m", "transformation_logic", "confirmed")] if bad else []), (order, text)


def test_average_that_is_reported_as_a_total(check):
    sql = "SELECT ticket_id, AVG(cost) AS {} FROM raw_visits GROUP BY ticket_id"
    for col, text, bad in [("costs", "Costs per ticket.", True), ("costs", "Average costs per ticket.", False), ("cost_level", "Costs per ticket.", False)]:
        assert check({"raw_visits": VISITS}, {"m": sql.format(col)}, docs={"m": text}, measures={"m": col}) == ([("m", "aggregation_change", "confirmed")] if bad else [])


STATES = VISITS.replace("2.0 AS cost", "CASE WHEN i % 4 = 0 THEN {} ELSE 'open' END AS state")


@pytest.mark.parametrize("value, bad", [
    ("CASE WHEN i >= 456 THEN 'void' ELSE 'closed' END", True),    # another code since the last day
    ("'Closed '", False),                                          # only written differently; the model repairs it
    ("'closd'", True),                                             # never matches, but something very similar is there
    ("CASE WHEN i >= 456 THEN 'open' ELSE 'closed' END", False),   # nothing new appears, it may simply not have happened
    ("'paused'", False)])
def test_condition_value_that_no_longer_arrives(check, value, bad):
    models = {"stg_visits": "SELECT visit_id, seen_at, LOWER(TRIM(state)) AS state FROM raw_visits", "m": "SELECT visit_id FROM stg_visits WHERE state <> 'closed'"}
    assert check({"raw_visits": STATES.format(value)}, models, day=DAY) == ([("raw_visits", "data_quality", "confirmed")] if bad else [])


@pytest.mark.parametrize("where, bad", [
    ("CAST(seen_at AS DATE) BETWEEN DATE '2024-01-09' AND DATE '2024-01-11'", True),
    ("CAST(seen_at AS DATE) = DATE '2024-01-10'", False),          # a single day can be a holiday
    ("dayofweek(seen_at) IN (0, 6)", False)])                      # closed at weekends
def test_days_without_rows(check, where, bad):
    raw = {"raw_visits": f"SELECT * FROM ({VISITS}) WHERE NOT ({where})"}
    assert check(raw, {"m": "SELECT visit_id FROM raw_visits"}, day=DAY) == ([("raw_visits", "missing_data", "confirmed")] if bad else [])


def test_days_without_rows_do_not_explain_a_change_on_one_day(check):
    raw = {"raw_visits": f"SELECT * FROM ({VISITS}) WHERE NOT (CAST(seen_at AS DATE) BETWEEN DATE '2024-01-09' AND DATE '2024-01-11')"}
    assert check(raw, {"m": "SELECT visit_id FROM raw_visits"}, day=DAY, si={"period_start": "2024-01-19"}) == []


@pytest.mark.parametrize("sql, pct, found", [
    ("cost / 100.0", -99, [("m", "transformation_logic", "confirmed")]), ("cost", 9900, [("raw_visits", "schema_change", "confirmed")]),
    ("cost / 60.0", -99, []), ("cost", -30, []), ("cost / 100.0", None, [])])
def test_report_that_is_wrong_by_a_round_factor(check, sql, pct, found):
    out = check({"raw_visits": VISITS}, {"m": f"SELECT visit_id, {sql} AS cost FROM raw_visits"}, day=DAY, si={"reported_change_pct": pct}, measures={"m": "cost", "raw_visits": "cost"})
    assert out == found


@pytest.mark.parametrize("keep, key, lost", [("i % 2 = 0 OR i < 456", "i", 0.5), ("i < 468", "i", 0.0), ("i < 468", "hash(i) % 1000000", None)])
def test_lost_rows_leave_gaps_in_the_numbers_but_a_quiet_day_does_not(tmp_path, keep, key, lost):
    path = tmp_path / "w.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(f"CREATE TABLE raw_visits AS SELECT CAST({key} AS BIGINT) AS visit_id, TIMESTAMP '2024-01-01' + INTERVAL (i) HOUR AS seen_at FROM range(0, 480) t(i) WHERE {keep}")
    lineage = LineageBuilder()
    lineage.add_asset("raw_visits", "manual", asset_type="source")
    ctx = PipelineContext(name="t", graph=lineage.build(), executor=ReadOnlyExecutor(path))
    got = _numbers_lost(ctx, "raw_visits", DAY, lambda sql, purpose: ctx.executor.run(sql, purpose=purpose, agent="t"))
    assert got == (None if lost is None else pytest.approx(lost, abs=0.05))


# ---------------------------------------------------------------- healthy pipelines that look suspicious

EMPLOYEES = "SELECT i AS employee_id, CASE WHEN i > 3 THEN i % 3 + 1 END AS manager_id FROM range(1, 21) t(i)"
HEALTHY = {
    "self join": ({"raw_employees": EMPLOYEES}, "SELECT e.employee_id, m.employee_id AS boss FROM raw_employees e LEFT JOIN raw_employees m ON e.manager_id = m.employee_id"),
    "role name": ({"raw_orders": "SELECT order_id, customer_id AS billing_customer_id, 1 AS customer_id FROM (" + ORDERS + ")", "raw_customers": CUSTOMERS},
                  "SELECT o.order_id FROM raw_orders o JOIN raw_customers c ON o.billing_customer_id = c.customer_id"),
    "plain id": ({"raw_orders": "SELECT order_id AS id, customer_id FROM (" + ORDERS + ")", "raw_customers": "SELECT customer_id AS id, full_name FROM (" + CUSTOMERS + ")"},
                 "SELECT o.id, c.full_name FROM raw_orders o JOIN raw_customers c ON o.customer_id = c.id"),
    "extension table with the same id": ({"raw_users": "SELECT i AS id, i AS height FROM range(1, 31) t(i)", "raw_profiles": "SELECT i AS id, 'x' AS bio FROM range(1, 11) t(i)"},
                                         "SELECT u.id, p.bio FROM raw_users u LEFT JOIN raw_profiles p ON u.id = p.id"),
    "one-row settings table": ({"raw_orders": ORDERS, "raw_settings": "SELECT 1 AS customer_id, 0.2 AS tax"}, "SELECT o.order_id, o.amount * s.tax AS tax FROM raw_orders o CROSS JOIN raw_settings s"),
    "condition in WHERE": ({"raw_orders": ORDERS, "raw_customers": CUSTOMERS}, "SELECT o.order_id FROM raw_orders o, raw_customers c WHERE o.customer_id = c.customer_id"),
    "duplicates removed downstream": ({"raw_orders": ORDERS + " UNION ALL SELECT 1, 2, DATE '2024-01-02', 10"}, "SELECT DISTINCT order_id, amount FROM raw_orders"),
    "one row per item": ({"raw_items": "SELECT i % 40 + 1 AS order_id, i AS item_id FROM range(0, 120) t(i)"}, "SELECT order_id, item_id FROM raw_items"),
}


@pytest.mark.parametrize("name", HEALTHY)
def test_healthy_pipelines_are_not_blamed(check, name):
    raw, sql = HEALTHY[name]
    assert check(raw, {"fct": sql}) == []


# ---------------------------------------------------------------- rows per day

@pytest.mark.parametrize("days, overdue", [
    (range(1, 20), True),                                             # daily, and the 20th is missing
    ([d for d in range(1, 20) if dt.date(2024, 1, d).weekday() < 5], False),  # weekdays only; the 20th is a Saturday
    ([1, 2, 9, 10, 16], False),                                       # sign-ups at random times
    ([1, 2], False),                                                  # too little history to know
])
def test_only_a_steady_table_can_be_overdue(tmp_path, days, overdue):
    path = tmp_path / "w.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE TABLE t (d DATE)")
        con.executemany("INSERT INTO t VALUES (?)", [[dt.date(2024, 1, d)] for d in days])
    ctx = PipelineContext(name="t", graph=LineageBuilder().build(), executor=ReadOnlyExecutor(path))
    assert is_overdue(ctx, "t", "d", dt.date(2024, 1, 20)) is overdue


def test_small_counts_are_not_an_anomaly():
    assert not notable_volume_change(1, 3) and not notable_volume_change(0, None)
    assert notable_volume_change(240, 400) and not notable_volume_change(380, 400)
