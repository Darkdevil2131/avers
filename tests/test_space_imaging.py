from ares import space_imaging
from ares.collection import EvidenceCollector


def test_scope_requires_same_explicit_primary_in_question_and_fingerprint():
    context = {"subject": "Eps Ind A", "measurement": "JWST MIRI", "study_design": "coronagraphic imaging"}
    assert space_imaging.target("How was Eps Ind A observed with the MIRI coronagraph?", context) == "Eps Ind A"
    assert space_imaging.discovery_query("Eps Ind A") == '"Eps Ind A" AND (MIRI OR JWST)'
    for question in (
        "What did the MIRI coronagraph observe?",
        "How did the MIRI coronagraph observe Eps Ind Ab?",
        "How did the MIRI coronagraph observe Eps Ind A b?",
        "How did the NIRSpec coronagraph observe Eps Ind A?",
        "What did MIRI measure at Eps Ind A?",
    ):
        assert space_imaging.target(question, context) is None
    assert space_imaging.target("How was Eps Ind A observed with the MIRI coronagraph?",
                                dict(context, subject='Eps Ind A" OR ""')) is None
    # Do not hardwire the only development article into the query templates.
    assert space_imaging.target("How was beta Pic observed with the MIRI coronagraph?", context) is None
    assert space_imaging.target("How was Bet Pic A observed with the MIRI coronagraph?",
                                dict(context, subject="Bet Pic A")) == "Bet Pic A"


def test_methods_span_is_exact_and_skips_model_discussion_and_companion_only_mentions():
    # Software boundary fixture, not astronomical evidence.
    past = "Our model simulates MIRI coronagraph filters for Eps Ind A."
    other = "We observed Eps Ind Ab with the MIRI coronagraph using a narrowband filter."
    packet = "We observed Eps Ind A with the MIRI coronagraph using a narrowband filter."
    text = f"{past}\n{other}\n{packet}\nAn unrelated sentence."
    left, right = space_imaging.methods_span(text, "Eps Ind A")
    assert text[left:right] == packet
    assert space_imaging.methods_span(f"{past}\n{other}", "Eps Ind A") is None


def test_open_original_first_only_for_scoped_root_documents():
    class Provider:
        def fulltext_from_archive(self, pmcid):
            return ("archive", pmcid)

        def fulltext(self, pmcid):
            return ("default", pmcid)

    def collector(**options):
        return EvidenceCollector(Provider(), None, None, lambda: False, True, **options)

    assert collector().download("PMC100", 0) == ("default", "PMC100")
    scoped = collector(prefer_root_archive=True)
    assert scoped.download("PMC100", 0) == ("archive", "PMC100")
    assert scoped.download("PMC200", 1) == ("default", "PMC200")
