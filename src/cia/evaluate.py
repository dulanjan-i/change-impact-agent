"""Evaluation against ground_truth.json. Numbers are reported as they come out.

1. Entity resolution: supplier pairwise P/R, quality-report linking P/R, review-queue size.
2. Gold questions: 12 impact questions asked THROUGH THE AGENT'S TOOLS, scored by set precision/recall.
   Questions are picked by a fixed rule (demo part + lowest-numbered part of each type), not by hand.

Usage:  python -m cia.evaluate --data data --build build --out eval
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .adapters import load_all
from .build_graph import load_graph
from .evaluation import quality_scores, supplier_pair_scores
from .resolve import ACCEPT, MARGIN, REVIEW, resolve_all
from .tools import Tools

# (category asked, answer-key field). Rotated over the selected parts so every category is asked.
CATEGORIES = [("plants", "plants"), ("customers", "customers"), ("lots", "lots"), ("units", "units"),
              ("products", "products"), ("assemblies", "assemblies"), ("open_orders", "open_pos"),
              ("suppliers", "suppliers")]
WORDING = {"plants": "Which plants are affected if {p} changes?",
           "customers": "Which customers must be informed if {p} changes?",
           "lots": "Which production lots used {p}?", "units": "Which serial units contain {p}?",
           "products": "Which products contain {p}?", "assemblies": "Which assemblies contain {p}?",
           "open_orders": "Which purchase orders for {p} are still open?",
           "suppliers": "Which suppliers deliver {p}?"}


def gold_questions(gt: dict) -> list[dict]:
    t = gt["truth"]
    first_of_type = {}
    for p in sorted(t["parts"], key=lambda p: p["part_id"]):
        first_of_type.setdefault(p["part_id"][0], p["part_id"])
    parts = ["C-0012"] + [pid for pid in first_of_type.values() if pid != "C-0012"]
    qs = []
    for i in range(12):
        pid = parts[i % len(parts)]
        cat, key = CATEGORIES[(i + 3 * (i // len(parts))) % len(CATEGORIES)]  # shift on 2nd pass: no repeats
        qs.append({"id": f"Q{i + 1:02d}", "part_id": pid, "category": cat, "answer_key_field": key,
                   "question": WORDING[cat].format(p=pid)})
    return qs


def _truth_set(q: dict, gt: dict, approved: bool = False) -> set[str]:
    t = gt["truth"]
    pid = q["part_id"]
    if q["category"] == "customers":
        name = {c["customer_id"]: c["name"] for c in t["customers"]}
        return {name[c] for c in gt["impact"][pid]["customers"]}
    if q["category"] == "suppliers":
        name = {s["supplier_id"]: s["name"] for s in t["suppliers"]}
        if approved:   # approved-supplier list: exists in no source system (docs/LIMITATIONS.md #3)
            return {name[s] for s in gt["impact"][pid]["suppliers"]}
        return {name[po["supplier_id"]] for po in t["pos"] if po["part_id"] == pid}
    return set(gt["impact"][pid][q["answer_key_field"]])


def _answer_set(q: dict, tools: Tools) -> set[str]:
    res = tools.impact_of_change(q["part_id"])
    if res["truncated"][q["category"]]:          # tool output is capped; use full query for scoring
        from .impact import impact_of_change
        items = impact_of_change(tools.g, q["part_id"])["items"][q["category"]]
    else:
        items = res["items"][q["category"]]
    use_label = q["category"] in ("customers", "suppliers")
    return {(i["label"] if use_label else i["id"]) for i in items}


def _pr(pred: set, true: set) -> tuple[float, float]:
    tp = len(pred & true)
    return (tp / len(pred) if pred else float(not true)), (tp / len(true) if true else float(not pred))


def run(data_dir: Path, build_dir: Path) -> dict:
    gt = json.loads((Path(data_dir) / "ground_truth.json").read_text(encoding="utf-8"))
    data = load_all(data_dir)
    res = resolve_all(data)
    key = gt["er_answer_key"]
    er = {"thresholds": {"accept": ACCEPT, "margin": MARGIN, "review": REVIEW},
          "suppliers": supplier_pair_scores(res["suppliers"], key["erp_supplier_to_supplier"]),
          "quality_links": quality_scores(res["quality_links"], res["review_queue"], key["quality_report_to_part"])}
    tools = Tools(load_graph(build_dir))
    rows = []
    for q in gold_questions(gt):
        pred, true = _answer_set(q, tools), _truth_set(q, gt)
        p, r = _pr(pred, true)
        row = {**q, "expected": len(true), "returned": len(pred), "precision": round(p, 3), "recall": round(r, 3)}
        if q["category"] == "suppliers":
            row["recall_vs_approved_list"] = round(_pr(pred, _truth_set(q, gt, approved=True))[1], 3)
        rows.append(row)
    macro_p = sum(r["precision"] for r in rows) / len(rows)
    macro_r = sum(r["recall"] for r in rows) / len(rows)
    return {"entity_resolution": er, "gold_questions": rows,
            "gold_macro": {"precision": round(macro_p, 3), "recall": round(macro_r, 3), "n": len(rows)}}


def to_markdown(r: dict) -> str:
    er = r["entity_resolution"]
    s, q = er["suppliers"], er["quality_links"]
    lines = ["# Evaluation results", "",
             "Generated by `make eval` from seed 42. Reported as they came out; thresholds fixed before any run.", "",
             "## Entity resolution", "",
             "| What | Precision | Recall | Notes |", "|---|---|---|---|",
             f"| Supplier records → companies (pairwise) | {s['precision']:.2f} | {s['recall']:.2f} | "
             f"{s['pairs_true']} true pairs among ERP duplicates |",
             f"| Quality reports → parts | {q['precision']:.2f} | {q['recall']:.2f} | "
             f"{q['accepted']}/{q['reports']} auto-accepted, review queue {q['review_queue']}, unmatched {q['unmatched']} |",
             "", "## Gold impact questions (asked through the agent's tools)", "",
             "| # | Question | Expected | Returned | Precision | Recall |", "|---|---|---|---|---|---|"]
    for g in r["gold_questions"]:
        extra = f" (vs approved list: recall {g['recall_vs_approved_list']:.2f})" if "recall_vs_approved_list" in g else ""
        lines.append(f"| {g['id']} | {g['question']} | {g['expected']} | {g['returned']} | "
                     f"{g['precision']:.2f} | {g['recall']:.2f}{extra} |")
    m = r["gold_macro"]
    lines += ["", f"**Macro average over {m['n']} questions: precision {m['precision']:.2f}, recall {m['recall']:.2f}.**", "",
              "## How to read this", "",
              "- The synthetic noise is mild, so these are an upper bound (see docs/LIMITATIONS.md).",
              "- Because entity resolution is perfect here, the gold questions test the graph and query logic,",
              "  not robustness to matching errors.",
              "- Supplier questions are graded against suppliers that have purchase orders, the only supplier",
              "  information any source system holds. Recall against the hidden approved-supplier list is shown in brackets.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate against the ground truth")
    ap.add_argument("--data", default="data", type=Path)
    ap.add_argument("--build", default="build", type=Path)
    ap.add_argument("--out", default="eval", type=Path)
    args = ap.parse_args()
    r = run(args.data, args.build)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    (args.out / "results.md").write_text(to_markdown(r), encoding="utf-8")
    m = r["gold_macro"]
    print(f"gold questions: {m['n']}, macro precision {m['precision']:.2f}, recall {m['recall']:.2f} -> {args.out}/results.md")


if __name__ == "__main__":
    main()
