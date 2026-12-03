// @vitest-environment happy-dom
import React from 'react';
import {render, screen, cleanup, fireEvent} from '@testing-library/react';
import {afterEach, expect, it} from 'vitest';
import DataLocations from './DataLocations';

afterEach(cleanup);
it('shows the publisher observation and does not render a similarly named hostname', () => {
  render(<DataLocations locations={[
    {archive:'MAST',url:'https://mast.stsci.edu',programme:'1366',observation:'4',section:'Data availability',paragraph:1},
    {archive:'Lookalike',url:'https://mast.stsci.edu.evil.example'},
  ]}/>);
  const summary=screen.getByText('Publisher data pointers');
  fireEvent.click(summary);
  summary.parentElement.open=true;
  expect(screen.getByRole('link',{name:'MAST archive'}).getAttribute('href')).toBe('https://mast.stsci.edu/');
  expect(screen.getByText(/JWST programme 1366 · observation 4/)).toBeTruthy();
  expect(screen.queryByRole('link',{name:'Lookalike archive'})).toBeNull();
  expect(screen.getByText(/has not downloaded/)).toBeTruthy();
});
