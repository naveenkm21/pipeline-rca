"""Connector: run our methods on DataTrace (https://github.com/HKUSTDial/datatrace, MIT), an external benchmark.

    python -m app.evaluation.datatrace --repo /path/to/datatrace --out data/experiments/datatrace.json
    python -m app.evaluation.datatrace --repo ... --models qwen2.5:3b-instruct --modes llm_direct,llm_agents

DataTrace is not copied into this repository. Its three built-in projects (ecom, retails, warehouse) need no API key.

What our methods are given
  Only what a DataTrace agent can read through that benchmark's own environment: model SQL, table data, the run log, test
  results, declared constraints, docs, tracker issues, and the reported symptom. The healthy version of the pipeline, the
  fault name and the reference answer are used for scoring only. DataTrace has no commit history, so our agents get none.

Scores (node_exact and located were defined before the first run)
  node_exact   the answer names exactly the reference object. Our system names tables and models only, so it cannot be
               right on tasks whose reference object is a constraint or a column.
  located      the answer names the table or model that holds the reference object.
  category     the fault category also matches, using CATEGORY_OF below.
These are NOT DataTrace's RC@1: that needs its own fault names and lets the agent explore step by step. Do not compare
these numbers with its leaderboard.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.agents.builders import chunks_from_bundle, context_from_bundle
from app.agents.context import PipelineContext
from app.evaluation import runner
from app.llm.provider import LLMClient, LLMError, get_llm
from app.retrieval.embeddings import Embedder, get_embedder
from app.services.artifacts import PipelineBundle, add_file

log = logging.getLogger(__name__)

PROJECTS = ("ecom", "retails", "warehouse")
MODEL_FREE = ["symptom", "hybrid_rag", "graph_only", "full"]
WITH_MODEL = ["llm_rag", "llm_agents", "llm_direct", "autonomous", "autonomous_checked"]
CATEGORY_OF = {
    "null_injection": "data_quality", "duplicate_pk": "duplicate_records", "unenforced_unique": "duplicate_records",
    "incorrect_join_key": "join_change", "dropped_join_predicate": "join_change", "off_by_one_temporal": "filter_change",
    "column_rename": "schema_change", "column_rename_pay": "schema_change", "column_rename_ord": "schema_change",
}
_NUMERIC = ("INT", "DECIMAL", "DOUBLE", "FLOAT")


class CachedEmbedder(Embedder):
    """The same SQL and docs appear in many tasks, so each text is embedded once."""

    def __init__(self, inner: Embedder):
        self.inner, self.name, self.dim, self._seen = inner, inner.name, inner.dim, {}

    def embed(self, texts: list[str]) -> np.ndarray:
        new = [t for t in dict.fromkeys(texts) if t not in self._seen]
        if new:
            self._seen.update(zip(new, self.inner.embed(new)))
        return np.vstack([self._seen[t] for t in texts])


# ============================================================================ loading

def add_lifted_projects(repo: Path, schema_files: list[Path]) -> tuple[str, ...]:
    """Register the environments that DataTrace generates from BIRD-CRITIC schemas (MIT, downloaded separately)."""
    load_tasks(repo, ())  # makes the benchmark importable
    if importlib.util.find_spec("openai") is None:  # run_bird imports it at the top, but choosing the schemas never calls it
        sys.modules.setdefault("openai", SimpleNamespace(OpenAI=None))
    from pilot.convert_bird import build_warehouse_case
    from pilot.registry import PROJECTS as REG
    from pilot.run_bird import pick_distinct_dbs
    names = []
    for name, ddl, _ in pick_distinct_dbs(1000, tuple(str(f) for f in schema_files), rich=True):
        REG[name] = (lambda ddl=ddl, name=name: build_warehouse_case(ddl, name)[0], lambda ddl=ddl, name=name: build_warehouse_case(ddl, name)[1])
        names.append(name)
    return tuple(names)


def reference_category(fault) -> str:
    return CATEGORY_OF.get(fault.operator) or CATEGORY_OF[fault.answer_operator]


def load_tasks(repo: Path, projects: tuple[str, ...] = PROJECTS) -> list:
    src = str(repo / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from pilot.registry import PROJECTS as REG
    from pilot.tasks import make_task

    out = []
    for name in projects:
        build, faults = REG[name]
        green = build()
        out += [make_task(green, f, f"{name}::{f.operator}") for f in faults()]
    return out


def healthy_tasks(repo: Path, projects: tuple[str, ...] = PROJECTS) -> list:
    """The same pipelines with nothing broken: one vague complaint per tested model. The right answer is "no fault"."""
    load_tasks(repo, ())  # makes the benchmark importable
    from pilot.registry import PROJECTS as REG
    out = []
    for name in projects:
        green = REG[name][0]()
        out += [SimpleNamespace(task_id=f"{name}::healthy_{m}", green=green, faulted=green, fault=None, symptom_type="healthy",
                                symptom_nodes=[f"model:{m}"], symptom_text=[f"The figures in {m} look wrong."])
                for m in dict.fromkeys(t.model for t in green.tests)]
    return out


def symptom_model(task) -> str | None:
    """The model the reported symptom is about. This is stated in the task prompt, so it is not a hint."""
    node = task.symptom_nodes[0]
    kind, _, name = node.partition(":")
    return next((t.model for t in task.faulted.tests if t.name == name), None) if kind == "test" else name


def reference_asset(task) -> str:
    """The table or model that holds the reference object."""
    kind, _, name = task.fault.injected_node.partition(":")
    if kind == "column":
        return name.split(".")[0]
    if kind == "constraint":
        return next(c.table for c in task.faulted.constraints if c.name == name)
    return name


def export_warehouse(env, path: Path) -> None:
    """Copy the faulted run (tables only) to a file, because our executor opens a file read-only."""
    con = env.wh.con
    con.execute(f"ATTACH '{path.as_posix()}' AS out_db")
    for t in env.wh.table_names():
        con.execute(f'CREATE TABLE out_db.main."{t}" AS SELECT * FROM main."{t}"')
    con.execute("DETACH out_db")


def _as_of(env) -> str | None:
    """Latest date stored in any table. DataTrace incidents carry no date, and our agents need one."""
    best = None
    for t in env.wh.table_names():
        for col, dtype in env.wh.schema(t):
            if dtype.upper() == "DATE" or dtype.upper().startswith("TIMESTAMP"):
                d = env.wh.con.execute(f'SELECT CAST(MAX(CAST("{col}" AS DATE)) AS VARCHAR) FROM "{t}"').fetchone()[0]
                best = max(filter(None, (best, d)), default=None)
    return best


def build_bundle(env) -> PipelineBundle:
    p = env.working
    b = PipelineBundle()
    built = set(env.wh.table_names())
    cols = {t: [{"name": c, "type": d} for c, d in env.wh.schema(t)] for t in built}
    monitored = {t.model for t in p.tests}
    assets = [{"key": s, "name": s, "asset_type": "source", "description": p.docs.get(s, ""), "columns": cols.get(s, [])}
              for s in p.seeds]
    for m in p.models:
        num = next((c["name"] for c in cols.get(m.name, []) if any(n in c["type"].upper() for n in _NUMERIC)
                    and not c["name"].lower().endswith(("_id", "key"))), None)
        assets.append({"key": m.name, "name": m.name, "description": m.description, "sql": p.compiled_sql(m),
                       "asset_type": "staging" if m.name.startswith("stg_") else "transformation", "columns": cols.get(m.name, []),
                       "metrics": [{"name": m.name, "asset": m.name, "column": num}] if m.name in monitored and num else []})
    edges = [[u.split(":", 1)[1], v.split(":", 1)[1]] for u, v, d in env.graph.edges(data=True) if d.get("kind") == "lineage"]
    add_file(b, "lineage.json", json.dumps({"assets": assets, "edges": edges}))

    for m in p.models:
        add_file(b, f"{m.name}.sql", p.compiled_sql(m))
    run_log = env._dbt_log()
    add_file(b, "dbt_run.log", run_log)
    failing = set(env.run_result.failing_tests)
    if not env.run_result.error:
        add_file(b, "run_results.json", json.dumps({"results": [
            {"unique_id": t.name.removeprefix(f"{t.model}__"), "asset_key": t.model, "message": t.description,
             "status": "fail" if t.name in failing else "pass"} for t in p.tests]}))
    broken = env.run_result.error.split(":", 1)[0].strip() if env.run_result.error else None
    events = [{"eventType": "COMPLETE" if m.name in built else "FAIL", "eventTime": "", "job": {"name": f"build_{m.name}"},
               "run": {"runId": m.name, "facets": {"errorMessage": {"message": env.run_result.error}} if m.name == broken else {}},
               "inputs": [], "outputs": [{"name": m.name}]} for m in p.models if m.name in built or m.name == broken]
    add_file(b, "runs.json", json.dumps(events))
    for name, text in p.docs.items():
        add_file(b, name if name.endswith(".md") else f"{name}.md", f"{name}: {text}")
    if p.constraints:
        add_file(b, "constraints.md", env.inspect_constraint(""))
    for i in p.issues:
        add_file(b, f"issue_{i.id}.md", env.read_issue(i.id))
    return b


def build_incident(task, env) -> dict:
    model = symptom_model(task)
    return {"title": f"Problem reported in {model}", "description": " ".join(task.symptom_text), "metric": model,
            "period_start": None, "period_end": _as_of(env)}


# ============================================================================ methods

def direct_evidence(env) -> list[tuple[str, str]]:
    """Baseline without our agents: everything readable, in a fixed order that does not depend on the symptom."""
    p = env.working
    items = [("log:dbt_run.log", env._dbt_log())]
    if p.constraints:
        items.append(("doc:constraints.md", env.inspect_constraint("")))
    items += [(f"doc:{m.name}.sql", f"{m.name}.sql: " + re.sub(r"\s+", " ", p.compiled_sql(m)).strip()) for m in p.models]
    items += [(f"profile:{t}", env.profile_table(t)) for t in [*p.seeds, *(m.name for m in p.models)] if t in env.wh.table_names()]
    items += [(f"doc:issue_{i.id}.md", env.read_issue(i.id)) for i in p.issues]
    return items


def predict(ctx: PipelineContext, incident: dict, env, mode: str, llm: LLMClient | None) -> dict:
    ctx._col_cache = {}
    ctx.executor._tables = None
    if mode == "symptom":  # floor: always blame the place where the problem was noticed
        return {"pred_asset": incident["metric"], "pred_category": None, "conclusion": "inconclusive"}
    if mode == "hybrid_rag":
        return runner._rag_baseline(ctx, incident, mode, None)
    if mode == "graph_only":
        return runner._graph_baseline(ctx, incident)
    if mode == "full":
        return runner._agent_run(ctx, incident, {}, use_llm=False)
    if mode == "llm_rag":
        return runner._llm_run(ctx, incident, "llm_rag", llm, {})
    if mode == "llm_agents":
        return runner._llm_run(ctx, incident, "llm_agents", llm, {})
    if mode in runner.AUTO_MODES:
        cache = ctx.__dict__.setdefault("_autonomous_runs", {})
        return runner._autonomous(ctx, incident, mode, llm, cache)
    if mode == "llm_direct":
        return runner._ask_model(ctx, incident, llm, direct_evidence(env))
    raise ValueError(f"unknown mode {mode}")


def score(task, pred_asset: str | None, pred_category: str | None) -> dict:
    if task.fault is None:
        return {"node_exact": False, "located": False, "category": False, "no_answer": pred_asset is None}
    kind, _, name = task.fault.injected_node.partition(":")
    located = pred_asset == reference_asset(task)
    return {"node_exact": kind in ("table", "model") and pred_asset == name, "located": located,
            "category": located and pred_category == reference_category(task.fault), "no_answer": pred_asset is None}


def summarise(runs: list[dict]) -> dict:
    out = {}
    for mode, model in dict.fromkeys((r["mode"], r["model"]) for r in runs):
        group = [r for r in runs if (r["mode"], r["model"]) == (mode, model)]
        ok = [r for r in group if "error" not in r]
        out[f"{mode}@{model}" if model else mode] = {
            "tasks": len(group), "errors": len(group) - len(ok), "invalid_answers": sum(r["invalid"] for r in ok),
            **{k: sum(r["scores"][k] for r in ok) for k in ("node_exact", "located", "category", "no_answer")}}
    return out


def run(repo: Path, modes: list[str], models: list[str], embedder: Embedder, progress=None,
        only: list[str] | None = None, projects: tuple[str, ...] = PROJECTS, healthy: bool = False) -> list[dict]:
    unknown = set(modes) - set(MODEL_FREE) - set(WITH_MODEL)
    if unknown:
        raise ValueError(f"unknown modes: {sorted(unknown)}")
    if any(m in WITH_MODEL for m in modes) and not models:
        raise ValueError("the llm_* modes need --models")
    from importlib import import_module
    tasks = [t for t in (healthy_tasks if healthy else load_tasks)(repo, projects) if not only or t.task_id in only]
    environment = import_module("pilot.env").Environment
    batches = [(None, [m for m in modes if m in MODEL_FREE])] + [(x, [m for m in modes if m in WITH_MODEL]) for x in models]
    embedder = CachedEmbedder(embedder)
    runs: list[dict] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        ready = []
        for i, task in enumerate(tasks):
            env = environment(task)
            path = Path(tmp) / f"{i}.duckdb"
            export_warehouse(env, path)
            bundle = build_bundle(env)
            ready.append((task, env, build_incident(task, env),
                          context_from_bundle(bundle, path, embedder, None, name=task.task_id, chunks=chunks_from_bundle(bundle))))
        for model, batch in batches:
            client = get_llm({"model": model}) if model else None
            for _ in range(3 if client and batch else 0):  # load the model first, so the first task cannot time out
                try:
                    client.chat("Reply with OK.", "OK?", max_tokens=5)
                    break
                except LLMError as e:
                    log.warning("warm-up failed for %s: %s", model, e)
            for task, env, incident, ctx in ready:
                for mode in batch:
                    rec = {"task": task.task_id, "mode": mode, "model": model, "symptom_type": task.symptom_type,
                           "reference": task.fault.injected_node if task.fault else None,
                           "reference_category": reference_category(task.fault) if task.fault else None}
                    t0 = time.perf_counter()
                    try:
                        ctx.llm = client
                        p = predict(ctx, incident, env, mode, client)
                        asset = p["pred_asset"]
                        rec.update(pred_asset=asset, pred_category=p["pred_category"], conclusion=p["conclusion"],
                                   invalid=bool(p.get("invalid")), answer=p.get("answer"), scores=score(task, asset, p["pred_category"]))
                    except Exception as e:  # noqa: BLE001 - a failing run is recorded, not hidden
                        log.exception("datatrace run failed: %s/%s/%s", task.task_id, mode, model)
                        rec["error"] = f"{type(e).__name__}: {e}"
                    rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                    runs.append(rec)
                    if progress:
                        progress(rec)
    return runs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--modes", default=None)
    ap.add_argument("--models", default="")
    ap.add_argument("--tasks", default="", help="comma-separated task ids, for example ecom::null_injection")
    ap.add_argument("--projects", default=",".join(PROJECTS))
    ap.add_argument("--bird-schemas", default="", help="comma-separated BIRD-CRITIC *_schema.jsonl files: use the environments lifted from them instead")
    ap.add_argument("--part", default="1/1", help="run one part of the lifted environments, for example 2/3")
    ap.add_argument("--healthy", action="store_true", help="run on the unbroken pipelines; every named asset is a false alarm")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    models = [m.strip() for m in a.models.split(",") if m.strip()]
    modes = a.modes.split(",") if a.modes else MODEL_FREE + (WITH_MODEL if models else [])
    emb = get_embedder()
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        partial = a.out.with_suffix(".partial.jsonl")  # every finished run, in case a long comparison is interrupted
        partial.unlink(missing_ok=True)

    def progress(r: dict) -> None:
        if a.out:
            with partial.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, default=str) + "\n")
        print(f"{r['task']:<36}{r['mode']:<12}{r['model'] or '':<22}{r.get('pred_asset')!s:<24}{r.get('error') or r['scores']}", flush=True)

    projects = tuple(a.projects.split(","))
    if a.bird_schemas:
        i, n = map(int, a.part.split("/"))
        projects = add_lifted_projects(a.repo, [Path(f) for f in a.bird_schemas.split(",")])[i - 1::n]
        print(f"environments: {', '.join(projects)}", flush=True)
    runs = run(a.repo, modes, models, emb, progress, [t for t in a.tasks.split(",") if t],
               projects, a.healthy)
    summary = summarise(runs)
    print(json.dumps(summary, indent=1))
    if a.out:
        a.out.write_text(json.dumps({"embedder": emb.name, "environments": projects, "summary": summary, "runs": runs}, indent=1, default=str), encoding="utf-8")
        partial.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
