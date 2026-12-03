"""Compare archived publisher pointers without adjudicating scientific independence."""
import re

from .study_identifiers import evidence_identity

POINTER_NOTE = (
    "Publisher pointers match; exposure and instrument may differ. "
    "Check the archive records before treating these citations as independent confirmation."
)


def compare_observation_pointers(citations):
    observations = {}
    for citation in citations:
        for pointer in citation.get("data_locations", []):
            programme = pointer.get("programme") or ""
            observation = pointer.get("observation") or ""
            checksum = pointer.get("archived_article_sha256") or ""
            if (pointer.get("archive") != "MAST" or
                    not re.fullmatch(r"[0-9]{1,6}", programme) or
                    not re.fullmatch(r"[0-9]{1,6}", observation) or
                    not re.fullmatch(r"[a-f0-9]{64}", checksum)):
                continue
            key = (int(programme), int(observation))
            row = (evidence_identity(citation), checksum)
            observations.setdefault(key, {}).setdefault(row, citation["label"])

    shared = []
    for (programme, observation), sources in sorted(observations.items()):
        # Different exports of the same article or two copies of identical
        # archived bytes do not constitute two publishers reporting a pointer.
        participants = [
            label for (study, checksum), label in sources.items()
            if any(study != other and checksum != digest for other, digest in sources)
        ]
        if participants:
            shared.append({"archive": "MAST", "programme": str(programme),
                           "observation": str(observation), "citations": participants,
                           "note": POINTER_NOTE})
    return shared
