"""Entity resolution with confidence scores and a review queue.

Thresholds are fixed BEFORE looking at results (never tuned to make numbers look good):
    ACCEPT  = 85   score needed to auto-accept a match
    MARGIN  = 5    best candidate must beat the runner-up by this much, otherwise it is ambiguous
    REVIEW  = 70   scores in [REVIEW, ACCEPT) or ambiguous matches go to the review queue
Anything weaker is treated as "no match" (not queued, not guessed).
"""
from __future__ import annotations

import csv
from pathlib import Path

from rapidfuzz import fuzz, process

from .normalise import supplier_key

ACCEPT = 85
MARGIN = 5
REVIEW = 70


# ---------------------------------------------------------------- suppliers
def resolve_suppliers(erp_suppliers: list[dict]) -> tuple[list[dict], list[dict]]:
    """Group duplicate ERP supplier records into real companies.

    Pass 1 (rule, confidence 1.0): same normalised key => same company.
    Pass 2 (fuzzy): keys that are similar but not equal are merged only if clearly the best match;
                    borderline pairs go to the review queue.
    Returns (resolved_records, review_items).
    """
    by_key: dict[str, list[dict]] = {}
    for s in erp_suppliers:
        by_key.setdefault(s["supplier_key"], []).append(s)
    keys = sorted(by_key)

    parent = {k: k for k in keys}            # tiny union-find over keys
    conf = {k: 1.0 for k in keys}            # confidence that key belongs to its cluster
    method = {k: "rule" for k in keys}
    review: list[dict] = []

    def find(k):
        while parent[k] != k:
            k = parent[k]
        return k

    for k in keys:
        cands = process.extract(k, [o for o in keys if o != k], scorer=fuzz.token_sort_ratio, limit=2)
        if not cands:
            continue
        best, score, _ = cands[0]
        second = cands[1][1] if len(cands) > 1 else 0
        if score >= ACCEPT and score - second >= MARGIN:
            if find(k) != find(best):
                parent[find(k)] = find(best)
            conf[k] = score / 100
            method[k] = "fuzzy"
        elif score >= REVIEW:
            review.append({"kind": "supplier", "record": k, "candidate": best, "score": score,
                           "reason": "ambiguous" if score >= ACCEPT else "below_accept"})

    cluster_ids = {r: f"SUPC-{i + 1:02d}" for i, r in enumerate(sorted({find(k) for k in keys}))}
    out = []
    for s in erp_suppliers:
        k = s["supplier_key"]
        members = [m["name"] for kk in keys if find(kk) == find(k) for m in by_key[kk]]
        out.append({"erp_supplier_id": s["erp_supplier_id"], "cluster_id": cluster_ids[find(k)],
                    "canonical_name": _canonical(members), "confidence": conf[k], "method": method[k],
                    "source_system": "ERP", "source_record_id": s["erp_supplier_id"]})
    return out, review


def _canonical(names: list[str]) -> str:
    """Pick the cleanest spelling: mixed case, no stray punctuation, legal form kept
    ('Solar Parts Europe BV' beats 'Solar Parts Europe')."""
    def ugly(n):
        return ((n == n.upper()) + (n == n.lower()) + n.endswith(".") + (" ." in n) + ("G.m.b.H." in n)
                + (supplier_key(n) == n.lower().strip()))  # no legal suffix left => less complete
    return sorted(set(names), key=lambda n: (ugly(n), n))[0]


# ---------------------------------------------------------------- quality reports -> parts
def _spec(part: dict) -> str:
    """Part name minus the kind word: 'Capacitor 470uF 630V' -> '470uf 630v'. Staff may abbreviate the kind
    ('cap') but the spec is what identifies the part, so we match on it."""
    kind = part["category"]
    return part["name"][len(kind) + 1:].lower()


def resolve_quality(reports: list[dict], parts: list[dict]) -> tuple[list[dict], list[dict]]:
    """Find which part each free-text report is about. Returns (links, review_items)."""
    specs = {p["part_id"]: _spec(p) for p in parts}
    ids = list(specs)
    texts = [specs[i] for i in ids]
    links, review = [], []
    for r in reports:
        text = r["description"].lower()
        cands = process.extract(text, texts, scorer=fuzz.partial_ratio, limit=2)
        (_, s1, i1), (_, s2, _) = cands[0], cands[1]
        top = ids[i1]
        if s1 >= ACCEPT and s1 - s2 >= MARGIN:
            links.append({"report_id": r["report_id"], "part_id": top, "confidence": s1 / 100, "method": "fuzzy",
                          "source_system": "QUALITY", "source_record_id": r["report_id"]})
        elif s1 >= REVIEW:
            review.append({"kind": "quality", "record": r["report_id"], "candidate": top, "score": s1,
                           "reason": "ambiguous" if s1 >= ACCEPT else "below_accept"})
        # else: no plausible match -> neither linked nor queued (counted as a miss in evaluation)
    return links, review


# ---------------------------------------------------------------- run + write
def resolve_all(data: dict) -> dict:
    sup, rev_s = resolve_suppliers(data["erp"]["suppliers"])
    links, rev_q = resolve_quality(data["quality"]["reports"], data["plm"]["parts"])
    return {"suppliers": sup, "quality_links": links, "review_queue": rev_s + rev_q}


def write_review_queue(review: list[dict], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "record", "candidate", "score", "reason"])
        w.writeheader()
        w.writerows(review)
