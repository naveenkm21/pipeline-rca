"""The autonomous mode: its limits, its read-only checks, and the independent check of its answer. A scripted model stands in for the LLM."""
import json

import httpx
import pytest

from app.agents.autonomous import AutonomousLimits, investigate_autonomously, verify_answer
from app.agents.autonomous.tools import TOOLS, Toolbox, upstream_tables
from app.agents.builders import bundle_from_directory, context_from_bundle
from app.agents.context import parse_date
from app.evaluation.runner import run_experiment, summarise
from app.evaluation.scenarios import build_scenario, get_spec
from app.llm.provider import LLMClient, LLMConfig
from app.retrieval.embeddings import HashingEmbedder

CHECKS = [{"tool": "profile", "table": "fct_revenue"}, {"tool": "recent_changes", "table": "fct_revenue"}, {"tool": "compare_days", "table": "fct_revenue"},
          {"tool": "tests_and_logs", "table": "fct_revenue"}]
RIGHT = {"tool": "report_fault", "table": "fct_revenue", "kind": "filter_change"}
WRONG = {"tool": "report_fault", "table": "raw_transactions", "kind": "missing_data"}


def _scripted(replies, name="scripted"):
    """Gives the replies in order and repeats the last one."""
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        r = replies[min(len(bodies), len(replies)) - 1]
        return httpx.Response(200, json={"message": {"content": r if isinstance(r, str) else json.dumps({"thought": "x", **r})}})
    return LLMClient(LLMConfig("ollama", name, "http://llm", None, 5, 0.0), transport=httpx.MockTransport(handler)), bodies


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    b = build_scenario(get_spec("filter_change_a"), tmp_path_factory.mktemp("auto") / "s")
    return b, context_from_bundle(bundle_from_directory(b.root), b.warehouse_path, HashingEmbedder(), None)


def _tools(body):
    return [o["properties"]["tool"]["enum"][0] for o in body["format"]["anyOf"]]


def test_model_chooses_checks_and_then_answers(demo):
    b, ctx = demo
    llm, bodies = _scripted([*CHECKS, RIGHT])
    out = investigate_autonomously(ctx, b.incident, llm)
    assert out["answer"] == {"table": "fct_revenue", "kind": "filter_change"} and out["checks"] == 4 and not out["invalid"]
    assert any(e.startswith("commit:") for s in out["steps"] for e in s["evidence"])
    # no answer is offered before four checks are done, and each result is in the next prompt
    assert "report_fault" not in _tools(bodies[0]) and "report_fault" in _tools(bodies[4])
    done = next(o for o in bodies[1]["format"]["anyOf"] if o["properties"]["tool"]["enum"] == ["profile"])
    assert "fct_revenue" not in done["properties"]["table"]["enum"]  # a finished check is not offered again
    assert out["steps"][1]["result"][:60] in bodies[2]["messages"][1]["content"]


def test_an_early_answer_is_not_accepted(demo):
    b, ctx = demo
    out = investigate_autonomously(ctx, b.incident, _scripted([RIGHT, *CHECKS, RIGHT])[0])
    assert out["unreadable"] == 1 and out["answer"] and len(out["steps"]) == 6


def test_steps_repeats_and_time_are_limited(demo):
    b, ctx = demo
    llm, bodies = _scripted(["no json here"])
    out = investigate_autonomously(ctx, b.incident, llm, AutonomousLimits(max_steps=4))
    assert out["invalid"] and out["answer"] is None and len(bodies) == 4 and _tools(bodies[-1]) == ["report_fault", "report_nothing_broken"]
    llm, bodies = _scripted([CHECKS[0]])
    out = investigate_autonomously(ctx, b.incident, llm)
    assert out["invalid"] and len(bodies) == 4  # one check, two repeats, then the forced answer
    llm, bodies = _scripted([RIGHT])
    assert investigate_autonomously(ctx, b.incident, llm, AutonomousLimits(max_seconds=-1))["answer"] and len(bodies) == 1


def test_the_same_kind_of_check_is_paused_after_two(demo):
    b, ctx = demo
    llm, bodies = _scripted([{"tool": "compare_days", "table": "fct_revenue"}, {"tool": "compare_days", "table": "stg_transactions"}, *CHECKS, RIGHT])
    investigate_autonomously(ctx, b.incident, llm)
    assert "compare_days" in _tools(bodies[1]) and "compare_days" not in _tools(bodies[2]) and "compare_days" in _tools(bodies[3])
    sql = next(o for o in bodies[0]["format"]["anyOf"] if o["properties"]["tool"]["enum"] == ["show_sql"])
    assert "raw_transactions" not in sql["properties"]["table"]["enum"]  # source tables have no SQL to show


def test_every_check_is_read_only_and_limited_to_the_lineage(demo):
    b, ctx = demo
    tables = upstream_tables(ctx, "revenue_dashboard")
    box = Toolbox(ctx, tables, parse_date(b.incident["period_end"]))
    assert "fct_revenue" in tables and "revenue_dashboard" not in tables
    ctx.executor.records.clear()
    for t in tables:
        cols = [c for c, _ in box.columns[t]]
        for name, tool in TOOLS.items():
            args = {"table": t, "other_table": t, "column": cols[0] if cols else "", "other_column": cols[0] if cols else "", "query": "revenue"}
            assert box.run(name, args).text
    assert ctx.executor.records and all(r.validation_status == "accepted" and not r.error for r in ctx.executor.records)
    n = len(ctx.executor.records)
    assert "not one of the tables" in box.run("profile", {"table": "users; DROP TABLE x"}).text
    assert "has no column" in box.run("column_values", {"table": "fct_revenue", "column": '1" FROM x --'}).text
    assert "no check" in box.run("run_sql", {"table": "fct_revenue"}).text
    assert len(ctx.executor.records) == n


def test_answer_check_confirms_the_fault_and_refutes_a_wrong_one(demo):
    b, ctx = demo
    day = parse_date(b.incident["period_end"])
    assert verify_answer(ctx, "fct_revenue", "filter_change", day)["status"] == "confirmed"
    assert verify_answer(ctx, "raw_transactions", "missing_data", day)["status"] == "refuted"
    assert verify_answer(ctx, "raw_transactions", "schema_change", day)["status"] != "confirmed"
    assert verify_answer(ctx, None, None, day)["status"] == "confirmed"


@pytest.mark.parametrize("sid", ["duplicate_records_a", "missing_data_a", "pipeline_failure_a", "schema_change_a", "join_change_a", "aggregation_change_a"])
def test_answer_check_confirms_other_kinds(tmp_path, sid):
    spec = get_spec(sid)
    b = build_scenario(spec, tmp_path / sid)
    ctx = context_from_bundle(bundle_from_directory(b.root), b.warehouse_path, HashingEmbedder(), None)
    v = verify_answer(ctx, b.ground_truth.root_asset, b.ground_truth.fault_type, parse_date(b.incident["period_end"]))
    assert v["status"] == "confirmed", v


def test_checked_mode_drops_an_answer_the_data_refute(tmp_path):
    # the first reply goes to the warm-up call
    good, wrong = _scripted(["OK", *CHECKS, RIGHT], "good")[0], _scripted(["OK", *CHECKS, WRONG], "wrong")[0]
    runs = run_experiment(["autonomous", "autonomous_checked"], ["filter_change_a"], HashingEmbedder(), [good, wrong], None)
    assert not [r for r in runs if r.get("error")]
    s = summarise(runs)
    assert s["autonomous@good"]["localization_accuracy"] == s["autonomous_checked@good"]["localization_accuracy"] == 1
    by = {(r["mode"], r["model"]): r for r in runs}
    assert by[("autonomous", "wrong")]["pred_asset"] == "raw_transactions" and by[("autonomous_checked", "wrong")]["pred_asset"] is None
    # both modes read the same run: five model calls and the warm-up
    assert good.calls == 6
    assert by[("autonomous", "good")]["detail"]["trace"]["steps"][0]["call"] == "profile(fct_revenue)"
