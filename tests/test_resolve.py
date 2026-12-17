"""Entity resolution tests: invariants of the resolver. Numbers are reported by `make er`, not asserted as targets."""
import json

import pytest

import generate_data as g
from cia import resolve
from cia.adapters import load_all
from cia.evaluation import quality_scores, supplier_pair_scores


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    d = tmp_path_factory.mktemp("raw")
    g.generate(d, 42)
    data, gt = load_all(d), json.loads((d / "ground_truth.json").read_text())
    return data, gt, resolve.resolve_all(data)


def test_thresholds_are_the_agreed_defaults():
    assert (resolve.ACCEPT, resolve.MARGIN, resolve.REVIEW) == (85, 5, 70)


def test_every_supplier_record_gets_a_cluster_and_confidence(run):
    data, _, res = run
    assert len(res["suppliers"]) == len(data["erp"]["suppliers"])
    assert all(0 < s["confidence"] <= 1 for s in res["suppliers"])


def test_accepted_links_respect_threshold_and_review_items_do_not(run):
    _, _, res = run
    assert all(l["confidence"] * 100 >= resolve.ACCEPT for l in res["quality_links"])
    assert all(resolve.REVIEW <= r["score"] for r in res["review_queue"])
    linked = {l["report_id"] for l in res["quality_links"]}
    assert not any(r["kind"] == "quality" and r["record"] in linked for r in res["review_queue"])  # never both


def test_review_queue_csv_written(run, tmp_path):
    _, _, res = run
    p = tmp_path / "review_queue.csv"
    resolve.write_review_queue(res["review_queue"], p)
    assert p.read_text().splitlines()[0] == "kind,record,candidate,score,reason"


def test_report_numbers(run, capsys):
    _, gt, res = run
    key = gt["er_answer_key"]
    sup = supplier_pair_scores(res["suppliers"], key["erp_supplier_to_supplier"])
    q = quality_scores(res["quality_links"], res["review_queue"], key["quality_report_to_part"])
    with capsys.disabled():
        print("\nSUPPLIERS", sup, "\nQUALITY", q)
    assert 0 <= sup["precision"] <= 1 and 0 <= q["recall"] <= 1
