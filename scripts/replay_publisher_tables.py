"""Authenticated development replay with locally supplied publisher PDFs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.api import create_app

SOURCES = [
    (
        'Multi-News', 'https://aclanthology.org/P19-1102.pdf',
        '75a98e1f795063ee50a2237dd7970d4476462a40bd585d7cae4a57b117df9b54',
        dict(page=7, table='Table 6', scope='Multi-News dataset', row='Hi-MAP (Our Model)', column='R-1'),
        {'R-1': '43.47', 'R-2': '14.89', 'R-SU': '17.41'},
        [{'table': 'Table 5'}, {'scope': 'DUC 2004 dataset'}, {'row': 'Hi-MAP'}, {'column': 'R-L'}, {'page': 6}],
    ),
    (
        'ELMo', 'https://aclanthology.org/N18-1202.pdf',
        '7539c5dbcabadd66a3096dd59cb4275e5ce1c44a1161d5775cea38bdd0914e23',
        dict(page=7, table='Table 5', scope='WSD F1', row='CoVe, First Layer', column='F1'),
        {'F1': '59.4'},
        [{'table': 'Table 6'}, {'scope': 'PTB'}, {'row': 'CoVe'}, {'column': 'Acc.'}, {'page': 6}],
    ),
]


def replay(files):
    with TemporaryDirectory(prefix='ares-publisher-tables-') as directory:
        key = 'a' * 40
        app = create_app(Path(directory) / 'table-replay.db', {'reader': key}, auto_process=False)
        with TestClient(app, headers={'Authorization': f'Bearer {key}'}) as api:
            project = api.post('/projects', json={'name': 'Publisher table development replay'}).raise_for_status().json()
            source_path = f"/projects/{project['id']}/sources"
            receipts = []
            for path, (title, publisher, digest, target, expected, negatives) in zip(files, SOURCES, strict=True):
                raw = path.read_bytes()
                assert sha256(raw).hexdigest() == digest, f'Unexpected publisher bytes for {title}'
                added = api.post(source_path + '/pdf',
                                 params={'title': title, 'license_status': 'Private original-source replay'},
                                 headers={'Content-Type': 'application/pdf'}, content=raw).raise_for_status().json()
                source = next(s for s in api.get(source_path).raise_for_status().json() if s['id'] == added['id'])
                base = source_path + '/' + added['id']
                assert api.get(base + '/original.pdf').raise_for_status().content == raw
                resolved = {}
                for column, literal in expected.items():
                    cell = api.get(base + '/pdf-table-cell', params=target | {'column': column}).raise_for_status().json()
                    assert cell['status'] == 'review_candidate' and cell['requires_review'], cell
                    assert cell['original_sha256'] == digest and cell['value']['text'] == literal
                    assert cell['source_text_sha256'] == sha256(source['text'].encode()).hexdigest()
                    for span in [*cell['caption_spans'], cell['row_label'], cell['column_label'], cell['value']]:
                        assert source['text'][span['start']:span['end']] == span['text']
                    resolved[column] = {k: cell[k] for k in ('row_index', 'column_index', 'value')}
                for mismatch in negatives:
                    result = api.get(base + '/pdf-table-cell', params=target | mismatch).raise_for_status().json()
                    assert result['status'] == 'inconclusive', (title, mismatch, result)
                receipts.append({'source': publisher, 'subject': title, 'original_sha256': digest,
                                 'target': target, 'cells': resolved, 'negative_controls': len(negatives)})
            return receipts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('multinews', type=Path)
    parser.add_argument('elmo', type=Path)
    args = parser.parse_args()
    print(json.dumps(replay([args.multinews, args.elmo]), indent=2))


if __name__ == '__main__':
    main()
