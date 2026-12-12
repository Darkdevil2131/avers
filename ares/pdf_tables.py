"""Review-only numeric table candidates from PDF layout text, not OCR."""

from dataclasses import dataclass
import re

MAX_TABLES = 20
MAX_TABLE_ROWS = 100
_CAPTION = re.compile(r'(?<!\w)Table\s+(\d{1,4}[a-z]?)\s*[.:|](?=\s|$)', re.I)
_CELL = re.compile(r'\S+(?: \S+)*')
_NUMBER = (
    r'(?:[+−-] ?)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
    r'(?:[eE][+-]?\d+)?'
)
_NUMERIC = re.compile(_NUMBER + r'(?:%| [A-Za-zµμ°][A-Za-zµμ°/²³]{0,11})?')
_UNCERTAINTY = re.compile(_NUMBER + r' ± ' + _NUMBER)
_INTERVAL = re.compile(r'\(' + _NUMBER + r', ' + _NUMBER + r'\)')
_MAX_SPACER_LINES = 2
_NAMED_PROPERTIES = re.compile(
    r'^Table\s+\d{1,4}[a-z]?\s*[.:|]\s+(?:Chemical composition and )?'
    r'physical properties of (?P<subject>[A-Za-z][A-Za-z0-9 .-]{1,55})\.$', re.I
)
_STRENGTH_BAND = re.compile(r'Compressive Strength \[(?:Pa|kPa|MPa|GPa)\]')
_DAY_LEAF = re.compile(r'([1-9][0-9]{0,3}) Days?', re.I)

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


def _is_numeric(text):
    return any(grammar.fullmatch(text) for grammar in (_NUMERIC, _UNCERTAINTY, _INTERVAL))


def _numeric_row(cells):
    return (2 <= len(cells) <= 12 and not _is_numeric(cells[0].text)
            and all(_is_numeric(c.text) for c in cells[1:]))


def _header_groups(groups, leaves):
    """Bind an explicit band to at least two consecutive aligned leaf headers."""
    if not 2 <= len(groups) <= 6 or len({_normalized(c.text) for c in groups}) != len(groups):
        return ()
    edges = []
    for group in groups:
        if len(group.text) > 100 or not re.search(r'[A-Za-z]', group.text) or _is_numeric(group.text):
            return ()
        eligible = [i for i, leaf in enumerate(leaves) if abs(leaf.start - group.start) <= 2]
        if len(eligible) != 1:
            return ()
        edges.append(eligible[0])
    if edges[0] != 0:
        return ()
    edges.append(len(leaves))
    result = []
    for k, group in enumerate(groups):
        start, end = edges[k:k+2]
        if end - start < 2 or (end < len(leaves) and group.end >= leaves[end].start):
            return ()
        result.extend([group] * (end - start))
    return tuple(result)


def _aligned(header, rows, groups=()):
    width = len(header) + bool(groups)
    if not (2 <= width <= 12) or any(len(r) != width for r in rows):
        return False
    keys = (list(zip((_normalized(c.text) for c in groups),
                     (_normalized(c.text) for c in header))) if groups else
            [_normalized(c.text) for c in header])
    if len(set(keys)) != width - bool(groups):
        return False
    if any(len(c.text) > 100 or not re.search(r'[A-Za-z]', c.text) for c in header):
        return False
    for row in rows:
        if not _numeric_row(row) or len(row[0].text) > 160:
            return False
        if (not groups and abs(header[0].start - row[0].start) > 4) or (
                groups and (row[0].end + 1 >= header[0].start or abs(rows[0][0].start - row[0].start) > 2)):
            return False
    for i in range(1, width):
        col = [r[i] for r in rows]
        leaf = header[i - bool(groups)]
        # Accept either flush-left or flush-right numeric cells, never shifting a column.
        if min(max(c.start for c in col) - min(c.start for c in col),
               max(c.end for c in col) - min(c.end for c in col)) > 3:
            return False
        if any(abs((c.start + c.end) - (leaf.start + leaf.end)) > 12 for c in col):
            return False
        if i > 1 and max(r[i-1].end for r in rows) + 1 >= min(c.start for c in col):
            return False
    return True


def _candidate(lines, caption_index, caption_parts, left, right, direction):
    index = caption_index + len(caption_parts) if direction > 0 else caption_index - 1
    for _ in range(_MAX_SPACER_LINES):
        if not 0 <= index < len(lines) or _cells(lines[index][1], left, right):
            break
        index += direction
    last = index
    if not 0 <= index < len(lines):
        return None
    if direction > 0:
        header = _cells(lines[index][1], left, right)
        index += 1
    rows = []
    spacers = 0
    while 0 <= index < len(lines):
        line = lines[index][1]
        cells = _cells(line, left, right)
        if not _numeric_row(cells):
            if (direction > 0 and rows and not cells and not line[left:right].strip()
                    and line[:left].strip() and spacers < _MAX_SPACER_LINES):
                # Text on the other side of a visible gutter is not a wrapped table row.
                spacers += 1
                index += direction
                continue
            if any(_is_numeric(c.text) for c in cells[1:]):
                return None
            if direction > 0 and any(
                _numeric_row(_cells(next_line, left, right)) and not _caption_matches(next_line)
                for _, next_line in lines[index + 1:index + 3]
            ):
                # Do not accept a valid-looking prefix of a wrapped table.
                return None
            break
        spacers = 0
        rows.append((index, cells))
        if len(rows) > MAX_TABLE_ROWS:
            return None
        index += direction
    if direction < 0:
        if index < 0:
            return None
        header = _cells(lines[index][1], left, right)
        rows.reverse()
    if len(rows) < 2:
        return None
    header_idx = last if direction > 0 else index
    row_values = [cells for _, cells in rows]
    if _aligned(header, row_values):
        return [(header_idx, header), *rows], ()
    # A two-tier header above bottom-captioned data rows may omit the row-name
    # header. Only use groups that start at visibly aligned child boundaries.
    if direction < 0 and len(header) + 1 == len(row_values[0]) and index > 0:
        groups = _header_groups(_cells(lines[index - 1][1], left, right), header)
        if groups and _aligned(header, row_values, groups):
            return [(header_idx, header), *rows], tuple(c.span(lines[index - 1][0]) for c in groups)
    return None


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


def _caption_bound_strength(lines, index, parts, left, right):
    """One named material's physical-properties panel before its next subtable.

    No label is borrowed from a different row. The caption must name the
    material, exactly one data line must align with the terminal headers,
    and the visible strength band must bind both adjacent time columns.
    """
    if len(parts) != 1:
        return None
    caption = parts[0]
    named = _NAMED_PROPERTIES.fullmatch(caption['text'])
    if not named or not re.search(r'\d', named['subject']) or ' and ' in named['subject'].casefold():
        return None
    start = index + 1
    while start <= index + 2 and start < len(lines) and not lines[start][1].strip():
        start += 1
    if start + 4 >= len(lines):
        return None
    bands, middle, leaves, data, next_panel = (
        _cells(line, left, right) for _, line in lines[start:start+5]
    )
    if (len(next_panel) != 1 or not _normalized(next_panel[0].text).startswith('chemical composition [')
            or not 4 <= len(data) == len(leaves) <= 12
            or not all(_is_numeric(c.text) for c in data)
            or not middle or any(_is_numeric(c.text) for c in middle)):
        return None
    strength = [c for c in bands if _STRENGTH_BAND.fullmatch(c.text)]
    times = [i for i, c in enumerate(leaves) if _DAY_LEAF.fullmatch(c.text)]
    if len(strength) != 1 or len(times) != 2 or times[1] != times[0]+1:
        return None
    j, k = times
    if int(_DAY_LEAF.fullmatch(leaves[j].text)[1]) >= int(_DAY_LEAF.fullmatch(leaves[k].text)[1]):
        return None
    band, = strength
    center = lambda c: (c.start + c.end) / 2
    if (not center(leaves[j]) <= center(band) <= center(leaves[k])
            or (j > 0 and band.start <= leaves[j-1].end)
            or (k+1 < len(leaves) and band.end >= leaves[k+1].start)
            or any(abs(center(leaf)-center(value)) > 6 for leaf, value in zip(leaves, data))):
        return None
    subject = {'text': named['subject'], 'start': caption['start']+named.start('subject'),
               'end': caption['start']+named.end('subject')}
    return {
        'rows': [[cell.span(lines[i][0]) for cell in row]
                 for i, row in ((start+2, leaves), (start+3, data))],
        'strength_band': band.span(lines[start][0]),
        'time_columns': times,
        'caption_subject': subject,
    }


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
                if above is None and below is None:
                    named = _caption_bound_strength(lines, index, parts, left, right)
                    if named:
                        tables.append({'page': location['page'], 'table_label': f'Table {caption[1]}',
                                       'caption': parts[0]['text'], 'caption_start': parts[0]['start'],
                                       'caption_spans': parts, 'method': 'caption_bound_strength_v1',
                                       'requires_review': True, **named})
                        if len(tables) >= MAX_TABLES:
                            return tables, True
                    continue
                if above and below:
                    continue
                result = above or below
                assert result is not None
                rows, groups = result
                tables.append({
                    'page': location['page'], 'table_label': f'Table {caption[1]}',
                    'caption': parts[0]['text'], 'caption_start': parts[0]['start'],
                    'caption_spans': parts,
                    'rows': [[c.span(lines[i][0]) for c in cells] for i, cells in rows],
                    'method': 'banded_text_candidate_v3' if groups else 'aligned_text_candidate_v2',
                    'requires_review': True,
                    **({'column_groups': list(groups)} if groups else {}),
                })
                if len(tables) >= MAX_TABLES:
                    return tables, True
    return tables, False


def select_table_cell(source_text, document, *, page, table, scope, row, column):
    """Coordinates are exact; semantic meaning and caption context require review."""
    matching = [t for t in document.get('tables', []) if t.get('method') in {'aligned_text_candidate_v2', 'banded_text_candidate_v3', 'caption_bound_strength_v1'}
                and t.get('page') == page and _normalized(t.get('table_label', '')) == _normalized(table)]
    if len(matching) != 1:
        return None
    candidate = matching[0]
    # Valid individual substrings can still belong to a different row.
    # Re-derive the complete binding from this single stored page. Never
    # silently replace a historical selection with a newer parser's answer.
    pages = [loc for loc in document.get('locations', []) if loc['page'] == page]
    if (len(pages) != 1 or pages[0]['method'] != 'text_layer'
            or not 0 <= pages[0]['start'] < pages[0]['end'] <= len(source_text)):
        return None
    rebuilt, bounded = table_candidates(source_text, pages)
    if bounded or [t for t in rebuilt if _normalized(t['table_label']) == _normalized(table)] != matching:
        return None
    scope = _normalized(scope)
    caption = _normalized(' '.join(span['text'] for span in candidate['caption_spans']))
    if not scope or not re.search(r'(?<![\w-])' + re.escape(scope) + r'(?![\w-])', caption):
        return None
    header, *data = candidate['rows']
    groups = candidate.get('column_groups', [])
    normalized_parts = [_normalized(part) for part in column.split(' / ')]
    caption_bound = candidate['method'] == 'caption_bound_strength_v1'
    if caption_bound:
        subject = candidate['caption_subject']
        band = candidate['strength_band']
        if len(data) != 1 or scope != _normalized(subject['text']) or _normalized(row) != scope:
            return None
        col = [j for j, c in enumerate(header) if j in candidate['time_columns'] and
               [_normalized(band['text']), _normalized(c['text'])] == normalized_parts]
    elif candidate['method'] == 'banded_text_candidate_v3':
        if len(groups) != len(header) or len(normalized_parts) != 2:
            return None
        col = [j for j, c in enumerate(header)
               if [_normalized(groups[j]['text']), _normalized(c['text'])] == normalized_parts]
    else:
        if groups:
            return None
        col = [j for j, c in enumerate(header[1:], 1) if _normalized(c['text']) == _normalized(column)]
    rows = ([(1, data[0])] if caption_bound else
            [(i, r) for i, r in enumerate(data, 1) if _normalized(r[0]['text']) == _normalized(row)])
    if len(col) != 1 or len(rows) != 1:
        return None
    j, (i, values) = col[0], rows[0]
    value_index = j + bool(groups)
    if value_index >= len(values):
        return None
    path = [band, header[j]] if caption_bound else [groups[j], header[j]] if groups else [header[j]]
    row_label = subject if caption_bound else values[0]
    spans = [*candidate['caption_spans'], *path, row_label, values[value_index]]
    if any(not (
            pages[0]['start'] <= s['start'] < s['end'] <= pages[0]['end'] <= len(source_text)
            and source_text[s['start']:s['end']] == s['text']) for s in spans):
        return None
    return {
        'status': 'review_candidate', 'requires_review': True, 'page': page,
        'table_label': candidate['table_label'], 'caption_spans': candidate['caption_spans'],
        'row_index': i, 'column_index': value_index + 1, 'row_label': row_label, 'column_label': header[j],
        **({'column_path': path} if groups or caption_bound else {}),
        **({'row_label_origin': 'single_subject_in_caption'} if caption_bound else {}),
        'value': values[value_index], 'original_sha256': document['original_sha256'],
        'method': candidate['method'],
    }
