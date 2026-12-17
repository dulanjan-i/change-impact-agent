"""Scoring against ground_truth.json. Entity-resolution metrics; the gold impact questions live in evaluate.py."""
from __future__ import annotations

from itertools import combinations


def supplier_pair_scores(resolved: list[dict], truth_map: dict[str, str]) -> dict:
    """Pairwise precision/recall: a pair of ERP records is 'together' if they share a cluster."""
    ids = sorted(r["erp_supplier_id"] for r in resolved)
    cluster = {r["erp_supplier_id"]: r["cluster_id"] for r in resolved}
    pred = {frozenset(p) for p in combinations(ids, 2) if cluster[p[0]] == cluster[p[1]]}
    true = {frozenset(p) for p in combinations(ids, 2) if truth_map[p[0]] == truth_map[p[1]]}
    tp = len(pred & true)
    return {"pairs_predicted": len(pred), "pairs_true": len(true),
            "precision": tp / len(pred) if pred else 1.0, "recall": tp / len(true) if true else 1.0}


def quality_scores(links: list[dict], review: list[dict], truth_map: dict[str, str]) -> dict:
    """precision = correct / accepted; recall = correct / all reports; plus review-queue size."""
    correct = sum(1 for l in links if truth_map[l["report_id"]] == l["part_id"])
    queued = [r for r in review if r["kind"] == "quality"]
    queued_correct = sum(1 for r in queued if truth_map[r["record"]] == r["candidate"])
    return {"reports": len(truth_map), "accepted": len(links), "correct": correct,
            "precision": correct / len(links) if links else 1.0, "recall": correct / len(truth_map),
            "review_queue": len(queued), "review_queue_candidate_correct": queued_correct,
            "unmatched": len(truth_map) - len(links) - len(queued)}
