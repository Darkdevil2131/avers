// Events from different research branches can interleave in the same run.
export function researchActivity(events, running) {
  let catalogue = false, abstracts = false, database = false;
  const documents = new Set();
  if (running) {
    for (const {stage, payload = {}} of events) {
      switch (stage) {
        case 'plan':
          catalogue = abstracts = database = false;
          documents.clear();
          break;
        case 'external_search_started': catalogue = true; break;
        case 'abstract_search_started': abstracts = true; break;
        case 'external_search_completed':
        case 'external_search_failed': catalogue = false; break;
        case 'abstract_search_completed': abstracts = false; break;
        case 'spider_fetch': documents.add(payload.pmcid); break;
        case 'document_ingested':
        case 'document_rejected': documents.delete(payload.pmcid); break;
        case 'collection_summary':
          catalogue = abstracts = false;
          documents.clear();
          break;
        case 'retrieval_started': database = true; break;
        case 'passages_loaded':
        case 'memory_retrieval':
        case 'retrieve': database = false; break;
      }
    }
  }
  return {collecting: catalogue || abstracts || documents.size > 0, querying: database, documents: [...documents]};
}
