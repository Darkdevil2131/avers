"""Public development replay of two archive forms and one excerpt of one paper."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app
from ares.documents import parse_bioc, parse_pmc_record
from ares.replay import replay_markdown
from ares.text_spans import sentence_spans

PMCID = "PMC6329418"
DOI = "10.2196/10418"
CL = "The iPhone recorded fewer mean daily steps than the pedometer in this adult study."
SCOPE = {
    "subject": "Personal iPhone versus Kenz Lifecorder pedometer",
    "variable": "Device used for counting", "population_or_material": "54 adult volunteers",
    "units": "steps per day", "conditions": "Free-living conditions",
    "study_design": "Cross-sectional validation", "outcome": "mean daily steps",
    "measurement": "Matched personal device counts", "timeframe": "7 consecutive days",
}
HASHES = (
    "741d3bf6df261f950f4d3ea226bddd27205dca109f2b58e5cfd0d0387370adab",
    "224466256d9fb270c5c57d388aad307c044ee5a98e858bdc84633bc7406b198c",
)


def exact_results(text):
    matches = [(a,b) for a,b in sentence_spans(text)
               if all(check in text[a:b] for check in ("9253 (SD 3787)", "10,530 (SD 3490)", "pedometer"))]
    (a,b), = matches
    return a,b


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oai_xml", type=Path)
    parser.add_argument("bioc_json", type=Path)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    originals = [args.oai_xml.read_bytes(), args.bioc_json.read_bytes()]
    assert tuple(sha256(raw).hexdigest() for raw in originals) == HASHES
    docs = [fn(raw, PMCID) for fn, raw in zip((parse_pmc_record, parse_bioc), originals, strict=True)]
    assert all(doc["study_id"] == DOI for doc in docs)
    assert docs[0]["text"] != docs[1]["text"]
    with TemporaryDirectory() as temp:
        app = create_app(Path(temp)/"local.sqlite", {"reviewer":"a"*40,"outsider":"b"*40}, auto_process=False)
        h, outsider = {"Authorization":"Bearer "+"a"*40}, {"Authorization":"Bearer "+"b"*40}
        with TestClient(app, headers=h) as api:
            p = api.post("/projects", json={"name":"Public publisher identity replay"}).raise_for_status().json()["id"]
            root = "/projects/"+p
            with app.state.storage.connect() as db:
                sources = [app.state.storage.add_source(db,p,doc,"reviewer") for doc in docs]
            a,b = exact_results(docs[1]["text"])
            copy = docs[1]["text"][a:b]
            source = api.post(root+"/sources",json={
                "url":f"https://pmc.ncbi.nlm.nih.gov/articles/{PMCID}/",
                "title":"Reviewer excerpt from the same study",
                "text": copy, "license_status":"CC BY 4.0", "study_id":PMCID,
            }).raise_for_status().json()
            cid = api.post(root+"/claims",json={"statement":CL,"fingerprint":SCOPE}).raise_for_status().json()["id"]
            evidence_url = root + f"/claims/{cid}/evidence"
            scopes = [exact_results(doc["text"]) for doc in docs] + [(0,len(copy))]
            for item,(start,end) in zip([*sources, source], scopes, strict=True):
                assert api.post(evidence_url,json={"source_id":item["id"],"start_offset":start,
                    "end_offset":end,"stance":"supports","fingerprint":SCOPE,
                    "rationale":"Exact body comparison in the archived study; two forms do not add independent evidence."
                }).status_code == 201
            submitted = api.get(root+"/claims").raise_for_status().json()[0]
            audit = submitted["study_dependency_audit"]
            assert audit["eligible_evidence_count"]==3 and not audit["independence_verified"]
            group, = audit["candidates"]
            assert len(group["evidence_ids"]) == (2 if args.baseline else 3)
            assert len(audit["unlinked_evidence_ids"]) == (1 if args.baseline else 0)
            if not args.baseline:
                assert any(link["kind"]=="pmc_article" and link["identifier"]==PMCID for link in group["links"])
            assert submitted["assessment"]=="supported"
            run = api.post(root+"/runs",json={"question":CL,"claim_id":cid,"external":False,"mode":"evidence_only"}).raise_for_status().json()
            assert run["status"]=="queued" and app.state.engine.run_once()
            run_url=root+"/runs/"+run["id"]
            report=api.get(run_url+"/report").raise_for_status().json()
            assert report["reviewed_claim"]["study_dependency_audit"]==audit and report["assessment"]=="supported"
            assert report.get("claim_screen") is None and api.get(run_url+"/report",headers=outsider).status_code==404
            bundle=api.get(run_url+"/replay.json").raise_for_status().json()
            markdown=replay_markdown(bundle)
            assert markdown==api.get(run_url+"/report.md").raise_for_status().text
            if not args.baseline:
                changed=deepcopy(bundle)
                changed["report"]["reviewed_claim"]["study_dependency_audit"]["candidates"][0]["links"].clear()
                try:
                    replay_markdown(changed)
                except ValueError as e:
                    assert "study-dependency audit" in str(e)
                else:
                    raise AssertionError("Tampered dependency record was accepted")
            print(json.dumps({
                "article": DOI, "pmcid":PMCID,"original_sha256":list(HASHES),
                "archived_representations":2,"reviewer_linked_excerpts":3,
                "linked_excerpts":len(group["evidence_ids"]),
                "unlinked_excerpts":len(audit["unlinked_evidence_ids"]),
                "basis":"One paper. Reviewer-entered scope, not independent replication.",
                "assessment":report["assessment"],"independence_verified":False,"markdown_replay":True,
                "outsider_denied":True,
            },indent=2))


if __name__ == "__main__":
    main()
