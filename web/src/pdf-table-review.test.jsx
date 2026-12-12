// @vitest-environment happy-dom
import React from 'react';
import {act, cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';
import PdfTableReview from './PdfTableReview';

afterEach(cleanup);

const project = {id: 'p1', role: 'viewer'};
const draft = {id: 'draft', title: 'Draft PDF', origin: 'user_pdf', status: 'active'};
const paper = {id: 'paper', title: 'Fixture paper', origin: 'user_pdf', status: 'active'};
const sources = [draft, paper, {...paper, id: 'withdrawn', status: 'retracted'}];
const literal = (text, start) => ({text, start, end: start + text.length});
const cell = {
  status: 'review_candidate', requires_review: true, page: 7, source_id: 'paper',
  table_label: 'Table 6', row_index: 4, column_index: 3,
  row_label: literal('A + B', 40), column_label: literal('Metric (%)', 30),
  value: literal('12.3', 100), caption_spans: [literal('Table 6. Sample & comparator', 0)],
  original_sha256: 'a'.repeat(64), source_text_sha256: 'b'.repeat(64),
};
const change = (label, value) => fireEvent.change(screen.getByLabelText(label), {target:{value}});
const select = value => change('PDF to inspect', value);

function search() {
  change('PDF file page (starting at 1)', '7');
  change('Table label', 'Table 6');
  change('Words from the caption', ' Sample & comparator ');
  change('Exact row label', 'A + B');
  change('Exact column heading', 'Metric (%)');
  fireEvent.submit(screen.getByRole('button', {name:'Look up exact table cell'}).closest('form'));
}

it('makes a scoped read-only request and shows literal value, source and provenance', async () => {
  const api = vi.fn().mockResolvedValue(cell), onDownload = vi.fn();
  render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources} onDownload={onDownload}/>);
  expect(screen.queryByRole('option', {name:'withdrawn'})).toBeNull();
  expect(within(screen.getByLabelText('PDF to inspect')).getAllByRole('option')).toHaveLength(3);
  expect(screen.getByRole('option', {name:'Draft PDF (current draft)'})).toBeTruthy();
  select('draft');
  expect(screen.getByRole('note').textContent).toContain('not independent evidence');
  select('paper');
  search();
  const [path, options] = api.mock.calls[0];
  const [route, query] = path.split('?');
  expect(route).toBe('/projects/p1/sources/paper/pdf-table-cell');
  expect(Object.fromEntries(new URLSearchParams(query))).toEqual({
    page:'7', table:'Table 6', scope:'Sample & comparator', row:'A + B', column:'Metric (%)',
  });
  expect(options).toEqual({signal: expect.any(AbortSignal), cache: 'no-store'});
  const result = await screen.findByRole('region', {name:'Original PDF table cell'});
  expect(within(result).getByRole('status').textContent).toBe('12.3 · PDF page 7, Table 6');
  expect(result.textContent).toContain('Row 4: A + B');
  expect(result.textContent).toContain('not a verdict');
  expect(result.textContent).toContain(cell.original_sha256);
  fireEvent.click(screen.getByRole('button', {name:'Download selected original PDF'}));
  expect(onDownload).toHaveBeenCalledWith('/sources/paper/original.pdf','ares-source.pdf');
});

it('separates no unique match from resource failure and does not keep an old value', async () => {
  const api = vi.fn().mockResolvedValueOnce(cell)
    .mockResolvedValueOnce({status:'inconclusive'})
    .mockRejectedValueOnce(new Error('Original PDF not available'));
  render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources}/>);
  select('paper');
  search();
  await screen.findByRole('region', {name:'Original PDF table cell'});
  change('Exact column heading', 'Wrong metric');
  expect(screen.queryByRole('region', {name:'Original PDF table cell'})).toBeNull();
  search();
  expect((await screen.findByText(/Inconclusive: no unique cell/)).textContent).toContain('does not contradict');
  search();
  expect((await screen.findByRole('alert')).textContent).toContain('Original PDF not available');
  expect(screen.queryByText(/Inconclusive: no unique cell/)).toBeNull();
});

it('aborts requests on edited input, PDF switch, or source removal', async () => {
  const resolvers = [];
  const api = vi.fn().mockImplementation(() => new Promise(resolve => resolvers.push(resolve)));
  const view = render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources}/>);
  select('paper');
  search();
  change('Exact row label', 'C');
  expect(api.mock.calls[0][1].signal.aborted).toBe(true);
  search();
  select('draft');
  expect(api.mock.calls[1][1].signal.aborted).toBe(true);
  select('paper');
  search();
  view.rerender(<PdfTableReview api={api} project={project} draftId={draft.id} sources={[draft]}/>);
  expect(api.mock.calls[2][1].signal.aborted).toBe(true);
  await act(async () => resolvers.forEach(resolve => resolve(cell)));
  expect(screen.queryByRole('region', {name:'Original PDF table cell'})).toBeNull();
});

it('rejects an unexpected result source or page instead of displaying a value', async () => {
  const api = vi.fn().mockResolvedValue({...cell, page: 6});
  render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources}/>);
  select('paper');
  search();
  expect((await screen.findByRole('alert')).textContent).toContain('did not match');
  expect(screen.queryByRole('region', {name:'Original PDF table cell'})).toBeNull();
});

it('shows the full column path and does not call a caption subject a printed row', async () => {
  const api = vi.fn().mockResolvedValue({...cell,
    row_label_origin:'single_subject_in_caption',
    column_path:[literal('Strength (MPa)', 13), literal('28 Days', 48)],
  });
  render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources}/>);
  select('paper');
  search();
  const result = await screen.findByRole('region', {name:'Original PDF table cell'});
  expect(result.textContent).toContain('Subject named in caption: A + B');
  expect(result.textContent).toContain('Strength (MPa) / 28 Days');
  expect(result.textContent).not.toContain('Row 4');
});

it('directs the researcher to the original when a scan cannot establish the table layout', async () => {
  const api = vi.fn().mockResolvedValue({status:'inconclusive', reason_code:'parser_uncertain', value:cell.value});
  render(<PdfTableReview api={api} project={project} draftId={draft.id} sources={sources}/>);
  select('paper');
  search();
  const result = await screen.findByText(/the page layout could not be verified/);
  expect(result.textContent).toContain('No value was inferred');
  expect(screen.queryByRole('region', {name:'Original PDF table cell'})).toBeNull();
});
