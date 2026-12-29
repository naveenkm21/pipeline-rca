"""The DataTrace connector's own logic. No download needed: tasks are small stand-ins for the benchmark's objects."""
from types import SimpleNamespace as NS

import pytest

from app.evaluation import datatrace as dt


def _task(node: str, operator: str, symptom: str = "test:fct__unique_id"):
    faulted = NS(tests=[NS(name="fct__unique_id", model="fct")], constraints=[NS(name="c_unique", table="stg")])
    return NS(fault=NS(injected_node=node, operator=operator), faulted=faulted, symptom_nodes=[symptom])


def test_symptom_is_mapped_to_the_model_it_is_about():
    assert dt.symptom_model(_task("model:fct", "incorrect_join_key")) == "fct"
    assert dt.symptom_model(_task("model:fct", "incorrect_join_key", "model:dim")) == "dim"


@pytest.mark.parametrize("node, asset", [("table:raw", "raw"), ("model:stg", "stg"), ("column:raw.country", "raw"), ("constraint:c_unique", "stg")])
def test_reference_asset(node, asset):
    assert dt.reference_asset(_task(node, "duplicate_pk")) == asset


def test_score_never_counts_a_constraint_or_column_as_exact():
    s = dt.score(_task("constraint:c_unique", "unenforced_unique"), "stg", "duplicate_records")
    assert s == {"node_exact": False, "located": True, "category": True, "no_answer": False}


def test_right_category_on_the_wrong_asset_scores_nothing():
    s = dt.score(_task("model:fct", "incorrect_join_key"), "stg", "join_change")
    assert not s["located"] and not s["category"]


def test_no_answer_is_wrong_because_every_task_has_a_fault():
    s = dt.score(_task("table:raw", "null_injection"), None, "no_technical_fault")
    assert s["no_answer"] and not s["located"]


def test_model_modes_need_a_model(tmp_path):
    with pytest.raises(ValueError, match="--models"):
        dt.run(tmp_path, ["llm_direct"], [], embedder=None)
    with pytest.raises(ValueError, match="unknown modes"):
        dt.run(tmp_path, ["typo"], [], embedder=None)


def test_symptom_baseline_blames_the_reported_model():
    ctx = NS(_col_cache={}, executor=NS(_tables=None))
    assert dt.predict(ctx, {"metric": "fct"}, None, "symptom", None)["pred_asset"] == "fct"


def test_healthy_pipeline_is_right_only_without_an_answer():
    healthy = NS(fault=None)
    assert dt.score(healthy, None, None)["no_answer"]
    assert not any(dt.score(healthy, "fct", "join_change").values())


def test_fault_variant_uses_the_category_of_its_base_type():
    assert dt.reference_category(NS(operator="some_variant", answer_operator="column_rename")) == "schema_change"
