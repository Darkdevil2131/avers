import React, {useId} from 'react';
import DataLocations from './DataLocations';
import DomainChecks from './DomainChecks';
import SourceTrace from './SourceTrace';

const assessmentScope = {
  supported: 'Eligible reviewer-entered evidence supports this claim in the saved run.',
  contradicted: 'Eligible reviewer-entered evidence opposes this claim in the saved run.',
  mixed: 'Eligible reviewer-entered evidence points in both directions.',
  inconclusive: 'This run does not establish support or contradiction.',
};

function citationUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

export default function DraftEvidenceCard({item, ordinal}) {
  const heading = useId();
  const report = item.report;
  const stale = report?.outdated_sources?.length > 0 || report?.review_links_changed;
  return <article className="draft-evidence-card" aria-labelledby={heading}>
    <h4 id={heading}>Claim {ordinal}</h4>
    <p><strong>{item.status.replaceAll('_',' ')} · Page {item.location.page || 'unknown'}</strong></p>
    <p><strong>Original draft claim:</strong></p>
    <blockquote>{item.draft_quote || item.statement}</blockquote>
    {item.location.start_offset != null && item.location.end_offset != null &&
      <p>Draft extracted characters {item.location.start_offset}–{item.location.end_offset}</p>}
    {item.draft_quote && item.draft_quote !== item.statement && <p><strong>Claim reviewed:</strong> {item.statement}</p>}
    {report && <>
      <p><strong>{stale ? 'Saved assessment' : 'Assessment'}:</strong> {report.assessment}</p>
      {!stale && assessmentScope[report.assessment] && <p>{assessmentScope[report.assessment]}</p>}
      {report.summary && <p>{report.summary}</p>}
      {stale ?
        <p className="warning">Evidence or review records changed. Rerun this claim before relying on the assessment.</p> : null}
      {!stale && <DomainChecks heading="h5" specialist={report.domain_specialist} critic={report.domain_provenance_critic}/>}
      {!stale && report.reviewed_evidence && <details>
        <summary>Reviewed evidence relationships</summary>
        <p>{report.reviewed_evidence.scope}</p>
        {report.reviewed_evidence.snapshot_truncated &&
          <p>The saved evidence snapshot was capped; counts reflect only its included links.</p>}
        {[['supports','Supporting evidence'], ['contradicts','Opposing evidence']].map(([stance,label]) => {
          const group = report.reviewed_evidence.groups[stance];
          return <section key={stance} aria-label={label}>
            <strong>{label}: {group.count} reviewed links (showing {group.items.length})</strong>
            {group.items.length > 0 && <ul>{group.items.map((row, index) => {
              const url = citationUrl(row.url);
              return <li key={index}>
                {url ? <a href={url} target="_blank" rel="noreferrer">{row.title}</a> : row.title}
                {' · Extracted characters '+row.start_offset+'–'+row.end_offset}
                <p>Source text SHA-256: {row.digest}</p>
              </li>;
            })}</ul>}
          </section>;
        })}
      </details>}
      {report.citations?.length > 0 && <section aria-label="Retrieved source passages">
        <h5>Retrieved source passages</h5>
        <p>These passages are candidates for review, not automatic support or opposition.</p>
        <ul className="draft-source-passages" aria-label="Citations">
        {report.citations.map(c => {
          const url = citationUrl(c.url);
          const decision = report.space_observation_review?.find(check => check.citation === c.label);
          return <li key={c.label}>[{c.label}] {url ?
            <a href={url} target="_blank" rel="noreferrer">{c.title}</a> : c.title}
            <p>Extracted characters {c.start_offset}–{c.end_offset}</p>
            {c.digest && <p className="draft-evidence-digest">Source text SHA-256: <code>{c.digest}</code></p>}
            {c.license_status && <p>{c.license_status}</p>}
            {c.quote ? <blockquote>{c.quote}</blockquote> :
              <p>Passage not available in this view. {url ? 'Open the linked source to inspect it.' : 'No source link is available to open.'}</p>}
            {c.curing_table?.values && <table aria-label="Measured compressive strength by curing age">
              <caption>{c.curing_table.label}{c.curing_table.id && " (" + c.curing_table.id + ")"} · {c.curing_table.specimen.toUpperCase()}{c.curing_table.row && " · logical row " + c.curing_table.row}
                {c.curing_table.bulk_dose && ' · ' + c.curing_table.bulk_dose + ' fibers by bulk volume'}</caption>
              <thead><tr><th scope="col">Curing age</th><th scope="col">Strength</th>{c.curing_table.layout === 'specimen_columns' && <th scope="col">Row</th>}<th scope="col">Column</th></tr></thead>
              <tbody>{Object.entries(c.curing_table.values).map(([age, cell]) =>
                <tr key={age}><th scope="row">{age} days</th><td>{cell.value} MPa</td>{cell.row && <td>{cell.row}</td>}<td>{cell.column}</td></tr>)}</tbody>
            </table>}
            {c.curing_table?.archive_sha256 && <p className="draft-evidence-digest">
              Archived article XML SHA-256: <code>{c.curing_table.archive_sha256}</code></p>}

            <SourceTrace trace={c.source_trace}/><DataLocations locations={c.data_locations}/>
            {c.space_observation && <p>Observation context · {Object.entries(c.space_observation)
              .map(([field,state])=>field+' '+state).join(' · ')}</p>}
            {decision && <p>Critic · {decision.reason}
              {decision.reused_study && ' Other passages reuse the same study.'}</p>}
            {decision?.observation_independence_note && <p>{decision.observation_independence_note}</p>}
            {c.draft_context && !c.space_observation && <p>Literal context check · {Object.entries(c.draft_context)
              .map(([field,state])=>field.replaceAll('_',' ')+' '+state).join(' · ')}</p>}</li>;
        })}
      </ul></section>}
      {report.shared_observation_pointers?.length > 0 && <ul aria-label="Shared publisher data pointers">
        {report.shared_observation_pointers.map(shared => <li key={shared.programme+':'+shared.observation}>
          <strong>Shared publisher pointer</strong>
          {' · '+shared.citations.map(label=>'['+label+']').join(' ')}
          {' · JWST programme '+shared.programme+', observation '+shared.observation}
          <p>{shared.note}</p>
          <p>Matching pointers do not establish independent observations.</p>
        </li>)}
      </ul>}
      {report.evidence_next_steps?.length > 0 && <section aria-label="Evidence gaps and next checks">
        <h5>Evidence gaps and next checks</h5>
        <ul aria-label="Next steps">
        {report.evidence_next_steps.map((step, index) => <li key={index}>
          {step.code === 'no_candidate' && <strong>No qualifying evidence identified in this run</strong>}
          {step.code === 'source_collection_failed' && <strong>Some sources could not be collected</strong>}
          {step.code === 'collection_budget_reached' && <strong>Search limit reached</strong>}
          {step.code === 'incomplete_collection' && <strong>Source collection incomplete</strong>}
          {step.code === 'potential_disagreement' && <strong>Potential disagreement, not a verified contradiction</strong>}
          <p>{step.observed} {step.citations.map(label => '['+label+']').join(' ')}</p>
          {step.code === 'body-quantity-review-v1' && step.quote && <blockquote>{step.quote}</blockquote>}
          {citationUrl(step.table_cell?.url) && <p><a href={citationUrl(step.table_cell.url)} target="_blank"
            rel="noreferrer">Open original table</a></p>}
          <p>Next: {step.action}</p>
        </li>)}
      </ul></section>}
    </>}
  </article>;
}
