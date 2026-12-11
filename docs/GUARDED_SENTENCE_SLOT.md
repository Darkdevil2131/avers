# Promote only a better last finding

The full-list candidate in #116 gained some first matches while losing
top-three coverage on all three test sets. This experiment targets the
remaining failure more narrowly: place an already retrieved, eligible quote
above a weaker third finding while leaving the first two and all citations
untouched. It does not add a second retrieval path or create evidence.

The bounded challenger list is formed from the same original-source spans
already visible to the semantic incumbent. Scope is single-source evidence:
fewer than three incumbent findings or multiple sources means no change. The
learner predicts the gain/loss of a third-slot replacement, not the truth of a
statement. Model inputs describe the two alternatives and the question. It
uses the same local cross-encoder scores as the incumbent and does not add
model calls. Repeated exact text and passages from either protected finding’s
paragraph cannot occupy the third slot.

- Fit only on 64 distinct papers from the official training split, using real
  authenticated queue reports. Labels & exact text matching stay offline.
- Calibrate the cutoff on 40 separate official development papers. A cutoff
  is accepted there only when it adds at least one match and drops none. The
  first average-utility fit abstained; the updated development comparison also
  tries a decisive-outcome fit and two bounded text-ranking rules. Model family
  and cutoff are both chosen on development only. If no option meets the rule,
  the selector returns the incumbent unchanged.
- Lock fit and calibration before scoring the fixed 30 and 80 and a new sealed
  30. The confirmation set excludes the original 110 and seven prior fresh cohorts. Reject
  overlapping paper IDs, question IDs, normalized questions or source hashes.
- Verify same citation coordinates, first two findings and output size case by
  case. Publish added matches, lost matches and how often the third slot moves.
  Recheck original archive replays alongside the QASPER tests.

Green checks mean the experiment ran, not that the ranking is better. A
first-place or top-three match means a selected exact sentence falls inside a
human-annotated paragraph; it is not a scientific verdict. Any held-out loss
blocks serving adoption. This candidate runs only in the reproducible
[benchmark workflow](../.github/workflows/guarded-slot.yml). The serving
configuration, #115 protected evidence, stored reports and launch assumptions
remain unchanged.
