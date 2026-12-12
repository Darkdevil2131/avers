// @vitest-environment happy-dom
import React from 'react';
import {afterEach, beforeEach, expect, test, vi} from 'vitest';
import {act, cleanup, render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
vi.mock('./Scene',()=>({default:()=> <div>Source graph</div>}));
import {App} from './main';
import Evidence from './Evidence';
afterEach(()=>{cleanup();vi.restoreAllMocks()});
beforeEach(()=>{window.matchMedia=vi.fn(()=>({matches:true}));});
const project={id:'p',name:'Coatings',role:'owner'};
const reply=data=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
test('disconnected research reconnects without submitting a new job',async()=>{
 const user=userEvent.setup();let streams=0;
 const run={id:'r',question:'Recover interrupted research',status:'completed'};
 const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async(url)=>{
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(url.endsWith('/sources'))return reply([]);
  if(url.endsWith('/runs'))return reply([run]);
  if(url.endsWith('/stream')){
   if(++streams===1)throw new TypeError('Network connection lost');
   return new Response('event: done\ndata: {"status":"completed"}\n\n');
  }
  if(url.endsWith('/runs/r'))return reply(run);
  if(url.endsWith('/report'))return reply({summary:'Recovered saved report',outdated_sources:[],citations:[],limitations:[],markdown:'# Recovered'});
  throw new Error('Unexpected endpoint '+url);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(await screen.findByRole('button',{name:run.question}));
 await screen.findByText('Network connection lost');
 await user.click(screen.getByRole('button',{name:'Reconnect to run'}));
 await screen.findByText('Recovered saved report');
 expect(streams).toBe(2);
 expect(fetcher.mock.calls.some(([,opts])=>opts?.method==='POST')).toBe(false);
 expect(screen.queryByRole('button',{name:'Reconnect to run'})).toBeNull();
});
test('late report cannot replace the newly selected run',async()=>{
 const user=userEvent.setup();let releaseOld;
 const oldReport=new Promise(resolve=>{releaseOld=resolve});
 const runs=[{id:'old',question:'Old research question',status:'completed'},{id:'new',question:'New research question',status:'completed'}];
 const report=summary=>({summary,outdated_sources:[],citations:[],limitations:[],markdown:summary});
 const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async(url)=>{
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(url.endsWith('/sources'))return reply([]);
  if(url.endsWith('/runs'))return reply(runs);
  if(url.endsWith('/stream'))return new Response('event: done\ndata: {"status":"completed"}\n\n');
  if(url.endsWith('/old/report'))return oldReport;
  if(url.endsWith('/new/report'))return reply(report('Correct new report'));
  return reply(runs.find(run=>url.endsWith('/'+run.id)));
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(await screen.findByRole('button',{name:runs[0].question}));
 await waitFor(()=>expect(fetcher.mock.calls.some(([url])=>url.endsWith('/old/report'))).toBe(true));
 await user.click(screen.getByRole('button',{name:runs[1].question}));
 await screen.findByText('Correct new report');
 await act(async()=>{releaseOld(reply(report('Stale old report')));await oldReport});
 expect(screen.getByText('Correct new report')).toBeTruthy();
 expect(screen.queryByText('Stale old report')).toBeNull();
});
test('workspace saves source and retains report on repeated history click',async()=>{
 const user=userEvent.setup();let source=null;
 const run={id:'r',question:'Humidity coating stability',status:'completed'};
 const report={question:run.question,summary:'Review required.',reasoner:{status:'completed',retry:{attempts:1}},outdated_sources:[],citations:[],limitations:['No calibrated confidence'],markdown:'# Report',hypotheses:[{statement:'Adhesion did not increase.',basis_quote:'Adhesion decreased.',mechanism:'Requires investigation',falsification:'Controlled comparison',consistency_check:{direction_check:{status:'requires_review',hypothesis_basis:'negation_requires_context_review',evidence_basis:'explicit_direction_word'}}}],collection:{status:'partial',metadata_records:1,fulltext_stored:0,bounded:false,scope:'Absence of results is not evidence against a hypothesis.',errors:[{stage:'fulltext',message:'Full text unavailable'}],queries:[{strategy:'primary_evidence',query:'humidity'}]}};
 const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async(url,options={})=>{
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(url.endsWith('/sources')){if(options.method==='POST')source={...JSON.parse(options.body),id:'s',origin:'user_supplied',status:'active'};return reply(options.method==='POST'?source:source?[source]:[])}
  if(url.endsWith('/runs'))return reply([run]);
  if(url.endsWith('/stream'))return new Response('event: done\ndata: {"status":"completed"}\n\n');
  if(url.endsWith('/report'))return reply(report);
  if(url.endsWith('/runs/r'))return reply(run);
  throw new Error('Unexpected endpoint '+url);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await screen.findByRole('button',{name:/Humidity coating stability/});
 await user.click(screen.getByRole('button',{name:/Add source/}));
 await user.type(screen.getByLabelText('Title'),'Coating experiment');
 await user.type(screen.getByLabelText('Source URL or reference'),'https://example.org/study');
 await user.type(screen.getByLabelText('License or permission'),'Own observations');
 await user.type(screen.getByLabelText('Source text'),'Humidity affected the coating stability.');
 await user.click(screen.getByRole('button',{name:'Save source'}));
 await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
 expect(source.text).toContain('Humidity');
 await user.click(screen.getByRole('button',{name:/Humidity coating stability/}));
 await screen.findByText('Review required.');
 expect(screen.getByText('One model correction attempt followed a potential opposition. The result requires scientific review.')).toBeTruthy();
 expect(screen.getByText('fulltext: Full text unavailable')).toBeTruthy();
 expect(screen.getByText(/Status: partial/)).toBeTruthy();
 expect(screen.getByText('Direction comparison needs human review')).toBeTruthy();
 expect(screen.getByText(/Passing these rules is not approval/)).toBeTruthy();
 await user.click(screen.getByRole('button',{name:/Humidity coating stability/}));
 expect(screen.getByText('Review required.')).toBeTruthy();
 expect(fetcher.mock.calls.filter(([url])=>url.endsWith('/stream'))).toHaveLength(1);
 expect(localStorage.length).toBe(0);
});
test('hypothesis form records mechanism and falsification',async()=>{
 const user=userEvent.setup();let saved;
 const api=vi.fn(async(path,options={})=>{if(options.method==='POST'){saved=JSON.parse(options.body);return {id:'h'}};return []});
 render(<Evidence api={api} project={project} sources={[]}/>);
 await user.click(screen.getByRole('button',{name:'Propose hypothesis'}));
 await user.type(screen.getByLabelText('Statement'),'Humidity weakens this coating');
 await user.type(screen.getByLabelText('Proposed mechanism'),'Water absorption changes the polymer');
 await user.type(screen.getByLabelText('Observation that would falsify it'),'No measurable effect in controlled trials');
 await user.click(screen.getByRole('button',{name:'Save hypothesis'}));
 await waitFor(()=>expect(saved?.predecessor).toBeNull());
 expect(saved.mechanism).toBe('Water absorption changes the polymer');
});
test('researching a reviewed claim preserves its identity and renders its evidence assessment', async () => {
 const user = userEvent.setup();
 const claim = {id:'claim-1', statement:'Humidity affects coating stability.', assessment:'mixed', evidence:[]};
 let submitted;
 let run;
 vi.spyOn(globalThis,'fetch').mockImplementation(async (url, options = {}) => {
  if (url === '/session') return reply({username:'researcher'});
  if (url === '/projects') return reply([project]);
  if (url.endsWith('/claims')) return reply([claim]);
  if (url.endsWith('/runs') && options.method === 'POST') {
   submitted = JSON.parse(options.body);
   run = {id:'review-run', question:submitted.question, status:'completed'};
   return reply(run);
  }
  if (url.endsWith('/runs')) return reply(run ? [run] : []);
  if (url.endsWith('/stream')) return new Response('event: done\ndata: {"status":"completed"}\n\n');
  if (url.endsWith('/runs/review-run')) return reply(run);
  if (url.endsWith('/report')) return reply({
   question:run.question, summary:'Evidence snapshot saved.', assessment:'mixed',
   outdated_sources:[], citations:[], limitations:[],
   reviewed_claim:{statement:claim.statement, reason:'Eligible reviewed links support and oppose the selected claim.', evidence:[]},
  });
  return reply([]);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(screen.getByRole('button',{name:/Evidence review/}));
 await user.click(await screen.findByRole('button',{name:'Research this claim'}));
 await user.click(screen.getByRole('button',{name:/Start research/}));
 await screen.findByRole('region',{name:'Reviewed claim assessment'});
 expect(submitted.claim_id).toBe(claim.id);
 expect(screen.getByText('Eligible reviewed links support and oppose the selected claim.')).toBeTruthy();
});

test('dialog errors are visible and Escape closes it',async()=>{
 const user=userEvent.setup();
 vi.spyOn(globalThis,'fetch').mockImplementation(async(url,opts={})=>{
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(opts.method==='POST')return new Response(JSON.stringify({detail:'Permission denied'}),{status:403});
  return reply([]);
 });
 render(<App/>);await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await waitFor(()=>expect(screen.queryByLabelText('Access token')).toBeNull());
 await user.click(screen.getByRole('button',{name:/Calculations/}));
 await user.type(screen.getByLabelText('Values, separated by commas'),'1,2,3');await user.click(screen.getByRole('button',{name:'Calculate'}));
 await waitFor(()=>expect(screen.getByRole('dialog').textContent).toContain('Permission denied'));
 await user.keyboard('{Escape}');expect(screen.queryByRole('dialog')).toBeNull();
});

test('collection report identifies provider failures and successful fallbacks', async () => {
 const user = userEvent.setup();
 const run = {id:'r', question:'Coating research question', status:'completed'};
 vi.spyOn(globalThis, 'fetch').mockImplementation(async url => {
  if (url === '/session') return reply({username:'researcher'});
  if (url === '/projects') return reply([project]);
  if (url.endsWith('/runs')) return reply([run]);
  if (url.endsWith('/stream')) return new Response('event: done\ndata: {"status":"completed"}\n\n');
  if (url.endsWith('/runs/r')) return reply(run);
  if (url.endsWith('/report')) return reply({
   question:run.question, summary:'Review evidence.', assessment:'inconclusive',
   outdated_sources:[], citations:[], limitations:[],
   collection:{status:'partial', metadata_records:1, fulltext_stored:1, scope:'Bounded',
    queries:[{strategy:'primary_evidence',query:'coating humidity',provider:'NCBI PMC',fallback_used:true}],
    errors:[{stage:'fulltext', pmcid:'PMC12', message:'Could not collect.', attempts:[
     {provider:'Europe PMC', reason:'timeout'}, {provider:'NCBI BioC', reason:'unsupported_license'}]}],
    fallbacks:[{pmcid:'PMC42', attempts:[{provider:'Europe PMC', reason:'not_found'},
     {provider:'NCBI BioC', reason:'collected'}]}]},
  });
  return reply([]);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'), 'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(await screen.findByRole('button',{name:run.question}));
 await screen.findByText('fulltext · PMC12: Could not collect.');
 expect(screen.getByText('Europe PMC: timeout')).toBeTruthy();
 expect(screen.getByText('NCBI BioC: unsupported license')).toBeTruthy();
 expect(screen.getByText('PMC42 collected using a fallback provider.')).toBeTruthy();
 await user.click(screen.getByText('Search strategy and queries'));
 expect(screen.getByText('Metadata provider: NCBI PMC')).toBeTruthy();
 expect(screen.getByText('Europe PMC was unavailable or returned an invalid response; the fallback was used.')).toBeTruthy();
});

test('shows preliminary evidence and resumes a long run from its last event', async () => {
 const user = userEvent.setup();
 const run = {id:'long',question:'Long-running investigation',status:'queued'};
 const frame = (id, stage, payload) => 'data: '+JSON.stringify({id,stage,payload,created_at:'2026-12-02T00:00:00Z'})+'\n\n';
 const preview = {sources:1,passages:1,findings:[{citation:'S1',source_id:'s',title:'Coating study',quote:'The coating adhesion decreased.',start_offset:0,end_offset:30}]};
 let finish;
 const second = new Promise(resolve=>{finish=resolve});
 const fetcher = vi.spyOn(globalThis,'fetch').mockImplementation(async url => {
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(url.endsWith('/sources'))return reply([]);
  if(url.endsWith('/runs'))return reply([run]);
  if(url.endsWith('/stream'))return new Response(frame(10,'evidence_ready',preview)+'event: reconnect\ndata: {}\n\n');
  if(url.endsWith('/stream?after=10'))return second;
  if(url.endsWith('/long'))return reply({...run,status:'completed'});
  if(url.endsWith('/report'))return reply({summary:'Final recorded report',outdated_sources:[],citations:[],limitations:[]});
  throw new Error('Unexpected endpoint '+url);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(await screen.findByRole('button',{name:run.question}));
 expect(await screen.findByRole('region',{name:'Preliminary evidence'})).toBeTruthy();
 expect(screen.getByText('The coating adhesion decreased.')).toBeTruthy();
 await act(async()=>finish(new Response('event: done\ndata: {"status":"completed"}\n\n')));
 expect(await screen.findByText('Final recorded report')).toBeTruthy();
 expect(fetcher.mock.calls.filter(([url])=>url.endsWith('/stream?after=10'))).toHaveLength(1);
});

test('login failure renders only one error inside the named login dialog',async()=>{
 const user=userEvent.setup();
 const fetcher=vi.spyOn(globalThis,'fetch').mockResolvedValue(
  new Response(JSON.stringify({detail:'Valid bearer credentials required'}),{status:401}));
 render(<App/>);
 const login=screen.getByRole('dialog',{name:'Welcome to ARES.'});
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 const message=await screen.findByRole('alert');
 expect(message.textContent).toBe('Valid bearer credentials required');
 expect(login.contains(message)).toBe(true);
 expect(fetcher.mock.calls.map(([path])=>path)).toEqual(['/session']);
});

test.each([false, true])('shows only current scope-bound body review leads (stale: %s)',async stale=>{
 const user=userEvent.setup();
 const run={id:'r',question:'Check body evidence',status:'completed'};
 vi.spyOn(globalThis,'fetch').mockImplementation(async(url)=>{
  if(url==='/session')return reply({username:'researcher'});
  if(url==='/projects')return reply([project]);
  if(url.endsWith('/sources'))return reply([]);
  if(url.endsWith('/runs'))return reply([run]);
  if(url.endsWith('/stream'))return new Response('event: done\ndata: {"status":"completed"}\n\n');
  if(url.endsWith('/runs/r'))return reply(run);
  if(url.endsWith('/report'))return reply({summary:'No automatic verdict',outdated_sources:stale?['s']:[],
    citations:[],limitations:[],markdown:'# Report',retrieval:{paired_body_results:[
     {source_id:'s',citation:'S1',quote:'Exact software test fixture',start_offset:4,end_offset:31,archive_sha256:'a'.repeat(64)}
    ]}});
  throw new Error('Unexpected endpoint '+url);
 });
 render(<App/>);
 await user.type(screen.getByLabelText('Access token'),'x'.repeat(32));
 await user.click(screen.getByRole('button',{name:/Open workspace/}));
 await user.click(await screen.findByRole('button',{name:run.question}));
 await screen.findByText('No automatic verdict');
 const heading=screen.queryByRole('heading',{name:'Paired measurements for verification'});
 if(stale) expect(heading).toBeNull();
 else {
   expect(heading).toBeTruthy();
   expect(screen.getByText('Exact software test fixture')).toBeTruthy();
 }
});
