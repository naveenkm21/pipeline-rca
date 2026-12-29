"""The 104 problems of suite C: they must be valid, repeatable, and must not give the answer away."""
import json
import random

import pytest

from app.agents.builders import bundle_from_directory, context_from_bundle
from app.agents.context import CATEGORIES, InvestigationConfig
from app.agents.orchestrator import run_investigation
from app.evaluation import suite_c
from app.retrieval.embeddings import HashingEmbedder

SPECS = {s.id: s for s in suite_c.catalog()}


def test_catalog():
    assert len(SPECS) == 104 and len(suite_c.catalog(hidden=True)) + len(suite_c.catalog(hidden=False)) == 104
    assert sum(s.fault_type == "no_technical_fault" for s in SPECS.values()) == 22
    assert {s.fault_type for s in SPECS.values()} <= {*CATEGORIES, "no_technical_fault"}
    for p, faults in suite_c.FAULTS.items():
        assert all(f.root in suite_c.PIPES[p].models or f.root in suite_c.PIPES[p].types for f in faults if f.root)


@pytest.mark.parametrize("sid", ["c_telecom_loaded_twice", "c_loans_dedup_removed", "c_shipments_first_status", "c_energy_price_renamed",
                                 "c_library_branch_renamed", "c_invoicing_healthy_refactor"])
def test_problem_is_built_and_does_not_leak_the_answer(tmp_path, sid):
    sb = suite_c.build(SPECS[sid], tmp_path / "a")
    gt = sb.ground_truth
    assert bool(gt.propagation_path) == bool(gt.root_asset)
    bundle = bundle_from_directory(sb.root)  # what the methods are given
    assert not any("ground_truth" in d.name or "incident" in d.name for d in bundle.documents)
    given = json.dumps(sb.incident) + "".join(d.content for d in bundle.documents)
    assert SPECS[sid].title not in given and SPECS[sid].variant["fault"] not in given
    assert bool(bundle.commits) == ("code history available" in gt.notes)
    again = suite_c.build(SPECS[sid], tmp_path / "b")
    assert (again.incident, again.ground_truth) == (sb.incident, gt)


def test_lost_rows_can_be_told_from_a_quiet_day(tmp_path):
    def log(sid):
        root = suite_c.build(SPECS[sid], tmp_path / sid).root
        line = next(x for x in (root / "logs" / "loader.log").read_text().splitlines() if "raw_calls" in x)
        return [int(w) for w in line.split("raw_calls: ")[1].split() if w.isdigit()]
    source, written = log("c_telecom_partial_load")
    assert written < source
    source, written = log("c_telecom_healthy_decline")
    assert written == source


def test_every_report_has_a_date(tmp_path):
    assert suite_c.build(SPECS["c_library_healthy_calm"], tmp_path / "x").incident["period_end"] == "2026-11-20"


def test_investigation_survives_a_column_without_any_value(tmp_path):
    sb = suite_c.build(SPECS["c_shipments_wrong_carrier_key"], tmp_path / "x")  # no shipment finds its carrier, so every fee is empty
    ctx = context_from_bundle(bundle_from_directory(sb.root), sb.warehouse_path, HashingEmbedder(), None)
    assert run_investigation(ctx, sb.incident, InvestigationConfig(use_llm=False))["report"]["conclusion"]


def test_a_fault_nobody_can_notice_is_refused(tmp_path, monkeypatch):
    weak = suite_c._raw("weak", "missing_data", "raw_calls", "drop", 0.001)
    monkeypatch.setitem(suite_c.FAULTS, "telecom", [weak])
    with pytest.raises(ValueError, match="cannot be noticed"):
        suite_c.build(suite_c.catalog()[0], tmp_path / "x")


@pytest.mark.parametrize("change, words", [(-99.0, "about 99% lower than"), (-99.7, "almost zero"), (-103.4, "negative"), (31.0, "about 31% higher than")])
def test_a_report_about_the_total_is_worded_like_a_person_would(change, words):
    pipe = suite_c.PIPES["library"]
    fault = next(f for f in suite_c.FAULTS["library"] if f.id == "average_fine")
    text = suite_c._incident(pipe, fault, change, False, random.Random(1))["description"]
    assert words in text and "100%" not in text and "103%" not in text
