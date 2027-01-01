"""Command-line experiment runner.

    python -m app.evaluation.cli --modes all --scenarios all --out data/experiments/run.json
    python -m app.evaluation.cli --modes full,graph_only --scenarios suite:B
    python -m app.evaluation.cli --modes llm_rag,llm_agents --models qwen2.5:3b-instruct,llama3.2:3b --out compare.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import time
from pathlib import Path

from dotenv import dotenv_values

from app.core.config import get_settings
from app.evaluation import suite_c, suite_l
from app.evaluation.runner import ALL_MODES, LLM_MODES, run_experiment, summarise
from app.evaluation.scenarios import catalog
from app.llm.provider import get_llm
from app.retrieval.embeddings import get_embedder


MAX_ERRORS = 6


def code_version() -> str:
    """Changes when a file changes that can influence a result."""
    app = Path(__file__).resolve().parents[1]
    files = [f for d in ("agents", "agents/autonomous", "graph", "llm", "retrieval", "sqlsafety") for f in sorted((app / d).glob("*.py"))] + \
        [app / "evaluation" / n for n in ("runner.py", "scenarios.py", "suite_c.py", "suite_l.py")]
    return hashlib.sha256(b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in files)).hexdigest()


def read_finished(partial: Path) -> list[dict]:
    """Finished runs of an interrupted experiment. Runs that ended in an error, and a line cut off by the interruption, are done again."""
    out = []
    for line in partial.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not r.get("error"):
            out.append(r)
    partial.write_text("".join(json.dumps(r) + "\n" for r in out), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--modes", default="all")
    ap.add_argument("--scenarios", default="all", help="all (= A and B) | suite:A | suite:B | suite:C | suite:C-hidden | suite:L | suite:L-hidden | comma-separated ids")
    ap.add_argument("--part", default="1/1", help="i/n: run every n-th scenario, to split a long run")
    ap.add_argument("--llm", action="store_true", help="use the configured LLM provider")
    ap.add_argument("--models", default=None, help="comma-separated models to compare on the configured provider (implies --llm)")
    ap.add_argument("--seeds", default=None, help="comma-separated: repeat every run that uses a model once per seed (set --temperature above 0)")
    ap.add_argument("--temperature", type=float, default=None)
    ap.add_argument("--resume", action="store_true", help="continue an interrupted run with the same --out; refused when code or settings differ")
    ap.add_argument("--out", default=None)
    ap.add_argument("--env-file", default=None, help="extra settings for this run only, e.g. large.env with the key and spending limit of a paid model")
    a = ap.parse_args()
    if a.env_file:
        if not Path(a.env_file).is_file():
            ap.error(f"{a.env_file} not found")
        os.environ.update({k: v for k, v in dotenv_values(a.env_file).items() if v})
        get_settings.cache_clear()
    models = [m.strip() for m in (a.models or "").split(",") if m.strip()]
    use_llm = a.llm or bool(models)
    modes = ALL_MODES + (LLM_MODES if use_llm else []) if a.modes == "all" else a.modes.split(",")
    specs = catalog()
    if a.scenarios == "all":
        sids = [s.id for s in specs]
    elif a.scenarios.startswith("suite:"):
        sids = [s.id for s in specs + suite_c.catalog() + suite_l.catalog() if s.suite == a.scenarios.split(":", 1)[1]]
    else:
        sids = a.scenarios.split(",")
    i, n = map(int, a.part.split("/"))
    sids = sids[i - 1::n]
    emb = get_embedder()
    seeds = [int(x) for x in a.seeds.split(",")] if a.seeds else None
    temp = {} if a.temperature is None else {"temperature": a.temperature}
    llms = [get_llm({"model": m, **temp}) for m in models] if models else [get_llm(temp)] if use_llm else []
    if use_llm and not all(c.enabled for c in llms):
        ap.error("no LLM provider is configured (set LLM_PROVIDER)")
    budget = llms[0].config.budget if llms else None
    if any(c.config.reasoning and c.config.provider == "openai_compatible" for c in llms) and not budget:
        ap.error("set LLM_BUDGET_USD, LLM_PRICE_IN and LLM_PRICE_OUT before using a paid model")
    if budget and len(llms) > 1:
        ap.error("the prices belong to one model: run paid models one at a time")
    t0, finished = time.time(), []
    partial = Path(a.out + ".partial.jsonl") if a.out else None  # every finished run, in case a long comparison is interrupted
    if partial:
        partial.parent.mkdir(parents=True, exist_ok=True)
        meta = partial.with_suffix(".meta.json")
        now = {"code": code_version(), "modes": modes, "scenarios": sids, "seeds": seeds, "embedder": emb.name,
               "models": [[c.config.model, c.config.temperature, c.config.context_tokens] for c in llms]}
        if a.resume and partial.exists():
            if json.loads(meta.read_text(encoding="utf-8")) != json.loads(json.dumps(now)):
                ap.error("cannot resume: the code or the settings changed since this run started")
            finished = read_finished(partial)
        else:
            partial.unlink(missing_ok=True)
            meta.write_text(json.dumps(now), encoding="utf-8")

    recent: list[bool] = []

    def progress(p: dict) -> None:
        print(f"\r{p['done']}/{p['total']}", end="", flush=True)
        if partial:
            with partial.open("a", encoding="utf-8") as f:
                f.write(json.dumps(p["last"], default=str) + "\n")
        recent.append(bool(p["last"].get("error")))
        if len(recent) >= MAX_ERRORS and all(recent[-MAX_ERRORS:]):  # the model server is probably down: do not fill the results with errors
            raise SystemExit(f"\nstopped after {MAX_ERRORS} errors in a row ({p['last']['error']}); continue later with --resume")

    if budget:
        print(f"spent so far ${budget.read()['spent_usd']:.2f} of ${budget.limit:.2f}")
    runs = run_experiment(modes, sids, emb, llms, progress, seeds, finished)
    print()
    if budget:
        print(f"spent in total ${budget.read()['spent_usd']:.2f} of ${budget.limit:.2f}")
    result = {"environment": {"embedder": emb.name, "llm": ", ".join(c.label for c in llms) or "none", "seeds": seeds,
                              "temperature": llms[0].config.temperature if llms else None, "code": code_version(), "python": platform.python_version(),
                              **({"thinking_tokens": llms[0].config.thinking_tokens, "temperature": None, "spend_total": budget.read()} if budget and llms[0].config.reasoning else {}),
                              "platform": platform.platform(terse=True), "seconds": round(time.time() - t0, 1)},
              "overall": summarise(runs),
              "by_suite": {s: summarise([r for r in runs if r.get("suite") == s]) for s in sorted({r.get("suite") for r in runs})},
              "runs": runs}
    cols = ["localization_accuracy", "fault_localization_accuracy", "control_correct_rate", "path_precision", "evidence_precision",
            "evidence_recall", "false_diagnosis_rate", "mean_assets_investigated", "mean_diagnostic_steps", "median_latency_ms"]
    for scope, summ in [("overall", result["overall"]), *[(f"suite {k}", v) for k, v in result["by_suite"].items()]]:
        print(f"\n== {scope} ({result['environment']['embedder']}, llm={result['environment']['llm']})")
        print("mode".ljust(50) + "".join(c[:12].rjust(13) for c in cols))
        for m, v in summ.items():
            print(m.ljust(50) + "".join(str(v[c]).rjust(13) for c in cols))
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        partial.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        print(f"\nwritten to {a.out}")


if __name__ == "__main__":
    main()
