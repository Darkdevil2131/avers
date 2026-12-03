// @vitest-environment happy-dom
import React from 'react';
import {expect, test} from 'vitest';
import {render, within} from '@testing-library/react';
import ReviewedClaim from './ReviewedClaim';

test('keeps a model-suggested opposition separate from the reviewed claim', () => {
  const claim = {statement:'Humidity improves adhesion.', reason:'No reviewed links.', evidence:[]};
  const item = {signal:'possible_opposition', citation:'S2', start_offset:10, end_offset:27, statement:'Adhesion declined.',
    context:{quote:'Measured. Adhesion declined.',start_offset:0,end_offset:27}};
  const result = {status:'completed', policy:'deberta-nli-v1', revision:'revision', attempted:1, items:[item]};
  const view = render(<ReviewedClaim claim={claim} screen={result}/>);
  const panel = within(view.getByRole('region', {name:'Automated claim screening'}));
  expect(panel.getByText('possible opposition · [S2]')).toBeTruthy();
  expect(panel.getByText(item.statement)).toBeTruthy();
  expect(panel.getByText(item.context.quote)).toBeTruthy();
  expect(panel.getByText('Characters 0–27')).toBeTruthy();
  expect(view.getByText(claim.reason)).toBeTruthy();
});
