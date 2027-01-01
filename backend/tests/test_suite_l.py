"""Large warehouses: same answer as the small problem, distractors that cannot reach the figure, and fair input for the one-call methods."""
import copy
import json

import duckdb
import networkx as nx
import pytest

from app.agents.builders import bundle_from_directory, context_from_bundle
from app.evaluation import runner, suite_c, suite_l
from app.retrieval.embeddings import HashingEmbedder

SPECS = {s.id: s for s in suite_l.catalog()}


@pytest.fixture(scope="module")
def large(tmp_path_factory):
    out = {}
    for sid in ("l_telecom_long_calls_removed", "l_shipments_carrier_twice"):
        sb = suite_l.build(SPECS[sid], tmp_path_factory.mktemp("l") / sid)
        out[sid] = sb, context_from_bundle(bundle_from_directory(sb.root), sb.warehouse_path, HashingEmbedder(), None, chunks=[])
    return out


def test_catalog_follows_suite_c():
    assert len(SPECS) == 104 and {s.suite for s in SPECS.values()} == {"L", "L-hidden"}
    assert sum(s.suite == "L" for s in SPECS.values()) == len(suite_c.catalog(hidden=False))


def test_warehouse_is_large_and_the_answer_is_the_same(large, tmp_path):
    for sid, (sb, ctx) in large.items():
        assert ctx.graph.number_of_nodes() > 300
        small = suite_c.build(next(s for s in suite_c.catalog() if s.id == "c" + sid[1:]), tmp_path / sid)
        assert (sb.ground_truth.root_asset, sb.ground_truth.fault_type) == (small.ground_truth.root_asset, small.ground_truth.fault_type)
        assert sb.incident["metric"] == small.incident["metric"]
        assert "base_calls" not in suite_c.PIPES["telecom"].models  # the small pipeline is unchanged


def test_other_departments_have_problems_that_cannot_reach_the_figure(large):
    for sb, ctx in large.values():
        own = {n for n in nx.node_connected_component(ctx.graph.to_undirected(), sb.ground_truth.root_asset)}
        failing = {t["asset_key"] for t in ctx.dq_results if t["status"] == "fail"}
        assert failing - own and ctx.graph.number_of_nodes() - len(own) > 280
        log = "".join(g["content"] for g in ctx.logs)
        assert "ERROR" in log and "WARN" in log
        given = json.dumps(sb.incident) + log
        assert SPECS[sb.spec.id].title not in given


def test_history_is_missing_everywhere_or_nowhere(large):
    assert len(large["l_telecom_long_calls_removed"][1].commits) > 30


def test_every_table_is_filled_and_failed_tests_are_real(large):
    sb, ctx = large["l_telecom_long_calls_removed"]
    with duckdb.connect(str(sb.warehouse_path), read_only=True) as con:
        for n in ctx.graph.nodes:
            if ctx.asset(n).get("asset_type") != "dashboard":
                assert con.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] > 0, n
        for t in ctx.dq_results:
            if t["status"] == "fail":
                assert con.execute(f"SELECT COUNT(*) FROM {t['asset_key']} WHERE {t['test'].split(t['asset_key'] + '_')[1]} IS NULL").fetchone()[0] == t["failures"]


def test_one_call_methods_get_everything_or_only_the_upstream_part(large):
    sb, ctx = large["l_telecom_long_calls_removed"]
    some = copy.copy(ctx)  # reading the statistics of all 300 tables takes minutes, so one department stands for the others
    some.graph = ctx.graph.subgraph([*nx.ancestors(ctx.graph, "billing_dashboard"), *nx.ancestors(ctx.graph, "payroll_dashboard")]).copy()
    whole = "\n".join(t for _, t in runner._prepare_whole(some, sb.incident)["evidence"])
    p = runner._prepare_upstream(ctx, sb.incident)
    part = "\n".join(t for _, t in p["evidence"])
    assert "raw_payslips" in whole and "raw_calls" in whole and "running" in whole
    assert "payslips" not in part and "minutes" in part and "raw_calls:" in part and "model stg_calls built" in part
    assert set(sb.ground_truth.propagation_path) <= set(p["shown"].graph) and len(p["shown"].graph) < 25
    assert len(whole) > 3 * len(part)


def test_no_table_name_is_used_twice():
    for pipe in suite_c.PIPES.values():
        deep, seen = suite_l.deepen(pipe), set()
        for names in [{*deep.types, *deep.models}, *({*d["raw"], *d["models"]} for d in map(suite_l._department, suite_l.DEPARTMENTS))]:
            assert not seen & names, pipe.name
            seen |= names
