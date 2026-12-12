import json
from typing import Literal
from pydantic import BaseModel, Field
from .study_identifiers import study_identifier
from .study_dependencies import audit_study_dependencies
from .source_trace import load_trace, review_exclusion
from .draft_review import DRAFT_INPUT_EXISTS, DRAFT_RATIONALE, draft_provenance, matches_draft
class Fingerprint(BaseModel):
    subject: str = Field(default="", max_length=300)
    variable: str = Field(default="", max_length=300)
    units: str = Field(default="", max_length=100)
    population_or_material: str = Field(default="", max_length=500)
    conditions: str = Field(default="", max_length=1000)
    study_design: str = Field(default="", max_length=300)
    outcome: str = Field(default="", max_length=500)
    measurement: str = Field(default="", max_length=300)
    timeframe: str = Field(default="", max_length=300)
class ClaimInput(BaseModel):
    statement: str = Field(min_length=8, max_length=2000)
    fingerprint: Fingerprint
class EvidenceInput(BaseModel):
    source_id: str
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    stance: Literal["supports", "contradicts", "neutral"]
    fingerprint: Fingerprint
    rationale: str = Field(min_length=8, max_length=2000)
class HypothesisInput(BaseModel):
    statement: str = Field(min_length=8, max_length=2000)
    mechanism: str = Field(min_length=8, max_length=3000)
    falsification: str = Field(min_length=8, max_length=3000)
    predecessor: str | None = None
def compare_context(left, right):
    mismatches, missing = [], []
    for field in Fingerprint.model_fields:
        first, second = left.get(field, "").strip(), right.get(field, "").strip()
        # Unit symbols are case-sensitive: MPa and mPa differ by nine orders of magnitude.
        if field != "units":
            first, second = first.casefold(), second.casefold()
        if not first or not second:
            missing.append(field)
        elif first != second:
            mismatches.append(field)
    if mismatches:
        return {"state": "context-mismatched", "fields": mismatches}
    if missing:
        return {"state": "unverified", "fields": missing}
    return {"state": "compatible", "fields": []}


def reviewed_finding_contexts(db, project_id, findings):
    """Load bounded reviewer records for the exact, currently active finding spans."""
    contexts = {}
    for finding in findings:
        rows = db.execute("""
            SELECT e.id, e.claim_id, e.fingerprint
            FROM evidence_links e
            JOIN claims c ON c.id=e.claim_id
            JOIN sources s ON s.id=e.source_id AND s.project_id=c.project_id
            WHERE c.project_id=? AND e.source_id=? AND e.start_offset=? AND e.end_offset=?
              AND e.quote=?
              AND coalesce((SELECT status FROM source_reviews WHERE source_id=s.id
                            ORDER BY id DESC LIMIT 1), 'active')='active'
            ORDER BY e.id LIMIT 65
        """, (project_id, finding['source_id'], finding['start_offset'],
              finding['end_offset'], finding['statement'])).fetchall()
        key = finding['source_id'], finding['start_offset'], finding['end_offset']
        contexts[key] = None if len(rows) > 64 else [
            {'id': row['id'], 'claim_id': row['claim_id'], 'fingerprint': json.loads(row['fingerprint'])}
            for row in rows
        ]
    return contexts


def compare_reviewed_findings(left, right, contexts):
    """Compare human-entered fields only where both records reference a common claim."""
    def records(finding):
        key = finding['source_id'], finding.get('start_offset'), finding.get('end_offset')
        return contexts.get(key, [])

    left_records, right_records = records(left), records(right)
    result = {'state': 'unverified', 'fields': [], 'review_ids': [], 'claim_ids': []}
    if left_records is None or right_records is None:
        return {**result, 'reason': 'Review record limit exceeded for an exact finding span.'}

    right_by_claim = {}
    for record in right_records:
        right_by_claim.setdefault(record['claim_id'], []).append(record)
    comparisons, review_ids, claim_ids = set(), set(), set()
    for first in left_records:
        for second in right_by_claim.get(first['claim_id'], []):
            comparison = compare_context(first['fingerprint'], second['fingerprint'])
            comparisons.add((comparison['state'], tuple(comparison['fields'])))
            review_ids.update((first['id'], second['id']))
            claim_ids.add(first['claim_id'])
    if not comparisons:
        return {**result, 'reason': 'No exact-span reviews link both findings to a shared claim.'}

    result.update(review_ids=sorted(review_ids), claim_ids=sorted(claim_ids))
    if len(comparisons) != 1:
        return {**result, 'state': 'review-conflict', 'reason': 'Reviewer records yield different context comparisons.'}
    state, fields = comparisons.pop()
    return {**result, 'state': state, 'fields': list(fields),
            'reason': 'Comparison of reviewer-entered fields on exact spans linked to the same claim.'}
def assess(db, claim):
    fingerprint = json.loads(claim["fingerprint"])
    rows = db.execute(f"""
        SELECT e.*,coalesce(d.study_id,s.url) AS study_id,s.url,s.digest,s.license_status,
        coalesce(d.origin,'user_supplied') AS origin,
        CASE WHEN e.start_offset >= 0 AND e.end_offset > e.start_offset
                  AND e.end_offset <= length(s.text) AND length(trim(e.quote)) > 0
             THEN substr(s.text, e.start_offset + 1, e.end_offset - e.start_offset)=e.quote
             ELSE FALSE END AS valid_span,
        {DRAFT_INPUT_EXISTS} AS project_draft_input,
        coalesce((SELECT status FROM source_reviews WHERE source_id=e.source_id ORDER BY id DESC LIMIT 1),'active') AS source_status
        FROM evidence_links e JOIN sources s ON s.id=e.source_id AND s.project_id=?
        LEFT JOIN source_details d ON d.source_id=e.source_id WHERE e.claim_id=? ORDER BY e.created_at,e.id
    """, (DRAFT_RATIONALE, claim["project_id"], claim["id"])).fetchall()
    draft = draft_provenance(db, claim["project_id"], claim["id"])
    evidence, eligible, stances, groups, traces = [], [], set(), set(), {}
    for row in rows:
        item = dict(row)
        item["fingerprint"] = json.loads(item["fingerprint"])
        item["context"] = compare_context(fingerprint, item["fingerprint"])
        trace = load_trace(db, item["source_id"], item["origin"], item["license_status"], traces)
        item["source_trace"] = trace
        valid_span = item.pop("valid_span")
        another_draft = bool(item.pop("project_draft_input")) and draft is not None
        if (valid_span and not review_exclusion(trace)
                and item["source_status"] == "active" and item["context"]["state"] == "compatible"
                and not another_draft and not matches_draft(draft, item)):
            stances.add(item["stance"])
            groups.add(study_identifier(item["study_id"]))
            if item["stance"] != "neutral":
                eligible.append(item)
        evidence.append(item)
    status = "inconclusive"
    if {"supports", "contradicts"} <= stances:
        status = "mixed"
    elif "contradicts" in stances:
        status = "contradicted"
    elif "supports" in stances:
        status = "supported"
    elif evidence and all(item["source_status"] == "retracted" for item in evidence):
        status = "retracted-source"
    elif any(item["context"]["state"] == "context-mismatched" for item in evidence):
        status = "context-mismatched"
    elif evidence:
        status = "unverified"
    return {**dict(claim), "fingerprint": fingerprint, "assessment": status,
            "basis": "reviewer-entered evidence relationships", "calibrated": False,
            "confidence": None, "study_groups": len(groups), "independence_verified": False,
            "evidence": evidence, "study_dependency_audit": audit_study_dependencies(eligible)}


REVIEWED_LINK_LIMIT = 100


def run_claim(db, project_id, run_id):
    return db.execute("""
        SELECT c.* FROM run_claims rc JOIN claims c
          ON c.id=rc.claim_id AND c.project_id=rc.project_id
        WHERE rc.run_id=? AND rc.project_id=?
    """, (run_id, project_id)).fetchone()


def snapshot_reviewed_claim(db, project_id, run_id):
    """Summarize recorded reviewer stances for the claim explicitly selected for a run."""
    claim = run_claim(db, project_id, run_id)
    if claim is None:
        return None

    rows = db.execute(f"""
        SELECT e.id, e.source_id, e.start_offset, e.end_offset, substr(e.quote,1,2000) AS quote, e.stance,
               {DRAFT_INPUT_EXISTS} AS project_draft_input,
               e.fingerprint, e.rationale, s.url, s.digest, s.license_status,
               CASE WHEN e.start_offset >= 0 AND e.end_offset > e.start_offset
                    AND e.end_offset <= length(s.text) AND length(trim(e.quote)) > 0
                    THEN substr(s.text, e.start_offset + 1, e.end_offset - e.start_offset)=e.quote
                    ELSE FALSE END AS valid_span,
               coalesce(d.title,s.url) AS title, coalesce(d.study_id,s.url) AS study_id,
               coalesce(d.origin,'user_supplied') AS origin,
               coalesce((SELECT sr.status FROM source_reviews sr WHERE sr.source_id=s.id
                         ORDER BY sr.id DESC LIMIT 1),'active') AS source_status,
               coalesce((SELECT max(sr.id) FROM source_reviews sr WHERE sr.source_id=s.id),0) AS review_version,
               count(*) OVER () AS link_count
        FROM evidence_links e
        JOIN sources s ON s.id=e.source_id AND s.project_id=?
        LEFT JOIN source_details d ON d.source_id=s.id
        WHERE e.claim_id=?
        ORDER BY e.created_at,e.id LIMIT ?
    """, (DRAFT_RATIONALE, project_id, claim['id'], REVIEWED_LINK_LIMIT)).fetchall()
    count = rows[0]['link_count'] if rows else 0
    draft = draft_provenance(db, project_id, claim['id'])
    fingerprint = json.loads(claim['fingerprint'])
    evidence, stances, groups, traces = [], set(), {}, {}
    for row in rows:
        item = dict(row)
        item.pop('link_count')
        context = compare_context(fingerprint, json.loads(item.pop('fingerprint')))
        item['context'] = context
        reasons = []
        if item['source_status'] != 'active':
            reasons.append('source-' + item['source_status'])
        trace = load_trace(db, item['source_id'], item['origin'], item['license_status'], traces)
        item['source_trace'] = trace
        if excluded := review_exclusion(trace):
            reasons.append(excluded)
        if not item.pop('valid_span'):
            reasons.append('source-span-invalid')
            item['quote'] = ''
        item['quote_truncated'] = bool(item['quote']) and item['end_offset'] - item['start_offset'] > 2000
        if context['state'] != 'compatible':
            reasons.append(context['state'])
        if item['stance'] == 'neutral':
            reasons.append('neutral-stance')
        another_draft = bool(item.pop('project_draft_input')) and draft is not None
        if another_draft or matches_draft(draft, item):
            reasons.append('draft-not-independent')
        item['exclusions'] = reasons
        if not reasons:
            stances.add(item['stance'])
            groups.setdefault(study_identifier(item['study_id']), set()).add(item['stance'])
        evidence.append(item)

    if count > REVIEWED_LINK_LIMIT:
        status = 'inconclusive'
        reason = 'The evidence review limit was exceeded. This report contains only the first 100 links.'
    elif stances == {'supports', 'contradicts'}:
        status, reason = 'mixed', 'Eligible reviewed links support and oppose the selected claim.'
    elif stances == {'supports'}:
        status, reason = 'supported', 'Eligible reviewed links support the selected claim.'
    elif stances == {'contradicts'}:
        status, reason = 'contradicted', 'Eligible reviewed links oppose the selected claim.'
    else:
        status, reason = 'inconclusive', 'No eligible reviewed links support or oppose the selected claim.'
    return {
        'claim_id': claim['id'], 'statement': claim['statement'], 'fingerprint': fingerprint,
        'assessment': status, 'reason': reason, 'basis': 'Reviewer-entered evidence relationships',
        'calibrated': False, 'independence_verified': False, 'link_count': count,
        'study_groups': [{'identifier': key, 'stances': sorted(values)} for key, values in sorted(groups.items())],
        'study_dependency_audit': audit_study_dependencies(
            (item for item in evidence if not item['exclusions']),
            truncated=count > REVIEWED_LINK_LIMIT,
        ),
        'evidence': evidence,
    }
