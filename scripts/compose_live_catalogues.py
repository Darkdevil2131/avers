"""Run a public literature question through the disposable Compose API, worker and database."""
import json
import os
import time
import urllib.request


def main():
    token = json.loads(os.environ['ARES_CREDENTIALS'])['fixture']

    def request(path, data=None):
        req = urllib.request.Request('http://127.0.0.1:8000' + path, headers={
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
        }, data=json.dumps(data).encode() if data is not None else None)
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.load(response)

    pid = request('/projects', {'name': 'Live photovoltaic literature'})['id']
    question = 'How does temperature affect photovoltaic module efficiency?'
    started = time.monotonic()
    rid = request(f'/projects/{pid}/runs', {'question': question, 'external': True, 'crossref': True})['id']
    route = f'/projects/{pid}/runs/{rid}'
    while time.monotonic() - started < 210:
        status = request(route)['status']
        if status == 'completed':
            break
        if status in {'failed', 'cancelled'}:
            raise RuntimeError('Live research run ended with status ' + status)
        time.sleep(2)
    else:
        raise RuntimeError('Live research report exceeded the deadline.')
    report = request(route + '/report')
    collection = report['collection']
    sources = {s['id']: s for s in request(f'/projects/{pid}/sources')}
    abstracts = [c for c in report['citations'] if c['origin'] == 'crossref_abstract']
    summary = {'question': question, 'seconds': round(time.monotonic() - started, 1),
               'primary_metadata': collection['metadata_records'], 'full_texts': collection['fulltext_stored'],
               'crossref': collection.get('crossref'), 'errors': collection['errors'],
               'source_dois': [c['study_id'] for c in abstracts], 'findings': len(report['findings']),
               'retrieval': report['retrieval']['mode']}
    print(json.dumps(summary), flush=True)
    assert collection['crossref']['status'] == 'collected' and abstracts
    for citation in report['citations']:
        source = sources[citation['source_id']]['text']
        assert citation['quote'] == source[citation['start_offset']:citation['end_offset']]
    assert any(f['source_id'] in {c['source_id'] for c in abstracts} for f in report['findings'])
    assert 'Publisher abstract via Crossref' in report['markdown']


if __name__ == '__main__':
    main()
