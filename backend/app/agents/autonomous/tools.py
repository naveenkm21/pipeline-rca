"""Checks the autonomous agent can choose from.

Each one returns plain facts as text. None of them uses findings, category hints or scores of the fixed workflow, so the two modes
can be compared. The model picks a check and its table and columns from fixed lists; it never writes SQL. All queries are templates
and pass the read-only validator.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Callable

import networkx as nx

from app.agents.context import PipelineContext, parse_date
from app.graph.sql_analysis import diff_sql

NAME = "autonomous_agent"
MAX_TEXT = 1300
NUMERIC = ("INT", "DECIMAL", "DOUBLE", "FLOAT", "NUMERIC", "REAL")


@dataclass(frozen=True)
class Tool:
    description: str
    args: tuple[str, ...]  # table, column, other_table, other_column, query


TOOLS: dict[str, Tool] = {
    "tests_and_logs": Tool("test results, build status and log lines about this table", ("table",)),
    "recent_changes": Tool("code commits and column changes of this table", ("table",)),
    "compare_days": Tool("rows, empty values and averages on the incident day against the seven days before", ("table",)),
    "show_sql": Tool("the SQL and the description of this table", ("table",)),
    "profile": Tool("rows, empty values, distinct values and averages of every column", ("table",)),
    "column_values": Tool("the most frequent values of one column", ("table", "column")),
    "repeated_values": Tool("how many values of a key column occur more than once", ("table", "column")),
    "match_tables": Tool("how many values of a column have no partner in a column of another table", ("table", "column", "other_table", "other_column")),
    "search_documents": Tool("search runbooks, logs and notes for a few words", ("query",)),
}


@dataclass
class Observation:
    text: str
    evidence: list[str] = field(default_factory=list)


class Toolbox:
    def __init__(self, ctx: PipelineContext, tables: list[str], day: dt.date | None):
        self.ctx, self.tables, self.day = ctx, tables, day
        self.columns = {t: ctx.executor.columns(t) if ctx.executor and ctx.executor.available else [] for t in tables}

    # ------------------------------------------------------------------ entry
    def run(self, tool: str, args: dict) -> Observation:
        spec = TOOLS.get(tool)
        if not spec:
            return Observation(f"There is no check called {tool!r}.")
        for a in ("table", "other_table"):
            if a in spec.args and args.get(a) not in self.tables:
                return Observation(f"{args.get(a)!r} is not one of the tables.")
        for a, t in (("column", "table"), ("other_column", "other_table")):
            if a in spec.args and args.get(a) not in [c for c, _ in self.columns[args[t]]]:
                known = ", ".join(c for c, _ in self.columns[args[t]]) or "none, the table is not in the warehouse"
                return Observation(f"{args[t]} has no column {args.get(a)!r}. Its columns: {known}")
        call: Callable[..., Observation] = getattr(self, "_" + tool)
        o = call(*[str(args.get(a) or "") for a in spec.args])
        return Observation(o.text if len(o.text) <= MAX_TEXT else o.text[:MAX_TEXT] + " ...", o.evidence)

    # ------------------------------------------------------------------ files
    def _show_sql(self, t: str) -> Observation:
        a = self.ctx.asset(t)
        about = f"Description: {a.get('description') or 'none'}. "
        return Observation(about + (f"SQL: {re.sub(r'\s+', ' ', a['sql']).strip()}" if a.get("sql") else "It has no SQL, it is loaded from outside."))

    def _recent_changes(self, t: str) -> Observation:
        out, ids = [], []
        for c in self.ctx.commits:
            for f in c.get("files", []):
                if f.get("asset_key") != t:
                    continue
                when = parse_date(c.get("date"))
                age = f"{(self.day - when).days} days before the incident" if self.day and when else str(c.get("date"))[:10]
                if f.get("before") is not None and f.get("after") is not None:
                    what = "; ".join(f"{ch.description}: {ch.before or '-'} -> {ch.after or '-'}" for ch in diff_sql(f["before"], f["after"])[:4]) or "no change in meaning found"
                else:
                    what = (f.get("diff") or "")[:400]
                out.append(f"Commit {age}, \"{(c.get('message') or '').strip()}\": {what}")
                ids.append(f"commit:{c['sha']}")
        snaps = sorted((s for s in self.ctx.schema_snapshots if s["asset_key"] == t), key=lambda s: s.get("captured_at") or "")
        for a, b in zip(snaps, snaps[1:]):
            p, q = ({c["name"]: c.get("type") for c in s["columns"]} for s in (a, b))
            diff = [f"{c} {p.get(c, 'missing')} -> {q.get(c, 'missing')}" for c in sorted(set(p) | set(q)) if p.get(c) != q.get(c)]
            if diff:
                out.append(f"Columns changed by {(b.get('captured_at') or '')[:10]}: {', '.join(diff)}")
                ids.append(f"schema:{t}")
        if out:
            return Observation(" | ".join(out), ids)
        return Observation(f"No recorded change of {t}." if self.ctx.commits or snaps else "No code history is available for this pipeline.")

    def _tests_and_logs(self, t: str) -> Observation:
        out, ids = [], []
        for r in self.ctx.dq_results:
            if r.get("asset_key") == t:
                failed = r.get("status") in ("fail", "error", "warn")
                out.append(f"Test {r['test']}: {r['status']}" + (f", {r.get('failures') or 0} rows, {r.get('message') or ''}" if failed else ""))
                if failed:
                    ids.append(f"dq:{r['test']}")
        for r in self.ctx.runs:
            if r.get("asset_key") == t and r.get("state") in ("FAIL", "ABORT"):
                out.append(f"Build {r['state']}: {r.get('message') or ''}")
                ids.append(f"run:{t}")
        word = re.compile(rf"(?<![A-Za-z0-9]){re.escape(t.removeprefix('raw_'))}(?![A-Za-z0-9])", re.I)
        for log in self.ctx.logs:
            lines = [x.strip() for x in log["content"].splitlines() if word.search(x) and (not self.day or not re.match(r"\d{4}-\d\d-\d\d", x) or str(self.day - dt.timedelta(days=1)) <= x[:10])]
            if lines:
                out.append(f"{log['name']}: " + " / ".join(x[:200] for x in lines[-5:]))
                ids.append(f"log:{log['name']}")
        return Observation(" | ".join(out) or f"No tests, failed builds or log lines about {t}.", ids)

    def _search_documents(self, query: str) -> Observation:
        hits = self.ctx.retriever.search(query or "incident", top_k=3, mode="hybrid", dependency_distances=None) if self.ctx.retriever else []
        return Observation(" | ".join(f"{h.chunk.source.get('document')}: {re.sub(r'\s+', ' ', h.chunk.content)[:380]}" for h in hits) or "Nothing found.")

    # ------------------------------------------------------------------ data
    def _query(self, sql: str, purpose: str) -> list | None:
        rec = self.ctx.executor.run(sql, purpose=purpose, agent=NAME)
        return rec.rows if rec.ok else None

    def _stats(self, t: str, where: str, purpose: str) -> tuple[int, dict[str, tuple]] | None:
        """Rows, and per column: share of empty values, distinct values, average."""
        cols = self.columns[t][:14]
        pick = ", ".join(f'COUNT("{c}"), COUNT(DISTINCT "{c}"), ' + (f'AVG("{c}")' if any(k in ty.upper() for k in NUMERIC) else "NULL") for c, ty in cols)
        rows = self._query(f"SELECT COUNT(*), {pick} FROM {t}{where}", purpose)
        if not rows:
            return None
        n, *v = rows[0]
        return n, {c: (1 - v[3 * i] / n if n else 0.0, v[3 * i + 1], v[3 * i + 2]) for i, (c, _) in enumerate(cols)}

    def _profile(self, t: str) -> Observation:
        s = self._stats(t, "", f"Profile of {t}") if self.columns[t] else None
        if not s:
            return Observation(f"{t} is not in the warehouse or cannot be read.")
        return Observation(f"{t} has {s[0]} rows. " + "; ".join(
            f"{c}: {e:.0%} empty, {d} distinct" + (f", average {float(m):.4g}" if m is not None else "") for c, (e, d, m) in s[1].items()))

    def _compare_days(self, t: str) -> Observation:
        dc = self.ctx.date_column(t)
        if not self.columns[t]:
            return Observation(f"{t} is not in the warehouse.")
        if not dc or not self.day:
            return Observation(f"{t} has no date column, so days cannot be compared.")
        day = f'CAST("{dc}" AS DATE)'
        now = self._stats(t, f" WHERE {day} = DATE '{self.day}'", f"{t} on the incident day")
        old = self._stats(t, f" WHERE {day} < DATE '{self.day}' AND {day} >= DATE '{self.day - dt.timedelta(days=7)}'", f"{t} in the week before")
        days = self._query(f"SELECT COUNT(DISTINCT {day}) FROM {t} WHERE {day} < DATE '{self.day}' AND {day} >= DATE '{self.day - dt.timedelta(days=7)}'", f"Days with rows in {t}")
        if not now or not old or not days or not days[0][0]:
            return Observation(f"{t} has no rows in the week before {self.day}" + (f", and {now[0]} on that day." if now else "."))
        usual = old[0] / days[0][0]
        out = [f"{t} on {self.day}: {now[0]} rows, usually {usual:.0f} a day ({(now[0] / usual - 1) * 100:+.0f}%)"]
        for c, (e, _, m) in now[1].items():
            e0, _, m0 = old[1][c]
            if now[0] and abs(e - e0) >= 0.02:
                out.append(f"{c}: {e:.0%} empty, before {e0:.0%}")
            if m is not None and m0 and not c.endswith("_id") and abs(float(m) / float(m0) - 1) >= 0.08:
                out.append(f"average {c}: {float(m):.4g}, before {float(m0):.4g} ({(float(m) / float(m0) - 1) * 100:+.0f}%)")
        return Observation("; ".join(out) + ("" if len(out) > 1 else "; the columns look as usual"))

    def _column_values(self, t: str, c: str) -> Observation:
        rows = self._query(f'SELECT CAST("{c}" AS VARCHAR), COUNT(*) FROM {t} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 12', f"Values of {t}.{c}")
        text = ", ".join(f"{'(empty)' if v is None else v}: {n}" for v, n in rows or [])
        dc = self.ctx.date_column(t)
        if rows and dc and self.day and dc != c:
            today = self._query(f'SELECT CAST("{c}" AS VARCHAR), COUNT(*) FROM {t} WHERE CAST("{dc}" AS DATE) = DATE \'{self.day}\' GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 8', f"Values of {t}.{c} on the incident day")
            text += f". On {self.day}: " + (", ".join(f"{'(empty)' if v is None else v}: {n}" for v, n in today or []) or "no rows")
        return Observation(f"{t}.{c}: {text or 'cannot be read'}")

    def _repeated_values(self, t: str, c: str) -> Observation:
        rows = self._query(f'SELECT COUNT("{c}"), COUNT(DISTINCT "{c}") FROM {t}', f"Repeated values in {t}.{c}")
        if not rows:
            return Observation("cannot be read")
        n, d = rows[0]
        return Observation(f"{t}.{c}: {n} values, {d} distinct" + (", so every value occurs once." if n == d else f", so {n - d} rows repeat a value."))

    def _match_tables(self, t: str, c: str, t2: str, c2: str) -> Observation:
        rows = self._query(f'SELECT COUNT(*), COUNT(b.k) FROM (SELECT DISTINCT CAST("{c}" AS VARCHAR) AS k FROM {t} WHERE "{c}" IS NOT NULL) AS a '
                           f'LEFT JOIN (SELECT DISTINCT CAST("{c2}" AS VARCHAR) AS k FROM {t2}) AS b ON a.k = b.k', f"Values of {t}.{c} without a partner in {t2}.{c2}")
        if not rows:
            return Observation("cannot be read")
        n, hit = rows[0]
        return Observation(f"{n - hit} of {n} different values of {t}.{c} have no partner in {t2}.{c2}.")


def upstream_tables(ctx: PipelineContext, target: str | None) -> list[str]:
    """Tables that can influence the reported figure, sources first. All tables when the figure is not in the lineage."""
    g = ctx.graph
    keep = (nx.ancestors(g, target) | {target}) if target in g else set(g.nodes)
    order = list(nx.lexicographical_topological_sort(g)) if nx.is_directed_acyclic_graph(g) else sorted(g.nodes)
    return [n for n in order if n in keep and ctx.asset(n).get("asset_type") != "dashboard"]
