from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
import pytest
from reportlab.pdfgen import canvas

from ares.pdf_export import FONT_PATH
from test_research import KEYS, client, project

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ('pdfinfo', 'pdftotext', 'pdftoppm', 'tesseract', 'prlimit'))
    or not Path(FONT_PATH).is_file(),
    reason='PDF tools and font are installed in the container and test job',
)


def fixture_pdf():
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(600, 800))
    pdf.drawString(42, 740, 'Humidity increased coating adhesion during the controlled test.')
    pdf.showPage()
    scan = Image.new('RGB', (1200, 1600), 'white')
    draw = ImageDraw.Draw(scan)
    font = ImageFont.truetype(FONT_PATH, 35)
    draw.text((75, 180), 'Humidity decreased coating adhesion.', font=font, fill='black')
    pdf.drawInlineImage(scan, 0, 0, width=600, height=800)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def table_pdf():
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(600, 800))
    pdf.drawString(40, 750, 'Table 1. Coating measurements')
    for y, row in [(720, ('Sample', 'Humidity', 'Adhesion')),
                   (700, ('A', '40%', '12 MPa')),
                   (680, ('B', '80%', '8 MPa'))]:
        for x, cell in zip((40, 200, 370), row):
            pdf.drawString(x, y, cell)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_pdf_structured_table_preserves_exact_page_spans(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    route = f'/projects/{pid}/sources/pdf'
    response = api.post(route, params={'license_status': 'Synthetic test fixture'},
                        content=table_pdf(), headers={'Content-Type': 'application/pdf'})
    assert response.status_code == 201, response.text
    source_id = response.json()['id']
    sources = api.get(f'/projects/{pid}/sources').json()
    text = next(source['text'] for source in sources if source['id'] == source_id)
    document_route = f'/projects/{pid}/sources/{source_id}/document'
    document = api.get(document_route).json()
    table, = document['tables']
    assert table['page'] == 1 and table['requires_review']
    assert [[cell['text'] for cell in row] for row in table['rows']] == [
        ['Sample', 'Humidity', 'Adhesion'], ['A', '40%', '12 MPa'], ['B', '80%', '8 MPa']]
    for row in table['rows']:
        for cell in row:
            assert text[cell['start']:cell['end']] == cell['text']
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.get(document_route).status_code == 404


def test_unsupported_layout_and_scanned_page_do_not_claim_table_structure():
    from ares.pdf_documents import _table_candidates

    text = ('Table 2. Synthetic observations\n'
            'Name  Result\nA  1\nThis wrapped row has no clear columns\nB  2\n')
    page = {'page': 1, 'start': 0, 'end': len(text), 'method': 'text_layer'}
    assert _table_candidates(text, [page])[0] == []
    assert _table_candidates(text, [{**page, 'method': 'ocr'}])[0] == []


def test_pdf_upload_ocr_provenance_and_download(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    prefix = f'/projects/{pid}'
    raw = fixture_pdf()
    route = prefix + '/sources/pdf'
    headers = {'Content-Type': 'application/pdf'}
    params = {'title': 'Coating fixture', 'license_status': 'Synthetic test fixture', 'study_id': 'coating-fixture'}
    assert api.post(route, params=params, content=b'bad input', headers=headers).status_code == 422
    assert api.post(route, params=params, content=b'x' * 10_000_001, headers=headers).status_code == 413
    other = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert other.post(route, params=params, content=raw, headers=headers).status_code == 404
    upload = api.post(route, params=params, content=raw, headers=headers)
    assert upload.status_code == 201, upload.text
    source_id = upload.json()['id']
    assert upload.json()['page_count'] == 2
    source_root = prefix + f'/sources/{source_id}'
    document = api.get(source_root + '/document').json()
    assert document['original_sha256'] == sha256(raw).hexdigest()
    assert b64decode(document['original_content_base64']) == raw
    assert [(page['page'], page['method']) for page in document['locations']] == [
        (1, 'text_layer'), (2, 'ocr'),
    ]
    original = api.get(source_root + '/original.pdf')
    assert original.content == raw
    assert 'attachment' in original.headers['content-disposition']
    assert other.get(source_root + '/original.pdf').status_code == 404

    created = api.post(prefix + '/runs', json={'question': 'How does humidity affect coating adhesion?'})
    assert created.status_code == 201, created.text
    report_route = prefix + '/runs/' + created.json()['id'] + '/report'
    report = api.get(report_route).json()
    assert report['citations']
    assert all(citation['study_id'] == 'coating-fixture' for citation in report['citations'])
    pages = {page['page'] for citation in report['citations'] for page in citation['pdf_pages']}
    assert pages == {1, 2}
    assert 'PDF pages:' in api.get(report_route + '.md').text
    exported = api.get(report_route + '.pdf')
    assert exported.status_code == 200
    assert exported.headers['content-type'] == 'application/pdf'
    assert exported.content.startswith(b'%PDF-')
    assert other.get(report_route + '.pdf').status_code == 404


def test_upload_at_ten_mb_is_archived_but_does_not_start_research(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = f'/projects/{pid}'
    raw = table_pdf()
    # Valid PDF whitespace before startxref preserves the offsets of all objects.
    index = raw.rindex(b'startxref')
    raw = raw[:index] + b' ' * (10_000_000 - len(raw)) + raw[index:]
    headers = {'Content-Type': 'application/pdf'}
    route = root + '/sources/pdf?license_status=Software+test+fixture'
    response = api.post(route, content=raw, headers=headers)
    assert response.status_code == 201, response.text
    original = api.get(root + '/sources/' + response.json()['id'] + '/original.pdf')
    assert original.status_code == 200 and sha256(original.content).digest() == sha256(raw).digest()
    assert api.post(route, content=raw + b' ', headers=headers).status_code == 413
    assert api.get(root + '/runs').json() == []
    run = api.post(root + '/runs', json={'question':'What humidity and adhesion does the coating table report?',
                                        'mode':'evidence_only'}).raise_for_status().json()['id']
    assert api.app.state.engine.run_once()
    run_root = root + '/runs/' + run
    sources = api.get(run_root + '/report').raise_for_status().json()['source_manifest']
    assert sources[0]['original']['format'] == 'pdf'
    saved_pdf = run_root + '/sources/' + response.json()['id'] + '/original'
    downloaded = api.get(saved_pdf).raise_for_status()
    assert downloaded.content == raw
    assert 'no-store' in downloaded.headers['cache-control']
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.get(saved_pdf).status_code == 404


def test_pdf_authorizes_before_reading_and_rejects_too_many_pages(tmp_path):
    api = client(tmp_path, auto=False)
    root = f"/projects/{project(api)}"
    route = root + '/sources/pdf?license_status=Software+test+fixture'
    headers = {'Content-Type': 'application/pdf'}

    def unread_body():
        raise AssertionError('Denied requests must not read the PDF body')
        yield b''

    assert TestClient(api.app).post(route, content=unread_body(), headers=headers).status_code == 401
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.post(route, content=unread_body(), headers=headers).status_code == 404

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    for _ in range(41):
        pdf.drawString(42, 740, 'This PDF contains too many pages for the upload policy.')
        pdf.showPage()
    pdf.save()
    response = api.post(route, content=buffer.getvalue(), headers=headers)
    assert response.status_code == 422 and 'between 1 and 40 pages' in response.json()['detail']
    assert api.get(root + '/sources').json() == []
    assert api.get(root + '/runs').json() == []


def test_unauthorized_requests_cannot_dispatch_research(tmp_path, monkeypatch):
    api = client(tmp_path, auto=True)
    root = f"/projects/{project(api)}"
    def must_not_dispatch(*args, **kwargs):
        pytest.fail('Denied requests must not dispatch a research job')
    monkeypatch.setattr(api.app.state.engine, 'execute', must_not_dispatch)
    raw = fixture_pdf()
    archived = api.post(root + '/sources/pdf?license_status=Software+test+fixture',
                        content=raw, headers={'Content-Type': 'application/pdf'}).raise_for_status().json()
    draft = root + '/sources/' + archived['id']
    excerpts = api.get(draft + '/draft-excerpts').raise_for_status().json()
    candidate = excerpts['candidates'][0]
    selection = {key: candidate[key] for key in ('page', 'start_offset', 'end_offset')}
    selection['source_digest'] = excerpts['source_digest']
    unauthorized = TestClient(api.app)
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    for requester, status in ((unauthorized, 401), (outsider, 404)):
        assert requester.post(root + '/runs', json={'question': 'What does this software test verify?'}).status_code == status
        assert requester.post(draft + '/draft-batch', json={'excerpts': [selection]}).status_code == status
    assert api.get(root + '/runs').json() == []


def test_scoped_table_cell_authentication_lookup_and_original_spans(tmp_path):
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = f'/projects/{pid}/sources'
    raw = table_pdf()
    upload = api.post(root + '/pdf', params={'license_status': 'Synthetic test fixture'},
                      content=raw, headers={'Content-Type': 'application/pdf'})
    source_id = upload.raise_for_status().json()['id']
    route = root + f'/{source_id}/pdf-table-cell'
    query = dict(page=1, table='Table 1', scope='Coating measurements', row='B', column='Adhesion')
    response = api.get(route, params=query).raise_for_status()
    assert response.headers['Cache-Control'] == 'no-store'
    cell = response.json()
    assert cell['status'] == 'review_candidate' and cell['requires_review']
    assert (cell['row_index'], cell['column_index'], cell['value']['text']) == (2, 3, '8 MPa')
    assert cell['original_sha256'] == sha256(raw).hexdigest()
    source = next(s for s in api.get(root).raise_for_status().json() if s['id'] == source_id)
    text = source['text']
    assert cell['source_text_sha256'] == sha256(text.encode()).hexdigest()
    for s in [*cell['caption_spans'], cell['row_label'], cell['column_label'], cell['value']]:
        assert text[s['start']:s['end']] == s['text']
    for name, invalid in [('scope', 'unrelated coating'), ('page', 2), ('table', 'Table 2'),
                          ('row', 'C'), ('column', 'Density')]:
        assert api.get(route, params=query | {name: invalid}).raise_for_status().json()['status'] == 'inconclusive'
    assert TestClient(api.app).get(route, params=query).status_code == 401
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.get(route, params=query).status_code == 404

    review = root + f'/{source_id}/review'
    for status in ('excluded', 'retracted'):
        api.post(review, json={'status': status, 'reason': 'Software regression test'}).raise_for_status()
        unavailable = api.get(route, params=query)
        assert unavailable.status_code == 409
        assert unavailable.json() == {'detail': 'Source is no longer active for evidence review'}
        assert api.get(root + f'/{source_id}/original.pdf').raise_for_status().content == raw
    api.post(review, json={'status': 'active', 'reason': 'Software regression test'}).raise_for_status()
    assert api.get(route, params=query).raise_for_status().json() == cell


def test_numeric_table_abstains_on_wrap_with_a_complete_prefix():
    from ares.pdf_tables import table_candidates

    text = ('Table 1. Synthetic observations\n'
            'Name      Result\n'
            'A             1\n'
            'B             2\n'
            'This wrapped name has no clear row\n'
            'C             3\n')
    assert table_candidates(text, [dict(page=1, start=0, end=len(text), method='text_layer')]) == ([], False)


def test_numeric_table_does_not_treat_prose_as_a_scope_or_choose_duplicate_row():
    from ares.pdf_tables import select_table_cell, table_candidates

    text = ('Name      Metric\n'
            'A             1\n'
            'A             2\n'
            'Table 1. Original dataset.\n'
            'An unrelated dataset was also studied.\n')
    page = dict(page=1, start=0, end=len(text), method='text_layer')
    tables, _ = table_candidates(text, [page])
    assert len(tables) == 1
    assert len(tables[0]['caption_spans']) == 1
    document = dict(tables=tables, locations=[page], original_sha256='a' * 64)
    assert select_table_cell(text, document, page=1, table='Table 1',
                             scope='Original dataset', row='A', column='Metric') is None
    tables[0]['rows'].pop()
    assert select_table_cell(text, document, page=1, table='Table 1',
                             scope='unrelated dataset', row='A', column='Metric') is None


def _image_plus_table_fixture(image_width, image_height, copies=1):
    """Software-only fixture for an image-backed page that has readable text."""
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(600, 800))
    image = Image.new('RGB', (600, 800), 'white')
    for i in range(copies):
        pdf.drawInlineImage(image, 0, i * image_height, width=image_width, height=image_height)
    pdf.drawString(40, 750, 'Table 1. Coating measurements')
    for y, row in [(720, ('Sample', 'Humidity', 'Adhesion')),
                   (700, ('A', '40%', '12 MPa')),
                   (680, ('B', '80%', '8 MPa'))]:
        for x, value in zip((40, 200, 370), row):
            pdf.drawString(x, y, value)
    pdf.save()
    return output.getvalue()


@pytest.mark.parametrize('is_scan', [True, False])
def test_detected_image_backing_blocks_only_uncertain_table_page(tmp_path, is_scan):
    if not shutil.which('pdfimages'):
        pytest.skip('pdfimages required for page classification')
    api = client(tmp_path)
    pid = project(api)
    raw = _image_plus_table_fixture(600, 800) if is_scan else _image_plus_table_fixture(120, 160)
    url = f'/projects/{pid}/sources'
    uploaded = api.post(url+'/pdf', params={'license_status':'Software fixture'},
                        content=raw, headers={'Content-Type':'application/pdf'}).raise_for_status().json()
    base = f"{url}/{uploaded['id']}"
    doc = api.get(base+'/document').raise_for_status().json()
    assert api.get(base+'/original.pdf').content == raw
    lookup = api.get(base+'/pdf-table-cell',
                     params=dict(page=1, table='Table 1', scope='Coating measurements', row='B', column='Adhesion')).json()
    if is_scan:
        assert doc['locations'][0]['method'] == 'ocr'
        assert doc['locations'][0]['ocr_origin'] == 'embedded_scan_text'
        assert not doc['tables'] and lookup['reason_code'] == 'parser_uncertain'
        assert 'value' not in lookup
    else:
        assert doc['locations'][0]['method'] == 'text_layer'
        assert lookup['status'] == 'review_candidate' and lookup['value']['text'] == '8 MPa'


def test_failed_image_check_keeps_text_but_does_not_offer_table_cells(monkeypatch):
    from ares import pdf_documents as reader
    original = reader._command

    def command(directory, deadline, program, *args, **kwargs):
        if program == 'pdfimages':
            raise reader.DocumentUnavailable('Software fixture: image tool unavailable')
        return original(directory, deadline, program, *args, **kwargs)

    monkeypatch.setattr(reader, '_command', command)
    pdf = reader.parse_pdf(table_pdf(), 'Software fixture')
    doc = pdf['document']
    assert 'Coating measurements' in pdf['text'] and doc['locations'][0]['method'] == 'unverified_text'
    assert doc['table_extraction']['image_check'] == 'unverified'
    assert doc['tables'] == []


@pytest.mark.parametrize('height, expected', [(400, 'unverified_text'), (80, 'text_layer')])
def test_multi_image_table_needs_review_only_for_page_scale_tiles(height, expected):
    from ares.pdf_documents import parse_pdf
    data = parse_pdf(_image_plus_table_fixture(600, height, 2), 'Software fixture')
    doc = data['document']
    assert doc['locations'][0]['method'] == expected
    assert bool(doc['tables']) == (expected == 'text_layer')


def test_review_rejects_neighbor_cell_with_valid_offsets():
    from ares.pdf_documents import parse_pdf
    from ares.pdf_tables import select_table_cell
    pdf = parse_pdf(table_pdf(), 'Software fixture')
    doc = pdf['document']
    rows = doc['tables'][0]['rows']
    rows[2][2] = rows[1][2]  # Valid literal and span, but from another specimen.
    assert select_table_cell(pdf['text'], doc, page=1, table='Table 1',
                             scope='Coating measurements', row='B', column='Adhesion') is None
