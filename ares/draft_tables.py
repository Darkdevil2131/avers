"""Locate exact draft spans for manual review. Never infer a cell or claim."""
import re

from .pdf_tables import table_candidates


def _scan_blocks(text, location, limit):
    # A caption adjacent to a delimited grid is enough to ask for
    # inspection, never enough to bind a numeric value to a header.
    start = location['start']
    lines = list(re.finditer(r'[^\n]+', text[start:location['end']]))
    for i, match in enumerate(lines):
        if not re.match(r'^\s*Table\s+\d+\b', match[0], re.I):
            continue
        for direction in (-1, 1):
            rows = []
            for j in range(i + direction, i + 13 * direction, direction):
                if not 0 <= j < len(lines):
                    break
                line = lines[j]
                if line[0].count('|') < 2 or len(line[0]) > limit:
                    break
                rows.append(line)
            if len(rows) < 3 or sum(len(re.findall(r'\d+', row[0])) >= 2 for row in rows) < 2:
                continue
            a, b = sorted((rows[0], rows[-1]), key=lambda row: row.start())
            if b.end() - a.start() <= limit:
                yield start + a.start(), start + b.end(), match[0][:160], []


def _native_rows(text, location, limit):
    tables, bounded = table_candidates(text, [location])
    if bounded:
        return
    for table in tables:
        header, *rows = table['rows']
        bands = table.get('column_groups', [])
        if 'strength_band' in table:
            bands = [table['strength_band']]
        headings = [c['text'] for c in [*bands, *header]]
        if sum(map(len, headings)) > limit:
            continue
        for row in rows:
            a, b = row[0]['start'], row[-1]['end']
            if 8 <= b-a <= limit and '\n' not in text[a:b]:
                yield a, b, table['caption'][:160], headings


def table_excerpts(text, locations, page, limit):
    for loc in locations:
        if page is not None and page != loc['page']:
            continue
        read = {'text_layer': _native_rows, 'ocr': _scan_blocks}.get(loc['method'])
        if read is None:
            continue
        for a, b, caption, headings in read(text, loc, limit):
            if loc['start'] <= a < b <= loc['end'] and 8 <= b-a <= limit:
                yield dict(page=loc['page'], method=loc['method'], start_offset=a, end_offset=b,
                           quote=text[a:b], table_review=dict(caption=caption, headings=headings))
