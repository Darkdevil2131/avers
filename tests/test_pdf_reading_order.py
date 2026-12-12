"""PDF layout mechanics, not scientific fixtures."""
from collections import Counter
from xml.etree import ElementTree as ET

from ares.draft_review import draft_excerpts, recover_excerpt
from ares.pdf_reading_order import geometry_pages, separate_prose

NS = '{http://www.w3.org/1999/xhtml}'


def layout(mechanical_altered=False, malformed=False):
    root = ET.Element(NS+'html')
    doc = ET.SubElement(ET.SubElement(root, NS+'body'), NS+'doc')
    page = ET.SubElement(doc, NS+'page', width='600', height='800')
    flow = ET.SubElement(page, NS+'flow')

    def block(rows, left, right, y):
        def box(top, bottom):
            return {'xMin': str(left), 'xMax': str(right), 'yMin': str(top), 'yMax': str(bottom)}
        element = ET.SubElement(flow, NS+'block', box(y, y+len(rows)*10))
        for i, row in enumerate(rows):
            line = ET.SubElement(element, NS+'line', box(y+i*10, y+i*10+8))
            for word in row.split():
                ET.SubElement(line, NS+'word').text = word

    left = [
        'This fixture text establishes where the prose starts.',
        'The software observed a change in the mechanical',
        'fixture only, with no physical measurement claimed.',
        'This complete next sentence stays in the left column.',
        'The far side values belong only to the right table.',
        'The final two rows still contain only fixture text.',
        'One last statement belongs to this same paragraph.',
    ]
    right = ['Table 1 | Fixture readings.', 'Sample        Reading', 'First         20',
             'Second        40', 'Third         60', '', '']
    block([*left[:-1], 'Unmatched final geometry line.' if mechanical_altered else left[-1]],
          30 if not malformed else '-inf', 275, 110)
    block(right[:1], 320, 510, 110)
    raw = '\n'.join(a.ljust(72)+b for a, b in zip(left, right))
    return raw, geometry_pages(ET.tostring(root), 1)[0]


def test_prose_is_exact_reordered_once_and_table_rows_keep_alignment():
    raw, page = layout()
    corrected, proof = separate_prose(raw, page)
    assert proof and len(proof['lines']) == 7
    assert Counter(c for c in raw if not c.isspace()) == Counter(c for c in corrected if not c.isspace())
    assert corrected.splitlines()[9].index('Sample') == 72
    loc = {'page': 1, 'start': 0, 'end': len(corrected), 'method': 'text_layer', 'reading_order': proof}
    items, _ = draft_excerpts(corrected, [loc])
    item = next(x for x in items if x['quote'].startswith('The software observed'))
    assert item['quote'] == ('The software observed a change in the mechanical\n'
                             'fixture only, with no physical measurement claimed.')
    assert len(item['original_regions']['line_boxes']) == 2
    recovered = recover_excerpt(corrected, [loc], 1, item['start_offset'], item['end_offset'])
    assert recovered['original_regions'] == item['original_regions']
    assert corrected[item['start_offset']:item['end_offset']] == item['quote']


def test_unreconciled_lines_and_nonfinite_boxes_fail_closed():
    for raw, page in (layout(mechanical_altered=True), layout(malformed=True)):
        assert separate_prose(raw, page) == (raw, None)


def test_xml_page_count_mismatch_and_entities_fall_back():
    payload = b'<!DOCTYPE html [<!ENTITY foo "a">]><html>&foo;</html>'
    assert geometry_pages(payload, 1) == ()
    assert geometry_pages(b'<html/>', 1) == ()
