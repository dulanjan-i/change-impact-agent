# Known limitations

1. **Mild synthetic noise.** Entity resolution scores 100% precision and recall because the planted
   noise is mild: supplier variants differ only in case, punctuation or legal suffix, and quality reports
   quote the part spec verbatim. The review queue stays empty. Treat this as an upper bound. Real data
   would be harder; the thresholds (accept >= 85, margin >= 5, review >= 70) were fixed before any results were seen.
2. **No impact-level ER errors to measure.** Because ER is perfect here, the impact evaluation measures the
   graph and query logic, not robustness to matching mistakes.
3. **Approved suppliers are invisible.** The answer key lists each part's approved suppliers, but none of the
   five source systems exports an approved-supplier list. The pipeline can only see suppliers that actually
   received purchase orders, and evaluation grades against that. In 13 of 80 parts an approved supplier
   has no orders, so a real deployment would need the approved-vendor list from PLM or ERP as a sixth source.
4. **Customer ids are name slugs.** Field service has customer names but no ids, so a renamed customer
   would appear as a new one.
