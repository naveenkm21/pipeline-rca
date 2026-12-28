"""Evaluation experiments: run in the background, persist every run, summarise only measured results."""
from __future__ import annotations

import logging
import platform
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ValidationFailed
from app.db.models import EvaluationExperiment, EvaluationRun, User
from app.db.session import session_scope
from app.evaluation.runner import ALL_MODES, LLM_MODES, MODE_LABELS, plan_runs, run_experiment, summarise
from app.evaluation.scenarios import catalog
from app.llm.provider import available_models, get_llm
from app.retrieval.embeddings import get_embedder

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="evaluation")


def options(user: User) -> dict:
    llm = get_llm((user.preferences or {}).get("llm"))
    return {"modes": [{"id": m, "label": MODE_LABELS[m], "needs_llm": m in LLM_MODES} for m in ALL_MODES + LLM_MODES],
            "llm": {"enabled": llm.enabled, "provider": llm.config.provider, "configured_model": llm.config.model if llm.enabled else None,
                    "models": available_models(llm) if llm.enabled else []},
            "scenarios": [{"id": s.id, "title": s.title, "fault_type": s.fault_type, "suite": s.suite} for s in catalog()]}


def create(db: Session, user: User, name: str, modes: list[str], scenario_ids: list[str], use_llm: bool,
           llm_models: list[str] | None = None) -> EvaluationExperiment:
    bad = [m for m in modes if m not in ALL_MODES + LLM_MODES]
    known = {s.id for s in catalog()}
    bad += [s for s in scenario_ids if s not in known]
    if bad or not modes or not scenario_ids:
        raise ValidationFailed("Invalid modes or scenarios", details={"invalid": bad})
    llm_prefs = (user.preferences or {}).get("llm") or {}
    models: list[str] = []
    if use_llm:
        llm = get_llm(llm_prefs)
        if not llm.enabled:
            raise ValidationFailed("No AI model is set up. Choose one in Settings, or turn off “Use AI models”.")
        models = list(dict.fromkeys(m.strip() for m in llm_models or [] if m.strip())) or [llm.config.model]
        offered = available_models(llm)
        missing = [m for m in models if m not in offered and f"{m}:latest" not in offered]
        if llm.config.provider == "ollama" and missing:
            raise ValidationFailed("The model server does not have these models, or could not be reached: " + ", ".join(missing),
                                   details={"available": offered})
    elif any(m in LLM_MODES for m in modes):
        raise ValidationFailed("The “Model decides” methods need “Use AI models” to be on")
    running = db.execute(select(EvaluationExperiment).where(EvaluationExperiment.owner_id == user.id,
                                                            EvaluationExperiment.status.in_(("pending", "running")))).first()
    if running:
        raise ValidationFailed("An experiment is already running")
    exp = EvaluationExperiment(owner_id=user.id, name=name, modes=modes, scenario_ids=scenario_ids, status="pending",
                               environment={"use_llm": use_llm, "llm_models": models})
    db.add(exp)
    db.commit()
    _pool.submit(_run, exp.id, models, llm_prefs)
    return exp


def _run(exp_id: uuid.UUID, models: list[str], llm_prefs: dict) -> None:
    try:
        embedder = get_embedder()
        llms = [get_llm({**llm_prefs, "model": m}) for m in models]
        with session_scope() as db:
            exp = db.get(EvaluationExperiment, exp_id)
            exp.status = "running"
            exp.environment = {**exp.environment, "embedder": embedder.name, "llm": ", ".join(c.label for c in llms) or "none",
                               "python": platform.python_version(), "platform": platform.platform(terse=True),
                               "progress": {"done": 0, "total": sum(len(b) for _, b in plan_runs(list(exp.modes), models)) * len(exp.scenario_ids)}}
            modes, sids = list(exp.modes), list(exp.scenario_ids)

        def progress(p: dict) -> None:
            r = p["last"]
            with session_scope() as db:
                db.add(EvaluationRun(experiment_id=exp_id, mode=r["mode"], scenario_id=r["scenario_id"], fault_type=r["fault_type"],
                                     expected_asset=r["expected_asset"], predicted_asset=r.get("pred_asset"),
                                     predicted_category=r.get("pred_category"), conclusion=r.get("conclusion"),
                                     metrics={**r.get("metrics", {}), "suite": r.get("suite"), "model": r.get("model"),
                                              "detail": r.get("detail")},
                                     latency_ms=r["latency_ms"], error=r.get("error")))
                exp = db.get(EvaluationExperiment, exp_id)
                exp.environment = {**exp.environment, "progress": {"done": p["done"], "total": p["total"]}}

        runs = run_experiment(modes, sids, embedder, llms, progress)
        with session_scope() as db:
            exp = db.get(EvaluationExperiment, exp_id)
            exp.summary = {"overall": summarise(runs),
                           "by_suite": {s: summarise([r for r in runs if r.get("suite") == s]) for s in sorted({r.get("suite") for r in runs})}}
            exp.status = "completed"
            exp.completed_at = datetime.now(timezone.utc)
    except Exception as e:  # noqa: BLE001
        log.exception("experiment %s failed", exp_id)
        with session_scope() as db:
            exp = db.get(EvaluationExperiment, exp_id)
            if exp:
                exp.status, exp.error = "failed", f"{type(e).__name__}: {e}"[:2000]


def get_owned(db: Session, user: User, exp_id: uuid.UUID) -> EvaluationExperiment:
    exp = db.get(EvaluationExperiment, exp_id)
    if exp is None or exp.owner_id != user.id:
        raise NotFound("Experiment not found")
    return exp


def view(exp: EvaluationExperiment, with_runs: bool = False) -> dict:
    d = {"id": str(exp.id), "name": exp.name, "modes": exp.modes, "scenario_ids": exp.scenario_ids, "status": exp.status,
         "environment": exp.environment, "summary": exp.summary, "error": exp.error, "created_at": exp.created_at.isoformat(),
         "completed_at": exp.completed_at.isoformat() if exp.completed_at else None}
    if with_runs:
        order = ALL_MODES + LLM_MODES
        d["runs"] = [{"mode": r.mode, "model": (r.metrics or {}).get("model"), "scenario_id": r.scenario_id, "fault_type": r.fault_type, "expected_asset": r.expected_asset,
                      "predicted_asset": r.predicted_asset, "predicted_category": r.predicted_category, "conclusion": r.conclusion,
                      "metrics": r.metrics, "latency_ms": r.latency_ms, "error": r.error}
                     for r in sorted(exp.runs, key=lambda r: (r.scenario_id, order.index(r.mode) if r.mode in order else 99,
                                                                    (r.metrics or {}).get("model") or ""))]
    return d


def recover_interrupted() -> None:
    with session_scope() as db:
        for exp in db.execute(select(EvaluationExperiment).where(EvaluationExperiment.status.in_(("pending", "running")))).scalars():
            exp.status, exp.error = "failed", "Interrupted by a server restart"
