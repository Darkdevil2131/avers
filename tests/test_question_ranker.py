from ares import question_ranker, study_ranker


def test_question_model_has_versioned_replay_identity():
    assert study_ranker.SELECTORS[question_ranker.POLICY] == (
        question_ranker.extract, question_ranker.load_model)
    weights, digest = question_ranker.load_model()
    assert len(weights) == len(question_ranker.FEATURES)
    assert len(bytes.fromhex(digest)) == 32
    assert study_ranker.POLICY != question_ranker.POLICY


def test_question_ranker_returns_a_verbatim_span():
    quote = 'The evaluation used 1500 handwritten samples in the training set.'
    citations = [{'label': 'C1', 'source_id': 'paper', 'url': 'https://example.org/paper',
                  'quote': quote, 'start_offset': 15, 'rerank_score': None}]
    findings = question_ranker.extract(citations, 'How many handwritten samples were used?')
    assert len(findings) == 1
    assert findings[0]['statement'] == quote
    assert findings[0]['start_offset'] == 15
    assert findings[0]['end_offset'] == 15 + len(quote)
    assert findings[0]['method'] == question_ranker.POLICY
