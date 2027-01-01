"""Independent check of the agent's answer. It never proposes a cause; it only asks whether the data agree with the named one.

  confirmed   a read-only query, a failed build or a code comparison shows the named fault in the named table
  refuted     the same kind of check shows that the table is fine in this respect
  supported   nothing of the above applies, but a data test fails in the named table itself
  unverified  nothing measurable speaks for the answer

The checked mode keeps `confirmed` and `supported` answers and turns the others into "no conclusion".
"""
from __future__ import annotations

import datetime as dt

from app.agents.autonomous.tools import NAME
from app.agents.context import PipelineContext, parse_date
from app.graph.sql_analysis import analyze_sql, compile_dbt_sql

CODE_KINDS = {"filter_change", "join_change", "aggregation_change", "transformation_logic", "duplicate_records"}
KEEP = {"confirmed", "supported"}
RECENT_DAYS = 3


def verify_answer(ctx: PipelineContext, table: str | None, kind: str | None, day: dt.date | None) -> dict:
    if table is None:
        return {"status": "confirmed", "summary": "the agent names no fault"}
    checks = [_code] if kind in CODE_KINDS else []
    checks += {"missing_data": [_rows], "duplicate_records": [_duplicates], "pipeline_failure": [_build, _stale], "schema_change": [_scale],
               "data_quality": [_values]}.get(kind or "", [])
    refuted = None
    for check in checks:
        found = check(ctx, table, day)
        if found and found["status"] == "confirmed":
            return found
        refuted = refuted or found
    if refuted:
        return refuted
    return _failed_test(ctx, table) or {"status": "unverified", "summary": f"nothing measurable shows this fault in {table}"}


def _result(ok: bool, summary: str) -> dict:
    return {"status": "confirmed" if ok else "refuted", "summary": summary}


def _rows_of(ctx: PipelineContext, sql: str, purpose: str) -> list | None:
    rec = ctx.executor.run(sql, purpose=purpose, agent=NAME) if ctx.executor and ctx.executor.available else None
    return rec.rows if rec and rec.ok else None


def _code(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    """Runs the table's SQL before and after its latest recent change on the same data."""
    recent = []
    for c in ctx.commits:
        when = parse_date(c.get("date"))
        if day and when and 0 <= (day - when).days <= RECENT_DAYS:
            recent += [f for f in c.get("files", []) if f.get("asset_key") == t and f.get("before") and f.get("after")]
    if not recent:
        return None
    old, new = compile_dbt_sql(recent[0]["before"]), compile_dbt_sql(recent[-1]["after"])
    both = [c for c in analyze_sql(new).projections if c in analyze_sql(old).projections]
    if not both:
        return None
    dc = ctx.date_column(t)
    where = f" WHERE CAST({dc} AS DATE) = DATE '{day}'" if dc and dc.lower() in both else ""
    cols = ", ".join(both)
    rows = _rows_of(ctx, f"WITH v1 AS ({old}), v2 AS ({new}), a AS (SELECT {cols} FROM v1{where}), b AS (SELECT {cols} FROM v2{where}) "
                         "SELECT (SELECT COUNT(*) FROM a), (SELECT COUNT(*) FROM (SELECT * FROM a EXCEPT ALL SELECT * FROM b) AS x), "
                         "(SELECT COUNT(*) FROM (SELECT * FROM b EXCEPT ALL SELECT * FROM a) AS y)", f"Compare {t} before and after its recent change")
    if not rows:
        return None
    n, gone, new_rows = rows[0]
    return _result(gone + new_rows > 0.02 * max(n, 1), f"the recent change of {t} alters {max(gone, new_rows)} rows ({n} before)" if gone + new_rows else f"the recent change of {t} does not alter its result")


def _daily(ctx: PipelineContext, t: str, day: dt.date | None, value: str, purpose: str) -> tuple[float, list[float]] | None:
    dc = ctx.date_column(t)
    if not dc or not day:
        return None
    d = f'CAST("{dc}" AS DATE)'
    rows = _rows_of(ctx, f"SELECT CAST({d} AS VARCHAR), {value} FROM {t} WHERE {d} BETWEEN DATE '{day - dt.timedelta(days=7)}' AND DATE '{day}' GROUP BY 1 ORDER BY 1", purpose)
    if not rows:
        return None
    by_day = {r[0]: float(r[1] or 0) for r in rows}
    before = sorted(v for k, v in by_day.items() if k < str(day))
    return (by_day.get(str(day), 0.0), before) if len(before) >= 3 else None


def _rows(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    """Rows lost on the incident day leave gaps in the row numbers; a quiet day does not."""
    v = _daily(ctx, t, day, "COUNT(*)", f"Rows per day of {t}")
    if not v:
        return None
    now, before = v
    if now >= 0.85 * before[0]:
        return _result(False, f"{t} has {now:.0f} rows on {day}, within the usual range")
    key = ctx.unique_key(t)
    if key and key in ctx.columns(t):
        filled = _daily(ctx, t, day, f'CASE WHEN TRY_CAST(MAX("{key}") AS BIGINT) IS NULL THEN NULL ELSE COUNT(DISTINCT "{key}") * 1.0 / '
                                     f'(TRY_CAST(MAX("{key}") AS BIGINT) - TRY_CAST(MIN("{key}") AS BIGINT) + 1) END', f"Gaps in the row numbers of {t}")
        if filled and filled[0] and filled[1][0] and filled[1][-1] <= 1.1 * filled[1][0] and filled[0] >= 0.95 * filled[1][0]:
            return {"status": "unverified", "summary": f"{t} has fewer rows on {day}, but its row numbers have no gaps, so it may have been a quiet day"}
    return _result(True, f"{t} has {now:.0f} rows on {day}, at least {before[0]:.0f} on every day before")


def _duplicates(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    key = ctx.unique_key(t)
    if not key or key not in ctx.columns(t):
        return None
    rows = _rows_of(ctx, f'SELECT COUNT("{key}") - COUNT(DISTINCT "{key}") FROM {t}', f"Repeated keys in {t}")
    return _result(rows[0][0] > 0, f"{rows[0][0]} rows of {t} repeat a value of {key}") if rows else None


def _build(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    failed = [r for r in ctx.runs if r.get("asset_key") == t and r.get("state") in ("FAIL", "ABORT")]
    return _result(True, f"the build of {t} failed: {failed[-1].get('message') or ''}"[:200]) if failed else None


def _stale(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    v = _daily(ctx, t, day, "COUNT(*)", f"Rows per day of {t}")
    return _result(v[0] == 0, f"{t} has {v[0]:.0f} rows on {day}") if v else None


def _scale(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    """A column that changed its type, or a number whose size changed by a factor of five or more."""
    snaps = sorted((s for s in ctx.schema_snapshots if s["asset_key"] == t), key=lambda s: s.get("captured_at") or "")
    for a, b in zip(snaps, snaps[1:]):
        p, q = ({c["name"]: c.get("type") for c in s["columns"]} for s in (a, b))
        lost = [c for c in p if p[c] != q.get(c)]
        if lost:
            return _result(True, f"columns of {t} were removed or changed their type: {', '.join(lost)}")
    seen = False
    for c, ty in ctx.executor.columns(t) if ctx.executor and ctx.executor.available else []:
        if c.endswith("_id") or not any(k in ty.upper() for k in ("INT", "DECIMAL", "DOUBLE", "FLOAT")):
            continue
        v = _daily(ctx, t, day, f'AVG(ABS("{c}"))', f"Size of {t}.{c} per day")
        if not v or not v[0] or not v[1][0]:
            continue
        seen = True
        if v[0] >= 5 * v[1][-1] or v[0] <= v[1][0] / 5:
            return _result(True, f"the average {c} of {t} is {v[0]:.4g} on {day}, before between {v[1][0]:.4g} and {v[1][-1]:.4g}")
    return _result(False, f"the numbers in {t} have their usual size on {day}") if seen else None


def _values(ctx: PipelineContext, t: str, day: dt.date | None) -> dict | None:
    """Empty values that were not there before, or in a reference that should always be filled."""
    seen = False
    for c, _ in ctx.executor.columns(t) if ctx.executor and ctx.executor.available else []:
        v = _daily(ctx, t, day, f'1 - COUNT("{c}") * 1.0 / COUNT(*)', f"Empty values of {t}.{c} per day")
        if v:
            seen = True
            if v[0] > v[1][-1] + 0.05:
                return _result(True, f"{v[0]:.0%} of {t}.{c} is empty on {day}, before at most {v[1][-1]:.0%}")
        if c.endswith("_id"):
            rows = _rows_of(ctx, f'SELECT 1 - COUNT("{c}") * 1.0 / COUNT(*) FROM {t}', f"Empty values of {t}.{c}")
            if rows and rows[0][0] and rows[0][0] > 0.05:
                return _result(True, f"{float(rows[0][0]):.0%} of the references in {t}.{c} are empty")
    return None


def _failed_test(ctx: PipelineContext, t: str) -> dict | None:
    failed = [r for r in ctx.dq_results if r.get("asset_key") == t and r.get("status") in ("fail", "error")]
    return {"status": "supported", "summary": f"test {failed[0]['test']} fails in {failed[0]['asset_key']}"} if failed else None
