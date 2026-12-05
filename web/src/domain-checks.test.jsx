// @vitest-environment happy-dom
import React from 'react';
import {cleanup, render, screen} from '@testing-library/react';
import {afterEach, expect, it} from 'vitest';
import DomainChecks from './DomainChecks';

afterEach(cleanup);
it('shows specialist context separately from provenance and uncertainty', () => {
  render(<DomainChecks
    specialist={{domain:'space', scope:'Candidate context, not a verdict.', candidates:[
      {citation:'S1',start_offset:4,end_offset:10,checks:{target:'reported',instrument:'unknown'}}
    ]}}
    critic={{scope:'Provenance only.',candidates:[{citation:'S1',start_offset:4,end_offset:10,exact_span:true,
      review_needed:['possible_shared_evidence_lineage','independent_corroboration_not_established']}]}}
  />);
  expect(screen.getByRole('region',{name:'Domain context and provenance'})).toBeTruthy();
  expect(screen.getByText('instrument: unknown')).toBeTruthy();
  expect(screen.getByText('Exact cited span checked.')).toBeTruthy();
  expect(screen.getByText('Independent corroboration was not established')).toBeTruthy();
});
