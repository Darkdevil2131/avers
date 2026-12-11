# Coordinated evidence experiment

This is a single review candidate tested through the authenticated API,
database queue, LangGraph worker, and report replay, not three separately
enabled product flags. No production setting is introduced. The serving
selector, verdict boundary, and deployment remain unchanged.

1. Keep the ordinary hybrid retrieval pool intact. When it is sparse and
   tied to one authorized snapshot, cross-rank a bounded union of pre-threshold
   dense and scoped lexical windows. Append up to two exact, nonoverlapping
   spans without crossing the eight-citation limit.
2. Rerank verbatim findings with both a standalone sentence and surrounding
   paragraph. Keep the first two incumbent findings in place. At most one
   alternative can enter the three-finding report, and only if both scoring
   inputs prefer it to the final incumbent and it offers a distinct context.
3. Verify every returned citation and finding against the original text
   offsets. Separately replay original paper archives and check that the
   uploaded draft PDF and downloadable primary-source bytes remain unchanged.

The comparison includes the repository's default sentence selector with
hybrid retrieval, the opt-in semantic incumbent, and the coordinated
candidate. Both existing fixed corpora (30 and 80), a previously unused
paper-disjoint 30, and the official development 40 are evaluated. Cases and
source content come from the published AllenAI QASPER release. Matching
human-annotated paragraphs is not independent scientific validation, discovery,
patient advice, or an assessment of generative reasoning. Archive examples
exercise cited evidence in astronomy, materials engineering and a nonclinical
human step-count observation; testing three cases does not establish domain
accuracy. The test keeps assessments inconclusive; it does not convert a
relevance score into a verdict.

The [integrated evidence workflow](../.github/workflows/integrated-evidence.yml)
publishes case coordinates, hashes, paired gains/losses and runtime separately
from verdicts. Reproduce locally with prepared models and the commands in the
workflow. The fresh manifest was frozen before running that cohort; labels
stay in scoring, not in the authenticated work requests.
