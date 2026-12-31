"""Agent behaviour on controlled scenarios. These assert *mechanisms* (validation, rejection, inconclusive
reporting), not a headline accuracy number."""
import pytest

from app.agents.builders import bundle_from_directory, context_from_bundle
from app.agents.context import InvestigationConfig, PipelineContext, null_emitter
from app.agents.dependency_discovery import discover
from app.agents.orchestrator import run_investigation
from app.evaluation.runner import run_experiment, score_run, summarise
from app.evaluation.scenarios import build_scenario, get_spec
from app.graph.lineage import LineageBuilder
from app.retrieval.embeddings import HashingEmbedder


def _run(tmp_root, sid, **cfg):
    b = build_scenario(get_spec(sid), tmp_root / "scen" / sid)
    ctx = context_from_bundle(bundle_from_directory(b.root), b.warehouse_path, HashingEmbedder(), None)
    events = []
    st = run_investigation(ctx, b.incident, InvestigationConfig(use_llm=False, **cfg), lambda a, e, p=None: events.append((a, e)))
    return b, st, events, ctx


def test_demo_filter_fault_is_confirmed_with_sql_evidence(tmp_root):
    b, st, events, ctx = _run(tmp_root, "filter_change_a")
    r = st["report"]
    assert [e for e in events if e[1] == "complete"] == [(a, "complete") for a in
            ["metric_interpreter", "dependency_discovery", "change_investigation", "hypothesis_testing", "explanation"]]
    si = st["structured_incident"]
    assert si["metric"] == "Revenue" and si["direction"] == "decrease" and si["observation"]["status"] == "ok"
    assert r["conclusion"] == "confirmed" and r["root_cause"]["asset_key"] == "fct_revenue"
    assert r["root_cause"]["category"] == "filter_change"
    assert any(s["kind"] == "git_commit" for s in r["root_cause"]["supporting"])
    assert r["root_cause"]["validation"]["status"] == "confirmed"
    assert all(q["validation_status"] == "accepted" for q in r["diagnostic_queries"])
    # the injected vendor note is flagged, never used as support
    flagged = [x for x in st["investigation"]["retrieved"] if "instruction_like" in x["flags"]]
    for h in r["hypotheses"]:
        assert not any("vendor_notes" in str(s["source"]) for s in h["supporting"])
    assert r["dependency_path"][-1] == "revenue_dashboard"


def test_control_scenario_reports_inconclusive(tmp_root):
    _, st, _, _ = _run(tmp_root, "no_technical_fault_a")
    r = st["report"]
    assert r["conclusion"] == "inconclusive" and r["root_cause"] is None
    neutral = [h for h in r["hypotheses"] if h["category"] == "transformation_logic" and h["asset_key"] == "fct_revenue"]
    assert neutral and neutral[0]["status"] == "rejected"  # the cosmetic commit is tested and rejected


def test_stale_data_detected(tmp_root):
    _, st, _, _ = _run(tmp_root, "pipeline_failure_a")
    r = st["report"]
    assert st["structured_incident"]["observation"]["status"] == "missing_value"
    assert r["root_cause"]["asset_key"] == "agg_daily_revenue" and r["root_cause"]["category"] == "pipeline_failure"


def test_no_validation_ablation_runs_no_hypothesis_queries(tmp_root):
    _, st, _, ctx = _run(tmp_root, "join_change_a", hypothesis_validation=False)
    assert not any(r.agent == "hypothesis_testing" for r in ctx.executor.records)
    assert all(h["validation"]["status"] == "not_run" for h in st["hypotheses"]["hypotheses"])


def test_metrics_definitions():
    from app.evaluation.scenarios import GroundTruth
    gt = GroundTruth("s", "filter_change", "fct", "filter_change", ["fct", "agg", "dash"], ["commit:abc"], "Revenue", "2026-12-10", -35)
    m = score_run({"pred_asset": "fct", "pred_category": "filter_change", "conclusion": "confirmed", "top3": ["fct"],
                   "pred_path": ["fct", "agg", "dash"], "cited": ["commit:abc", "log:x"]}, gt)
    assert m["correct"] and m["path_precision"] == 1 and m["evidence_precision"] == 0.5 and m["evidence_recall"] == 1
    wrong = score_run({"pred_asset": "stg", "pred_category": "filter_change", "conclusion": "confirmed", "top3": [], "pred_path": ["stg"], "cited": []}, gt)
    assert wrong["false_diagnosis"] and wrong["path_precision"] == 0


@pytest.mark.slow
def test_experiment_runner_smoke(tmp_root):
    runs = run_experiment(["graph_only", "full"], ["filter_change_a"], HashingEmbedder(), None)
    s = summarise(runs)
    assert set(s) == {"graph_only", "full"} and s["full"]["n_scenarios"] == 1 and not s["full"]["errors"]


def test_primary_path_follows_the_metric_not_a_lookup_table():
    """`raw_meters` (lookup) and `raw_readings` are equally far from the metric; only the latter carries it."""
    lineage = LineageBuilder()
    cols = {
        "raw_meters": ["meter_id", "region"], "dim_meters": ["meter_id", "region"],
        "raw_readings": ["reading_id", "meter_id", "energy_used"], "stg_readings": ["reading_id", "meter_id", "energy_used"],
        "fct_consumption": ["event_date", "region", "energy_kwh"], "agg_daily": ["event_date", "total_kwh"],
    }
    sql = {
        "dim_meters": "select meter_id, region from raw_meters",
        "stg_readings": "select reading_id, meter_id, energy_used from raw_readings",
        "fct_consumption": "select r.event_date, m.region, r.energy_used as energy_kwh from stg_readings r "
                           "left join dim_meters m on r.meter_id = m.meter_id",
        "agg_daily": "select event_date, sum(energy_kwh) as total_kwh from fct_consumption group by event_date",
    }
    for key, names in cols.items():
        lineage.add_asset(key, "manual", sql=sql.get(key), columns=[{"name": n} for n in names])
    for up, down in [("raw_meters", "dim_meters"), ("raw_readings", "stg_readings"), ("dim_meters", "fct_consumption"),
                     ("stg_readings", "fct_consumption"), ("fct_consumption", "agg_daily")]:
        lineage.add_edge(up, down, "manual")
    ctx = PipelineContext(name="meters", graph=lineage.build())
    si = {"metric": "Energy", "metric_asset": "agg_daily", "metric_column": "total_kwh"}
    dep = discover(ctx, si, InvestigationConfig(), null_emitter)
    assert dep["primary_path"] == ["raw_readings", "stg_readings", "fct_consumption", "agg_daily"]


def _fake_llm(model, reply):
    import httpx
    from app.llm.provider import LLMClient, LLMConfig
    prompts = []

    def handler(request):
        import json
        body = json.loads(request.content)
        prompts.append(body["messages"][1]["content"])
        return httpx.Response(200, json={"message": {"content": reply}})
    client = LLMClient(LLMConfig("ollama", model, "http://llm", None, 5, 0.0), transport=httpx.MockTransport(handler))
    return client, prompts


def test_model_comparison_scores_each_model_separately(tmp_root):
    good, prompts = _fake_llm("good", '{"reason": "x", "asset": "fct_revenue", "category": "filter_change", "evidence": [1]}')
    bad, _ = _fake_llm("bad", "I think it is the filter")
    done = []
    runs = run_experiment(["graph_only", "llm_rag", "llm_agents"], ["filter_change_a"], HashingEmbedder(), [good, bad], done.append)
    s = summarise(runs)
    assert set(s) == {"graph_only", "llm_rag@good", "llm_agents@good", "llm_rag@bad", "llm_agents@bad"}
    assert done[-1]["done"] == done[-1]["total"] == 5  # the model-free method runs once
    assert s["llm_agents@good"]["localization_accuracy"] == 1 and s["llm_agents@good"]["path_recall"] == 1
    # an unusable reply is wrong, never replaced by a rule-based guess
    assert s["llm_agents@bad"]["localization_accuracy"] == 0 and s["llm_agents@bad"]["invalid_answers"] == 1
    # the model sees observations, not the agents' own category hints or verdict
    assert "category_hint" not in prompts[-1] and "New filter condition" in prompts[-1]


def test_one_simple_call_sees_the_raw_files_but_none_of_our_findings(tmp_root):
    good, prompts = _fake_llm("good", '{"reason": "x", "asset": "fct_revenue", "category": "filter_change", "evidence": [1]}')
    s = summarise(run_experiment(["llm_direct"], ["filter_change_a"], HashingEmbedder(), good))
    assert s["llm_direct@good"]["localization_accuracy"] == 1 and s["llm_direct@good"]["errors"] == 0
    seen = prompts[-1]
    for part in ("Test unique_stg_transactions_transaction_id", "ingestion.log", "changed models/marts/fct_revenue.sql", "fct_revenue, rows per day", "Columns of raw_transactions"):
        assert part in seen, part
    assert "New filter condition" not in seen and "median" not in seen  # words of our agents' findings


def test_unusable_reply_is_wrong_on_a_control_and_no_fault_is_right(tmp_root):
    none, _ = _fake_llm("none", '{"reason": "real decline", "asset": null, "category": null, "evidence": []}')
    empty, _ = _fake_llm("empty", "{}")
    s = summarise(run_experiment(["llm_agents"], ["no_technical_fault_a"], HashingEmbedder(), [none, empty]))
    assert s["llm_agents@none"]["control_correct_rate"] == 1 and s["llm_agents@empty"]["control_correct_rate"] == 0


def test_model_methods_refuse_to_run_without_a_model():
    with pytest.raises(ValueError):
        run_experiment(["llm_rag"], ["filter_change_a"], HashingEmbedder(), None)


def test_repeats_use_their_seed_and_an_interrupted_run_continues(tmp_root):
    good, _ = _fake_llm("good", '{"reason": "x", "asset": "fct_revenue", "category": "filter_change", "evidence": [1]}')
    used, chat = [], good.chat
    good.chat = lambda *a, **k: (used.append(good.config.seed), chat(*a, **k))[1]
    args = (["graph_only", "llm_rag", "llm_agents"], ["filter_change_a"], HashingEmbedder(), good)
    runs = run_experiment(*args, seeds=[1, 2])
    assert [(r["mode"], r.get("seed")) for r in runs] == [("graph_only", None), ("llm_rag", 1), ("llm_rag", 2), ("llm_agents", 1), ("llm_agents", 2)]
    assert used[1:] == [1, 2, 1, 2]  # the first call only loads the model
    used.clear()
    again = run_experiment(*args, seeds=[1, 2], finished=runs[:3])
    assert again[:3] == runs[:3] and len(again) == 5 and used[1:] == [1, 2]
    used.clear()
    assert run_experiment(*args, seeds=[1, 2], finished=runs) == runs and used == []


def test_finished_runs_are_read_back_without_errors_and_cut_off_lines(tmp_path):
    from app.evaluation.cli import read_finished
    f = tmp_path / "x.jsonl"
    f.write_text('{"mode": "a"}\n{"mode": "b", "error": "timeout"}\n{"mode": "c", "sc', encoding="utf-8")
    assert read_finished(f) == [{"mode": "a"}] and f.read_text(encoding="utf-8") == '{"mode": "a"}\n'


def test_cli_stops_when_the_model_server_is_down(tmp_root, monkeypatch, capsys):
    import sys

    from app.evaluation import cli
    failing = lambda *a, **k: [a[4]({"done": i + 1, "total": 9, "last": {"mode": "llm_rag", "error": "LLMError: refused"}}) for i in range(9)]  # noqa: E731
    monkeypatch.setattr(cli, "run_experiment", failing)
    monkeypatch.setattr(sys, "argv", ["cli", "--modes", "graph_only", "--scenarios", "filter_change_a", "--out", str(tmp_root / "down.json")])
    with pytest.raises(SystemExit, match="errors in a row"):
        cli.main()
    assert not (tmp_root / "down.json").exists() and len((tmp_root / "down.json.partial.jsonl").read_text().splitlines()) == cli.MAX_ERRORS
