"""Synthetic alignment fixtures only; numbers here are not scientific evidence."""
from ares.pdf_tables import select_table_cell, table_candidates


def line(*words):
    out = ''
    for start, word in words:
        assert start >= len(out) + (2 if out else 0)
        out = out.ljust(start) + word
    return out


def cell(text, method='text_layer', **kwargs):
    location = dict(page=1, start=0, end=len(text), method=method)
    tables, limited = table_candidates(text, [location])
    assert not limited
    return select_table_cell(text, dict(tables=tables, locations=[location], original_sha256='f' * 64),
                             **({'page': 1, 'table': 'Table 1', 'scope': 'Fixture scope',
                                 'row': 'A', 'column': 'Indoor / Metric'} | kwargs))


def grouped(second_group=39, second_row='B'):
    return '\n'.join([
        line((12, 'Indoor'), (second_group, 'Outdoor')),
        line((12, 'Metric'), (25, 'Spread'), (39, 'Metric'), (52, 'Spread')),
        line((0, 'A'), (12, '2.5'), (25, '(1.2, 4.0)'), (39, '4.8'), (52, '(2.0, 7.7)')),
        line((0, second_row), (12, '3.5'), (25, '(1.0, 5.0)'), (39, '6.8'), (52, '(3.0, 9.7)')),
        '', '', 'Table 1. Fixture scope.'])


def test_banded_header_must_use_exact_group_and_leaf_with_offsets():
    text = grouped()
    item = cell(text)
    assert item['method'] == 'banded_text_candidate_v3'
    assert item['requires_review']
    assert (item['row_index'], item['column_index'], item['value']['text']) == (1, 2, '2.5')
    assert [span['text'] for span in item['column_path']] == ['Indoor', 'Metric']
    for span in [*item['column_path'], *item['caption_spans'], item['row_label'], item['value']]:
        assert text[span['start']:span['end']] == span['text']
    assert cell(text, column='Outdoor / Metric')['value']['text'] == '4.8'
    assert cell(text, column='Outdoor / Spread')['value']['text'] == '(2.0, 7.7)'
    assert cell(text, column='Metric') is None
    assert cell(text, column='Mixed / Metric') is None
    assert cell(text, scope='Unrelated scope') is None
    assert cell(text, row='C') is None
    assert cell(text, method='ocr') is None
    assert cell(grouped(second_group=34)) is None  # Not anchored to a child.
    assert cell(grouped(second_row='A')) is None  # Ambiguous row.


def test_uncertainty_cell_in_right_table_survives_other_column_only_line():
    text = '\n'.join([
        line((0, 'Left text one'), (45, 'Table 1 | Fixture scope.')),
        line((0, 'Left text two')),
        line((0, 'Left text three'), (46, 'Name'), (63, 'Estimate')),
        line((0, 'Left text four'), (46, 'A'), (63, '−2.1 ± 0.6')),
        line((0, 'Left text five')),
        line((0, 'Left text six'), (46, 'B'), (63, '3.1 ± 0.7')),
        line((0, 'Text continues'), (46, 'Table notes.')),
    ])
    item = cell(text, column='Estimate')
    assert item['requires_review'] and item['value']['text'] == '−2.1 ± 0.6'
    assert text[item['value']['start']:item['value']['end']] == item['value']['text']
    assert cell(text, row='B', column='Estimate')['value']['text'] == '3.1 ± 0.7'
    assert cell(text, column='Baseline') is None


def test_unlabeled_row_cannot_inherit_its_subject_from_caption():
    text = '\n'.join([
        'Table 1. Fixture scope.',
        line((12, 'Early'), (25, 'Late')),
        line((12, '3.5'), (25, '4.2')),
    ])
    assert cell(text, column='Late') is None


def _strength_panel(subject='Binder T 20', extra=''):
    # Software layout fixture. Explicit composition separator and label define
    # the panel; these invented numbers are never scientific evidence.
    lines = [
        f'Table 3. Chemical composition and physical properties of {subject}.',
        '',
        '    Initial                  Final                 Compressive Strength [MPa]                           Blaine                Loss on            Water',
        '    Setting                 Setting                                                                   Fineness                Ignition          Demand',
        '  Time [min]              Time [min]                     2 Days               28 Days                  [cm2 /g]                 [%]               [%]',
        '        155                  195                          30.2                 57.3                     3504                    3.4                   27.5',
    ]
    if extra:
        lines.append(extra)
    lines.extend(['                                                            Chemical composition [%]',
                  ' Silicon    Aluminium', ' 19.1       16.5'])
    return '\n'.join(lines)


def test_single_subject_strength_uses_caption_and_full_time_header_path():
    from ares.pdf_tables import select_table_cell, table_candidates
    raw = _strength_panel()
    scope = {'page': 1, 'table': 'Table 3', 'scope': 'Binder T 20', 'row': 'Binder T 20'}
    loc = [{'page': 1, 'start': 0, 'end': len(raw), 'method': 'text_layer'}]
    tables, _ = table_candidates(raw, loc)
    doc = {'tables': tables, 'locations': loc, 'original_sha256': 'a'*64}
    def get(column, **overrides):
        return select_table_cell(raw, doc, column=column, **{**scope, **overrides})
    match = get('Compressive Strength [MPa] / 28 Days')
    assert match['value']['text'] == '57.3'
    assert match['row_label_origin'] == 'single_subject_in_caption'
    assert get('Compressive Strength [MPa] / 2 Days')['value']['text'] == '30.2'
    assert get('28 Days') is None
    assert get('Compressive Strength [MPa] / 90 Days') is None
    assert get('Compressive Strength [MPa] / 28 Days', row='Binder T 21') is None


def test_caption_only_panel_abstains_for_multi_subject_or_second_data_row():
    from ares.pdf_tables import table_candidates
    for raw in (_strength_panel('Binder T 20 and Binder T 21'),
                _strength_panel(extra='        155                  196                          40.2                 67.3                     3504                    3.4                   27.5')):
        tables, _ = table_candidates(raw, [{'page': 1, 'start': 0, 'end': len(raw), 'method': 'text_layer'}])
        assert not any(t['method']=='caption_bound_strength_v1' for t in tables)
