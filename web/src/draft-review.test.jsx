// @vitest-environment happy-dom
import React from 'react';
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, describe,expect,it,vi} from 'vitest';
afterEach(cleanup);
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


it('queues excerpts together without public search unless selected and shows pending work',async()=>{
  const candidates=[
    {page:1,start_offset:0,end_offset:52,quote:'The first software fixture is available for review.',method:'text_layer'},
    {page:2,start_offset:80,end_offset:141,quote:'The second software fixture is available for review.',method:'text_layer'},
  ];
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1,2],candidates})
    .mockResolvedValueOnce({jobs_created:2})
    .mockResolvedValueOnce({items:[{claim_id:'c1',statement:candidates[0].quote,status:'queued',location:{page:1}}]});
  const onDownload=vi.fn();
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}
    onClaim={vi.fn()} onDownload={onDownload}/>);
  const picks=await screen.findAllByRole('checkbox',{name:'Add excerpt to batch'});
  picks.forEach(box=>fireEvent.click(box));
  fireEvent.click(screen.getByRole('button',{name:'Queue selected claims'}));
  expect(await screen.findByText('queued · Page 1')).toBeTruthy();
  expect(JSON.parse(api.mock.calls[1][1].body)).toEqual({
    excerpts:candidates.map(({page,start_offset,end_offset})=>({page,start_offset,end_offset,source_digest:'version'})),
    external:false,
  });
  fireEvent.click(screen.getByRole('button',{name:'Download combined review PDF'}));
  expect(onDownload).toHaveBeenCalledWith('/sources/s1/draft-packet.pdf','ares-draft-review.pdf');
});
