// @vitest-environment happy-dom
import React from 'react';
import {fireEvent, render, screen, waitFor} from '@testing-library/react';
import {describe,expect,it,vi} from 'vitest';
import DraftReview from './DraftReview';

describe('DraftReview',()=> {
  it('records the exact version and offset of a selected passage',async()=>{
    const claim={id:'c1',statement:'A software test passage for the draft review interface.'};
    const candidate={page:2,start_offset:10,end_offset:64,quote:claim.statement,method:'ocr'};
    const api=vi.fn().mockResolvedValueOnce({source_digest:'version',pages:[2],candidates:[candidate]})
      .mockResolvedValueOnce(claim);
    const onClaim=vi.fn();
    render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}} onClaim={onClaim}/>);
    expect(await screen.findByText(/OCR, confirm against original/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name:'Research this excerpt'}));
    await waitFor(()=>expect(onClaim).toHaveBeenCalledWith(claim));
    const [path,options]=api.mock.calls[1];
    expect(path).toBe('/projects/p1/sources/s1/draft-claims');
    expect(JSON.parse(options.body)).toEqual({page:2,start_offset:10,end_offset:64,source_digest:'version'});
  });
});
