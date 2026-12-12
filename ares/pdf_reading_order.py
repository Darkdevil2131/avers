"""Conservatively separate a geometry-confirmed prose block beside a PDF table."""
import math
import re

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

METHOD = 'bbox_prose_next_to_table_v1'
MAX_BBOX_BYTES = 8_000_000
_NS = '{http://www.w3.org/1999/xhtml}'
_CAPTION = re.compile(r'^Table\s+\d+[A-Za-z]?\s*[|.:](?:\s|$)', re.I)
_ROW_CAPTION = re.compile(r'(?:^| {5,})Table\s+\d+[A-Za-z]?\s*[|.:](?:\s|$)', re.I)
_GUTTER = re.compile(r'[ \t]{4,}')
_NONSPACE = re.compile(r'\S')


def could_mix(page):
    return sum(bool(_GUTTER.search(line.strip())) for line in page.splitlines()) >= 4 and any(
        _ROW_CAPTION.search(line) for line in page.splitlines()
    )


def geometry_pages(raw, page_count):
    if not raw or len(raw) > MAX_BBOX_BYTES:
        return ()
    try:
        document = ElementTree.fromstring(raw, forbid_entities=True, forbid_external=True)
    except (ElementTree.ParseError, DefusedXmlException, ValueError):
        return ()
    pages = document.findall(f'./{_NS}body/{_NS}doc/{_NS}page')
    return pages if len(pages) == page_count else ()


def _box(element):
    box = tuple(float(element.attrib[key]) for key in ('xMin', 'yMin', 'xMax', 'yMax'))
    if not all(math.isfinite(k) and 0 <= k <= 100_000 for k in box) or not (
        box[0] < box[2] and box[1] < box[3]
    ):
        raise ValueError('Invalid PDF text box')
    return box


def _line_text(line):
    return ' '.join(''.join(word.itertext()) for word in line.findall(f'./{_NS}word'))


def _compact(text):
    return ''.join(text.split())


def _match_block(rows, normalized, lines, boxes):
    """Use bbox geometry only to prove that existing layout slices belong together."""
    matches = {}
    after = -1
    shared = []
    for line, box in zip(lines, boxes):
        text = _compact(line)
        candidates = [pos for pos, row in enumerate(normalized) if row.startswith(text)]
        if len(candidates) != 1 or candidates[0] <= after:
            return None
        pos, = candidates
        row = rows[pos]
        positions = list(_NONSPACE.finditer(row))
        end = positions[len(text) - 1].end()
        tail = row[end:]
        if tail.strip():
            gap = _GUTTER.match(tail)
            if gap is None:
                return None
            shared.append(end + gap.end())
        matches[pos] = (row[:end].rstrip(), ' ' * end + tail, box)
        after = pos
    if len(shared) < 4:
        return None
    # Rows with no left-hand line may belong to the adjacent table, but
    # previously unaccounted text in the prose column makes the proof ambiguous.
    right_edge = min(shared)
    first, last = min(matches), max(matches)
    if any(row.strip() and len(row) - len(row.lstrip()) < right_edge - 3
           for i, row in enumerate(rows[first:last+1], first) if i not in matches):
        return None
    return first, last, matches


def separate_prose(value, page):
    """Return reordered text and line locators or unchanged text with no claim of recovery.

    Only handle one unambiguous left-hand prose block and a named neighboring
    table. No characters are joined, substituted or inferred. Table rows
    retain their physical order and horizontal alignment in the layout text.
    """
    rows = value.split('\n')
    if len(rows) > 1200:
        return value, None
    blocks = page.findall(f'./{_NS}flow/{_NS}block')
    if len(blocks) > 350:
        return value, None
    try:
        width = float(page.attrib['width'])
        if not math.isfinite(width) or not 0 < width < 100_000:
            return value, None
        prepared = [(_box(b), b.findall(f'./{_NS}line')) for b in blocks]
        captions = [(box, _compact(_line_text(lines[0]))) for box, lines in prepared
                    if lines and _CAPTION.match(_line_text(lines[0]))]
        if not captions:
            return value, None
        normalized = [_compact(row) for row in rows]
        alternatives = []
        for box, lines in prepared:
            if not 7 <= len(lines) <= 80 or not width * .25 <= box[2]-box[0] <= width * .49:
                continue
            neighbors = [(b, cap) for b, cap in captions if box[2]+7 <= b[0]
                         and box[1]-12 <= b[1] <= box[3]-20]
            if not neighbors:
                continue
            strings = [_line_text(line) for line in lines]
            # Prefer full prose lines, not a micro-label, legend, table row, or fragment.
            if sum(len(s.split()) >= 6 for s in strings) < len(strings) * .65:
                continue
            proof = _match_block(rows, normalized, strings, [_box(line) for line in lines])
            if proof is None:
                continue
            first, last, chosen = proof
            right = [chosen[i][1] if i in chosen else rows[i] for i in range(first, last+1)
                     if i not in chosen or chosen[i][1].strip()]
            if sum(any(_compact(s).startswith(cap) for s in right) for _, cap in neighbors) != 1:
                continue
            alternatives.append((first, last, chosen, right))
        if len(alternatives) != 1:
            return value, None
    except (KeyError, ValueError, OverflowError):
        return value, None
    first, last, chosen, right = alternatives[0]
    parts = ['\n'.join(rows[:first]).rstrip('\n')] if first else []
    cursor = len(parts[0])+2 if parts else 0
    left = []
    locators = []
    for pos in sorted(chosen):
        snippet, _, box = chosen[pos]
        left.append(snippet)
        locators.append({'start': cursor, 'end': cursor+len(snippet),
                         'bbox': [round(k, 3) for k in box]})
        cursor += len(snippet) + 1
    parts.append('\n'.join(left))
    neighbor = '\n'.join(s.rstrip() for s in right).strip('\n')
    if not neighbor:
        return value, None
    parts.append(neighbor)
    if rows[last+1:]:
        parts.append('\n'.join(rows[last+1:]).lstrip('\n'))
    return '\n\n'.join(parts), {'method': METHOD, 'lines': locators}
