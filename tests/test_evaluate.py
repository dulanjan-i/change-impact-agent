"""Evaluation tests: gold questions are rule-picked, unique, and the evaluation runs end to end."""
import json

import generate_data as g

from cia.adapters import load_all
from cia.build_graph import build
from cia.evaluate import gold_questions, run, to_markdown
from cia.resolve import resolve_all


def test_gold_questions_unique_and_cover_every_category(tmp_path):
    g.generate(tmp_path, 42)
    qs = gold_questions(json.loads((tmp_path / "ground_truth.json").read_text()))
    assert len(qs) == 12
    assert len({(q["part_id"], q["category"]) for q in qs}) == 12
    assert {q["category"] for q in qs} >= {"plants", "customers", "lots", "units", "products",
                                           "assemblies", "open_orders", "suppliers"}


def test_evaluation_runs_and_renders(tmp_path):
    g.generate(tmp_path / "data", 42)
    data = load_all(tmp_path / "data")
    (tmp_path / "build").mkdir()
    build(data, resolve_all(data)).serialize(tmp_path / "build" / "graph.ttl", format="turtle")
    r = run(tmp_path / "data", tmp_path / "build")
    assert r["gold_macro"]["n"] == 12
    assert 0 <= r["gold_macro"]["precision"] <= 1 and 0 <= r["gold_macro"]["recall"] <= 1
    assert "Gold impact questions" in to_markdown(r)
