"""Command-line experiment runner.

    python -m app.evaluation.cli --modes all --scenarios all --out data/experiments/run.json
    python -m app.evaluation.cli --modes full,graph_only --scenarios suite:B
    python -m app.evaluation.cli --modes llm_rag,llm_agents --models qwen2.5:3b-instruct,llama3.2:3b --out compare.json
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

from app.evaluation import suite_c
from app.evaluation.runner import ALL_MODES, LLM_MODES, run_experiment, summarise
from app.evaluation.scenarios import catalog
from app.llm.provider import get_llm
from app.retrieval.embeddings import get_embedder


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--modes", default="all")
    ap.add_argument("--scenarios", default="all", help="all (= A and B) | suite:A | suite:B | suite:C | suite:C-hidden | comma-separated ids")
    ap.add_argument("--part", default="1/1", help="i/n: run every n-th scenario, to split a long run")
    ap.add_argument("--llm", action="store_true", help="use the configured LLM provider")
    ap.add_argument("--models", default=None, help="comma-separated models to compare on the configured provider (implies --llm)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    models = [m.strip() for m in (a.models or "").split(",") if m.strip()]
    use_llm = a.llm or bool(models)
    modes = ALL_MODES + (LLM_MODES if use_llm else []) if a.modes == "all" else a.modes.split(",")
    specs = catalog()
    if a.scenarios == "all":
        sids = [s.id for s in specs]
    elif a.scenarios.startswith("suite:"):
        sids = [s.id for s in specs + suite_c.catalog() if s.suite == a.scenarios.split(":", 1)[1]]
    else:
        sids = a.scenarios.split(",")
    i, n = map(int, a.part.split("/"))
    sids = sids[i - 1::n]
    emb = get_embedder()
    llms = [get_llm({"model": m}) for m in models] if models else [get_llm()] if use_llm else []
    if use_llm and not all(c.enabled for c in llms):
        ap.error("no LLM provider is configured (set LLM_PROVIDER)")
    t0 = time.time()
    partial = Path(a.out + ".partial.jsonl") if a.out else None  # every finished run, in case a long comparison is interrupted
    if partial:
        partial.parent.mkdir(parents=True, exist_ok=True)
        partial.unlink(missing_ok=True)

    def progress(p: dict) -> None:
        print(f"\r{p['done']}/{p['total']}", end="", flush=True)
        if partial:
            with partial.open("a", encoding="utf-8") as f:
                f.write(json.dumps(p["last"], default=str) + "\n")

    runs = run_experiment(modes, sids, emb, llms, progress)
    print()
    result = {"environment": {"embedder": emb.name, "llm": ", ".join(c.label for c in llms) or "none", "python": platform.python_version(),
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
        print(f"\nwritten to {a.out}")


if __name__ == "__main__":
    main()
