# Deterministic scientific tools v2

The existing authenticated `GET /capabilities` lists the input and result JSON
schemas, availability, method references and prerequisites. A project owner or
editor can explicitly invoke a tool at `POST /projects/{project_id}/tools/{name}`
with `{"parameters": {...}}`. Neither publication text nor the reasoner can
trigger this route. Existing v1 tool names, responses and versions are unchanged.
Do not feed a computation into a scientific verdict without independent evidence,
verified assumptions and a reviewer.

## Independent proportions

`compare_independent_proportions` accepts integer event and trial counts from two
groups, a caller-supplied study reference and boolean attestations to independent
groups, independent observations and matched outcome definitions/follow-up. It
returns A minus B and a two-sided 95% Newcombe method-10 interval assembled
from Wilson bounds. It refuses missing or false prerequisites, paired or
clustered designs (when disclosed), and inconsistent counts. This is an
unadjusted association and makes no causal or clinical recommendation.

In the bundled regression check the public R `datasets::UCBAdmissions` counts
for Department A use A = 89/108 and B = 512/825. [R dataset
documentation](https://search.r-project.org/R/refmans/datasets/html/UCBAdmissions.html)
identifies the [primary publication](https://doi.org/10.1126/science.187.4175.398).
The independent arithmetic reference is:

```python
# Isolated verification only (statsmodels 0.14.6 is not an ARES dependency).
from statsmodels.stats.proportion import confint_proportions_2indep
confint_proportions_2indep(89, 108, 512, 825, method="newcomb")
# (0.11473991714662593, 0.2725027804206446)
```

This is parity for one known calculation, conditional on the stated
prerequisites. It does not validate independence of historical applications
or draw any conclusion about admissions bias.

## Proposed backdoor adjustment

`check_backdoor_adjustment` takes a caller-supplied directed acyclic graph,
observed nodes, one exposure and one outcome, an explicit `backdoor` strategy,
one proposed adjustment set, and explicit temporal ordering, defensible graph,
positivity and consistency attestations. It checks the [Pearl back-door
criterion](https://doi.org/10.1093/biomet/82.4.669): no exposure descendants in
the adjustment set, and d-separation after removing outgoing exposure arrows.
Undeclared or duplicate nodes/edges and cycles are rejected. Unknown, false or
insufficient conditions do not establish identification. Even a passing
check is only conditional on the assumed graph and never returns a causal
estimate, infers a graph, chooses an adjustment set, or verifies study design.
The graph tests are logic fixtures, not scientific acceptance cases.

## Provenance and remaining work

The API response and existing project audit retain version, method reference,
formula identifier, normalized input SHA-256, caller-attested assumptions and
validated result. The normalized JSON is hashed using sorted keys, compact
separators and ASCII escapes. The raw inputs and study reference are not logged
by v2. The hash can verify inputs provided later; it is not a claim that ARES
verified the source's identity or licensed a copy. The tool does not auto-promote
itself into memory or reports. Broader statistical tooling (paired outcomes,
study linkage, heterogeneity and meta-analysis), general causal analysis and
held-out evaluation remain separate work.
