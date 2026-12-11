# Exact evidence: a reserved context slot

The experimental `semantic-context-reserve-v2` selector keeps the first two
exact findings from `semantic-evidence-context-v1`. In a single-source
report, it tests a distinct original span from a high-scoring context for
the third review slot. It will not replace a finding when multiple primary
source snapshots are represented. It uses the same prepared CPU model,
input bounds, offsets and report limits. It does not create claims, add an
automatic verdict, or promote an abstract, catalogue entry or unverified
original. It is available only in the isolated evaluation harness; no
new product setting or deployment change is included.

The evaluation now distinguishes:
1. **Retrieval:** the report does not cite at least 30 characters from an
   annotated evidence paragraph.
2. **Capture or eligibility:** an annotated paragraph overlaps a citation
   but yields no eligible exact sentence.
3. **Ranking:** an eligible sentence exists in the candidate pool but is
   not selected in the top three.

The final stage is the only one this selector can improve. These measures
identify QASPER annotation locations, not scientific fact or calibrated
confidence. A user-provided paper in an NLP benchmark is not independent
cross-domain validation or a live discovery test.

## Result: do not promote this variant

| Cohort | Current semantic selector: first / any | Reserved slot: first / any | New matches / lost matches |
| --- | ---: | ---: | ---: |
| Original 30 concurrent submissions | 10 / 20 | 10 / 16 | 0 / 4 |
| Separate 80 papers | 22 / 49 | 22 / 49 | 5 / 5 |
| 30 papers disjoint from both existing cohorts | 7 / 11 | 7 / 10 | 0 / 1 |

“Any” means a qualifying exact span in any of the three findings. Every
case from the existing baseline independently reproduced its previous
first/any result. A separate 38-paper development-only replay favored
context reservation (18→21 any, four recovered and one lost), but that
did not transfer. No eval answers were supplied to the authenticated API,
worker, or ranker. The three focus-domain original-archive regressions
also preserved the expected evidence and inconclusive assessment. Those
regressions do not override the broader test failure.

### What the misses say to fix next

- In the original 30, **9 misses already had an eligible exact span**;
  the other **1** did not retrieve the annotated paragraph.
- In the separate 80, **22** were final-ranking misses; **9** did not
  retrieve the annotated paragraph.
- On the additional 30, **12** were final-ranking misses; **7** did not
  retrieve the annotated paragraph.

In these cohorts, when annotated context was retrieved, an eligible
sentence was available. Fixing ranking alone still could not get to
30/30 or 80/80. Work separately on choosing the right sentence from
available candidates and on retrieving the missing passages. Do not
change the quality bar or increase the number of findings to raise scores.

## Reproduce

These commands require the same prepared local snapshots and pinned
QASPER data as the [existing semantic evaluation](SEMANTIC_EVIDENCE.md).
The isolated evaluator runs the candidate through the authenticated API
and LangGraph worker but does not register it in the real app. Each finding
and citation has its source offsets checked; representatives are also
replayed. The shared 30-user database is not partitioned.

```sh
python -m scripts.evaluate_semantic_evidence target /tmp/ares-reserve-target.json --comparison reserve
python -m scripts.evaluate_semantic_evidence other /tmp/ares-reserve-other.json --comparison reserve --workers 3
python -m scripts.evaluate_semantic_evidence new-papers /tmp/ares-reserve-new.json --comparison reserve --workers 2
```

See the [case-level results](context-reserve-results-2026-12-10.json).
