import gzip
import http.client
import json
import copy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re
from .documents import (ConflictingLicense, DocumentIdentityError, DocumentLimitError, UnsupportedLicense,
                        parse_bioc, parse_jats, parse_pmc_record)
from .study_identifiers import DOI, study_identifier
from .source_rights import ROUTES, rights_snapshot
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from defusedxml.common import DefusedXmlException

ENDPOINT = ROUTES["europe_search"].endpoint  # Used by the public follow-up development script.
NCBI_DEFAULT_COOLDOWN = 15
BIOC_TIMEOUT = 20
DOI_INDEX_TIMEOUT = 12


class ProviderError(Exception):
    def __init__(self, message, *, attempts=None):
        super().__init__(message)
        self.attempts = attempts or []


class NCBICooldown(ProviderError):
    def __init__(self, remaining):
        super().__init__("NCBI requested a pause before further requests")
        self.remaining = remaining


def retry_after_seconds(headers):
    """Parse the provider's delay without logging the raw response header."""
    value = (headers.get("Retry-After", "") if headers else "").strip()
    if not value:
        return None
    if value.isascii() and value.isdecimal():
        return int(value) if len(value) <= 8 else 100_000_000
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return None
        return max(0, (date - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def fulltext_failure(provider, error):
    """Classify failures without exposing remote payloads or exception messages."""
    if isinstance(error, UnsupportedLicense):
        reason = 'unsupported_license'
    elif isinstance(error, DocumentIdentityError):
        reason = 'identity_mismatch'
    elif isinstance(error, DocumentLimitError):
        reason = 'content_limit'
    elif isinstance(error, NCBICooldown):
        return {'provider': provider, 'reason': 'rate_limited', 'retry_after_seconds': error.remaining}
    elif isinstance(error, urllib.error.HTTPError):
        if error.code == 404:
            reason = 'not_found'
        elif error.code == 429:
            reason = 'rate_limited'
        elif error.code in (502, 503, 504):
            reason = 'upstream_unavailable'
        elif error.code in (401, 403):
            reason = 'access_denied'
        else:
            reason = 'http_error'
    elif isinstance(error, TimeoutError):
        reason = 'timeout'
    elif isinstance(error, urllib.error.URLError):
        reason = 'timeout' if isinstance(error.reason, TimeoutError) else 'network_error'
    elif isinstance(error, OSError):
        reason = 'network_error'
    elif isinstance(error, ProviderError):
        reason = 'redirect_blocked'
    elif isinstance(error, (ValueError, TypeError, KeyError, AttributeError, SyntaxError, DefusedXmlException)):
        reason = 'invalid_or_unreadable_content'
    else:
        reason = 'processing_error'
    result = {'provider': provider, 'reason': reason}
    if reason in {'rate_limited', 'upstream_unavailable'}:
        delay = retry_after_seconds(error.headers)
        if delay is not None:
            result['retry_after_seconds'] = delay
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        raise ProviderError("The source redirected the request")


class EuropePMC:
    concurrent_fulltext = True
    def __init__(self):
        self.lock = threading.Lock()
        self.oai_lock = threading.Lock()
        self.pacing_lock = threading.Lock()
        self.bioc_retry_lock = threading.Lock()
        self.last_request = {'europe': 0.0, 'ncbi': 0.0}
        self.ncbi_resume = 0.0
        self.cache = {}
        self.opener = urllib.request.build_opener(NoRedirect())

    def pace_request(self, provider):
        # Serialize starts per provider, while allowing earlier requests to finish
        # independently. The collector bounds simultaneous document tasks.
        with self.pacing_lock:
            now = time.monotonic()
            if provider == 'ncbi' and now < self.ncbi_resume:
                raise NCBICooldown(self.ncbi_resume - now)
            delay = 1.0 - (now - self.last_request[provider])
            if delay > 0:
                time.sleep(delay)
            self.last_request[provider] = time.monotonic()

    def open_ncbi(self, request, timeout):
        self.pace_request('ncbi')
        try:
            return self.opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            delay = retry_after_seconds(error.headers) if error.code in {429, 503} else None
            if error.code == 429 or delay is not None:
                pause = NCBI_DEFAULT_COOLDOWN if delay is None else max(1, delay)
                with self.pacing_lock:
                    self.ncbi_resume = max(self.ncbi_resume, time.monotonic() + pause)
            raise

    def search_titles(self, query):
        return self.search(query, require_titles=True)

    def search_with_provenance(self, query, limit=8):
        return self.search(query, limit, with_provenance=True)

    def search(self, query, limit=8, *, require_titles=False, with_provenance=False):
        if not isinstance(query, str) or not query.strip() or len(query) > 2000:
            raise ProviderError("Search query must contain 1–2000 characters")
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ProviderError("Search limit must be an integer from 1 to 10")
        key = (query, limit)
        with self.lock:
            cached = self.cache.get(key)
            if cached and time.monotonic() - cached[0] < 300:
                records = copy.deepcopy(cached[1])
                return (records, {'provider': 'Europe PMC', 'fallback_used': False}) if with_provenance else records
            self.pace_request('europe')
            params = {"query": query, "format": "json", "pageSize": min(limit, 10), "resultType": "lite"}
            request = urllib.request.Request(ROUTES["europe_search"].url(params), headers={"User-Agent": "ARES/0.2"})
            try:
                with self.opener.open(request, timeout=15) as response:
                    raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ProviderError("Source response exceeded the 2 MB budget")
                records = json.loads(raw)["resultList"]["result"]
                if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
                    raise ValueError("Invalid search result structure")
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, ProviderError) as exc:
                if require_titles and isinstance(exc, (OSError, http.client.HTTPException)):
                    return self.ncbi_titles(query, limit)
                if require_titles:
                    raise ProviderError('Europe PMC title search is unavailable') from exc
                records = self.ncbi_search(query,limit)
                if with_provenance:
                    return records, {'provider': 'NCBI PMC', 'fallback_used': True,
                                     'primary_status': 'unavailable_or_invalid_response'}
                return records
            results = []
            for record in records[:limit]:
                source_id = str(record.get("id") or "")
                source = str(record.get("source") or "MED")
                title = record.get("title")
                if not isinstance(title, str):continue
                title = title.strip()
                if not source_id or not title:
                    continue
                url = "https://europepmc.org/article/" + urllib.parse.quote(source, safe="") + "/" + urllib.parse.quote(source_id, safe="")
                # Only bibliographic metadata is stored automatically. Article rights vary.
                text = title + "\n" + str(record.get("authorString", "")) + "\n" + str(record.get("firstPublicationDate", ""))
                results.append({
                    "publication_date": record.get("firstPublicationDate"),
                    "url": url, "title": title, "text": text[:100000],
                    "study_id": record.get("doi") if isinstance(record.get("doi"),str) and record['doi'] else url,
                    "license_status": "bibliographic metadata; article rights require review",
                    "document": {"source_rights": rights_snapshot("europepmc_metadata")},
                    "origin": "europepmc_metadata", "pmcid": record.get("pmcid") if isinstance(record.get("pmcid"),str) and re.fullmatch(r"PMC[0-9]{1,12}",record['pmcid']) else None,
                    "is_open_access": record.get("isOpenAccess") == "Y",
                })
            self.cache[key] = (time.monotonic(), copy.deepcopy(results))
            if len(self.cache) > 100:
                self.cache.pop(next(iter(self.cache)))
            return (results, {'provider': 'Europe PMC', 'fallback_used': False}) if with_provenance else results

    def table_archive(self, pmcid):
        """Fetch one canonical XML original, never falling back to another text copy."""
        if not isinstance(pmcid, str) or not re.fullmatch(r"PMC[0-9]{1,12}", pmcid):
            raise ProviderError("Invalid PMC identifier")
        try:
            return self.pmc_record(pmcid)
        except (OSError, http.client.HTTPException, ValueError, SyntaxError, DefusedXmlException, ProviderError) as error:
            raise ProviderError("Structured article archive unavailable.",
                                attempts=[fulltext_failure("NCBI PMC OAI", error)]) from error

    def fulltext_from_archive(self, pmcid):
        return self.fulltext(pmcid, archive_first=True)

    def fulltext(self, pmcid, *, archive_first=False):
        if not isinstance(pmcid,str) or not re.fullmatch(r"PMC[0-9]{1,12}",pmcid):
            raise ProviderError("Invalid PMC identifier")
        attempts = []
        if archive_first:
            try:
                return self.pmc_record(pmcid)
            except (OSError, http.client.HTTPException, ValueError, SyntaxError, DefusedXmlException, ProviderError) as error:
                attempts.append(fulltext_failure('NCBI PMC OAI', error))
                if attempts[-1]['reason'] in {'unsupported_license', 'identity_mismatch', 'content_limit'}:
                    raise ProviderError('PMC archive did not meet the reuse or identity requirements.',
                                        attempts=attempts) from error
        self.pace_request('europe')
        url = ROUTES["europe_archive"].url(pmcid=pmcid)
        try:
            with self.opener.open(urllib.request.Request(url,headers={"User-Agent":"ARES/0.3"}),timeout=15) as response:
                raw=response.read(4_000_001)
            result = parse_jats(raw,pmcid)
            if attempts:
                result['document']['fulltext_attempts'] = attempts + [{'provider': 'Europe PMC', 'reason': 'collected'}]
            return result
        except Exception as primary:
            attempts.append(fulltext_failure('Europe PMC', primary))
            if isinstance(primary, ConflictingLicense):
                raise ProviderError('The article supplied an unsupported or conflicting reuse declaration.',
                                    attempts=attempts) from primary
            # An independent approved public API, not an arbitrary webpage scraper.
            try:
                result = self.bioc_document(pmcid, attempts)
                result['document']['primary_provider_error']=type(primary).__name__
                result['document']['fulltext_attempts'] = attempts + [{'provider':'NCBI BioC','reason':'collected'}]
                return result
            except Exception as fallback:
                attempts.append(fulltext_failure('NCBI BioC', fallback))
                if not archive_first and attempts[-1]['reason'] in {'invalid_or_unreadable_content', 'not_found', 'identity_mismatch'}:
                    try:
                        result = self.pmc_record(pmcid)
                    except (OSError, http.client.HTTPException, ValueError, SyntaxError, DefusedXmlException, ProviderError) as archive_error:
                        attempts.append(fulltext_failure('NCBI PMC OAI', archive_error))
                    else:
                        result['document']['fulltext_attempts'] = attempts + [{'provider': 'NCBI PMC OAI', 'reason': 'collected'}]
                        return result
                raise ProviderError('Full text could not be collected from the available providers.', attempts=attempts) from fallback

    def bioc_document(self, pmcid, attempts):
        request = urllib.request.Request(ROUTES["ncbi_bioc"].url(pmcid=pmcid),
                                         headers={'User-Agent': 'ARES/0.4'})
        deadline = time.monotonic() + BIOC_TIMEOUT
        try:
            with self.open_ncbi(request, BIOC_TIMEOUT) as response:
                raw = response.read(4_000_001)
        except urllib.error.HTTPError as error:
            if error.code != 429 or not self.bioc_retry_lock.acquire(blocking=False):
                raise
            try:
                with self.pacing_lock:
                    resume = self.ncbi_resume
                if deadline - resume < 2:
                    raise
                attempts.append(fulltext_failure('NCBI BioC', error))
                time.sleep(max(0, resume - time.monotonic()))
                remaining = deadline - time.monotonic()
                if remaining < 1:
                    raise TimeoutError("BioC retry window expired")
                with self.open_ncbi(request, remaining) as response:
                    raw = response.read(4_000_001)
            finally:
                self.bioc_retry_lock.release()
        return parse_bioc(raw, pmcid)

    def pmc_record(self, pmcid):
        params = {'verb': 'GetRecord', 'metadataPrefix': 'pmc',
                  'identifier': 'oai:pubmedcentral.nih.gov:' + pmcid[3:]}
        request = urllib.request.Request(ROUTES["ncbi_oai"].url(params),
                                         headers={'User-Agent': 'ARES/0.5', 'Accept-Encoding': 'gzip'})
        with self.oai_lock:
            with self.open_ncbi(request, timeout=12) as response:
                if response.headers.get('Content-Encoding', '').casefold() == 'gzip':
                    with gzip.GzipFile(fileobj=response) as stream:
                        raw = stream.read(4_000_001)
                else:
                    raw = response.read(4_000_001)
        return parse_pmc_record(raw, pmcid)

    def resolve_pmcid(self, doi):
        """Resolve one catalogue DOI through NCBI's official identifier converter."""
        doi = study_identifier(doi)
        if not doi or not DOI.fullmatch(doi) or len(doi) > 250 or ',' in doi:
            return None
        params = {'ids': doi, 'idtype': 'doi', 'format': 'json', 'tool': 'ares'}
        url = ROUTES["ncbi_id"].url(params)
        try:
            with self.open_ncbi(urllib.request.Request(url, headers={'User-Agent': 'ARES/0.5'}), timeout=8) as response:
                raw = response.read(65_537)
            if len(raw) > 65_536:
                raise ValueError('Identifier response over budget')
            result = json.loads(raw)
            records = result['records']
            if result['status'] != 'ok' or not isinstance(records, list) or len(records) > 1:
                raise ValueError('Invalid identifier response')
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, ProviderError) as exc:
            raise ProviderError('PMC identifier lookup unavailable',
                                attempts=[fulltext_failure('NCBI PMC ID Converter', exc)]) from exc
        if records and isinstance(records[0], dict):
            record = records[0]
            pmcid = record.get('pmcid')
            returned_doi = record.get('doi')
            if (isinstance(returned_doi, str) and study_identifier(returned_doi) == doi and isinstance(pmcid, str)
                    and re.fullmatch(r'PMC[0-9]{1,12}', pmcid)):
                return pmcid

    def resolve_pmcid_with_provenance(self, doi, *, stopped):
        """Resolve one DOI with at most one alternative catalogue transport."""
        primary = 'NCBI PMC ID Converter'
        secondary = 'Europe PMC DOI index'
        try:
            pmcid = self.resolve_pmcid(doi)
        except ProviderError as error:
            doi = study_identifier(doi)
            # Quoted query syntax is fixed. Unusual DOI suffixes stay on the
            # official ID converter path; no query operators are interpolated.
            if (stopped() or not re.fullmatch(r"10\.[0-9]{4,9}/[a-z0-9._;()/:-]+", doi)
                    or len(doi) > 250 or not error.attempts
                    or 'retry_after_seconds' in error.attempts[-1]
                    or error.attempts[-1]['reason'] not in {'timeout', 'network_error', 'upstream_unavailable'}):
                raise
            try:
                pmcid = self.europe_pmc_id(doi)
            except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, ProviderError) as fallback:
                attempts = error.attempts + [fulltext_failure(secondary, fallback)]
                raise ProviderError('PMC identifier lookup unavailable', attempts=attempts) from fallback
            attempts = error.attempts + [{'provider': secondary, 'reason': 'mapped' if pmcid else 'not_mapped'}]
            return pmcid, {'provider': secondary, 'attempts': attempts}
        return pmcid, {'provider': primary}

    def europe_pmc_id(self, doi):
        """Accept a unique, open-access PMCID from an exact DOI metadata query."""
        params = {'query': f'DOI:"{doi}"', 'format': 'json', 'pageSize': 3, 'resultType': 'lite'}
        request = urllib.request.Request(ROUTES["europe_search"].url(params), headers={'User-Agent': 'ARES/0.5'})
        self.pace_request('europe')
        with self.opener.open(request, timeout=DOI_INDEX_TIMEOUT) as response:
            raw = response.read(65_537)
        if len(raw) > 65_536:
            raise ValueError('Identifier response over budget')
        result = json.loads(raw)
        records = result['resultList']['result']
        hits = result['hitCount']
        if (type(hits) is not int or not isinstance(records, list) or hits != len(records)
                or len(records) > 3 or any(not isinstance(record, dict) for record in records)):
            raise ValueError('Incomplete or invalid DOI metadata response')
        matches = []
        for record in records:
            returned_doi, pmcid = record.get('doi'), record.get('pmcid')
            if (isinstance(returned_doi, str) and study_identifier(returned_doi) == doi
                    and isinstance(pmcid, str) and re.fullmatch(r'PMC[0-9]{1,12}', pmcid)):
                matches.append((pmcid, record.get('isOpenAccess') == 'Y'))
        ids = {pmcid for pmcid, _ in matches}
        if len(ids) == 1 and any(is_open for _, is_open in matches):
            return next(iter(ids))

    def ncbi_titles(self, query, limit):
        records = self.ncbi_search(query, limit)
        if not records:
            return []
        ids = [r['pmcid'][3:] for r in records]
        params = {'db': 'pmc', 'id': ','.join(ids), 'retmode': 'json'}
        request = urllib.request.Request(ROUTES["ncbi_titles"].url(params),
                                         headers={'User-Agent': 'ARES/0.5'})
        try:
            with self.open_ncbi(request, timeout=10) as response:
                raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError('Title response too large')
            items = json.loads(raw)['result']
            titles = []
            for record, uid in zip(records, ids):
                item = items[uid]
                title = item['title']
                if str(item['uid']) != uid or not isinstance(title, str) or not title.strip():
                    raise ValueError('Missing or mismatched title')
                titles.append(dict(record, title=title.strip(), text=title.strip(), origin='ncbi_summary_metadata',
                                   document={'source_rights': rights_snapshot('ncbi_summary_metadata')}))
            return titles
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, ProviderError) as exc:
            raise ProviderError('Literature title search is unavailable') from exc

    def ncbi_search(self,query,limit):
        params = {'db':'pmc','term':query+' AND open access[filter]','retmode':'json','retmax':min(limit,10)}
        try:
            request=urllib.request.Request(ROUTES["ncbi_search"].url(params),headers={'User-Agent':'ARES/0.4'})
            with self.open_ncbi(request,timeout=20) as response:raw=response.read(1_000_001)
            if len(raw)>1_000_000:raise ValueError('Search response over budget')
            identifiers=json.loads(raw)['esearchresult']['idlist']
            if not isinstance(identifiers,list):raise ValueError('Invalid identifier list')
            return [{'pmcid':'PMC'+identifier,'is_open_access':True,'title':'Open-access candidate PMC'+identifier,
                     'text':'NCBI PMC search record '+identifier,'url':'https://pmc.ncbi.nlm.nih.gov/articles/PMC'+identifier+'/',
                     'study_id':'PMC'+identifier,'license_status':'Bibliographic identifier; full-text license requires checking',
                     'origin':'ncbi_metadata', 'document': {'source_rights': rights_snapshot('ncbi_metadata')}}
                    for identifier in identifiers[:limit] if isinstance(identifier,str) and re.fullmatch(r'\d{1,12}',identifier)]
        except Exception as exc:raise ProviderError('Both metadata search APIs are unavailable') from exc
