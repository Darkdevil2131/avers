import React, {useEffect, useRef, useState} from 'react';

const fields = [
  ['table', 'Table label', 20, 'Table 6'],
  ['scope', 'Words from the caption', 200, 'Dataset, sample, or test name'],
  ['row', 'Exact row label', 160, 'Row label, or the only subject named in the caption'],
  ['column', 'Exact column heading', 100, 'For grouped headings: Group / Heading'],
];

function CellLookup({api, project, source, isDraft, onDownload}) {
  const active = useRef(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const sourcePath = '/sources/' + encodeURIComponent(source.id);

  function reset() {
    active.current?.abort();
    active.current = null;
    setResult(null);
    setError('');
    setBusy(false);
  }

  useEffect(() => () => active.current?.abort(), []);

  async function inspect(event) {
    event.preventDefault();
    reset();
    const query = new URLSearchParams();
    for (const [key, value] of new FormData(event.currentTarget)) query.set(key, value.trim());
    if ([...query.values()].some(value => !value)) {
      setError('Enter the PDF page, table label, caption words, row label, and column heading.');
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    try {
      const response = await api('/projects/' + encodeURIComponent(project.id) + sourcePath
        + '/pdf-table-cell?' + query.toString(), {signal: controller.signal, cache: 'no-store'});
      if (controller.signal.aborted) return;
      if (response.status === 'inconclusive') {
        setResult({status: 'inconclusive', parserUncertain: response.reason_code === 'parser_uncertain'});
      } else if (response.status === 'review_candidate' && response.requires_review === true
        && response.source_id === source.id && response.page === Number(query.get('page'))) {
        setResult(response);
      } else {
        setError('The response did not match the selected PDF and page. No result is shown.');
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(e.message || 'The source could not be checked.');
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  return <>
    {isDraft && <p role="note">This PDF is the draft under review. A value in it is not independent evidence for the draft.</p>}
    {onDownload && <button type="button" className="secondary"
      onClick={() => onDownload(sourcePath + '/original.pdf', 'ares-source.pdf')}>Download selected original PDF</button>}
    <form onSubmit={inspect} onChange={reset}>
      <label>PDF file page (starting at 1)
        <input name="page" type="number" required min="1" max="40" step="1"/>
      </label>
      {fields.map(([key, label, maxLength, placeholder]) => <label key={key}>{label}
        <input name={key} required maxLength={maxLength} placeholder={placeholder}/>
      </label>)}
      <button type="submit" className="secondary" disabled={busy}>Look up exact table cell</button>
    </form>
    {busy && <p role="status">Checking the stored PDF…</p>}
    {error && <p role="alert" className="error">Could not check this PDF: {error}</p>}
    {result?.status === 'inconclusive' &&
      (result.parserUncertain
        ? <p role="status">Inconclusive: the page layout could not be verified. Open the original PDF and check the row, column and units. No value was inferred.</p>
        : <p role="status">Inconclusive: no unique cell matched all five fields. Check the original for the correct labels or an unsupported layout. This does not contradict a claim.</p>)}
    {result?.status === 'review_candidate' && <section aria-label="Original PDF table cell" className="citation">
      <h4>Exact cell for your review</h4>
      <p role="status"><strong>{result.value.text}</strong> · PDF page {result.page}, {result.table_label}</p>
      <p>{result.row_label_origin === 'single_subject_in_caption' ? 'Subject named in caption' : 'Row ' + result.row_index}: {result.row_label.text}
        {' · Column ' + result.column_index + ': ' + (result.column_path?.map(span => span.text).join(' / ') || result.column_label.text)}</p>
      <blockquote>{result.caption_spans.map(span => span.text).join(' ')}</blockquote>
      <p>Check the caption, units, sample and conditions in the original. This cell is not a verdict and is not added to the report or revision.</p>
      <details>
        <summary>Exact source location and provenance</summary>
        <p>Value text offsets: {result.value.start}–{result.value.end} (end excluded).</p>
        <p>Original PDF SHA-256: <code>{result.original_sha256}</code></p>
        <p>Stored text SHA-256: <code>{result.source_text_sha256}</code></p>
      </details>
    </section>}
  </>;
}

export default function PdfTableReview({api, project, draftId, sources, onDownload}) {
  const [sourceId, setSourceId] = useState('');
  const candidates = sources.filter(source => source.origin === 'user_pdf' && source.status === 'active');
  const activeSource = candidates.find(source => source.id === sourceId);
  return <details className="pdf-table-review">
    <summary>Check a value in an original PDF table</summary>
    <p>Use the printed table label, words from its caption, and the exact row and column labels. For a grouped column, enter the group and heading separated by “ / ”. For a supported single-subject table without a row label, use the subject named in the caption. Use the PDF viewer's page number, not the number printed on the page. Scanned or unusually formatted tables may not have a match.</p>
    {candidates.length ? <>
      <label>PDF to inspect
        <select value={activeSource?.id || ''} onChange={event => setSourceId(event.target.value)}>
          <option value="">Choose a PDF</option>
          {candidates.map(source => <option value={source.id} key={source.id}>
            {source.title}{source.id === draftId ? ' (current draft)' : ''}
          </option>)}
        </select>
      </label>
      {activeSource && <CellLookup key={project.id + ':' + activeSource.id}
        api={api} project={project} source={activeSource} isDraft={activeSource.id === draftId} onDownload={onDownload}/>}
    </> : <p>No active PDFs are available in this project.</p>}
  </details>;
}
