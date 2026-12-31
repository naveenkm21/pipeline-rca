"""Statistics of the final comparison, checked against values that can be worked out by hand."""
import math
from fractions import Fraction as F

import pytest

from app.evaluation.stats import bootstrap, compare, holm, sign_flip, wilson


def run(method, sid, right, seed=None, healthy=False, **kw):
    mode, _, model = method.partition("@")
    root = None if healthy else "t"
    return {"mode": mode, "model": model or None, "scenario_id": sid, "suite": "C-hidden", "expected_asset": root, "pred_asset": "t" if right != healthy else None,
            "metrics": {"correct": right}, **({"seed": seed} if seed is not None else {}), **kw}


def test_sign_flip_is_the_exact_mcnemar_test_for_single_runs():
    diff = [F(1)] * 9 + [F(-1)] * 2 + [F(0)] * 20
    mcnemar = 2 * sum(math.comb(11, k) for k in range(0, 3)) / 2 ** 11
    assert sign_flip(diff) == pytest.approx(mcnemar)
    assert sign_flip([F(0)] * 5) == 1 and sign_flip([F(1), F(-1)]) == 1


def test_sign_flip_with_repeats():
    # totals of +-1/3 +-1: 4/3, 2/3, -2/3, -4/3 -> two of four are at least as far away as 4/3
    assert sign_flip([F(1, 3), F(1)]) == 0.5


def test_wilson_and_holm():
    lo, hi = wilson(24, 42)
    assert (round(lo, 3), round(hi, 3)) == (0.422, 0.709)
    assert wilson(0, 12)[0] == 0 and 0.2 < wilson(0, 12)[1] < 0.3
    assert holm({"a": 0.01, "b": 0.04, "c": 0.03}) == pytest.approx({"a": 0.03, "c": 0.06, "b": 0.06})


def test_bootstrap_covers_the_mean_and_is_repeatable():
    x = [0, 1] * 50
    lo, hi = bootstrap(x)
    assert lo < 0.5 < hi and bootstrap(x) == (lo, hi) and 0.15 < hi - lo < 0.25


def test_problems_are_the_unit_not_the_repeats():
    runs = [run("full", f"p{i}", True) for i in range(10)]
    runs += [run("llm_rag@m", f"p{i}", i < 4 or (i == 4 and s == 1), seed=s) for i in range(10) for s in (1, 2, 3)]
    full, rag = compare(runs, "right", ("C-hidden",))
    assert rag["n"] == 10 and rag["mean_count"] == pytest.approx(4 + 1 / 3) and rag["count_per_repeat"] == [5, 4, 4] and rag["same_in_all_repeats"] == 9
    assert rag["p"] == 2 / 2 ** 6 and full["interval"] == wilson(10, 10)  # six problems differ, all in one direction


def test_errors_count_against_a_method_and_gaps_are_refused():
    runs = [run("full", "p1", True), run("full", "h1", True, healthy=True), run("graph_only", "p1", True), run("graph_only", "h1", True, healthy=True, error="x")]
    runs[2]["error"] = "x"
    assert compare(runs, "right", ("C-hidden",))[1]["rate"] == 0
    assert compare(runs, "alarm", ("C-hidden",))[1]["rate"] == 1
    with pytest.raises(ValueError, match="incomplete"):
        compare(runs + [run("full", "p2", True)], "right", ("C-hidden",))
    with pytest.raises(ValueError, match="two results"):
        compare(runs + [run("full", "p1", True)], "right", ("C-hidden",))
