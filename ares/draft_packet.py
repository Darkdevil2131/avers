"""Summarize a set of claim reviews without creating a scientific verdict."""
from collections import Counter
from urllib.parse import urlsplit

from .report_export import curing_table_lines
from .quantity_review import POLICY as QUANTITY_POLICY

REVIEW_LOCATORS_PER_DIRECTION = 3
REVIEW_DIRECTIONS = {"supports": "Supporting evidence", "contradicts": "Opposing evidence"}
REVIEW_SCOPE = ("Reviewer-entered relationships in this saved run. "
                "They do not establish independent confirmation.")


def _locator_url(value):
    if not isinstance(value, str) or len(value) > 2000 or any(
            character.isspace() or ord(character) < 32 or character == "\\"
            for character in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None and parsed.password is None:
            return value
    except ValueError:
        pass
    return None


def reviewed_evidence_locators(report):
    """Display a bounded, quote-free projection of a current reviewer snapshot."""
    reviewed = report.get("reviewed_claim")
    if not reviewed or report.get("outdated_sources") or report.get("review_links_changed"):
        return None
    groups = {stance: {"count": 0, "items": []} for stance in REVIEW_DIRECTIONS}
    for link in reviewed.get("evidence", []):
        group = groups.get(link.get("stance"))
        if group is None or link.get("exclusions") != []:
            continue
        group["count"] += 1
        if len(group["items"]) >= REVIEW_LOCATORS_PER_DIRECTION:
            continue
        group["items"].append({
            "title": " ".join(link["title"].split())[:300] or "Untitled source",
            "url": _locator_url(link.get("url")),
            **{key: link[key] for key in ("start_offset", "end_offset", "digest")},
        })
    return {"scope": REVIEW_SCOPE, "groups": groups,
            "snapshot_truncated": reviewed.get("link_count", 0) > len(reviewed.get("evidence", []))}


def saved_domain_checks(report):
    """Project the current, paired specialist and provenance stage records."""
    specialist = report.get("domain_specialist")
    critic = report.get("domain_provenance_critic")
    if not specialist or not critic or report.get("outdated_sources") or report.get("review_links_changed"):
        return {}
    locations = ("citation", "start_offset", "end_offset")
    candidates = specialist["candidates"][:8]
    challenges = critic["candidates"][:8]
    if ([tuple(row[key] for key in locations) for row in candidates]
            != [tuple(row[key] for key in locations) for row in challenges]):
        return {}
    return {
        "domain_specialist": {
            **{key: specialist[key] for key in ("policy", "domain", "scope")},
            "candidates": [{key: row[key] for key in (*locations, "checks")} for row in candidates],
        },
        "domain_provenance_critic": {
            **{key: critic[key] for key in ("policy", "scope")},
            "candidates": [{key: row[key] for key in (*locations, "exact_span", "review_needed")}
                           for row in challenges],
        },
    }


def packet_markdown(items, truncated=False, coverage=None):
    counts = Counter(item["status"] for item in items)
    lines = ["# ARES draft evidence review", "",
             "This packet records checks on selected draft excerpts, not proof or a rewrite of the original.",
             f"Claims shown: {len(items)}; completed: {counts['completed']}; queued: {counts['queued']}; "
             f"running: {counts['running']}; failed: {counts['failed']}; cancelled: {counts['cancelled']}; "
             f"not started: {counts['not_started']}.", ""]
    if truncated:
        lines += ["This packet is limited to the latest 40 saved draft claims.", ""]
    if coverage:
        lines += ["## Draft passage coverage", coverage["scope"], ""]
        for page in coverage["pages"]:
            if page["extraction"] is None:
                lines.append(f"- Page {page['page']}: no extracted text; inspect the original.")
            else:
                cap = " (passage limit reached)" if page["offer_capped"] else ""
                lines.append(f"- Page {page['page']}: {page['offered']} offered{cap}; {page['selected']} selected; "
                             f"{page['completed']} completed; {page['current']} without known stale evidence.")
                if page.get("selected_outside_offered"):
                    lines.append(f"  {page['selected_outside_offered']} selected outside offered passages; "
                                 f"{page['completed_outside_offered']} completed.")
        lines.append("")
        for check in coverage.get("layout_review", []):
            reasons = ", ".join(reason.replace("_", " ") for reason in check["reasons"])
            lines.append(f"- Inspect original page {check['page']} ({reasons}).")
        if coverage.get("suggestions"):
            lines += ["## Flagged passages by suggestion mode", coverage["suggestions_scope"], ""]
            for entry in coverage["suggestions"]:
                page = coverage["pages"][entry["page"] - 1]
                if page["extraction"] is None:
                    continue
                for mode in ("standard", "quantitative"):
                    count = entry[mode]
                    cap = " (passage limit reached)" if count["offer_capped"] else ""
                    lines.append(
                        f"- Page {entry['page']} ({mode}): {count['suggested']} flagged{cap}; "
                        f"{count['selected']} selected; {count['completed']} completed; "
                        f"{count['current']} without known stale evidence; "
                        f"{count['not_in_packet']} not in this packet."
                    )
            lines.append("")
    for index, item in enumerate(items, 1):
        location = item["location"]
        lines += [f"## Claim {index}", item["statement"],
                  f"Draft page {location['page'] or 'not recorded'}; extracted characters "
                  f"{location['start_offset']}–{location['end_offset']}.",
                  f"Review status: {item['status'].replace('_', ' ')}."]
        if item["run_id"]:
            lines += ["Research run: " + item["run_id"]]
        report = item.get("report")
        if not report:
            lines += ["No completed evidence report is available for this claim.", ""]
            continue
        lines += [f"Assessment: {report['assessment']}.",
                  "This assessment applies only to the cited research run.", report["summary"]]
        if report["outdated_sources"] or report["review_links_changed"]:
            lines += ["WARNING: evidence or review records changed since this run. Rerun before relying on it."]
        domain_checks = saved_domain_checks(report)
        if domain_checks:
            specialist = domain_checks["domain_specialist"]
            critic = domain_checks["domain_provenance_critic"]
            lines += ["Domain specialist · " + specialist["domain"].replace("_", " "),
                      specialist["scope"], "Provenance Critic", critic["scope"]]
            if not specialist["candidates"]:
                lines.append("No candidate finding was available for these checks.")
            for candidate, challenge in zip(specialist["candidates"], critic["candidates"], strict=True):
                conditions = ", ".join(f"{key.replace('_', ' ')}: {value}"
                                       for key, value in candidate["checks"].items())
                needed = ", ".join(reason.replace("_", " ") for reason in challenge["review_needed"])
                exact = "Exact cited span checked." if challenge["exact_span"] else "Exact cited span not verified."
                lines += [f"- [{candidate['citation']}] Extracted characters "
                          f"{candidate['start_offset']}–{candidate['end_offset']}.",
                          f"  Specialist: {conditions}.",
                          f"  Critic: {exact} Review needed: {needed}."]
        reviewed = report.get("reviewed_evidence")
        if reviewed:
            lines += ["Reviewed evidence relationships", reviewed["scope"]]
            if reviewed["snapshot_truncated"]:
                lines += ["The saved evidence snapshot was capped; counts reflect only its included links."]
            for stance, heading in REVIEW_DIRECTIONS.items():
                group = reviewed["groups"][stance]
                lines += [f"{heading}: {group['count']} reviewed links (showing {len(group['items'])})."]
                for row in group["items"]:
                    locator = f" · {row['url']}" if row["url"] else ""
                    lines += [f"- {row['title']}{locator}",
                              f"  Extracted characters {row['start_offset']}–{row['end_offset']}; "
                              f"source text SHA-256 {row['digest']}."]
        decisions = {item["citation"]: item for item in report.get("space_observation_review", [])}
        shown_data_pointers = set()
        for citation in report["citations"]:
            lines += [f"[{citation['label']}] {citation['title']} · {citation['url']}",
                      f"Extracted characters {citation['start_offset']}–{citation['end_offset']}; "
                      f"source text SHA-256 {citation['digest']}."]
            if trace := citation.get("source_trace"):
                lines.append("Source status: " + trace["status"].replace("_", " ") + ".")
                if trace["status"] in {"abstract_only", "catalogue_record", "original_unverified"}:
                    lines.append("Discovery context only until the original is verified.")
            curing = citation.get("curing_table")
            if curing:
                lines.extend(curing_table_lines(curing))
            decision = decisions.get(citation["label"])
            if decision:
                lines.append("Critic · " + decision["reason"])
                if decision.get("reused_study"):
                    lines.append("Other passages use the same study.")
                if decision.get("observation_independence_note"):
                    lines.append(decision["observation_independence_note"])
            for entry in citation.get("data_locations", []):
                key = (entry.get("archived_article_sha256") or citation["url"], entry["url"],
                       entry.get("programme"), entry.get("observation"), entry.get("section_id"), entry["paragraph"])
                if key in shown_data_pointers:
                    continue
                shown_data_pointers.add(key)
                where = (f"; JWST programme {entry['programme']}" if entry.get("programme") else "")
                where += (f"; observation {entry['observation']}" if entry.get("observation") else "")
                lines += [f"Publisher data pointer: {entry['archive']} · {entry['url']}{where}",
                          f"Data availability paragraph {entry['paragraph']}. Dataset not downloaded; reuse not verified."]
        for shared in report.get("shared_observation_pointers", []):
            refs = " ".join(f"[{label}]" for label in shared["citations"])
            lines += [f"Shared publisher pointer: {refs} · JWST programme {shared['programme']}, "
                      f"observation {shared['observation']}.", shared["note"]]
        for step in report["evidence_next_steps"]:
            refs = " ".join(f"[{label}]" for label in step["citations"])
            lines += [f"- {step['observed']} {refs}", "  Next: " + step["action"]]
            if step.get("code") == QUANTITY_POLICY and step.get("quote"):
                lines.extend("  > " + line for line in step["quote"].splitlines())
                lines.append("  Original SHA-256 " + step["archive_sha256"])
            if step.get("table_cell") and step.get("target"):
                lines.append("  Original table: " + step["target"])
        lines += [""]
    return "\n".join(lines) + "\n"
