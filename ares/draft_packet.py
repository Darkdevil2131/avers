"""Summarize a set of claim reviews without creating a scientific verdict."""
from collections import Counter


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
        shown_data_pointers = set()
        for citation in report["citations"]:
            lines += [f"[{citation['label']}] {citation['title']} · {citation['url']}",
                      f"Extracted characters {citation['start_offset']}–{citation['end_offset']}; "
                      f"source text SHA-256 {citation['digest']}."]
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
        lines += [""]
    return "\n".join(lines) + "\n"
