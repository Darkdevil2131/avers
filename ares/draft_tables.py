"""Locate exact draft spans for manual review. Never infer a cell or claim."""
import re

from .pdf_tables import table_candidates


_CAPTION = re.compile(r'^\s*Table\s+\d+\b', re.I)
_NUMERIC_TOKEN = re.compile(r'(?=.*[0-9])[0-9.,±+−%()–—-]+')


def _looks_tabular(lines):
    # OCR can strip the grid while leaving the lines. Do not interpret
    # symbols, recover missing digits or treat these as column positions.
    numeric_lines = 0
    for line in lines:
        fields = line.split()
        if _CAPTION.match(line) or len(fields) < 2:
            return False
        numeric = sum(bool(_NUMERIC_TOKEN.fullmatch(field)) for field in fields)
        if numeric and numeric * 2 >= len(fields):
            numeric_lines += 1
    return len(lines) >= 3 and numeric_lines >= 2


def _scan_blocks(text, location, limit):
    start = location['start']
    page = text[start:location['end']]
    lines = list(re.finditer(r'[^\n]+', page))
    for i, match in enumerate(lines):
        if not _CAPTION.match(match[0]):
            continue
        for direction in (-1, 1):
            rows = []
            for j in range(i + direction, len(lines) if direction > 0 else -1, direction):
                line = lines[j]
                if rows:
                    left, right = (rows[-1], line) if direction > 0 else (line, rows[-1])
                    if right.start() > left.end() + 1:
                        break  # Blank line ends the block.
                first = rows[0] if rows else line
                width = max(line.end(), first.end()) - min(line.start(), first.start())
                if width > limit:
                    rows = []  # Never offer a cropped grid.
                    break
                rows.append(line)
            if len(rows) < 3:
                continue
            a, b = sorted((rows[0], rows[-1]), key=lambda row: row.start())
            values = [r[0] for r in rows]
            ruled = all(v.count('|') >= 2 for v in values) and sum(
                len(re.findall(r'\d+', v)) >= 2 for v in values) >= 2
            if ruled or (direction > 0 and _looks_tabular(values)):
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
