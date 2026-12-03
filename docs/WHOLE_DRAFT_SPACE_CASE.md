# Whole-draft Space walkthrough

Use **Source library → Add source → Upload a PDF**. The review offers exact extracted passages and marks sentences with observation wording as suggested claims. Check each page, including unflagged excerpts. Edit the claim or record context separately from the original quote. Skip applies to the current review screen. Select up to eight claims per batch, with public literature discovery off until you opt in. The combined review shows the statuses saved by the workers.

The worker checks the normalized subject in the source title and each retrieved passage when the researcher supplies a subject. It records literal matches and unconfirmed fields for measurement, study design and conditions. These checks do not establish compatible observations or directions of effect. The Critic still groups repeated study identifiers and abstains from scientific verdicts. For a draft with candidate evidence it seeks opposition or replication within the existing two-search, four-document budget. One skipped first-round root can carry into that budget, leaving the other remaining slot for follow-up. Exact draft digests and known same-study copies are excluded. The reviewer records a stance on an exact span in **Evidence review** and reruns the linked claim to refresh the assessment.

Choose a licensed replacement and supply a specific researcher follow-up for any unchanged inconclusive claim in the export. The revised PDF preserves the original before wording in its change record even if the research wording was edited. The archive retains the uploaded bytes. Blank pages are identified, and figures and tables require inspection in the original.

## Case and measurements

The CC0 walkthrough note poses two review questions about actual observations of WASP-107b and includes a third annotated factual statement. The author recorded the three target statements and their page numbers outside the suggestions before running ARES. This is a separate annotation of a purpose-written note, without independent expert review. The detection target is the published NIRSpec methane observation. The expected study is Sing et al., DOI 10.1038/s41586-024-07395-z, and the expected text is its abstract’s NIRSpec spectrum sentence identifying CH₄ or its immediately following 4.2σ detection result. The provider supplies CC BY license metadata. [Primary study and source data](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208151/).

The variability target needs repeat JWST NIRSpec visits, consistent reduction, and comparison of methane band depths with instrumental and stellar uncertainties. The run abstains unless reviewed evidence establishes a directional result. Failure to find a repeat-transit comparison does not disprove variability.

The Chromium script uploads the note, edits and skips suggestions, queues claims with opt-in public search, inspects the completed packet, approves a licensed replacement, downloads a revised PDF, and verifies the original bytes. It records the reviewer stance using the existing evidence API and reopens the saved assessment in the browser. The project starts with no sources. The expected DOI and passages are used only for checking results, with no identifier sent in a search or upload. The script saves result JSON even when the expected replacement is missing. Provider timeouts and ranking may change the result.

Early attempt: 2 of 3 annotated claims were suggested. The warm-Neptune statement was unflagged and remained accessible as an excerpt. A flagged observing-plan sentence was skipped. Three pages included one blank page and two queued claims. The expected source was discovered at rank three in the first literature response and was not fetched in that attempt. Detection had zero correct first and any replacement matches. Both claims abstained and there were zero false contradictions. The carry-forward change addresses that precise miss within the existing fetch cap. The completed rerun retained the 2/3 suggestion count, with 3 suggestions, 1 skipped suggestion, 1 unflagged annotated claim, and 2 completed reviews. It excluded six retrieved passages without the explicit target subject on the detection run. For the one preset evidence target, the first citation and any citation matched (1/1 and 1/1). The first proposed replacement was a methods sentence (0/1 first, 1/1 any). There were 2/2 abstentions before human review and zero false contradictions. The final assessment was supported for detection after explicit review and inconclusive for variability. Chromium downloaded the approved PDF with the repeat-observation follow-up, and the script verified byte-identical original upload and downloaded the licensed source archive. This single case supplies no macro-F1 estimate and says nothing about the release thresholds across domains.

## Run on a disposable stack

Use Python 3.12, a built frontend, Chromium, Poppler, Tesseract and DejaVu Sans. Run from the repo root. The worker uses local indexed retrieval and no model API or paid service. This walkthrough does not exercise model inference.

```sh
python -m pip install -r requirements.lock playwright==1.57.0
(cd web && npm ci && npm run build)
export ARES_DATABASE=/tmp/ares-whole-draft.sqlite
export ARES_CREDENTIALS='{"fixture":"ffffffffffffffffffffffffffffffffffffffff"}'
export PYTHONPATH=.
```

Start the API and worker separately using those same exports.

```sh
ARES_QUEUE_MODE=db python -m uvicorn ares.api:app_factory --factory --host 127.0.0.1 --port 3001
```

```sh
ARES_ORCHESTRATION=langgraph ARES_LEXICAL_ONLY=1 python -m ares.cli worker
```

```sh
python scripts/whole_draft_space_case.py --chromium /usr/bin/chromium --output /tmp/ares-whole-draft-case
python -m pytest -q
(cd web && npm test)
```

No database migration is required for these changes. Roll back by running the previous build. The original PDF and ordinary saved claim and evidence records remain readable. Older clients can omit the edited wording and export follow-up fields.

The original ARES–Noesis design and December Development Report were unavailable. This work uses the requirement descriptions in the request and the repo’s [release checklist](REMAINING_ACCEPTANCE.md). Domain-qualified appraisal, independently annotated evaluation and a sustained deployment on the intended ₹0 host remain unverified.
