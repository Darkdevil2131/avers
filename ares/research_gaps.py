"""Traceable research guidance, not a second scientific verdict."""


def evidence_next_steps(comparison, critique, collection, reviewed_claim):
    """Derive bounded actions from the immutable evidence and review state."""
    rows = []

    def add(code, observed, action, citations=(), target=None):
        row = {"code": code, "observed": observed, "action": action,
               "citations": list(dict.fromkeys(citations))}
        if target is not None:
            row["target"] = target
        rows.append(row)

    observations = comparison["observations"]
    labels = [row["citation"] for row in observations]
    if not observations:
        fields = ", ".join(field.replace("_", " ") for field in comparison["required_conditions"])
        add("no_candidate", "No qualifying observation was extracted in this run.",
            "Find a primary results table, figure, or dataset that measures the requested outcome"
            + (f" and records {fields}." if fields else ", with its methods and measurement conditions."),
            target="primary observation with methods")
    elif comparison["study_identifiers"] == 1:
        add("single_study", "Only one study identifier contributed a qualifying observation.",
            "Look for a separate study or dataset measuring the same outcome under comparable conditions. "
            "Verify that it does not reuse the same participants, observations, or experiment.",
            labels, "independent primary evidence")
    for pair in critique["potential_disagreements"][:3]:
        add("potential_disagreement", "The critic flagged a potential disagreement, not a verified contradiction.",
            "Open the cited methods and results; compare the outcome definition, population or material, "
            "conditions, units, and uncertainty before judging opposition.",
            [pair["left"], pair["right"]], "methods and uncertainty for both observations")
    if collection["errors"]:
        add("source_collection_failed", "At least one source search or retrieval step failed. "
            "This does not establish that relevant evidence is absent.",
            "Check the source log, retry the failed step, or attach the permitted primary material.",
            target="source not retrieved")
    if collection["bounded"]:
        add("collection_budget_reached", "Source collection reached a run limit; other sources may remain unchecked.",
            "Review coverage and narrow the question or attach a permitted primary source.",
            target="primary source outside this run's collection limits")
    if not reviewed_claim or reviewed_claim.get("assessment") == "inconclusive":
        add("claim_unresolved", "The report does not establish a scientific verdict.",
            "Review comparable supporting and opposing evidence before deciding whether to continue or revise.",
            labels, "evidence evaluated by a domain reviewer")
    return rows
