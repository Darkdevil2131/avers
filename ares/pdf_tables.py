"""Review-only numeric table candidates from PDF layout text, not OCR."""

from dataclasses import dataclass
import re

MAX_TABLES = 20
MAX_TABLE_ROWS = 100
_CAPTION = re.compile(r'(?<!\w)Table\s+(\d{1,4}[a-z]?)\s*[.:](?=\s|$)', re.I)
_CELL = re.compile(r'\S+(?: \S+)*')
_NUMERIC = re.compile(
    r'[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
    r'(?:[eE][+-]?\d+)?(?:%| [A-Za-zµμ°][A-Za-zµμ°/²³]{0,11})?'
)


@dataclass(frozen=True)
class Cell:
    text: str
    start: int
    end: int

    def span(self, origin):
        return {'text': self.text, 'start': origin + self.start, 'end': origin + self.end}


def _cells(line, left, right):
    # A neighboring text column must not overlap a boundary.
    if (left and line[left-1:left].strip() and line[left:left+1].strip()) or (
            right and line[right-1:right].strip() and line[right:right+1].strip()):
        return ()
    return tuple(Cell(m[0], m.start(), m.end()) for m in _CELL.finditer(line, left, right))


def _caption_matches(line):
    return [m for m in _CAPTION.finditer(line) if m.start() == 0
            or not line[:m.start()].strip() or line[m.start()-2:m.start()] == '  ']


def _normalized(value):
    return ' '.join(value.casefold().split())


def _numeric_row(cells):
    return (2 <= len(cells) <= 12 and not _NUMERIC.fullmatch(cells[0].text)
            and all(_NUMERIC.fullmatch(c.text) for c in cells[1:]))


def _aligned(header, rows):
    if not (2 <= len(header) <= 12) or any(len(r) != len(header) for r in rows):
        return False
    if len(set(_normalized(c.text) for c in header)) != len(header):
        return False
    if any(len(c.text) > 100 or not re.search(r'[A-Za-z]', c.text) for c in header):
        return False
    for row in rows:
        if not _numeric_row(row) or len(row[0].text) > 160 or abs(header[0].start - row[0].start) > 4:
            return False
    for i in range(1, len(header)):
        col = [r[i] for r in rows]
        # Accept either flush-left or flush-right values. Both must still lie
        # under the explicit header rather than match a neighboring column.
        if min(max(c.start for c in col) - min(c.start for c in col),
               max(c.end for c in col) - min(c.end for c in col)) > 3:
            return False
        if any(abs((c.start + c.end) - (header[i].start + header[i].end)) > 12 for c in col):
            return False
        if i > 1 and max(r[i-1].end for r in rows) + 1 >= min(c.start for c in col):
            return False
    return True


def _candidate(lines, caption_index, caption_parts, left, right, direction):
    index = caption_index + 1
    if direction > 0:
        index += len(caption_parts) - 1
    else:
        index = caption_index - 1
    if 0 <= index < len(lines) and not _cells(lines[index][1], left, right):
        index += direction
    last = index
    if not 0 <= index < len(lines):
        return None
    if direction > 0:
        header = _cells(lines[index][1], left, right)
        index += 1
    rows = []
    while 0 <= index < len(lines):
        cells = _cells(lines[index][1], left, right)
        if not _numeric_row(cells):
            if any(_NUMERIC.fullmatch(c.text) for c in cells[1:]):
                # Some numeric-looking rows/columns are present but incomplete.
                return None
            if direction > 0 and any(
                _numeric_row(_cells(line, left, right)) and not _caption_matches(line)
                for _, line in lines[index + 1:index + 3]
            ):
                # Do not accept a valid-looking prefix of a wrapped table.
                return None
            break
        rows.append((index, cells))
        if len(rows) > MAX_TABLE_ROWS:
            return None
        index += direction
    if direction < 0:
        if index < 0:
            return None
        header = _cells(lines[index][1], left, right)
        rows.reverse()
    if len(rows) < 2 or not _aligned(header, [cells for _, cells in rows]):
        return None
    header_idx = last if direction > 0 else index
    return [(header_idx, header), *rows]


def _caption_parts(lines, index, start, right):
    first = lines[index][1][start:right].rstrip()
    spans = [Cell(first, start, start + len(first)).span(lines[index][0])]
    # A wrapped caption stays in the caption's own column, without a blank
    # line or an aligned header. Do not interpret the caption's narrative.
    for offset, line in lines[index + 1:index + 3]:
        if spans[-1]['text'].endswith(('.', '?', '!')) or _caption_matches(line):
            break
        cells = _cells(line, max(0, start - 2), right)
        if (len(cells) != 1 or abs(cells[0].start - start) > 2
                or not re.search(r'[A-Za-z]', cells[0].text)):
            break
        spans.append(cells[0].span(offset))
    return spans


def table_candidates(text, locations):
    tables = []
    for location in locations:
        if location['method'] != 'text_layer':
            continue
        lines = []
        offset = location['start']
        for line in text[offset:location['end']].splitlines(keepends=True):
            lines.append((offset, line.rstrip('\r\n')))
            offset += len(line)
        for index, (_, line) in enumerate(lines):
            caps = _caption_matches(line)
            for j, caption in enumerate(caps):
                start = caption.start()
                right = caps[j+1].start() if j + 1 < len(caps) else len(line) + 200
                left = max(0, start - 2)
                right = max(left, right)
                parts = _caption_parts(lines, index, start, right)
                above = _candidate(lines, index, parts, left, right, -1)
                below = _candidate(lines, index, parts, left, right, 1)
                if bool(above) == bool(below):
                    continue
                rows = above or below
                assert rows is not None
                tables.append({
                    'page': location['page'], 'table_label': f'Table {caption[1]}',
                    'caption': parts[0]['text'], 'caption_start': parts[0]['start'],
                    'caption_spans': parts,
                    'rows': [[c.span(lines[i][0]) for c in cells] for i, cells in rows],
                    'method': 'aligned_text_candidate_v2', 'requires_review': True,
                })
                if len(tables) >= MAX_TABLES:
                    return tables, True
    return tables, False


def select_table_cell(source_text, document, *, page, table, scope, row, column):
    """Coordinates are exact; semantic meaning and caption context require review."""
    matching = [t for t in document.get('tables', []) if t.get('method') == 'aligned_text_candidate_v2'
                and t.get('page') == page and _normalized(t.get('table_label', '')) == _normalized(table)]
    if len(matching) != 1:
        return None
    candidate = matching[0]
    scope = _normalized(scope)
    caption = _normalized(' '.join(span['text'] for span in candidate['caption_spans']))
    if not scope or not re.search(r'(?<![\w-])' + re.escape(scope) + r'(?![\w-])', caption):
        return None
    header, *data = candidate['rows']
    col = [j for j, c in enumerate(header[1:], 1) if _normalized(c['text']) == _normalized(column)]
    rows = [(i, r) for i, r in enumerate(data, 1) if _normalized(r[0]['text']) == _normalized(row)]
    if len(col) != 1 or len(rows) != 1:
        return None
    j, (i, values) = col[0], rows[0]
    spans = [*candidate['caption_spans'], header[j], values[0], values[j]]
    locations = [loc for loc in document.get('locations', []) if loc['page'] == page
                 and loc['method'] == 'text_layer']
    if len(locations) != 1 or any(not (
            locations[0]['start'] <= s['start'] < s['end'] <= locations[0]['end'] <= len(source_text)
            and source_text[s['start']:s['end']] == s['text']) for s in spans):
        return None
    return {
        'status': 'review_candidate', 'requires_review': True, 'page': page,
        'table_label': candidate['table_label'], 'caption_spans': candidate['caption_spans'],
        'row_index': i, 'column_index': j + 1, 'row_label': values[0], 'column_label': header[j],
        'value': values[j], 'original_sha256': document['original_sha256'],
        'method': candidate['method'],
    }
