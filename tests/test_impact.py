"""Impact query tests: the impact query returns the TRUE set, for every part, in every category."""
import json

import generate_data as g
import pytest

from cia.adapters import load_all
from cia.build_graph import build
from cia.impact import impact_of_change
from cia.resolve import resolve_all

ID_CATEGORIES = {"assemblies": "assemblies", "products": "products", "lots": "lots",
                 "units": "units", "plants": "plants", "open_orders": "open_pos"}


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    d = tmp_path_factory.mktemp("raw")
    g.generate(d, 42)
    data = load_all(d)
    resolved = resolve_all(data)
    return build(data, resolved), json.loads((d / "ground_truth.json").read_text()), resolved


def test_demo_part_c0012(setup):
    graph, gt, _ = setup
    res = impact_of_change(graph, "C-0012")
    for ours, theirs in ID_CATEGORIES.items():
        assert {i["id"] for i in res["items"][ours]} == set(gt["impact"]["C-0012"][theirs]), ours


def test_every_part_every_category_matches_truth(setup):
    """Canonical ids compare directly. Customers get name-slug ids, so compare by name.
    Suppliers get new cluster ids, so compare by WHICH ERP RECORDS were merged (label-independent).

    Known gap: the answer key's 'suppliers' lists APPROVED suppliers, but no source system exports an
    approved-supplier list. We therefore grade against suppliers that actually have POs for the part,
    which is all the five systems can show. See docs/LIMITATIONS.md."""
    graph, gt, resolved = setup
    t = gt["truth"]
    cust_name = {c["customer_id"]: c["name"] for c in t["customers"]}
    erp_to_true = gt["er_answer_key"]["erp_supplier_to_supplier"]
    cluster_to_true = {}
    for s in resolved["suppliers"]:
        cluster_to_true.setdefault(s["cluster_id"], set()).add(erp_to_true[s["erp_supplier_id"]])
    po_suppliers = {}
    for po in t["pos"]:
        po_suppliers.setdefault(po["part_id"], set()).add(po["supplier_id"])
    mismatches = []
    for part in t["parts"]:
        pid = part["part_id"]
        res, truth = impact_of_change(graph, pid), gt["impact"][pid]
        for ours, theirs in ID_CATEGORIES.items():
            if {i["id"] for i in res["items"][ours]} != set(truth[theirs]):
                mismatches.append((pid, ours))
        if {i["label"] for i in res["items"]["customers"]} != {cust_name[c] for c in truth["customers"]}:
            mismatches.append((pid, "customers"))
        ours_sup = set().union(*(cluster_to_true[i["id"]] for i in res["items"]["suppliers"])) if res["items"]["suppliers"] else set()
        if ours_sup != po_suppliers.get(pid, set()):
            mismatches.append((pid, "suppliers"))
    assert mismatches == [], mismatches[:10]


def test_unknown_part_raises(setup):
    graph, _, _ = setup
    with pytest.raises(KeyError):
        impact_of_change(graph, "Z-9999")
