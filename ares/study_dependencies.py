"""Conservative, replayable links between eligible reviewer evidence records.

Shared identifiers are candidates for dependence, not proof of shared cohorts.
A different identifier, or absent metadata, never establishes independence.
"""

from collections import defaultdict
import re
from typing import Literal

from pydantic import BaseModel

from .study_identifiers import DOI, study_identifier

DEPENDENCY_AUDIT_VERSION = "exact-reviewed-dependency-v2"
DEPENDENCY_LINK_LIMIT = 100
KeyKind = Literal["publication_doi", "pmc_article", "registered_trial", "source_sha256", "archive_sha256"]


class DependencyLink(BaseModel):
    kind: KeyKind
    identifier: str
    evidence_ids: list[str]


class DependencyComponent(BaseModel):
    evidence_ids: list[str]
    source_ids: list[str]
    links: list[DependencyLink]


class StudyDependencyAudit(BaseModel):
    schema_version: Literal["exact-reviewed-dependency-v2"] = DEPENDENCY_AUDIT_VERSION
    confidence: None = None
    independence_verified: Literal[False] = False
    eligible_evidence_count: int
    candidates: list[DependencyComponent]
    unlinked_evidence_ids: list[str]
    truncated: bool
    scope: str = "Exact source identity links only; cohort or dataset overlap and study independence require review."


def _keys(item):
    # Use recognized, whole source identifiers only. Arbitrary URLs, titles,
    # and identifiers merely mentioned in quotes do not establish identity.
    canonical = study_identifier(item.get("study_id") or item.get("url") or "")
    if re.fullmatch(r"nct[0-9]{8}", canonical, re.I):
        yield "registered_trial", canonical.upper()
    elif re.fullmatch(r"pmc[0-9]{1,12}", canonical, re.I):
        yield "pmc_article", canonical.upper()
    elif DOI.fullmatch(canonical):
        yield "publication_doi", canonical.casefold()
    digest = item.get("digest") or ""
    if re.fullmatch(r"[a-f0-9]{64}", digest):
        yield "source_sha256", digest
    trace = item.get("source_trace", {})
    if trace.get("original_verified") is True and trace.get("status") in {"open_archive", "project_original"}:
        archive = trace.get("archive_sha256")
        if isinstance(archive, str) and re.fullmatch(r"[a-f0-9]{64}", archive):
            yield "archive_sha256", archive
            pmcid = trace.get("archive_pmcid")
            if (trace["status"] == "open_archive" and isinstance(pmcid, str)
                    and re.fullmatch(r"PMC[0-9]{1,12}", pmcid)):
                yield "pmc_article", pmcid


def audit_study_dependencies(records, *, truncated=False):
    """Group only supplied eligible links; callers enforce scope and rights."""
    by_id = {}
    for item in records:
        by_id[item["id"]] = item
        if len(by_id) > DEPENDENCY_LINK_LIMIT:
            # Never present an incomplete component as if it were complete.
            return StudyDependencyAudit(
                eligible_evidence_count=DEPENDENCY_LINK_LIMIT + 1,
                candidates=[], unlinked_evidence_ids=[], truncated=True,
            ).model_dump()
    if truncated:
        return StudyDependencyAudit(
            eligible_evidence_count=len(by_id),
            candidates=[], unlinked_evidence_ids=[], truncated=True,
        ).model_dump()
    memberships = defaultdict(set)
    for identifier, record in by_id.items():
        for key in _keys(record):
            memberships[key].add(identifier)

    roots = {key: key for key in by_id}

    def root(key):
        while roots[key] != key:
            key = roots[key]
        return key

    links = []
    for (kind, identifier), members in sorted(memberships.items()):
        if len(members) < 2:
            continue
        ordered = sorted(members)
        for key in ordered[1:]:
            one, other = sorted([root(ordered[0]), root(key)])
            roots[other] = one
        links.append(DependencyLink(kind=kind, identifier=identifier, evidence_ids=ordered))

    components = defaultdict(list)
    for key in sorted(roots):
        components[root(key)].append(key)
    component_links = defaultdict(list)
    for link in links:
        component_links[root(link.evidence_ids[0])].append(link)
    candidates, unlinked = [], []
    for key, ids in sorted(components.items()):
        if len(ids) == 1:
            unlinked.extend(ids)
        else:
            candidates.append(DependencyComponent(
                evidence_ids=ids, source_ids=sorted({by_id[i]["source_id"] for i in ids}),
                links=component_links[key],
            ))
    return StudyDependencyAudit(
        eligible_evidence_count=len(by_id), candidates=candidates,
        unlinked_evidence_ids=unlinked, truncated=False,
    ).model_dump()
