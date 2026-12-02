import {expect, test} from 'vitest';
import {researchActivity} from './researchActivity';

test('parallel fetches stay active until every real branch finishes', () => {
  const events = [];
  const add = (stage, pmcid) => events.push({stage, payload:{pmcid}});
  add('external_search_started'); add('abstract_search_started'); add('retrieval_started');
  add('external_search_completed'); add('spider_fetch','PMC1'); add('spider_fetch','PMC2');
  add('parallel_document_fetch'); add('document_rejected','PMC1');
  expect(researchActivity(events,true)).toEqual({collecting:true,querying:true,documents:['PMC2']});
  add('passages_loaded'); add('abstract_search_completed');
  expect(researchActivity(events,true)).toEqual({collecting:true,querying:false,documents:['PMC2']});
  add('document_ingested','PMC2');
  expect(researchActivity(events,true)).toEqual({collecting:false,querying:false,documents:[]});
  add('retrieval_started'); add('plan');
  expect(researchActivity(events,true).querying).toBe(false);
  add('spider_fetch','PMC3');
  expect(researchActivity(events,false).collecting).toBe(false);
});
