"""Adapter tests: rules fix what they should, and adapters agree with the ground truth."""
import json
import re

import pytest

import generate_data as g
from cia.adapters import load_all
from cia.normalise import norm_date, norm_lot_id, norm_part_id, norm_serial, supplier_key


@pytest.mark.parametrize("raw", ["C12", "c_0012", "C0012", "C-0012", " c-12 "])
def test_part_variants_collapse(raw):
    assert norm_part_id(raw) == "C-0012"


@pytest.mark.parametrize("raw", ["MES-L0007", "L0007", "L-0007"])
def test_lot_variants_collapse(raw):
    assert norm_lot_id(raw) == "L-0007"


def test_serial_dates_suppliers():
    assert norm_serial("SN2026000123") == norm_serial("SN-2026-000123") == "SN-2026-000123"
    assert norm_date("01.03.2025") == norm_date("2025-03-01") == "2025-03-01"
    assert norm_date("") is None
    assert supplier_key("KONDENSATOR GMBH.") == supplier_key("Kondensator G.m.b.H.") == supplier_key("Kondensator") == "kondensator"


def test_garbage_is_rejected_not_guessed():
    for fn, bad in [(norm_part_id, "??"), (norm_lot_id, "X1"), (norm_serial, "SN-1"), (norm_date, "yesterday")]:
        with pytest.raises(ValueError):
            fn(bad)


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    d = tmp_path_factory.mktemp("raw")
    g.generate(d, 42)
    return load_all(d), json.loads((d / "ground_truth.json").read_text())


def test_erp_part_ids_match_truth_100_percent(loaded):
    data, gt = loaded
    truth = {p["po_id"]: p["part_id"] for p in gt["truth"]["pos"]}
    assert all(po["part_id"] == truth[po["po_id"]] for po in data["erp"]["purchase_orders"])


def test_mes_and_field_ids_are_canonical_and_known(loaded):
    data, gt = loaded
    serials = {u["serial"] for u in gt["truth"]["units"]}
    lots = {l["lot_id"] for l in gt["truth"]["lots"]}
    assert {u["serial"] for u in data["mes"]["units"]} == serials
    assert {u["lot_id"] for u in data["mes"]["units"]} <= lots
    assert {u["serial"] for u in data["field"]["installed_units"]} <= serials
    iso = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    assert all(iso.match(l["produced_date"]) for l in data["mes"]["lots"])


def test_every_record_has_provenance(loaded):
    data, _ = loaded
    for system in data.values():
        for records in system.values():
            assert all(r["source_system"] and r["source_record_id"] for r in records)
