"""Run DQ-RCA (https://github.com/autopost/dq-rca, MIT, commit 758c1a7) on our suite C problems.

DQ-RCA is not copied into this repository. Clone it and install its requirements plus `duckdb` in a separate environment, then:

    PYTHONPATH=<dq-rca>/src python dqrca_adapter.py --scenarios <data/scenarios> --suite C --out dqrca.json                 # detection only
    PYTHONPATH=<dq-rca>/src python dqrca_adapter.py ... --models qwen2.5:3b-instruct --base-url http://127.0.0.1:11436      # with its LLM agent

This file only connects the two systems. Profiling checks, learned baselines, lineage correlation, the origin, the prompts, the
tools and the grounding check are DQ-RCA's own code with its default thresholds.

How our data is presented
  * One day is one batch, and days are replayed in order. Its simulation uses hourly batches, so the two windows that count
    batches (12 h of changes, 3 h of deduplication) keep their length in batches: 12 days, and one incident per batch.
  * dbt models and the nightly load are run events; not_null and unique tests become its data contracts; commits become deploy events
    whose description holds the message and the changed lines. With commits it runs at its level L2, otherwise at L1.
  * Tables without a date exist only in their present state, so it gets one profile for them and no history. Our own methods have
    the same limit, but DQ-RCA would have built that history itself if it had been running all along.
  * Columns named *_id are given as text, as in its own demo. As numbers they would raise alarms about the "median" of an identifier.
  * Its simulated human is switched off and the remediation plan is not requested: only the diagnosis is scored.

Scoring (fixed before the first run)
  * Its answer for a problem is the incident of the reported day; if the report names no day, the latest incident. Of several, the most severe, then the highest
    score, among those whose origin feeds the reported figure. No such incident = no answer; on a healthy pipeline such an incident is a false alarm.
  * located: its origin dataset is the table or model that holds the fault. This needs no language model.
  * correct: located, and its first cause is one of ACCEPTED. DQ-RCA has 6 causes and we have 9 kinds, so several of its causes are
    accepted for some kinds. That is lenient towards DQ-RCA.
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import duckdb
import httpx
from dq_rca.adapters.clock import ManualClock
from dq_rca.adapters.store.memory import InMemoryStateStore
from dq_rca.agents.prefetch import PrefetchSources
from dq_rca.detection import Monitor
from dq_rca.domain import (
    BatchRef, BatchSpec, Catalog, ChangeEvent, ChangeKind, ColumnContract, ColumnProfile, ColumnSchema, DataContract, DatasetIO, DatasetKind,
    DatasetProfile, DatasetSpec, IntegrationLevel, PipelineRun, RunStatus, Tier,
)
from dq_rca.graph.incident import AgentConfig, IncidentGraphDeps, build_incident_graph
from dq_rca.runtime import DetectionRuntime, RuntimeConfig
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

UTC = dt.timezone.utc
CODE_KINDS = {"filter_change", "join_change", "aggregation_change", "transformation_logic"}
PG_TYPES = {"INTEGER": "integer", "BIGINT": "bigint", "HUGEINT": "numeric", "DOUBLE": "double precision", "VARCHAR": "text", "DATE": "date",
            "TIMESTAMP": "timestamp without time zone"}
NUMERIC = {"integer", "bigint", "numeric", "double precision"}


def accepted(kind: str, root: str) -> set[str]:
    """DQ-RCA causes that count as the right kind of fault."""
    in_model = not root.startswith("raw_")
    out = {"missing_data": {"upstream_outage", "upstream_delay"}, "duplicate_records": {"duplicate_load"}, "pipeline_failure": {"transformation_bug", "upstream_outage", "upstream_delay"},
           "schema_change": {"upstream_schema_change", "semantic_change"}, "data_quality": {"semantic_change", "upstream_schema_change", "upstream_outage"}}.get(kind, set())
    return out | ({"transformation_bug"} if in_model or kind in CODE_KINDS else set())


# ============================================================================ ports

class Warehouse:
    """WarehouseProfiler and RowSampler for DuckDB, following DQ-RCA's PostgreSQL adapter (same statistics, same limits)."""

    def __init__(self, path: Path, clock: ManualClock) -> None:
        self.con, self.clock = duckdb.connect(str(path), read_only=True), clock

    def tables(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall()]

    def schema(self, table: str) -> list[ColumnSchema]:
        rows = self.con.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position", [table]).fetchall()
        return [ColumnSchema(name=n, data_type="text" if n.endswith("_id") else PG_TYPES.get(t, "numeric" if t.startswith("DECIMAL") else t.lower())) for n, t in rows]

    def _where(self, spec: DatasetSpec, batch: BatchRef) -> str:
        return f"CAST({spec.batch.time_column} AS DATE) = DATE '{batch.batch_id}'" if spec.batch else "TRUE"

    def profile(self, dataset: str, spec: DatasetSpec, batch: BatchRef) -> DatasetProfile:
        columns, where, profiles = self.schema(dataset), self._where(spec, batch), {}
        n = self.con.execute(f"SELECT COUNT(*) FROM {dataset} WHERE {where}").fetchone()[0]
        for c in columns:
            if n == 0 or (spec.batch and c.name == spec.batch.time_column):
                continue
            stats: dict[str, Any] = {}
            filled, distinct = self.con.execute(f"SELECT COUNT({c.name}), COUNT(DISTINCT {c.name}) FROM {dataset} WHERE {where}").fetchone()
            if c.data_type in NUMERIC:
                v = f"CAST({c.name} AS DOUBLE)"
                stats = dict(zip(("min", "max", "mean", "p05", "p50", "p95"), self.con.execute(
                    f"SELECT MIN({v}), MAX({v}), AVG({v}), quantile_cont({v}, 0.05), quantile_cont({v}, 0.5), quantile_cont({v}, 0.95) FROM {dataset} WHERE {where}").fetchone()))
            elif c.data_type == "text" and 0 < distinct <= 50:
                stats["top_values"] = {str(k): m / filled for k, m in self.con.execute(
                    f"SELECT {c.name}, COUNT(*) FROM {dataset} WHERE {where} AND {c.name} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10").fetchall()}
            profiles[c.name] = ColumnProfile(name=c.name, null_rate=1 - filled / n, distinct_count=distinct, **stats)
        return DatasetProfile(dataset=dataset, batch=batch, profiled_at=self.clock.now(), row_count=n, columns=columns, column_profiles=profiles)

    def sample(self, dataset: str, spec: DatasetSpec, batch: BatchRef, columns, limit: int) -> list[dict]:
        cols = [c for c in columns if c in {x.name for x in self.schema(dataset)}]
        if not cols:
            return []
        rows = self.con.execute(f"SELECT {', '.join(cols)} FROM {dataset} WHERE {self._where(spec, batch)} ORDER BY 1 LIMIT {int(limit)}").fetchall()
        return [{c: v if v is None or isinstance(v, (str, int, float, bool)) else str(v) for c, v in zip(cols, r)} for r in rows]


class Events:
    """RunEventSource and ChangeEventSource."""

    def __init__(self) -> None:
        self.runs: list[PipelineRun] = []
        self.changes: list[ChangeEvent] = []

    def fetch_runs(self, since):
        return [r for r in self.runs if (r.finished_at or r.started_at) >= since]

    def fetch_changes(self, since, until):
        return [c for c in self.changes if since <= c.occurred_at <= until]


class Quiet:
    def request(self, request) -> None: ...

    def publish(self, report) -> None: ...


def bounded(node: Any, name: str = "") -> Any:
    if isinstance(node, dict):
        out = {k: bounded(v, k) for k, v in node.items()}
        return out | {"maxItems": {"hypotheses": 3, "ruled_out": 2}.get(name, 4)} if node.get("type") == "array" else out
    return [bounded(x, name) for x in node] if isinstance(node, list) else node


class OllamaTools(BaseChatModel):
    """Tool calls for any Ollama model: the reply is constrained to the JSON schema of the offered tools, so a small model is not
    failed for the call format alone. DQ-RCA itself was evaluated with Claude, which has native tool calls. Lists are limited to
    the lengths its prompt suggests (one primary cause and up to two alternatives), otherwise small models list until they are cut off."""

    model: str
    base_url: str
    context: int = 8192
    temperature: float = 0.0
    seed: int = 0
    tools: list = []
    log: list = []

    @property
    def _llm_type(self) -> str:
        return "ollama-tools"

    def bind_tools(self, tools, tool_choice=None, **kw):
        named = [t for t in tools if t["name"] == tool_choice]
        return self.model_copy(update={"tools": named or list(tools), "log": self.log})

    def _ask(self, messages: list[dict], shape: dict) -> dict | None:
        r = httpx.post(f"{self.base_url}/api/chat", timeout=600, json={
            "model": self.model, "stream": False, "messages": messages, "format": shape,
            "options": {"temperature": self.temperature, "seed": self.seed, "num_ctx": self.context, "num_predict": 1200}})
        r.raise_for_status()
        body = r.json()
        text = body["message"]["content"]
        self.log.append({"prompt_tokens": body.get("prompt_eval_count"), "tokens": body.get("eval_count"), "reply": text[:1500]})
        try:
            reply, _ = json.JSONDecoder().raw_decode(text, text.index("{"))
            if reply["tool"] in {t["name"] for t in self.tools} and isinstance(reply["arguments"], dict):
                return {"name": reply["tool"], "args": reply["arguments"]}
        except (ValueError, KeyError, TypeError):  # no JSON, cut off, or another shape
            pass
        return None

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kw) -> ChatResult:
        out = []
        for m in messages:
            if isinstance(m, SystemMessage):
                listing = "\n".join(f"- {t['name']}: {t['description']} Arguments: {json.dumps(t['input_schema'])}" for t in self.tools)
                out.append({"role": "system", "content": f"{m.content}\n\nTools:\n{listing}\n\nReply with one JSON object: {{\"tool\": <name>, \"arguments\": {{...}}}}"})
            elif isinstance(m, AIMessage):
                c = m.tool_calls[0] if m.tool_calls else {"name": "", "args": {}}
                out.append({"role": "assistant", "content": json.dumps({"tool": c["name"], "arguments": c["args"]})})
            else:
                out.append({"role": "user", "content": ("Tool result: " if isinstance(m, ToolMessage) else "") + str(m.content)})
        shapes = [{"type": "object", "properties": {"tool": {"type": "string", "enum": [t["name"]]}, "arguments": t["input_schema"]}, "required": ["tool", "arguments"]} for t in self.tools]
        call = self._ask(out, bounded(shapes[0] if len(shapes) == 1 else {"anyOf": shapes}))
        # still unreadable: DQ-RCA sees a reply without a call and sends its critique
        calls = [{**call, "id": uuid.uuid4().hex[:8]}] if call else []
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=calls))])


# ============================================================================ one problem

def at(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), UTC)


def detect(root: Path) -> tuple[dict, Callable[[OllamaTools], dict]]:
    """Replays the days. Returns the located problem (no language model involved) and a function that lets a model name its cause."""
    read = lambda p: json.loads((root / p).read_text(encoding="utf-8")) if (root / p).exists() else None  # noqa: E731
    manifest, incident = read("dbt_project/target/manifest.json"), read("incident.json")
    commits = (read("git/commits.json") or {}).get("commits", [])
    events = {e["job"]["name"].split(".")[-1]: e for e in read("lineage/openlineage_events.json")}
    models = {n["name"]: n for n in manifest["nodes"].values() if n["resource_type"] == "model"}
    tests = [(n["name"], manifest["nodes"][n["depends_on"]["nodes"][0]]["name"]) for n in manifest["nodes"].values() if n["resource_type"] == "test"]
    raw = [f"raw_{s['name']}" for s in manifest["sources"].values()]
    metric_asset = next(m["asset"] for n in models.values() for m in n["meta"]["metrics"])
    D = dt.date.fromisoformat(incident["period_end"])

    clock = ManualClock(at(D - dt.timedelta(days=60), 0))
    wh, source, store = Warehouse(root / "warehouse.duckdb", clock), Events(), InMemoryStateStore()
    schema = {t: wh.schema(t) for t in [*raw, *models]}
    # a table is cut into days when it has a date that the pipeline fills for every row
    dates = {t: next((c.name for c in cols if c.data_type in ("date", "timestamp without time zone") and c.name not in ("loaded_at", "returned_at", "returned_date", "joined_on")), None)
             for t, cols in schema.items()}
    days = sorted({r[0] for t, c in dates.items() if c and t in raw for r in wh.con.execute(f"SELECT DISTINCT CAST({c} AS DATE) FROM {t} WHERE CAST({c} AS DATE) <= DATE '{D}'").fetchall()})
    workdays_only = all(d.weekday() < 5 for d in days)
    nights = [days[0] + dt.timedelta(days=i) for i in range((D - days[0]).days + 1)]
    nights = [d for d in nights if not workdays_only or d.weekday() < 5]

    def spec(t: str) -> DatasetSpec:
        contract = {}
        for name, asset in tests:
            for kind in ("unique", "not_null"):
                column = name.removeprefix(f"{kind}_{asset}_")
                if asset == t and column != name and (c := next((c for c in schema[t] if c.name == column), None)):
                    contract[column] = ColumnContract(type=c.data_type, nullable=kind != "not_null", unique=kind == "unique")
        return DatasetSpec(owner="data-team", tier=Tier.TIER_1 if t == metric_asset else Tier.TIER_3, description=models[t]["description"] if t in models else "",
                           batch=BatchSpec(time_column=dates[t], grain="1d") if dates[t] else None, contract=DataContract(columns=contract) if contract else None)

    catalog = Catalog(datasets={t: spec(t) for t in schema} | {
        f"src.{t.removeprefix('raw_')}": DatasetSpec(owner="source-team", tier=Tier.TIER_3, kind=DatasetKind.SOURCE) for t in raw})
    for c in commits:
        for f in c["files"]:
            diff = [x for x in difflib.unified_diff(f["before"].splitlines(), f["after"].splitlines(), lineterm="", n=0) if x[:1] in "+-" and x[:3] not in ("+++", "---")]
            source.changes.append(ChangeEvent(change_id=c["sha"][:8], kind=ChangeKind.DEPLOY, target=Path(f["path"]).stem, version=c["sha"][:7], author=c["author"],
                                              description=f"{c['message']}. Changed lines: " + " | ".join(diff), occurred_at=dt.datetime.fromisoformat(c["date"].replace("Z", "+00:00")).replace(tzinfo=UTC)))

    level = IntegrationLevel.L2 if commits else IntegrationLevel.L1
    store_incidents = []
    runtime = DetectionRuntime(level=level, catalog=catalog, monitor=Monitor(wh, store, clock), store=store, clock=clock, runs=source,
                               config=RuntimeConfig(dedup_window=dt.timedelta(0), poll_lookback=dt.timedelta(hours=6)), on_incident=store_incidents.append)

    def io(t: str, last: bool) -> DatasetIO:
        return DatasetIO(dataset=t, columns=schema.get(t) if last else None)

    for d in nights:
        night, last = d + dt.timedelta(days=1), d == D
        jobs = [(f"load_{t}", [f"src.{t.removeprefix('raw_')}"], t) for t in raw] + [(m, None, m) for m in models]
        for i, (job, inputs, out) in enumerate(jobs):
            e = events.get(job)
            if last and job in models and e is None:
                continue  # skipped that night
            if not last and not dates[out]:
                continue  # its earlier state is unknown
            started = at(night, 1, 5 + i)
            version = next((c.version for c in sorted(source.changes, key=lambda c: c.occurred_at, reverse=True) if c.target == job and c.occurred_at <= started), None)
            if inputs is None:
                inputs = [u["name"].split(".")[-1] for u in (events.get(job) or {"inputs": []})["inputs"]] or \
                    [manifest["sources"][u]["name"].join(("raw_", "")) if u in manifest["sources"] else manifest["nodes"][u]["name"] for u in models[job]["depends_on"]["nodes"]]
            failed = last and e is not None and e["eventType"] == "FAIL"
            source.runs.append(PipelineRun(run_id=f"{job}-{d}", job_name=job, job_version=version, batch_id=d.isoformat(), started_at=started, finished_at=started,
                                           status=RunStatus.FAILED if failed else RunStatus.COMPLETED, inputs=[io(u, last) for u in inputs], outputs=[io(out, last)]))
        clock.set(at(night, 1, 40))
        runtime.tick()
        clock.set(at(night, 4))
        runtime.tick()

    feeds = store.lineage().upstream(metric_asset) | {metric_asset}
    relevant = [i for i in store_incidents if i.origin_dataset in feeds]
    if incident["period_start"]:
        relevant = [i for i in relevant if i.batch_id == D.isoformat()]
    latest = max((i.batch_id for i in relevant), default=None)
    same = [i for i in relevant if i.batch_id == latest]
    rec: dict[str, Any] = {"level": level.value, "incidents": len(store_incidents), "origin": None, "cause": None}
    if not same:
        return rec, lambda llm: {}
    best = min(same, key=lambda i: (i.severity.rank, -i.findings[0].score))
    rec.update(origin=best.origin_dataset, batch=best.batch_id, anomaly=best.anomaly_type.value, findings=[f"{f.dataset}: {f.detail}" for f in best.findings[:6]])

    def ask(llm: OllamaTools) -> dict:
        llm.log.clear()
        deps = IncidentGraphDeps(model=llm, sources=PrefetchSources(store=store, catalog=catalog, clock=clock, changes=source, change_window=dt.timedelta(days=12)),
                                 gate=Quiet(), sink=Quiet(), sampler=wh, config=AgentConfig(ask_humans=False, propose=False))
        state = build_incident_graph(deps).invoke({"incident": best}, {"recursion_limit": 60})
        diagnosis = state.get("diagnosis")
        out = dict(calls=len(llm.log), cut_off=sum(x["tokens"] >= 1200 for x in llm.log), max_prompt_tokens=max(x["prompt_tokens"] or 0 for x in llm.log), escalated=diagnosis is None,
                   rejections=state.get("diagnosis_rejections", []), last_reply=llm.log[-1]["reply"])
        if diagnosis:
            out.update(cause=diagnosis.primary.cause.value, confidence=diagnosis.primary.confidence, statement=diagnosis.primary.statement)
        return out
    return rec, ask


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", required=True, type=Path)
    ap.add_argument("--suite", default="C", help="C | C-hidden | comma-separated scenario ids")
    ap.add_argument("--models", help="comma-separated; without it only the detection runs")
    ap.add_argument("--seeds", default="0", help="comma-separated: one repeat per seed")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--resume", action="store_true", help="keep the finished runs of an interrupted run with the same --out")
    ap.add_argument("--base-url", default="http://127.0.0.1:11434")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    hidden = ("c_loans_", "c_energy_", "c_invoicing_")
    ids = sorted(p.name for p in a.scenarios.glob("c_*") if (p / "ground_truth.json").exists())
    ids = [i for i in ids if i.startswith(hidden) == (a.suite == "C-hidden")] if a.suite in ("C", "C-hidden") else a.suite.split(",")
    built = {(a.scenarios / i / "generator.txt").read_text(encoding="utf-8") if (a.scenarios / i / "generator.txt").exists() else "" for i in ids}
    if len(built) > 1:
        ap.error("the problems were built by different versions of the generator; remove left-over folders and build them again")
    models = a.models.split(",") if a.models else [None]
    seeds = [int(x) for x in a.seeds.split(",")] if a.models else [None]
    settings = {"dq_rca_commit": "758c1a7", "models": models, "seeds": seeds, "temperature": a.temperature, "scenarios": ids,
                "adapter": hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
    runs: list[dict] = []
    if a.resume and a.out and a.out.exists():
        old = json.loads(a.out.read_text(encoding="utf-8"))
        if {k: old.get(k) for k in settings} != settings:
            ap.error("cannot resume: the code or the settings changed since this run started")
        runs = [r for r in old["runs"] if "error" not in r]
    done = {(r["model"], r["seed"], r["scenario_id"]) for r in runs}
    found: dict[str, tuple[dict, Callable]] = {}
    total = len(models) * len(seeds) * len(ids)
    for model in models:  # one model at a time, because switching models on a small GPU is slow
        for sid in ids:
            gt = json.loads((a.scenarios / sid / "ground_truth.json").read_text(encoding="utf-8"))
            for seed in seeds:
                if (model, seed, sid) in done:
                    continue
                t0 = time.time()
                rec = {"scenario_id": sid, "suite": "C-hidden" if sid.startswith(hidden) else "C", "mode": "dq_rca", "model": model, "seed": seed,
                       "fault_type": gt["fault_type"], "expected_asset": gt["root_asset"]}
                try:
                    if sid not in found:
                        found[sid] = detect(a.scenarios / sid)
                    base, ask = found[sid]
                    rec.update(base)
                    if model:
                        rec.update(ask(OllamaTools(model=model, base_url=a.base_url, temperature=a.temperature, seed=seed, log=[])))
                    located = rec["origin"] == gt["root_asset"] if gt["root_asset"] else rec["origin"] is None
                    rec.update(located=located, correct=located and (not gt["root_asset"] or rec["cause"] in accepted(gt["root_category"], gt["root_asset"])))
                except Exception as e:  # noqa: BLE001 - recorded, not hidden
                    rec["error"] = f"{type(e).__name__}: {e}"[:500]
                rec["seconds"] = round(time.time() - t0, 1)
                runs.append(rec)
                print(f"\r{len(runs)}/{total}", end="", flush=True)
                if a.out:
                    tmp = a.out.with_suffix(".tmp")  # written completely, then swapped, so an interruption cannot damage the file
                    tmp.write_text(json.dumps({**settings, "runs": runs}, indent=1), encoding="utf-8")
                    tmp.replace(a.out)
                if len(runs) >= 6 and all("error" in r for r in runs[-6:]):  # the model server is probably down
                    raise SystemExit(f"\nstopped after 6 errors in a row ({rec['error']}); continue later with --resume")
    ok = lambda rs, k: sum(bool(r.get(k)) for r in rs)  # noqa: E731
    for model in models:
        for seed in seeds:
            rs = [r for r in runs if (r["model"], r["seed"]) == (model, seed)]
            faults, healthy = [r for r in rs if r["expected_asset"]], [r for r in rs if not r["expected_asset"]]
            print(f"\n{model or 'detection only'} seed {seed}: faults {len(faults)} located {ok(faults, 'located')} correct {ok(faults, 'correct')} no answer "
                  f"{sum(r.get('origin') is None and 'error' not in r for r in faults)} | healthy {len(healthy)} false alarms {len(healthy) - ok(healthy, 'located')} | errors {ok(rs, 'error')}", end="")
    print()


if __name__ == "__main__":
    main()
