# WASP catalogue spelling in draft screening

The draft subject gate now recognizes a WASP planet with the same catalogue
number and suffix whether the suffix is attached or separated. A host-star-only
mention, a sibling planet and a different catalogue number do not match.
Non-WASP subjects retain their previous literal matching. The check does not rewrite source text or
citation offsets, change the downstream ranking policy, or assign a verdict by
normalizing this identity check.

## Development replay

The [published JexoPipe study](https://doi.org/10.1093/mnras/stae1230) uses
`WASP-39 b` in the title and abstract. The test draft uses `WASP-39b`.
Use the genuine licensed bibliographic record without copying it into the repo:

```sh
curl -fLsS 'https://api.crossref.org/works/10.1093/mnras/stae1230' -o /tmp/wasp-crossref.json
ARES_LEXICAL_ONLY=1 ARES_ORCHESTRATION=langgraph PYTHONPATH=. \
  python scripts/wasp_target_alias_case.py /tmp/wasp-crossref.json
```

Identical input snapshot SHA-256:
`b4871a570cb3bce0724f0fc1639bd876eeafad9e68ec86e5e67c3e19443b4316`.

| Authenticated SQLite/LangGraph replay | Baseline a947b01 | Fixed |
| --- | ---: | ---: |
| Passages excluded because subject was unconfirmed | 2 | 0 |
| Citations from the expected study | 0 | 2 |
| Assessment | Inconclusive | Inconclusive |

The fixed branch checks each exact citation span and downloads the original
draft byte-for-byte. The study abstract was preloaded and both passages come
from one study. This is not live discovery, independent confirmation, or an
estimate of scientific accuracy.
