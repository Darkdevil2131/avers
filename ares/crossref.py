"""Read a bounded set of publisher-deposited abstracts through the public Crossref API."""

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

from .providers import NoRedirect, ProviderError
from .source_rights import CROSSREF_ABSTRACT_LICENSE as LICENSE, ROUTES, rights_snapshot

ENDPOINT = ROUTES["crossref"].endpoint
MAX_RESPONSE = 1_000_000
MAX_ABSTRACTS = 4


class AbstractText(HTMLParser):
    """Keep inline markup contiguous, separate JATS paragraphs, ignore tag attributes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag.split(':')[-1] in {'p', 'title', 'sec', 'br'}:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        self.handle_starttag(tag, ())


def plain_text(value):
    if not isinstance(value, str) or len(value) > 32_000:
        return ''
    parser = AbstractText()
    try:
        parser.feed(value)
        parser.close()
    except (ValueError, AssertionError):
        return ''
    return ' '.join(''.join(parser.parts).split())


def active_license(entry, now_ms):
    if not isinstance(entry, dict) or entry.get('content-version') != 'vor':
        return False
    url = entry.get('URL')
    if url not in (LICENSE, LICENSE.replace('https:', 'http:')):
        return False
    start = entry.get('start')
    stamp = start.get('timestamp') if isinstance(start, dict) else None
    return type(stamp) is int and stamp <= now_ms


def licensed_abstract(item, now_ms):
    if not isinstance(item, dict) or item.get('type') != 'journal-article':
        return None
    licenses = item.get('license')
    if not isinstance(licenses, list) or not any(active_license(x, now_ms) for x in licenses):
        return None
    doi = item.get('DOI')
    if not isinstance(doi, str) or not re.fullmatch(r'10\.\d{4,9}/[^\s\x00-\x1f\x7f]{1,240}', doi, re.I):
        return None
    titles = item.get('title')
    title = plain_text(titles[0]) if isinstance(titles, list) and titles else ''
    abstract = plain_text(item.get('abstract'))
    if not title or not 30 <= len(abstract) <= 16_000:
        return None
    creators = []
    authors = item.get('author')
    for author in authors if isinstance(authors, list) else ():
        if isinstance(author, dict):
            name = ' '.join(x.strip() for x in (author.get('given'), author.get('family')) if isinstance(x, str))
            name = name or plain_text(author.get('name'))
            if name:
                creators.append(name)
    return {
        'study_id': doi.casefold(),
        'url': 'https://doi.org/' + urllib.parse.quote(doi, safe='/'),
        'title': title, 'text': abstract, 'origin': 'crossref_abstract',
        'license_status': 'CC BY 4.0 · ' + LICENSE,
        'document': {'provider': 'Crossref', 'kind': 'publisher_abstract', 'authors': creators,
                     'license_url': LICENSE,
                     'source_rights': rights_snapshot('crossref_abstract', licence=LICENSE, version='vor'),
                     'text_processing': 'Markup removed and whitespace normalized.'},
    }


def search_abstracts(question):
    params = {'query.bibliographic': question, 'rows': 12,
              'filter': 'type:journal-article,has-abstract:true,license.url:' + LICENSE,
              'select': 'DOI,type,title,abstract,license,author'}
    url = ROUTES['crossref'].url(params)
    request = urllib.request.Request(url, headers={'User-Agent': 'ARES/0.5 (https://github.com/Darkdevil2131/avers)',
                                                   'Accept': 'application/json'})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ProviderError('Crossref response exceeded its size limit.')
        message = json.loads(raw)
        items = message['message']['items']
        if message.get('status') != 'ok' or not isinstance(items, list):
            raise ValueError('invalid response')
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException, ProviderError) as exc:
        raise ProviderError('Crossref abstract search was unavailable.') from exc
    records = {}
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    for item in items[:12]:
        record = licensed_abstract(item, now_ms)
        if record:
            records.setdefault(record['study_id'], record)
        if len(records) == MAX_ABSTRACTS:
            break
    return list(records.values())
