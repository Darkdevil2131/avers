import hashlib
import json
import os
import re
from pathlib import Path
import threading

from . import anchored_ranker, compression_results, veneer_measurements
from .study_identifiers import diversify_evidence, evidence_identity
from .draft_review import DRAFT_INPUT_EXISTS, DRAFT_RATIONALE, screen_draft_citation

MODEL='sentence-transformers/all-MiniLM-L6-v2'
RERANKER_MODEL='Xenova/ms-marco-MiniLM-L-6-v2'
MAX_PASSAGES=10000


def artifact_digest(directory):
    """Hash relative paths and bytes of the loaded model snapshot."""
    root = Path(directory)
    digest = hashlib.sha256()
    files = sorted(path for path in root.rglob('*') if path.is_file())
    if not files:
        raise ValueError('Model snapshot contains no files')
    for path in files:
        name = path.relative_to(root).as_posix().encode('utf-8')
        digest.update(len(name).to_bytes(8, 'big'))
        digest.update(name)
        digest.update(path.stat().st_size.to_bytes(8, 'big'))
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
    return digest.hexdigest()

class DenseIndex:
    def __init__(self):
        self.model=None
        self.lock=threading.RLock()
        self.error=None
        self.reranker=None
        self.reranker_artifact_hash=None
        self.artifact_hash=None
    def load(self):
        with self.lock:
            return self._load()
    def _load(self):
        if self.model is not None:return self.model
        from fastembed import TextEmbedding
        self.model=TextEmbedding(model_name=MODEL,cache_dir=os.environ.get('ARES_MODEL_CACHE','state/models'),
                                 threads=2,local_files_only=True)
        sha=hashlib.sha256()
        for file in sorted(Path(self.model.model._model_dir).rglob('*')):
            if file.is_file() and file.suffix in {'.onnx','.json'}:
                sha.update(file.name.encode())
                with file.open('rb') as stream:
                    for block in iter(lambda:stream.read(1024*1024),b''):sha.update(block)
        self.artifact_hash=sha.hexdigest()
        return self.model
    def embed(self,texts):
        import numpy as np
        with self.lock:
            vectors=np.asarray(list(self.load().embed(texts,batch_size=16)),dtype=np.float32)
        if not np.isfinite(vectors).all():raise ValueError('Nonfinite embeddings')
        return vectors

    def _prepare_reranker(self):
        if os.environ.get('ARES_LEXICAL_ONLY') == '1':
            raise RuntimeError('Neural reranking disabled by host configuration')
        if self.reranker is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder
            reranker=TextCrossEncoder(RERANKER_MODEL,cache_dir=os.environ.get('ARES_MODEL_CACHE','state/models'),threads=2,local_files_only=True)
            digest = artifact_digest(reranker.model._model_dir)
            self.reranker = reranker
            self.reranker_artifact_hash = digest
        return self.reranker

    def reranker_identity(self):
        with self.lock:
            self._prepare_reranker()
            return self.reranker_artifact_hash

    def rerank(self,query,texts):
        with self.lock:
            return list(self._prepare_reranker().rerank(query,texts,batch_size=8))

DENSE=DenseIndex()

def matching_feedback(db, project_id, question):
    """Snapshot the latest comparable owner review per source, including later corrections."""
    from .agents import terms
    query = terms(question)
    rows = db.execute("""SELECT f.id,f.run_id,f.source_id,f.relevant,f.created_at,r.question FROM feedback f
        JOIN runs r ON r.id=f.run_id AND r.project_id=f.project_id
        WHERE f.project_id=? ORDER BY f.created_at DESC, f.id DESC LIMIT 100""", (project_id,))
    matched = {}
    for row in rows:
        previous = terms(row['question'])
        if row['source_id'] not in matched and len(query & previous) / max(1, len(query | previous)) >= .4:
            matched[row['source_id']] = {
                'review_id': row['id'], 'source_id': row['source_id'], 'run_id': row['run_id'],
                'relevant': bool(row['relevant']), 'reviewed_at': row['created_at'],
            }
    return matched


def _hybrid_search(storage,db,project_id,question,limit=8, *, diversify=False, backfill_sparse=False,
                   exclude_digest=None, exclude_draft_inputs=False, trace=None):
    # Optional in-process observer for evaluation. Worker requests never set it.
    # Pass coordinates only, not document text or labels.
    def record(stage, items):
        if trace is not None:
            trace(stage, tuple((row['source_id'], row['start_offset'], row['end_offset'])
                               for row in items))
    scope = {"exclude_digest": exclude_digest} if exclude_digest else {}
    if exclude_draft_inputs:
        scope["exclude_draft_inputs"] = True
    lexical=storage.search(db,project_id,question,limit=40,per_snapshot=3 if diversify else None, **scope)
    backfill = {}
    if backfill_sparse and diversify and 0 < len(lexical) < limit:
        initial_count = len(lexical)
        if backfill_sparse == 'anchored-v1':
            initial_sources = {row['source_id'] for row in lexical}
            lexical_only = os.environ.get('ARES_LEXICAL_ONLY') == '1'
            eligible = all(not row['origin'].endswith(('_metadata', '_abstract'))
                           and row['origin'] != 'benchmark_abstract' for row in lexical)
            if lexical_only and not exclude_draft_inputs and len(initial_sources) == 1 and eligible:
                wider = storage.search(db,project_id,question,limit=40,per_snapshot=min(limit,40), **scope)
                initial_ids = {row['id'] for row in lexical}
                lexical += [dict(row, **{anchored_ranker.TIER: True}) for row in wider
                            if row['source_id'] in initial_sources and row['id'] not in initial_ids][:limit-initial_count]
        else:
            lexical = storage.search(db,project_id,question,limit=40,per_snapshot=min(limit,40), **scope)
        backfill = {'sparse_backfill': {'initial_candidates':initial_count,
                    'expanded_candidates':len(lexical),'per_snapshot_limit':min(limit,40)}}
        if backfill_sparse == 'anchored-v1':
            backfill['sparse_backfill']['policy'] = anchored_ranker.POLICY
    record('lexical', lexical)
    reviews = matching_feedback(db, project_id, question)
    def select(rows):
        if not diversify:
            return rows[:limit]
        return [{key: value for key, value in row.items() if key != 'snapshot_rank'}
                for row in diversify_evidence(rows, limit)]
    def lexical_result(reason, **details):
        # Only the most recent comparable review of each retrieved source counts.
        candidates = {item['source_id'] for item in lexical}
        applied = [review for source, review in reviews.items() if source in candidates]
        votes = {row['source_id']: 1 if row['relevant'] else -1 for row in applied}
        # A vote moves a passage up or down by at most two ranking positions
        # relative to an unreviewed passage. It cannot introduce a new source.
        ordered = sorted(enumerate(lexical), key=lambda pair: pair[0] - 2 * votes.get(pair[1]['source_id'], 0))
        selected = select([row for _, row in ordered])
        record('selected', selected)
        return selected, {
            'mode': 'lexical', 'dense_available': False, 'reason': reason,
            'reviewed_feedback_used': len(votes), 'applied_feedback': applied, **backfill, **details,
        }

    if os.environ.get('ARES_LEXICAL_ONLY') == '1':
        return lexical_result('This host uses indexed keyword retrieval.')
    dense_sql = '''SELECT p.*,s.url,s.digest,s.license_status,s.created_at AS retrieved_at,
      coalesce(d.title,s.url) AS title,coalesce(d.study_id,s.url) AS study_id,coalesce(d.origin,'user_supplied') AS origin,
      coalesce((SELECT max(id) FROM source_reviews WHERE source_id=s.id),0) AS review_version
      FROM passages p JOIN sources s ON s.id=p.source_id LEFT JOIN source_details d ON d.source_id=s.id
      WHERE p.project_id=? AND coalesce((SELECT status FROM source_reviews WHERE source_id=s.id ORDER BY id DESC LIMIT 1),'active')='active'
      AND s.digest<>? '''
    dense_params = (project_id, exclude_digest or '')
    if exclude_draft_inputs:
        dense_sql += ' AND NOT ' + DRAFT_INPUT_EXISTS
        dense_params += (DRAFT_RATIONALE,)
    rows = [dict(row) for row in db.execute(dense_sql + ' ORDER BY p.id LIMIT 10001', dense_params)]
    record('indexed', rows)
    if not rows:return [],{'mode':'hybrid','indexed_passages':0,'dense_available':False}
    if len(rows)>MAX_PASSAGES:
        return lexical_result('Dense corpus limit exceeded (10000 passages)')
    try:
        import numpy as np
        DENSE.load()
        cache_model=MODEL+"@"+DENSE.artifact_hash
        cached={r['passage_id']:r['vector'] for r in db.execute('SELECT * FROM embeddings WHERE project_id=? AND model=?',(project_id,cache_model))}
        missing=[r for r in rows if r['id'] not in cached]
        if missing:
            vectors=DENSE.embed([r['text'] for r in missing])
            for r,v in zip(missing,vectors):
                raw=v.astype('<f4').tobytes();cached[r['id']]=raw
                db.execute('INSERT OR REPLACE INTO embeddings VALUES(?,?,?,?,?)',(r['id'],project_id,cache_model,raw,hashlib.sha256(r['text'].encode()).hexdigest()))
        query=DENSE.embed([question])[0]
        reviewed_passages = {}
        for row in rows:
            if row['source_id'] in reviews:
                reviewed_passages.setdefault(row['source_id'], []).append(row['id'])
        applied = [review for source, review in reviews.items() if source in reviewed_passages]
        adjustments = []
        for review in applied:
            vectors = [np.frombuffer(cached[pid], dtype='<f4') for pid in reviewed_passages[review['source_id']]]
            mean = np.mean(vectors, axis=0)
            adjustments.append(mean if review['relevant'] else -mean)
        if adjustments:query=query+.1*np.mean(adjustments,axis=0)
        matrix=np.asarray([np.frombuffer(cached[r['id']],dtype='<f4') for r in rows])
        similarity=(matrix@query)/(np.linalg.norm(matrix,axis=1)*np.linalg.norm(query)+1e-12)
        order = np.argsort(-similarity)
        if trace is not None:
            record('dense_before_threshold', (rows[i] for i in order))
        if diversify:
            eligible = [dict(rows[i], semantic_similarity=float(similarity[i]))
                        for i in order if similarity[i] >= 0.20]
            dense = diversify_evidence(eligible, 40)
        else:
            dense = [dict(rows[i], semantic_similarity=float(similarity[i]))
                     for i in order[:40] if similarity[i] >= 0.20]
        record('dense', dense)
        by_id={r['id']:r for r in rows};scores={}
        for ranking in (lexical,dense):
            for rank,r in enumerate(ranking,1):
                scores[r['id']]=scores.get(r['id'],0)+1/(60+rank)
                by_id[r['id']].update({k:v for k,v in r.items() if k in {'semantic_similarity','rank'}})
        results=[]
        fused = sorted(scores,key=lambda p:(-scores[p],p))
        record('fusion', (by_id[pid] for pid in fused))
        for pid in fused[:40 if diversify else 24]:
            results.append(dict(by_id[pid],retrieval_score=scores[pid]))
        record('shortlist', results)
        reranked=False
        try:
            relevance=DENSE.rerank(question,[r['text'] for r in results]) if results else []
            for item,score in zip(results,relevance):item['rerank_score']=float(score)
            results.sort(key=lambda r:-r['rerank_score'])
            reranked=bool(results)
        except (ImportError,OSError,ValueError,RuntimeError):pass
        record('reranked', results)
        selected = select(results)
        record('selected', selected)
        return selected,{'reviewed_feedback_used':len(adjustments),'applied_feedback':applied,'reranked':reranked,'mode':'hybrid','dense_available':True,'model':MODEL,'model_sha256':DENSE.artifact_hash,'indexed_passages':len(rows),'fusion':'RRF k=60','similarity_is_truth_probability':False}
    except (ImportError,OSError,ValueError,RuntimeError) as exc:
        return lexical_result('Embedding model unavailable; run model preparation on the host', error_type=type(exc).__name__)


def expand_passages(db,passages):
    from .text_spans import complete_passage
    originals={};result=[];seen=set()
    for passage in passages:
        source_id=passage['source_id']
        if source_id not in originals:
            row=db.execute('SELECT text FROM sources WHERE id=?',(source_id,)).fetchone()
            if row is None:raise ValueError('Retrieved source is unavailable')
            originals[source_id]=row[0]
        text=originals[source_id]
        start,end=complete_passage(text,passage['start_offset'],passage['end_offset'])
        key=(source_id,start,end)
        if key in seen:continue
        seen.add(key)
        result.append(dict(passage,retrieved_start_offset=passage['start_offset'],retrieved_end_offset=passage['end_offset'],start_offset=start,end_offset=end,text=text[start:end]))
    return result

# This rescues an exact methods quote, not a structured measurement or verdict.
_LAB_TEST_QUESTION = re.compile(
    r"^\s*(?:what|which) (?:testing|test) temperatures? and relative humidity(?: levels?)? (?:was|were) used\b",
    re.I,
)
_LAB_CONTEXT = re.compile(r"\blaboratory conditions\b", re.I)
_TEST_WORD = re.compile(r"\btest(?:s|ed|ing)?\b", re.I)
_TEMPERATURE_UNIT = re.compile(r"\d\s*°\s*C\b", re.I)
_HUMIDITY_UNIT = re.compile(r"\d\s*%\s*(?:RH|relative humidity)\b", re.I)


def _backfill_lab_test(storage, db, project_id, question, passages, limit, exclude_digest):
    """One local lookup; preserve the first passage from every represented study."""
    if not (_LAB_TEST_QUESTION.match(question) and _LAB_CONTEXT.search(question)):
        return passages, {}
    from .agents import terms
    from .text_spans import sentence_spans

    question_context = terms(question) - set(
        "what which testing test tests temperature temperatures relative humidity levels "
        "used laboratory conditions under performance".split()
    )
    if not question_context:
        return passages, {}

    def has_conditions(passage):
        if passage["origin"] not in {"europepmc_fulltext", "ncbi_oai_fulltext"}:
            return False
        text = passage["text"]
        for left, right in sentence_spans(text):
            statement = text[left:right]
            if (_LAB_CONTEXT.search(statement) and _TEST_WORD.search(statement)
                    and _TEMPERATURE_UNIT.search(statement) and _HUMIDITY_UNIT.search(statement)
                    and question_context & terms(statement)):
                return True
        return False

    if not passages or any(has_conditions(p) for p in passages):
        return passages, {}
    seen_studies, seen_digests = set(), set()
    replaceable = []
    for index, passage in enumerate(passages):
        key = evidence_identity(passage)
        digest = passage["digest"]
        if key in seen_studies or digest in seen_digests:
            replaceable.append(index)
        seen_studies.add(key)
        seen_digests.add(digest)
    if len(passages) >= limit and not replaceable:
        return passages, {}

    archive_ids = {p["source_id"] for p in passages
                   if p["origin"] in {"europepmc_fulltext", "ncbi_oai_fulltext"}}
    if not archive_ids:
        return passages, {}
    query = "laboratory conditions tests " + " ".join(sorted(question_context)[:5])
    extra = storage.search(db, project_id, query, limit=16,
                           exclude_digest=exclude_digest, exclude_draft_inputs=True)
    eligible = [row for row in extra if row["source_id"] in archive_ids]
    for candidate in expand_passages(db, eligible):
        if has_conditions(candidate):
            result = list(passages)
            if len(result) < limit:
                result.append(candidate)
            else:
                result[replaceable[-1]] = candidate
            return result, {"lab_test_backfill": "archived-methods-v1"}
    return passages, {}



def _backfill_compression_result(db, passages, question, limit):
    context = compression_results.scope(question)
    if context is not None:
        eligible, match = compression_results.eligible_source, lambda text: compression_results.matching_span(text, context)
        policy = compression_results.POLICY
    elif compression_results.trend_scope(question):
        eligible, match = compression_results.eligible_trend_source, compression_results.matching_trend_span
        policy = compression_results.TREND_POLICY
    else:
        return passages, {}
    seen = set()
    for passage in passages:
        source_id = passage["source_id"]
        if source_id in seen or not eligible(passage):
            continue
        seen.add(source_id)
        archived = db.execute("SELECT text FROM sources WHERE id=?", (source_id,)).fetchone()
        if archived is None:
            continue
        original = archived[0]
        span = match(original)
        if span is None:
            continue
        start, end = span
        if any(p["source_id"] == source_id and p["start_offset"] <= start < end <= p["end_offset"] for p in passages):
            return passages, {}
        # Keep the same sources and passage budget. Adjust only this
        # represented study's passage, preserving its original rank.
        result = [dict(passage, start_offset=start, end_offset=end, text=original[start:end])
                  if p is passage else p for p in passages]
        return result[:limit], {"compression_result_backfill": policy}
    return passages, {}


def _backfill_veneer_pair(db, passages, question):
    if not veneer_measurements.scope(question):
        return passages, {}
    replacements = {}
    represented = set()
    for passage in passages:
        source = passage["source_id"]
        if (source in represented or passage["origin"] != "ncbi_oai_fulltext"
                or screen_draft_citation({"title": passage["title"], "quote": ""},
                                        {"subject": "PET masonry veneer"})["subject"] != "present"):
            continue
        represented.add(source)
        stored = db.execute("""SELECT s.text, d.metadata FROM sources s
                             JOIN documents d ON d.source_id=s.id WHERE s.id=?""", (source,)).fetchone()
        if not stored or json.loads(stored[1]).get("identity_status") != "matched":
            continue
        original = stored[0]
        span = veneer_measurements.paired_span(original)
        if span:
            start, end, _ = span
            replacements[id(passage)] = dict(
                passage, start_offset=start, end_offset=end, text=original[start:end],
                veneer_measurement_pair=veneer_measurements.POLICY,
            )
    if not replacements:
        return passages, {}
    return ([replacements.get(id(p), p) for p in passages],
            {"veneer_measurement_backfill": veneer_measurements.POLICY})


def hybrid_search(storage,db,project_id,question,limit=8, *, diversify=False, backfill_sparse=False,
                  exclude_digest=None, exclude_draft_inputs=False, trace=None):
    passages,details=_hybrid_search(storage,db,project_id,question,limit,diversify=diversify,backfill_sparse=backfill_sparse,exclude_digest=exclude_digest,
                                    exclude_draft_inputs=exclude_draft_inputs,trace=trace)
    if diversify:
        details['selection_policy'] = 'study-diverse-v1'
    expanded = expand_passages(db, passages)
    if diversify and exclude_draft_inputs:
        expanded, backfill = _backfill_lab_test(storage, db, project_id, question, expanded, limit, exclude_digest)
        details.update(backfill)
        expanded, backfill = _backfill_compression_result(db, expanded, question, limit)
        details.update(backfill)
        expanded, backfill = _backfill_veneer_pair(db, expanded, question)
        details.update(backfill)
    if trace is not None:
        trace('expanded', tuple((row['source_id'], row['start_offset'], row['end_offset'])
                                for row in expanded))
    return expanded, dict(details, passage_boundaries='bounded-sentence-expansion-v1')
