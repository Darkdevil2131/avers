// @vitest-environment happy-dom
import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import SourceTrace from './SourceTrace';

afterEach(cleanup);
it('separates verified originals from abstracts and other discovery material', () => {
  const {rerender} = render(<SourceTrace trace={{status:'abstract_only'}}/>);
  expect(screen.getByText(/Abstract only; not original results/)).toBeTruthy();
  rerender(<SourceTrace trace={{status:'original_unverified'}}/>);
  expect(screen.getByText(/Original not verified/)).toBeTruthy();
  rerender(<SourceTrace trace={{status:'open_archive'}}/>);
  expect(screen.getByText(/Original open archive verified/)).toBeTruthy();
});
