"""Bounded local PDF ingestion. Page offsets refer to the stored extracted text."""

import base64
from contextlib import nullcontext
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .pdf_reading_order import MAX_BBOX_BYTES, could_mix, geometry_pages, separate_prose
from .pdf_tables import table_candidates as _table_candidates

PDF_MAX_MB = 10
PDF_BYTES = PDF_MAX_MB * 1_000_000
MAX_PAGES = 40
MAX_TEXT = 250_000
MAX_OCR_PAGES = 8
PARSER_SLOTS = threading.BoundedSemaphore(2)
IMAGE_LIST_BYTES = 750_000
IMAGE_LIST_SECONDS = 5
_PAGE_SIZE = re.compile(rb'^Page\s+(\d+) size:\s+([0-9.]+) x ([0-9.]+) pts', re.M)


TABLE_CAPTION = re.compile(r'^\s*Table\s+\d+[\w.:-]*\b', re.I)
TABLE_CELL = re.compile(r'\S(?:.*?\S)??(?=\s{2,}|$)')
MAX_TABLES = 20
MAX_TABLE_ROWS = 100


def _legacy_tables(text, locations):
    """Identify simple captioned tables in layout-preserving PDF text."""
    tables = []
    bounded = False
    for location in locations:
        if location['method'] != 'text_layer':
            continue
        page = text[location['start']:location['end']]
        lines = []
        cursor = 0
        for line in page.splitlines(keepends=True):
            lines.append((cursor, line.rstrip('\r\n')))
            cursor += len(line)
        for index, (offset, line) in enumerate(lines):
            if not TABLE_CAPTION.match(line):
                continue
            rows = []
            columns = None
            anchors = None
            for row_offset, row_text in lines[index + 1:]:
                cells = list(TABLE_CELL.finditer(row_text))
                if not cells:
                    if rows:
                        break
                    continue
                if len(cells) < 2 or len(cells) > 12:
                    break
                positions = [cell.start() for cell in cells]
                if columns is None:
                    columns, anchors = len(cells), positions
                if len(cells) != columns or any(abs(a - b) > 4 for a, b in zip(anchors, positions)):
                    break
                rows.append([{'text': cell.group(),
                              'start': location['start'] + row_offset + cell.start(),
                              'end': location['start'] + row_offset + cell.end()}
                             for cell in cells])
                if len(rows) >= MAX_TABLE_ROWS:
                    bounded = True
                    break
            if len(rows) < 3 or not any(re.search(r'\d', cell['text']) for row in rows[1:] for cell in row):
                continue
            tables.append({'page': location['page'], 'caption': line.strip(),
                           'caption_start': location['start'] + offset,
                           'rows': rows, 'method': 'aligned_text_candidate',
                           'requires_review': True})
            if len(tables) >= MAX_TABLES:
                return tables, True
    return tables, bounded


class DocumentError(ValueError):
    pass


class DocumentUnavailable(RuntimeError):
    pass


def _command(directory, deadline, program, *args, output_limit=None):
    executable = shutil.which(program)
    limit = shutil.which('prlimit')
    if not executable or not limit:
        raise DocumentUnavailable(f'PDF processing requires {program} and prlimit.')
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise DocumentError('PDF processing exceeded its time limit.')
    try:
        with (nullcontext() if output_limit is None else tempfile.TemporaryFile(dir=directory)) as sink:
            result = subprocess.run(
                [limit, '--as=805306368', '--cpu=25', f'--fsize={output_limit or 12000000}',
                 '--nofile=64', '--core=0', '--', executable, *args],
                env={'PATH': os.defpath, 'HOME': str(directory), 'TMPDIR': str(directory),
                     'LC_ALL': 'C', 'OMP_THREAD_LIMIT': '1'},
                cwd=directory, stdin=subprocess.DEVNULL,
                stdout=sink if output_limit is not None else subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=timeout, check=False,
            )
            if result.returncode:
                raise DocumentError('The PDF could not be processed within the supported format and resource limits.')
            if output_limit is None:
                return result.stdout
            sink.seek(0)
            output = sink.read(output_limit)
            if len(output) >= output_limit:
                raise DocumentError('PDF image-list output reached its resource limit.')
            return output
    except subprocess.TimeoutExpired as exc:
        raise DocumentError('PDF processing exceeded its time limit.') from exc
    except OSError as exc:
        raise DocumentUnavailable('PDF processing tools could not start.') from exc


def image_backed_pages(info, listing, page_count, *, possible_tiles=None):
    """Conservatively spot a single near-page-sized raster, including scans with text.

    This is a review trigger, not a proof that any recognized word is correct.
    Small photos or figures do not make the entire page scan-like.
    """
    sizes = {int(page): (float(width), float(height)) for page, width, height in _PAGE_SIZE.findall(info)}
    if set(sizes) != set(range(1, page_count + 1)) or any(
            not (10 <= min(wh) <= max(wh) <= 20_000) for wh in sizes.values()):
        return None
    lines = listing.splitlines()
    if len(lines) < 2 or b'x-ppi' not in lines[0] or not re.fullmatch(rb'-{10,}', lines[1].strip()):
        return None
    detected = set()
    strips = {}
    for line in lines[2:]:
        if not line.strip():
            continue
        values = line.split()
        if len(values) < 15:
            return None
        try:
            page = int(values[0])
            w, h = int(values[3]), int(values[4])
            xdpi, ydpi = int(values[-4]), int(values[-3])
        except ValueError:
            return None
        if page not in sizes or min(w, h) <= 0:
            return None
        if values[2] != b'image':
            continue
        if min(xdpi, ydpi) <= 0:
            return None
        x, y = w*72/xdpi, h*72/ydpi
        p, q = sizes[page]
        if ((0.9*p <= x <= 1.1*p and 0.9*q <= y <= 1.1*q)
                or (0.9*q <= x <= 1.1*q and 0.9*p <= y <= 1.1*p)):
            detected.add(page)
        elif possible_tiles is not None:
            # pdfimages gives physical dimensions but no placement. Similar
            # page-spanning strips may overlap, so flag uncertainty only.
            for width, height in {(p, q), (q, p)}:
                if 0.9 * width <= x <= 1.1 * width and y < 0.9 * height:
                    strips.setdefault((page, 'x', width, xdpi, ydpi), []).append(y / height)
                if 0.9 * height <= y <= 1.1 * height and x < 0.9 * width:
                    strips.setdefault((page, 'y', height, xdpi, ydpi), []).append(x / width)
    if possible_tiles is not None:
        possible_tiles.update(key[0] for key, spans in strips.items()
                              if len(spans) >= 2 and sum(spans) >= 0.9 and key[0] not in detected)
    return detected


def parse_pdf(raw, license_status, title='', study_id=''):
    if not raw.startswith(b'%PDF-') or len(raw) > PDF_BYTES:
        raise DocumentError(f'Choose a PDF no larger than {PDF_MAX_MB} MB.')
    if not PARSER_SLOTS.acquire(blocking=False):
        raise DocumentUnavailable('PDF processing is busy. Try again shortly.')
    try:
        return _parse(raw, license_status, title, study_id)
    finally:
        PARSER_SLOTS.release()


def _parse(raw, license_status, title, study_id):
    deadline = time.monotonic() + 45
    digest = hashlib.sha256(raw).hexdigest()
    with tempfile.TemporaryDirectory(prefix='ares-pdf-') as work:
        directory = Path(work)
        (directory / 'source.pdf').write_bytes(raw)
        info = _command(directory, deadline, 'pdfinfo', '-f', '1', '-l', str(MAX_PAGES), '-box', 'source.pdf')
        pages = re.search(rb'^Pages:\s+(\d+)\s*$', info, re.MULTILINE)
        if not pages or not 1 <= int(pages[1]) <= MAX_PAGES:
            raise DocumentError('The PDF must contain between 1 and 40 pages.')
        if not re.search(rb'^Encrypted:\s+no\b', info, re.MULTILINE):
            raise DocumentError('Encrypted PDFs are unsupported.')
        page_count = int(pages[1])
        _command(directory, deadline, 'pdftotext', '-layout', '-enc', 'UTF-8', 'source.pdf', 'pages.txt')
        extracted = (directory / 'pages.txt').read_text(encoding='utf-8', errors='replace').split('\f')
        if len(extracted) < page_count:
            raise DocumentError('The PDF did not produce a reliable page map.')
        raster_pages = None
        possible_tiles = set()
        if any(value.strip() for value in extracted[:page_count]):
            try:
                images = _command(directory, min(deadline, time.monotonic() + IMAGE_LIST_SECONDS),
                                  'pdfimages', '-list', 'source.pdf', output_limit=IMAGE_LIST_BYTES)
                raster_pages = image_backed_pages(info, images, page_count, possible_tiles=possible_tiles)
            except (DocumentError, DocumentUnavailable, ValueError):
                pass  # Keep text available for manual review, but do not infer table cells.
        original, blank_pages = [], []
        text_total = ocr_pages = embedded_ocr_pages = 0
        for page, value in enumerate(extracted[:page_count], start=1):
            origin = None
            method = 'text_layer'
            value = value.strip()
            if value and (raster_pages is None or page in possible_tiles):
                method = 'unverified_text'
            if value and raster_pages is not None and page in raster_pages:
                method, origin = 'ocr', 'embedded_scan_text'
                embedded_ocr_pages += 1
            if not value:
                ocr_pages += 1
                if ocr_pages > MAX_OCR_PAGES:
                    raise DocumentError('Split scanned PDFs into files with at most 8 pages that need OCR.')
                _command(directory, deadline, 'pdftoppm', '-f', str(page), '-l', str(page),
                         '-scale-to', '1800', '-singlefile', '-gray', '-png', 'source.pdf', 'page')
                value = _command(directory, deadline, 'tesseract', 'page.png', 'stdout', '-l', 'eng').decode(
                    'utf-8', errors='replace').strip()
                method, origin = 'ocr', 'local_ocr'
            if not value:
                blank_pages.append(page)
                continue
            value = value.replace('\x00', '\ufffd')
            text_total += len(value) + (2 if original else 0)
            if text_total > MAX_TEXT:
                raise DocumentError('Extracted PDF text exceeds 250,000 characters. Split the document.')
            original.append((page, value, method, origin))
        if not original:
            raise DocumentError('No readable text was found. Scanned pages use English OCR.')
        geometry = ()
        if any(method == 'text_layer' and could_mix(value) for _, value, method, _ in original):
            try:
                _command(directory, deadline, 'pdftotext', '-bbox-layout', '-enc', 'UTF-8', 'source.pdf', 'coords.html')
                with (directory / 'coords.html').open('rb') as coords:
                    geometry = geometry_pages(coords.read(MAX_BBOX_BYTES + 1), page_count)
            except (DocumentError, DocumentUnavailable, OSError):
                # Optional geometry must not fail a previously supported upload.
                pass
        chunks, locations, start = [], [], 0
        for page, value, method, origin in original:
            reading_order = None
            if geometry and method == 'text_layer' and could_mix(value):
                improved, proof = separate_prose(value, geometry[page-1])
                growth = len(improved)-len(value)
                if proof and text_total + growth <= MAX_TEXT:
                    value, reading_order = improved, proof
                    text_total += growth
            end = start + len(value)
            loc = {'page': page, 'start': start, 'end': end, 'method': method}
            if origin:
                loc['ocr_origin'] = origin
            if method == 'unverified_text' and page in possible_tiles:
                loc['review_reason'] = 'possible_raster_strips'
            if reading_order:
                for line in reading_order['lines']:
                    line['start'] += start
                    line['end'] += start
                loc['reading_order'] = reading_order
            chunks.append(value)
            locations.append(loc)
            start = end + 2
    text = '\n\n'.join(chunks)
    tables, tables_bounded = _table_candidates(text, locations)
    if not tables_bounded:
        modern = {(t['page'], t['caption_start']) for t in tables}
        legacy, legacy_bounded = _legacy_tables(text, locations)
        tables.extend(t for t in legacy if (t['page'], t['caption_start']) not in modern)
        tables_bounded = legacy_bounded or len(tables) >= MAX_TABLES
        del tables[MAX_TABLES:]
    return {
        'title': title or f'PDF document {digest[:12]}',
        'url': f'urn:sha256:{digest}',
        'text': text,
        'license_status': license_status,
        'study_id': study_id,
        'origin': 'user_pdf',
        'document': {
            'original_format': 'pdf', 'original_sha256': digest,
            'original_content_base64': base64.b64encode(raw).decode('ascii'),
            'page_count': page_count, 'locations': locations, 'blank_pages': blank_pages,
            'tables': tables, 'tables_bounded': tables_bounded,
            'table_extraction': {
                'scope': 'Captioned tables with consistently aligned numeric text-layer rows.',
                'ocr_pages_skipped': ocr_pages + embedded_ocr_pages,
                'embedded_ocr_pages': embedded_ocr_pages,
                'image_check': 'completed' if raster_pages is not None else 'unverified',
                'limitations': 'Candidates require page review; only explicit supported heading bands are recognized. Scanned tables are unsupported.',
            },
        },
    }
