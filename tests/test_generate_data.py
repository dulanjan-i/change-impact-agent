"""Generator tests: the generator produces the five systems and the answer key as specified."""
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_data as g  # noqa: E402


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    g.generate(d, seed=42)
    return d


def rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_sizes_match_plan(out):
    gt = json.loads((out / "ground_truth.json").read_text())["truth"]
    assert (len(gt["products"]), len(gt["assemblies"]), len(gt["parts"]), len(gt["suppliers"])) == (3, 15, 80, 12)
    assert (len(gt["pos"]), len(gt["lots"]), len(gt["units"]), len(gt["plants"])) == (300, 40, 2000, 150)


def test_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    g.generate(a, 7)
    g.generate(b, 7)
    assert (a / "ground_truth.json").read_bytes() == (b / "ground_truth.json").read_bytes()
    assert (a / "mes/units.csv").read_bytes() == (b / "mes/units.csv").read_bytes()


def test_demo_part_is_capacitor(out):
    parts = {r["part_id"]: r for r in rows(out / "plm/parts.csv")}
    assert parts["C-0012"]["category"] == "Capacitor"


def test_erp_mess_present(out):
    con = sqlite3.connect(out / "erp/erp.sqlite")
    refs = {r[0] for r in con.execute("SELECT part_ref FROM purchase_orders")}
    assert any(re.fullmatch(r"[A-Z]\d{1,3}", x) for x in refs)      # C12 style
    assert any(re.fullmatch(r"[a-z]_\d{4}", x) for x in refs)       # c_0012 style
    names = [r[0] for r in con.execute("SELECT name FROM suppliers")]
    assert len(names) > 12                                           # duplicate supplier records exist


def test_mes_two_date_formats_and_prefixes(out):
    dates = [r["produced_date"] for r in rows(out / "mes/lots.csv")]
    assert any(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in dates)
    assert any(re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", d) for d in dates)
    assert all(r["lot_id"].startswith("MES-L") for r in rows(out / "mes/lots.csv"))


def test_field_service_serial_variants(out):
    doc = json.loads((out / "field_service/installed_units.json").read_text())
    serials = [u["serial"] for p in doc["plants"] for u in p["installed_units"]]
    assert any("-" in s for s in serials) and any("-" not in s for s in serials)


def test_quality_has_no_part_ids(out):
    for r in rows(out / "quality/quality_reports.csv"):
        assert not re.search(r"\b[A-Z]-\d{4}\b", r["description"])


def test_answer_key_consistent(out):
    gt = json.loads((out / "ground_truth.json").read_text())
    imp = gt["impact"]["C-0012"]
    assert imp["products"] and imp["lots"] and imp["units"] and imp["plants"]
    # every unit in the impact set really sits in an impacted lot
    unit_lot = {u["serial"]: u["lot_id"] for u in gt["truth"]["units"]}
    assert all(unit_lot[s] in imp["lots"] for s in imp["units"])
    # every messy ERP part ref maps to a real part
    parts = {p["part_id"] for p in gt["truth"]["parts"]}
    assert set(gt["er_answer_key"]["erp_part_ref_to_part"].values()) <= parts
