"""Checks that need neither code history nor a sudden daily change (used by the Change Investigation agent).

Three questions, each answered with read-only queries on the current data and the current model SQL:

  1. A data-quality test failed: in which table do the bad rows FIRST appear? The tested column is followed upstream
     through the SQL. A test reports where a problem was noticed, which is often not where it started.
  2. A model failed to build because a column is missing: which upstream asset stopped providing it?
  3. Nothing above explains the incident: does any model upstream break a general rule? The rules are join keys that do
     not correspond, joins without a condition, repeated identifiers, and date filters that contradict the model's own
     description.

A finding has status "confirmed" only when a query measured the effect. A match in the SQL text alone is "inconclusive".
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field

import networkx as nx
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, build_scope

from app.agents.context import Emitter, PipelineContext, make_finding
from app.graph.sql_analysis import DIALECT, analyze_sql, compile_dbt_sql

NAME = "change_investigation"
MAX_QUERIES = 80
NEAR_UNIQUE = 0.8  # an identifier with at least this share of distinct values was meant to be unique
GENERIC = {"id", "key", "code", "name", "no", "num", "number", "type", "date", "status"}
_MISSING_COLUMN = [
    re.compile(r'Table "(?P<table>\w+)" does not have a column named "(?P<col>\w+)"', re.I),  # DuckDB
    re.compile(r'Referenced column "(?P<col>\w+)" not found', re.I),  # DuckDB
    re.compile(r'column "?(?:(?P<table>\w+)\.)?(?P<col>\w+)"? does not exist', re.I),  # PostgreSQL, Redshift
    re.compile(r"invalid identifier '\"?(?:(?P<table>\w+)\.)?(?P<col>\w+)\"?'", re.I),  # Snowflake
    re.compile(r"Unrecognized name: (?:(?P<table>\w+)\.)?(?P<col>\w+)", re.I),  # BigQuery
]


@dataclass
class Origin:
    """Where a problem starts, and what was measured there."""
    asset: str
    category: str
    summary: str
    status: str = "confirmed"  # confirmed | inconclusive
    path: list[str] = field(default_factory=list)  # assets followed, from the symptom to the origin


def check_structure(ctx: PipelineContext, dep: dict, findings: list[dict], emit: Emitter) -> list[dict]:
    c = _Checker(ctx, set(dep["candidate_assets"]), emit)
    found: list[tuple[Origin, list[str]]] = []
    for f in findings:
        if f["finding_type"] == "run_failure":
            o = c.explain_build_failure(f["asset_key"], f.get("detail") or "")
            if o:
                found.append((o, [f["id"]]))
    unexplained: set[str] = set()
    for f in findings:
        if f["finding_type"] == "dq_failure":
            o = c.trace_test(f["asset_key"], f["source"].get("ref") or "")
            if o:
                found.append((o, [f["id"]]))
            else:
                unexplained.add(f["asset_key"])
    if unexplained or not found:
        failed = {f["asset_key"]: f["id"] for f in findings if f["finding_type"] == "dq_failure" and f["asset_key"] in unexplained}
        scope = set().union(*(c.upstream(a) for a in unexplained)) if unexplained else c.candidates
        for o in c.scan(scope):
            found.append((o, [i for a, i in failed.items() if o.asset in c.upstream(a)]))

    merged: dict[tuple[str, str], tuple[Origin, list[str]]] = {}
    for o, explains in found:
        kept, ids = merged.setdefault((o.asset, o.category), (o, []))
        ids.extend(i for i in explains if i not in ids)
        if kept.status != "confirmed" and o.status == "confirmed":
            merged[(o.asset, o.category)] = (o, ids)
    emit(NAME, "log", {"message": f"Structural checks: {len(merged)} possible origin(s) from {c.used} read-only queries"})
    return [make_finding(
        NAME, "structural_check", o.summary, detail=("Followed upstream: " + " → ".join(o.path)) if len(o.path) > 1 else "",
        severity="high" if o.status == "confirmed" else "medium", asset_key=o.asset, evidence_id=f"check:{o.asset}",
        category_hint=o.category, source={"kind": "structural_check", "ref": o.asset},
        data={"status": o.status, "summary": o.summary, "path": o.path, "explains": ids}) for o, ids in merged.values()]


class _Checker:
    def __init__(self, ctx: PipelineContext, candidates: set[str], emit: Emitter):
        self.ctx, self.candidates, self.emit, self.used = ctx, candidates, emit, 0
        self._scopes: dict[str, Scope | None] = {}
        self._rows: dict[str, list | None] = {}

    # ==================================================================== small helpers
    def query(self, sql: str, purpose: str) -> list | None:
        """First row of a read-only query, or None when it could not be run."""
        if sql not in self._rows:
            if self.used >= MAX_QUERIES or not (self.ctx.executor and self.ctx.executor.available):
                return None
            self.used += 1
            rec = self.ctx.executor.run(sql, purpose=purpose, agent=NAME)
            self.emit(NAME, "query", {"purpose": purpose, "status": rec.validation_status, "rows": rec.row_count})
            self._rows[sql] = rec.rows[0] if rec.ok and rec.rows else None
        return self._rows[sql]

    def upstream(self, asset: str) -> set[str]:
        g = self.ctx.graph
        return ({asset} | nx.ancestors(g, asset)) & self.candidates if asset in g else set()

    def column(self, table: str, name: str) -> str | None:
        return next((c for c in self.ctx.columns(table) if c.lower() == name.lower()), None)

    def scope(self, asset: str) -> Scope | None:
        if asset not in self._scopes:
            sql = self.ctx.asset(asset).get("sql")
            try:
                self._scopes[asset] = build_scope(sqlglot.parse_one(compile_dbt_sql(sql), read=DIALECT)) if sql else None
            except Exception:  # noqa: BLE001 - SQL we cannot parse is simply not checked
                self._scopes[asset] = None
        return self._scopes[asset]

    def selects(self, asset: str) -> list[Scope]:
        root = self.scope(asset)
        return [s for s in root.traverse() if isinstance(s.expression, exp.Select)] if root else []

    def table_of(self, source) -> str | None:
        return source.name.lower() if isinstance(source, exp.Table) and source.name.lower() in self.ctx.graph else None

    def sources_of(self, scope: Scope, column: str) -> list[tuple[str, str]]:
        """Tables and columns that an output column is computed from, followed through CTEs, subqueries and unions."""
        parts = getattr(scope, "set_operation_scopes", None) or getattr(scope, "union_scopes", None)  # name depends on the sqlglot version
        if parts:
            return list(dict.fromkeys(x for s in parts for x in self.sources_of(s, column)))
        out: list[tuple[str, str]] = []
        for proj in getattr(scope.expression, "expressions", None) or []:
            if proj.is_star:
                for src in scope.sources.values():
                    out += self._leaf(src, column)
            elif proj.alias_or_name.lower() == column.lower():
                for col in proj.find_all(exp.Column):
                    if col.table:
                        out += self._leaf(scope.sources.get(col.table), col.name)
                    else:
                        out += next(filter(None, (self._leaf(s, col.name) for s in scope.sources.values())), [])
        return list(dict.fromkeys(out))

    def _leaf(self, source, column: str) -> list[tuple[str, str]]:
        if isinstance(source, Scope):
            return self.sources_of(source, column)
        t = self.table_of(source)
        col = self.column(t, column) if t else None
        return [(t, col)] if col else []

    # ==================================================================== measurements
    def count(self, table: str) -> int:
        r = self.query(f'SELECT COUNT(*) FROM "{table}"', f"Count rows of {table}")
        return r[0] if r else 0

    def nulls(self, table: str, col: str) -> int:
        r = self.query(f'SELECT COUNT(*) - COUNT("{col}") FROM "{table}"', f"Count empty values of {table}.{col}")
        return r[0] if r else 0

    def repeats(self, table: str, col: str) -> tuple[int, float]:
        """(rows beyond the first for a value, share of distinct values)."""
        r = self.query(f'SELECT COUNT("{col}"), COUNT(DISTINCT "{col}") FROM "{table}"', f"Count repeated values of {table}.{col}")
        return (r[0] - r[1], r[1] / r[0]) if r and r[0] else (0, 1.0)

    def match(self, lt: str, lc: str, rt: str, rc: str) -> tuple[float, float] | None:
        """(share of left rows that find a partner, partners per matched left row)."""
        r = self.query(f'WITH k AS (SELECT "{rc}" AS v, COUNT(*) AS n FROM "{rt}" GROUP BY 1) '
                       f'SELECT COUNT(*), COUNT(k.v), COALESCE(SUM(k.n), 0) FROM "{lt}" AS l LEFT JOIN k ON l."{lc}" = k.v',
                       f"Measure how well {lt}.{lc} matches {rt}.{rc}")
        return (r[1] / r[0], float(r[2]) / r[1] if r[1] else 0.0) if r and r[0] else None

    # ==================================================================== 1. failed tests
    def trace_test(self, asset: str, test: str) -> Origin | None:
        name = test.lower()
        kind = "unique" if "unique" in name else "null" if re.search(r"not_?null|no_?null", name) else None
        col = self._tested_column(asset, name) if kind and self.ctx.in_warehouse(asset) else None
        if not col:
            return None
        o = self.trace_repeats(asset, col, []) if kind == "unique" else self.trace_nulls(asset, col, [])
        return o

    def _tested_column(self, asset: str, test: str) -> str | None:
        """Column named in a test such as `not_null_orders_customer_id`; an incomplete name must match one column only."""
        rest = re.sub(rf"(^|_){re.escape(asset)}(_|$)", "_", test)
        cols = self.ctx.columns(asset)
        full = [c for c in cols if re.search(rf"(^|_){re.escape(c.lower())}(_|$)", rest)]
        if full:
            return max(full, key=len)
        words = [w for w in re.split(r"_+", rest) if w and w not in ("unique", "not", "no", "null", "test")]
        part = [c for c in cols if words and all(w in c.lower() for w in words)]
        ids = [c for c in part if _is_id(c)]
        return part[0] if len(part) == 1 else ids[0] if "unique" in test and ids else None

    def trace_nulls(self, asset: str, col: str, seen: list[str]) -> Origin | None:
        n = self.nulls(asset, col)
        if not n or asset in seen:
            return None
        path = [*seen, asset]
        scope = self.scope(asset)
        if scope is None:
            return Origin(asset, "data_quality", f"{n} empty values of {col} are already in {asset}, the first table on the path", path=path)
        sources = self.sources_of(scope, col)
        for t, c in sorted(sources, key=lambda s: -self.nulls(*s)):
            o = self.trace_nulls(t, c, path)
            if o:
                return o
        joins = self.check_joins(asset)
        if joins:
            joins[0].path = path
            return joins[0]
        for lt, lc, rt, rc in self.join_keys(asset, outer_only=True):
            if rt not in {t for t, _ in sources}:
                continue
            o = self.trace_nulls(lt, lc, path)  # the join found no partner because its own key is empty
            if o:
                return o
            return Origin(asset, "join_change", f"{n} empty values of {col} first appear in {asset}, where rows of {lt} find no partner in "
                                                f"{rt}; the data does not show whether the join or {rt} is wrong", "inconclusive", path)
        return Origin(asset, "transformation_logic", f"{n} empty values of {col} first appear in {asset}: its inputs have none, "
                                                     f"so they are created by its own logic", path=path)

    def trace_repeats(self, asset: str, col: str, seen: list[str]) -> Origin | None:
        n, _ = self.repeats(asset, col)
        if not n or asset in seen:
            return None
        path = [*seen, asset]
        scope = self.scope(asset)
        if scope is None:
            return Origin(asset, "duplicate_records", f"{n} repeated values of {col} are already in {asset}, the first table on the path", path=path)
        for t, c in self.sources_of(scope, col):
            repeated, distinct = self.repeats(t, c)
            if repeated and distinct >= NEAR_UNIQUE:
                o = self.trace_repeats(t, c, path)
                if o:
                    return o
        joins = self.check_joins(asset)  # the inputs are clean for this column, so the model multiplies the rows
        if joins:
            joins[0].path = path
            return joins[0]
        for lt, _, rt, rc in self.join_keys(asset):
            repeated, distinct = self.repeats(rt, rc)
            if repeated and lt != rt:
                if distinct >= NEAR_UNIQUE:
                    o = self.trace_repeats(rt, rc, path)
                    if o:
                        return o
                return Origin(asset, "join_change", f"{n} repeated values of {col} first appear in {asset}: "
                                                    f"it joins {rt} on {rc}, which has several rows per value", path=path)
        return Origin(asset, "transformation_logic", f"{n} repeated values of {col} first appear in {asset}; its inputs have none", path=path)

    # ==================================================================== 2. failed builds
    def explain_build_failure(self, model: str, message: str) -> Origin | None:
        m = next(filter(None, (rx.search(message) for rx in _MISSING_COLUMN)), None)
        if not m:
            return None
        missing, alias = m["col"].lower(), (m.groupdict().get("table") or "").lower()
        inputs = []
        for s in self.selects(model):
            uses = [c for c in s.columns if c.name.lower() == missing]
            for name, src in s.sources.items():
                t = self.table_of(src)
                if t and (name.lower() == alias if alias else any(u.table in ("", name) for u in uses)):
                    inputs.append(t)
        inputs = [t for t in dict.fromkeys(inputs) if self.ctx.columns(t) and not self.column(t, missing)]
        weak = None
        for t in inputs:
            new = self._new_name(t, missing)
            if new:
                return Origin(t, "schema_change", f"{model} reads {t}.{missing}, but {t} now provides it as {new}, which nothing else reads",
                              path=[model, t])
            weak = weak or Origin(t, "schema_change", f"{model} reads {t}.{missing}, but {t} has no such column", "inconclusive", [model, t])
        return weak if len(inputs) == 1 else None

    def _new_name(self, table: str, missing: str) -> str | None:
        """The column that took the missing one's place: not read by any consumer, and same expression or similar name."""
        read = set()
        for child in self.ctx.graph.successors(table):
            for s in self.selects(child):
                names = {n for n, src in s.sources.items() if self.table_of(src) == table}
                read |= {c.name.lower() for c in s.columns if c.table in names or not c.table}
        unread = [c for c in self.ctx.columns(table) if c.lower() not in read]
        root = self.scope(table)
        for proj in (getattr(root.expression, "expressions", None) or []) if root else []:
            if proj.alias_or_name.lower() in {c.lower() for c in unread} and any(c.name.lower() == missing for c in proj.find_all(exp.Column)):
                return proj.alias_or_name
        alike = [c for c in unread if set(_words(c)) & set(_words(missing)) or difflib.SequenceMatcher(None, c.lower(), missing).ratio() >= 0.7]
        return alike[0] if len(alike) == 1 else None

    # ==================================================================== 3. general rules
    def scan(self, scope: set[str]) -> list[Origin]:
        order = [a for a in nx.topological_sort(self.ctx.graph) if a in scope] if nx.is_directed_acyclic_graph(self.ctx.graph) else sorted(scope)
        out: list[Origin] = []
        for a in order:
            out += self.check_joins(a)
            out += self.check_date_filter(a)
        for a in order:
            o = self.check_identifier(a, scope)
            if o and o.asset not in {x.asset for x in out}:
                out.append(o)
        return out

    def join_keys(self, asset: str, outer_only: bool = False) -> list[tuple[str, str, str, str]]:
        """(left table, left column, joined table, joined column) for equality joins between real tables."""
        out = []
        for s in self.selects(asset):
            for j in s.expression.args.get("joins") or []:
                if outer_only and j.side not in ("LEFT", "FULL"):
                    continue
                right = j.this.alias_or_name if j.this else ""
                rt = self.table_of(s.sources.get(right))
                for eq in _equalities(j.args.get("on")):
                    a, b = eq.left, eq.right
                    if a.table == right:
                        a, b = b, a
                    lt = self.table_of(s.sources.get(a.table))
                    lc, rc = (self.column(lt, a.name) if lt else None), (self.column(rt, b.name) if rt else None)
                    if b.table == right and lc and rc:
                        out.append((lt, lc, rt, rc))
        return out

    def check_joins(self, asset: str) -> list[Origin]:
        if not self.ctx.asset(asset).get("sql"):
            return []
        for lt, lc, rt, rc in self.join_keys(asset):
            if lt == rt or _same_entity(lc, rc):
                continue
            options = [(lc2, rc) for lc2 in self.ctx.columns(lt) if _entity(lc2) == _entity(rc) and _specific(rc)] + \
                      [(lc, rc2) for rc2 in self.ctx.columns(rt) if _entity(rc2) == _entity(lc) and _specific(lc)]
            used = self.match(lt, lc, rt, rc)
            for lc2, rc2 in options:
                alt = self.match(lt, lc2, rt, rc2)
                if used and alt and (alt[0] > used[0] + 0.02 or (alt[0] >= used[0] and used[1] > alt[1] * 1.2)):
                    return [Origin(asset, "join_change",
                                   f"{asset} joins {lt}.{lc} to {rt}.{rc}, which are different things: {used[0]:.0%} of rows match with "
                                   f"{used[1]:.1f} partners each, against {alt[0]:.0%} and {alt[1]:.1f} for {lt}.{lc2} = {rt}.{rc2}", path=[asset])]
        read = {c.name.lower() for s in self.selects(asset) for c in s.columns}
        for lt, lc, rt, rc in self.join_keys(asset):
            if lt == rt or lc != (self.ctx.unique_key(lt) or self.ctx.columns(lt)[0]):
                continue
            used = self.match(lt, lc, rt, rc)  # joined on the table's own identifier: is a reference to `rt` left unused?
            for lc2 in (c for c in self.ctx.columns(lt) if c.lower() not in read and _refers_to(c, rt)):
                alt = self.match(lt, lc2, rt, rc)
                if used and alt and alt[0] > used[0] + 0.02:
                    return [Origin(asset, "join_change",
                                   f"{asset} joins {rt} on {lt}.{lc}, the identifier of {lt} itself, and never uses {lt}.{lc2}: {used[0]:.0%} "
                                   f"of rows find a partner, against {alt[0]:.0%} with {lc2}", path=[asset])]
        for s in self.selects(asset):
            joins = s.expression.args.get("joins") or []
            where = _equalities(s.expression.args["where"].this) if s.expression.args.get("where") else []
            for j in joins:
                on = j.args.get("on")
                if j.args.get("using") or j.args.get("method") or (on is not None and not isinstance(on, exp.Boolean)):
                    continue
                right = j.this.alias_or_name if j.this else ""
                rt = self.table_of(s.sources.get(right))
                if not rt or any(right in (e.left.table, e.right.table) for e in where):
                    continue
                shared = [(lt, c) for n, src in s.sources.items() if n != right and (lt := self.table_of(src)) and lt != rt
                          for c in self.ctx.columns(lt) if _is_id(c) and _specific(c)
                          and _entity(c) in {_entity(x) for x in self.ctx.columns(rt)}]
                if shared and self.count(rt) > 1:
                    return [Origin(asset, "join_change", f"{asset} combines every row with all {self.count(rt)} rows of {rt}: the join has no "
                                                         f"condition, although both sides have {shared[0][1]}", path=[asset])]
        return []

    def check_identifier(self, asset: str, scope: set[str]) -> Origin | None:
        """Repeated values in the column that identifies the table, unless every consumer removes duplicates."""
        cols = self.ctx.columns(asset)
        if not self.ctx.in_warehouse(asset) or not cols:
            return None
        key = self.ctx.unique_key(asset) or (cols[0] if _is_id(cols[0]) else None)
        if not key or not self.column(asset, key):
            return None
        n, distinct = self.repeats(asset, key)
        if not n or distinct < NEAR_UNIQUE:
            return None
        consumers = [c for c in self.ctx.graph.successors(asset) if c in scope and self.ctx.asset(c).get("sql")]
        if consumers and all(analyze_sql(self.ctx.asset(c)["sql"]).has_dedup for c in consumers):
            return None
        return self.trace_repeats(asset, key, [])

    def check_date_filter(self, asset: str) -> list[Origin]:
        """A fixed date in WHERE that cuts into the period the model's own description promises."""
        text = self.ctx.asset(asset).get("description") or ""
        iso = [dt.date.fromisoformat(d) for d in re.findall(r"\b(?:19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d)\b", text)
               if _valid(d)]
        years = [int(y) for y in re.findall(r"\b((?:19|20)\d\d)\b(?!-\d)", text)]
        start = min(iso) if iso else dt.date(min(years), 1, 1) if years else None
        if not start:
            return []
        for s in self.selects(asset):
            where = s.expression.args.get("where")
            for cmp in where.find_all(exp.GT, exp.GTE) if where else []:
                lit = re.search(r"'(\d{4}-\d{2}-\d{2})", cmp.expression.sql(dialect=DIALECT))
                col = cmp.this.find(exp.Column)
                if not lit or not _valid(lit[1]) or col is None or dt.date.fromisoformat(lit[1]) <= start or cmp.find_ancestor(exp.Or, exp.Not):
                    continue
                found = self._leaf(s.sources.get(col.table), col.name) if col.table else \
                    next(filter(None, (self._leaf(x, col.name) for x in s.sources.values())), [])
                if not found:
                    continue
                t, c = found[0]
                r = self.query(f"SELECT COUNT(*) FROM \"{t}\" WHERE CAST(\"{c}\" AS DATE) >= DATE '{start}' AND CAST(\"{c}\" AS DATE) < DATE '{lit[1]}'",
                               f"Count rows of {t} that {asset} promises but filters out")
                if r and r[0]:
                    return [Origin(asset, "filter_change", f"{asset} keeps rows from {lit[1]}, but its description promises data from {start}: "
                                                           f"{r[0]} rows of {t} in between are dropped", path=[asset])]
        return []


# ======================================================================== names

def _words(name: str) -> list[str]:
    return [w for w in name.lower().split("_") if w]


def _entity(col: str) -> str:
    """`o_custkey` and `c_custkey` name the same thing: a one- or two-letter table prefix is ignored."""
    w = _words(col)
    return "_".join(w[1:] if len(w) > 1 and len(w[0]) <= 2 else w)


def _specific(col: str) -> bool:
    return _entity(col) not in GENERIC


def _same_entity(a: str, b: str) -> bool:
    """Also true for a role name such as `billing_customer_id` = `customer_id`, or `customer_id` = `id`."""
    x, y = _entity(a), _entity(b)
    return x == y or x.endswith(y) or y.endswith(x)


def _refers_to(col: str, table: str) -> bool:
    """`alignment_id` and `link_to_major` refer to the tables `stg_alignment` and `stg_majors`."""
    names = [w.rstrip("s") for w in _words(table) if w not in ("stg", "raw", "dim", "fct", "int", "src")]
    return any(len(n) >= 4 and w.startswith(n) for n in names for w in _words(col))


def _is_id(col: str) -> bool:
    return bool(re.search(r"(id|key)$", col.lower()))


def _valid(d: str) -> bool:
    try:
        return bool(dt.date.fromisoformat(d))
    except ValueError:
        return False


def _equalities(e: exp.Expression | None) -> list[exp.EQ]:
    return [x for x in (e.find_all(exp.EQ) if e is not None else []) if isinstance(x.left, exp.Column) and isinstance(x.right, exp.Column)]
