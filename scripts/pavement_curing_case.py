"""Compare discovery and provided-archive modes for a real curing study."""
import argparse, json, os
from hashlib import sha256
from ares.api import create_app
from ares.documents import parse_bioc, parse_pmc_record
from ares.replay import verify_findings
from fastapi.testclient import TestClient
from io import BytesIO
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from tempfile import TemporaryDirectory

DOI="10.3390/ma17215352"
PMC="PMC11547718"
QUERY="Waste PET fiber latex modified ultra rapid hardening concrete pavement compressive and flexural strength"
CLAIMS={
    "correct": "Road repair concrete with 3.84 kg/m3 of waste PET fibers had a compressive strength of 42.5 MPa at 28 days.",
    "swap": "Road repair concrete with 3.84 kg/m3 of waste PET fibers had a compressive strength of 7.0 MPa at 28 days.",
    "gap": "Road repair concrete with 3.84 kg/m3 of waste PET fibers had a compressive strength of 42.5 MPa at 90 days.",
}


def is_exact(quote, mode):
    quote = " ".join(quote.lower().split())
    dose = "3.84 kg/m3" in quote or "3.84 kg/m³" in quote
    curve = dose and "42.5 mpa" in quote and "28" in quote and "compressive strength" in quote
    if mode == "correct":
        return curve
    return curve and "7.0 mpa" in quote and "flexural strength" in quote


def check(mode, source):
    with TemporaryDirectory() as folder:
        key, outsider = "a"*40, "b"*40
        app = create_app(Path(folder)/"run.sqlite", {"fixture":key,"outsider":outsider}, auto_process=False)
        with TestClient(app,headers={"Authorization":"Bearer "+key}) as api:
            def get(route): return api.get(route).raise_for_status().json()
            def post(route, **kwargs): return api.post(route, **kwargs).raise_for_status().json()
            root="/projects/"+post("/projects", json={"name":"No-seed road materials transfer"})["id"]
            assert get(root+"/sources") == []
            b=BytesIO()
            pdf=Canvas(b,invariant=True)
            pdf.setFont("Helvetica",9)
            pdf.drawString(25,700,CLAIMS[mode])
            pdf.save()
            original=b.getvalue()
            draft=root+"/sources/"+post(root+"/sources/pdf",content=original,
                headers={"Content-Type":"application/pdf"},
                params={"title":"Road materials review","license_status":"CC0 development note"})["id"]
            assert len(get(root+"/sources"))==1
            preview=get(draft+"/draft-excerpts")
            excerpt=next(r for r in preview["candidates"] if r["quote"] == CLAIMS[mode])
            if source:
                with app.state.storage.connect() as con:
                    app.state.storage.add_source(con, root.rsplit("/",1)[-1], source, "fixture")
            claim=post(draft+"/draft-claims",json={**{k:excerpt[k] for k in ("page","start_offset","end_offset")},
                "source_digest":preview["source_digest"],
                "fingerprint":{"subject":"waste PET fiber","outcome":"compressive strength",
                    "conditions":"3.84 kg/m3 waste PET fibers in latex-modified ultra-rapid hardening cement concrete",
                    "units":"MPa","timeframe":"90 days" if mode=="gap" else "28 days"}})["id"]
            job=post(root+"/runs",json={"claim_id":claim,"external":source is None,"crossref":source is None,
                "mode":"evidence_only","question":QUERY})
            assert job["status"]=="queued" and app.state.engine.run_once()
            path=root+"/runs/"+job["id"]
            report=get(path+"/report")
            assert verify_findings(get(path+"/replay.json"))["match"]
            assert api.get(draft+"/original.pdf").raise_for_status().content==original
            assert api.get(draft+"/original.pdf",headers={"Authorization":"Bearer "+outsider}).status_code==404
            citations={x["label"]:x for x in report["citations"]}
            hits=[mode!="gap" and citations[x["citation"]]["study_id"]==DOI and is_exact(x["statement"],mode) for x in report["findings"]]
            cited=[x["label"] for x in citations.values() if mode!="gap" and x["study_id"]==DOI and is_exact(x["quote"],mode)]
            for query in report["collection"]["queries"]:
                assert not any(g in query["query"] for g in (DOI, PMC, "42.5", "7.0", "3.84", "90 days"))
            for entry in report["source_manifest"]:
                if entry.get("original") and entry.get("study_id")==DOI:
                    payload=api.get(path+"/sources/"+entry["source_id"]+"/original").raise_for_status().content
                    assert sha256(payload).hexdigest()==entry["original"]["sha256"]
            return {"mode":mode,"seeded":bool(source),"assessment":report["assessment"],"target_sources":[x["origin"] for x in get(root+"/sources") if DOI in x["url"] or PMC in x["url"]],"first":bool(hits and hits[0]),"any":any(hits),"exact_citations":cited,"actions":report["evidence_next_steps"],"citations":list(citations.values()),"findings":report["findings"],"collection":report["collection"],"retrieval":report["retrieval"],"replay_match":True,"original_intact":True,"suggested":bool(excerpt.get("suggested_claim"))}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--archive-format", choices=("oai", "bioc"), default="oai")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("modes",nargs="+",choices=list(CLAIMS))
    args=parser.parse_args()
    os.environ["ARES_LEXICAL_ONLY"]="1"
    record=None
    if args.archive:
        parse = parse_bioc if args.archive_format == "bioc" else parse_pmc_record
        record = parse(args.archive.read_bytes(), PMC)
        assert record["study_id"]==DOI and record["document"]["identity_status"]=="matched"
        if args.archive_format == "oai":
            assert record["license_status"] == "https://creativecommons.org/licenses/by/4.0/"
        else:
            assert record["document"]["license"] == "CC BY"
    results=[]
    for mode in args.modes:
        result=check(mode,record)
        results.append(result)
        args.output.write_text(json.dumps(results,indent=2))
        print({k:result[k] for k in ("mode","seeded","assessment","target_sources","first","any","exact_citations")},flush=True)
