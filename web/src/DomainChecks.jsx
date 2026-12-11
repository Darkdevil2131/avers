import React from 'react';

const domains = {
  space: 'Space',
  technology_materials: 'Materials technology',
  medicine_observational: 'Observational health research',
};

const blockers = {
  unverified_candidate_span: 'Candidate text could not be verified against the citation',
  primary_fulltext_not_verified: 'Original primary full text was not verified',
  possible_shared_evidence_lineage: 'Some passages may reuse the same study or observation',
  specialist_context_mismatch: 'A study condition differs from what the claim requires',
  specialist_context_incomplete: 'The passage does not establish every required study condition',
  independent_corroboration_not_established: 'Independent corroboration was not established',
};

const readable = value => value.replaceAll('_', ' ');

export default function DomainChecks({specialist, critic, heading: Heading = 'h3'}) {
  if (!specialist) return null;
  const candidates = specialist.candidates ?? [];
  const challenges = new Map((critic?.candidates ?? []).map(row => [
    [row.citation, row.start_offset, row.end_offset].join(':'), row
  ]));
  return <section aria-label="Domain context and provenance" className="citation">
    <Heading>{domains[specialist.domain] ?? 'Domain'} evidence checks</Heading>
    <p>{specialist.scope}</p>
    {critic?.scope && <p>{critic.scope}</p>}
    {candidates.length === 0 && <p>No candidate finding was available for these checks.</p>}
    {candidates.map(row => {
      const key = [row.citation, row.start_offset, row.end_offset].join(':');
      const challenged = challenges.get(key);
      return <details key={key}>
        <summary>[{row.citation}] · characters {row.start_offset}–{row.end_offset}</summary>
        <ul>{Object.entries(row.checks).map(([field, state]) =>
          <li key={field}>{readable(field)}: {readable(state)}</li>)}</ul>
        {challenged && <>
          <p>{challenged.exact_span ? 'Exact cited span checked.' : 'Exact cited span not verified.'}</p>
          <ul>{challenged.review_needed.map(reason =>
            <li key={reason}>{blockers[reason] ?? readable(reason)}</li>)}</ul>
        </>}
      </details>;
    })}
  </section>;
}
