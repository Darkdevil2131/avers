// @vitest-environment happy-dom
import React from 'react';
import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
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

it('updates queued drafts automatically and shows cited evidence and next steps',async()=>{
  const path='/projects/p1/sources/s1/draft-packet';
  const claim={claim_id:'c1',statement:'Selected draft passage',location:{page:1}};
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({items:[{...claim,status:'running'}]})
    .mockResolvedValueOnce({items:[{...claim,status:'completed',report:{
      assessment:'inconclusive',summary:'The study does not resolve the claim.',
      outdated_sources:['s1'],
      citations:[
        {label:'S1',title:'Source record',url:'https://example.org/paper',start_offset:12,end_offset:48,
         quote:'The recorded source passage.',license_status:'https://creativecommons.org/licenses/by/4.0/',
         curing_table:{label:'Table 3',id:'results',specimen:'fixture',row:4,archive_sha256:'a'.repeat(64),
           values:{28:{value:'80.0',column:2},90:{value:'81.0',column:3}}}},
        {label:'S2',title:'Unlinked record',url:'file:///example',start_offset:50,end_offset:72},
      ],
      shared_observation_pointers:[{programme:'1366',observation:'4',citations:['S1','S2'],
        note:'Exposure and instrument may differ.'}],
      evidence_next_steps:[{observed:'Population differs.',citations:['S1'],action:'Check the target population.'}],
    }}]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  vi.useFakeTimers();
  try {
    await act(async()=>fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'})));
    expect(screen.getByRole('status').textContent).toContain('Checking for updates');
    await act(async()=>vi.advanceTimersByTimeAsync(5000));
    expect(api.mock.calls[2][0]).toBe(path);
    expect(screen.getByRole('status').textContent).toBe('1 of 1 reviews complete.');
    expect(screen.getByRole('link',{name:'Source record'}).getAttribute('href')).toBe('https://example.org/paper');
    expect(screen.getByRole('list',{name:'Shared publisher data pointers'}).textContent).toContain('[S1] [S2]');
    expect(screen.getByText('Exposure and instrument may differ.')).toBeTruthy();
    expect(screen.queryByRole('link',{name:'Unlinked record'})).toBeNull();
    expect(screen.getByText('The recorded source passage.')).toBeTruthy();
    expect(screen.getByRole('table',{name:'Measured compressive strength by curing age'}).textContent).toContain('90 days81.0 MPa3');
    expect(screen.getByText('Table 3 (results) · FIXTURE · logical row 4')).toBeTruthy();
    expect(screen.getByText('a'.repeat(64))).toBeTruthy();
    expect(screen.getByText('Next: Check the target population.')).toBeTruthy();
    expect(screen.getByText(/Rerun this claim/)).toBeTruthy();
    await act(async()=>vi.advanceTimersByTimeAsync(15000));
    expect(api).toHaveBeenCalledTimes(3);
  } finally {
    vi.useRealTimers();
  }
});

it('requires explicit approval and retains the follow-up on an inconclusive edit',async()=>{
  const entry={claim_id:'c1',statement:'Draft statement',status:'completed',location:{page:1},
    report:{assessment:'inconclusive',summary:'Still unresolved'},
    revision_candidates:[{id:'v1',quote:'A source observation',title:'Source record'}]};
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({source_digest:'version',items:[entry]});
  const download=vi.fn();
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}} onDownload={download}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  const choice=await screen.findByRole('radio',{name:/A source observation/});
  expect(screen.queryByRole('button',{name:/Download proposed revised PDF/})).toBeNull();
  const note = screen.getByLabelText('Researcher follow-up for PDF');
  fireEvent.change(note,{target:{value:'Compare the original observation records.'}});
  fireEvent.click(choice);
  expect(screen.getByLabelText('Researcher follow-up for PDF').value).toBe('Compare the original observation records.');
  fireEvent.click(screen.getByRole('button',{name:/Download proposed revised PDF/}));
  expect(download).toHaveBeenCalledWith('/sources/s1/draft-revision.pdf','ares-proposed-draft.pdf',
    {source_digest:'version',changes:[{claim_id:'c1',candidate_id:'v1'}],
      follow_ups:{c1:'Compare the original observation records.'}});
});

it('shows measured passage coverage and opens a page with unselected excerpts', async()=>{
  const api = vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1,2],candidates:[]})
    .mockResolvedValueOnce({items:[],coverage:{scope:'A completed run is not a verified finding.',pages:[
      {page:1,extraction:null,offered:0,selected:0,completed:0,current:0},
      {page:2,extraction:'text_layer',offered:4,selected:2,completed:1,current:0,offer_capped:true},
    ]}})
    .mockResolvedValueOnce({source_digest:'version',pages:[1,2],candidates:[]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  const summary = await screen.findByText('Draft passage coverage by page');
  summary.parentElement.open = true;
  expect(screen.getByText('No extracted text. Inspect the original.')).toBeTruthy();
  expect(screen.getByText(/4 offered \(passage limit reached\); 2 selected; 1 completed/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Show page 2 excerpts'}));
  await waitFor(()=>expect(api.mock.calls[2][0]).toBe('/projects/p1/sources/s1/draft-excerpts?page=2'));
});

it('opts into quantitative comparisons without changing saved draft text', async()=>{
  const casePassage={page:1,start_offset:0,end_offset:74,method:'text_layer',
    quote:'The runtime is reduced by a factor of 4 under the same conditions.'};
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[casePassage]})
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[{
      ...casePassage,suggested_claim:true,suggestion_reason:'quantitative_comparison',
    }]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByText(casePassage.quote);
  fireEvent.click(screen.getByRole('checkbox',{name:'Include quantitative comparisons and measurements (experimental)'}));
  expect(await screen.findByText(/Suggested quantitative comparison/)).toBeTruthy();
  expect(api.mock.calls[1][0]).toBe('/projects/p1/sources/s1/draft-excerpts?quantitative=true');
});


it('keeps reviewed support and opposition separate from raw citations',async()=>{
  const locator = {title:'Opposing paper',url:'https://example.org/opposing',
                   start_offset:25,end_offset:89,digest:'a'.repeat(64)};
  const entry = {claim_id:'claim',statement:'Reviewed claim',status:'completed',location:{page:1},
    report:{assessment:'mixed',summary:'Saved review',reviewed_evidence:{
      scope:'These relationships do not establish independent confirmation.',
      snapshot_truncated:true,
      groups:{supports:{count:0,items:[]},contradicts:{count:1,items:[locator]}},
    }}};
  const api=vi.fn().mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({source_digest:'version',items:[entry]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  const summary = await screen.findByText('Reviewed evidence relationships');
  summary.parentElement.open = true;
  expect(screen.getByText('Supporting evidence: 0 reviewed links (showing 0)')).toBeTruthy();
  expect(screen.getByText('Opposing evidence: 1 reviewed links (showing 1)')).toBeTruthy();
  expect(screen.getByText(/counts reflect only its included links/)).toBeTruthy();
  expect(screen.getByRole('link',{name:'Opposing paper'}).getAttribute('href')).toBe(locator.url);
  expect(screen.getByText('Source text SHA-256: '+locator.digest)).toBeTruthy();
});

it('shows the saved Critic caveat beside the source without changing the assessment',async()=>{
  const entry = {claim_id:'claim',statement:'Observation claim',status:'completed',location:{page:1},
    report:{assessment:'inconclusive',summary:'Saved review',
      citations:[{label:'S1',title:'Source paper',url:'https://example.org/paper',start_offset:0,end_offset:75}],
      space_observation_review:[{citation:'S1',reason:'Review the measurement.',
        observation_independence:'unknown',observation_independence_note:'Observation independence is unverified.'}],
    }};
  const api=vi.fn().mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({source_digest:'version',items:[entry]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  expect(await screen.findByText('Observation independence is unverified.')).toBeTruthy();
  expect(screen.getByText('Critic · Review the measurement.')).toBeTruthy();
  expect(screen.getByText('Source paper')).toBeTruthy();
});

it('keeps unavailable passages, missing evidence and recorded contradiction distinct per claim',async()=>{
  const common = {status:'completed',location:{page:2,start_offset:5,end_offset:43}};
  const entries = [{
    ...common,claim_id:'c1',statement:'Reworded claim',draft_quote:'Exact original wording',
    report:{assessment:'inconclusive',summary:'Saved review',citations:[
      {label:'S1',title:'Withheld passage',url:'https://example.org/paper',start_offset:7,end_offset:9,digest:'a'.repeat(64)},
      {label:'S2',title:'Available passage',url:'https://example.org/open',start_offset:10,end_offset:22,quote:'An exact source quotation.'},
    ],evidence_next_steps:[
      {code:'source_collection_failed',observed:'One source could not be fetched.',action:'Attach the original paper.',citations:[]},
      {code:'no_candidate',observed:'No qualifying observation was extracted in this run.',action:'Compare a repeat observation.',citations:['S2']},
      {code:'collection_budget_reached',observed:'The collection limit was reached.',action:'Use a more focused question.',citations:[]},
      {code:'verify_sample_table_average',observed:'A cell was recovered.',action:'Check the original.',citations:['S2'],table_cell:{url:'https://pmc.ncbi.nlm.nih.gov/articles/PMC8510005/#materials-14-05678-t003'}},
    ]},
  },{
    ...common,claim_id:'c2',statement:'Reviewed opposing evidence claim',
    report:{assessment:'contradicted',summary:'Saved assessment',evidence_next_steps:[]},
  },{
    ...common,claim_id:'c3',statement:'Stale assessed claim',
    report:{assessment:'supported',summary:'Previous report',review_links_changed:true},
  }];
  const api=vi.fn().mockResolvedValueOnce({source_digest:'version',pages:[2],candidates:[]})
    .mockResolvedValueOnce({source_digest:'version',items:entries});
  render(<DraftReview api={api} project={{id:'p1',role:'viewer'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  const cards = await screen.findAllByRole('article');
  expect(cards).toHaveLength(3);
  expect(cards[0].textContent).toContain('Exact original wording');
  expect(cards[0].textContent).toContain('Claim reviewed: Reworded claim');
  expect(cards[0].textContent).toContain('Draft extracted characters 5–43');
  expect(cards[0].textContent).toContain('Extracted characters 7–9');
  expect(cards[0].querySelector('a[href*=materials-14-05678-t003]')?.textContent).toBe('Open original table');
  expect(cards[0].textContent).toContain('An exact source quotation.');
  expect(cards[0].textContent).toContain('Passage not available in this view.');
  expect(cards[0].textContent).toContain('Some sources could not be collected');
  expect(cards[0].textContent).toContain('Search limit reached');
  expect(cards[0].textContent).toContain('No qualifying evidence identified in this run');
  expect(cards[0].textContent).toContain('Next: Compare a repeat observation.');
  expect(cards[0].textContent).not.toContain('opposes this claim');
  expect(cards[1].textContent).toContain('Eligible reviewer-entered evidence opposes this claim');
  expect(cards[2].textContent).toContain('Saved assessment');
  expect(cards[2].textContent).toContain('Rerun this claim');
  expect(cards[2].textContent).not.toContain('supports this claim');
});

it('shows distinct source row coordinates for transposed strength values', async () => {
  const {default: DraftEvidenceCard} = await import('./DraftEvidenceCard');
  render(<DraftEvidenceCard ordinal={1} item={{status:'completed', location:{page:1}, statement:'Fixture claim.',
    report:{assessment:'inconclusive', citations:[{label:'S1',title:'Fixture table source',
      quote:'Reference to the table.', curing_table:{layout:'specimen_columns', label:'Table 2',
        specimen:'J4', values:{28:{value:'75',row:3,column:4},56:{value:'80',row:4,column:4}}}}]}}}/>);
  expect(screen.getByRole('table',{name:'Measured compressive strength by curing age'}).textContent).toContain('Table 2 · J4');
  expect(screen.getByRole('row',{name:/28 days 75 MPa 3 4/})).toBeTruthy();
  expect(screen.getByRole('row',{name:/56 days 80 MPa 4 4/})).toBeTruthy();
});

it('stages at most eight visible suggestions without queueing or restaging saved claims', async()=>{
  const candidates=Array.from({length:11}, (_,i)=>({
    page:1,start_offset:i*100,end_offset:i*100+50,method:'text_layer',
    quote:'Mechanical software fixture passage '+i+'.',suggested_claim:i<10,
  }));
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates})
    .mockResolvedValueOnce({source_digest:'version',items:[{
      claim_id:'saved',location:candidates[0],statement:candidates[0].quote,status:'not_started',
    }], coverage:{
      scope:'Passage coverage.',pages:[],suggestions_scope:'Suggestions are not a measure of claim recall.',
      suggestions:[{page:1,standard:{suggested:10,selected:1,completed:0,current:0,not_in_packet:9}}],
    }});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  const summary = await screen.findByText('Suggested passages to review by page');
  summary.parentElement.open = true;
  expect(screen.getByText(/10 flagged; 1 selected; 0 completed/)).toBeTruthy();
  const skips = screen.getAllByRole('button',{name:'Skip suggestion',hidden:true});
  fireEvent.click(skips[1]);
  fireEvent.click(await screen.findByRole('button',{name:'Stage visible unselected suggestions'}));
  expect(screen.getByText('8 of 8 excerpts selected for this batch.')).toBeTruthy();
  const boxes = screen.getAllByRole('checkbox',{name:'Add excerpt to batch'});
  expect(boxes[0].checked).toBe(false);
  expect(boxes.at(-1).checked).toBe(false);
  expect(api).toHaveBeenCalledTimes(2);
});

it('gives cancelled reviews an explicit retry and refreshes the packet',async()=>{
  const item={claim_id:'c1',run_id:'old',statement:'A draft statement',status:'cancelled',
    location:{page:1},retry:{external:true}};
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({items:[item]})
    .mockResolvedValueOnce({run_id:'new',claim_id:'c1',status:'queued'})
    .mockResolvedValueOnce({items:[{...item,run_id:'new',status:'queued',retry:undefined}]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  await screen.findByLabelText('PDF page');
  fireEvent.click(screen.getByRole('button',{name:'View or refresh combined review'}));
  fireEvent.click(await screen.findByRole('button',{name:'Retry review with external sources'}));
  expect(await screen.findByText('queued · Page 1')).toBeTruthy();
  const [path,options]=api.mock.calls[2];
  expect(path).toBe('/projects/p1/sources/s1/draft-reviews/old/retry');
  expect(JSON.parse(options.body)).toEqual({external:true});
  expect(screen.queryByRole('button',{name:/Retry review/})).toBeNull();
});

it('isolates the specialist and Critic in the draft card and hides their stale snapshot', async () => {
  const {default: DraftEvidenceCard} = await import('./DraftEvidenceCard');
  const location = {citation:'S1', start_offset:10, end_offset:19};
  const report = {
    assessment:'inconclusive',
    domain_specialist:{domain:'technology_materials', scope:'Context only.', candidates:[
      {...location, checks:{conditions:'reported'}}]},
    domain_provenance_critic:{scope:'Provenance only.', candidates:[
      {...location, exact_span:true, review_needed:['independent_corroboration_not_established']}]},
  };
  const item = {status:'completed', statement:'A software fixture claim', location:{page:1}, report};
  const {rerender} = render(<DraftEvidenceCard item={item} ordinal={1}/>);
  expect(screen.getByRole('heading', {level:5, name:'Materials technology evidence checks'})).toBeTruthy();
  expect(screen.getByText('conditions: reported')).toBeTruthy();
  expect(screen.getByText('Independent corroboration was not established')).toBeTruthy();
  rerender(<DraftEvidenceCard item={{...item, report:{...report, review_links_changed:true}}} ordinal={1}/>);
  expect(screen.queryByRole('heading', {name:'Materials technology evidence checks'})).toBeNull();
  expect(screen.getByText(/Evidence or review records changed/)).toBeTruthy();
});

it('requires a written claim for manual table review',async()=>{
  const row={page:1,method:'ocr',start_offset:0,end_offset:15,quote:'Fixture | X | Y',
    table_review:{caption:'Table 1. Fixture',headings:[]},suggested_claim:true};
  const api=vi.fn().mockResolvedValueOnce({source_digest:'v',pages:[1],candidates:[row]});
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}}/>);
  const button=await screen.findByRole('button',{name:'Research this excerpt'});
  expect(button.disabled).toBe(true);
  const input=screen.getByLabelText('Claim wording');
  expect(input.value).toBe('');
  fireEvent.change(input,{target:{value:row.quote}});
  expect(button.disabled).toBe(true);
  fireEvent.change(input,{target:{value:'Check the specific fixture condition.'}});
  expect(button.disabled).toBe(false);
});

it('requires separately written claim wording when manual selection overlaps a detected table', async()=>{
  const row = 'Wrist    9.09    13.20';
  const api=vi.fn()
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[]})
    .mockResolvedValueOnce({source_digest:'version',pages:[1],candidates:[],
      page_snapshot:{page:1,start:10,end:10+row.length,text:row,method:'text_layer',
        table_review_regions:[{start_offset:10,end_offset:10+row.length}]}})
    .mockResolvedValueOnce({id:'claim'});
  const onClaim=vi.fn();
  render(<DraftReview api={api} project={{id:'p1',role:'owner'}} source={{id:'s1',title:'Draft'}} onClaim={onClaim}/>);
  fireEvent.change(await screen.findByLabelText('PDF page'),{target:{value:'1'}});
  const sourceText=await screen.findByLabelText('Original extracted page text');
  sourceText.setSelectionRange(0,row.length);
  fireEvent.click(screen.getByRole('button',{name:'Add highlighted passage'}));
  expect(screen.getByText(/Table for manual review/)).toBeTruthy();
  const submit=screen.getByRole('button',{name:'Research this excerpt'});
  expect(submit.disabled).toBe(true);
  const wording=screen.getByLabelText('Claim wording');
  expect(wording.value).toBe('');
  fireEvent.change(wording,{target:{value:'Wrist 9.09 13.20'}});
  expect(submit.disabled).toBe(true);
  fireEvent.change(wording,{target:{value:'Check the reported walking error for the wrist.'}});
  expect(submit.disabled).toBe(false);
  fireEvent.click(submit);
  await waitFor(()=>expect(onClaim).toHaveBeenCalledWith({id:'claim'}));
  expect(JSON.parse(api.mock.calls[2][1].body)).toEqual({
    page:1,start_offset:10,end_offset:10+row.length,source_digest:'version',
    statement:'Check the reported walking error for the wrist.',recovered:true,
  });
});
