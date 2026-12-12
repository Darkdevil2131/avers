import hashlib
import base64
import re
from urllib.parse import urlsplit
from defusedxml import ElementTree as ET

from .source_rights import ALLOWED_LICENSE, BIOC_LICENSES, rights_snapshot
# A subset of Europe PMC documents declares this external JATS DTD. Remove
# only its declaration; the parser still forbids all DTDs and entity declarations.
JATS_EXTERNAL_DOCTYPE = re.compile(
    rb'\A((?:\xef\xbb\xbf)?\s*(?:<\?xml\s+[^?]*\?>\s*)?)'
    rb'<!DOCTYPE\s+article\s+PUBLIC\s+"-//NLM//DTD JATS [^"<>\[\]]{1,250}"\s+'
    rb'"JATS-[A-Za-z0-9._-]+\.dtd"\s*>\s*',
)


class UnsupportedLicense(ValueError):
    pass


class ConflictingLicense(UnsupportedLicense):
    """An affirmative unsupported or inconsistent licence; not a missing record."""


class DocumentLimitError(ValueError):
    pass


class DocumentIdentityError(ValueError):
    pass


def _text(node):
    return ' '.join(''.join(node.itertext()).split()) if node is not None else ''


def _jats_tables(parts):
    """Preserve physical rows and span attributes for explicit JATS HTML-style tables."""
    tables = []
    cells_left = 2000
    for part in parts:
        for wrapper in part.iter('table-wrap'):
            table = wrapper.find('table')
            if table is None:
                continue
            rows = []
            for row in table.findall('tr') + [
                row for group in table if group.tag in {'thead', 'tbody', 'tfoot'}
                for row in group.findall('tr')
            ]:
                if cells_left <= 0:
                    break
                cells = []
                for cell in row:
                    if cell.tag not in {'td', 'th'}:
                        continue
                    if cells_left <= 0:
                        break
                    value = _text(cell)
                    cells.append({
                        'text': value[:2000], 'text_truncated': len(value) > 2000,
                        'header': cell.tag == 'th',
                        'rowspan': cell.get('rowspan', '1')[:20],
                        'colspan': cell.get('colspan', '1')[:20],
                    })
                    cells_left -= 1
                if cells:
                    rows.append(cells)
            if rows:
                tables.append({
                    'id': wrapper.get('id'), 'label': _text(wrapper.find('label'))[:200],
                    'caption': _text(wrapper.find('caption'))[:2000], 'rows': rows,
                })
            if len(tables) >= 20 or cells_left <= 0:
                return tables, True
    return tables, False


def parse_jats(raw: bytes, pmcid: str):
    if len(raw)>4_000_000:
        raise DocumentLimitError('XML exceeds 4 MB budget')
    parse_input = JATS_EXTERNAL_DOCTYPE.sub(rb'\1', raw, count=1)
    root=ET.fromstring(parse_input, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    return _article_document(raw, pmcid, root)


def parse_pmc_record(raw, pmcid):
    """Validate the OAI envelope and preserve the exact received XML for replay."""
    if len(raw) > 4_000_000:
        raise DocumentLimitError('XML exceeds 4 MB budget')
    envelope = ET.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    ns = '{http://www.openarchives.org/OAI/2.0/}'
    if envelope.tag != ns + 'OAI-PMH':
        raise DocumentIdentityError('Unexpected OAI envelope')
    records = envelope.findall(f'{ns}GetRecord/{ns}record')
    if len(records) != 1:
        raise DocumentIdentityError('Expected a single PMC record')
    header = records[0].find(ns + 'header')
    if (header is None or header.get('status') == 'deleted'
            or header.findtext(ns + 'identifier') != 'oai:pubmedcentral.nih.gov:' + pmcid[3:]):
        raise DocumentIdentityError('PMC record identity mismatched')
    metadata = records[0].find(ns + 'metadata')
    if metadata is None or len(metadata) != 1:
        raise ValueError('No single article in PMC record')
    article = metadata[0]
    prefix, _, name = article.tag.rpartition('}')
    if name != 'article':
        raise ValueError('Expected JATS article')
    if prefix:
        namespace = prefix + '}'
        for node in article.iter():
            if node.tag.startswith(namespace):
                node.tag = node.tag[len(namespace):]
    result = _article_document(raw, pmcid, article)
    result.update(origin='ncbi_oai_fulltext', url=f'https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/')
    version = header.findtext(ns + 'datestamp')
    if not (isinstance(version, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)?", version)):
        version = None
    result['document'].update(original_format='oai_pmh_jats', envelope_identity='matched',
                              source_rights=rights_snapshot('ncbi_oai_fulltext',
                                                           licence=result['license_status'], version=version))
    return result


def _mast_data_locations(root):
    """Record publisher pointers, not downloaded datasets or evidence judgments."""
    locations = []
    seen = set()
    for section in root.findall("./back//notes") + root.findall("./body//sec") + root.findall("./back//sec"):
        kind = (section.get("notes-type") or section.get("sec-type") or "").casefold()
        heading = _text(section.find("title")).casefold()
        if kind != "data-availability" and heading != "data availability":
            continue
        for number, paragraph in enumerate(section.findall("./p"), 1):
            text = _text(paragraph)
            direct = set(re.findall(r"\bJWST\s+program(?:me)?\s+(?:ERS\s+|GO\s+)?(\d{1,6})\b", text, re.I))
            expanded = set(re.findall(
                r"\bJWST\s+(?:data|observations)\s+were\s+(?:collected|obtained|taken)\s+"
                r"(?:through|under|as\s+part\s+of)\s+(?:the\s+)?General\s+Observer\s+"
                r"program(?:me)?\s+(\d{1,6})\b(?!\.\d)", text, re.I))
            programmes = direct | expanded
            # Papers listing several telescopes in one paragraph may attach
            # unrelated observation IDs to the others. The expanded wording
            # identifies only the programme, not a visit or exposure.
            observations = (set(re.findall(r"\bobservation\s*#\s*(\d{1,6})\b", text, re.I))
                            if direct and not expanded else set())
            for link in paragraph.iter("ext-link"):
                href = link.get("{http://www.w3.org/1999/xlink}href", "")
                # Non-networking parser. Only an exact official HTTPS origin
                # with no credentials, port or query is eligible in this slice.
                try:
                    u = urlsplit(href)
                except ValueError:
                    continue
                if (u.scheme != "https" or u.netloc != "mast.stsci.edu" or u.query
                        or len(href) > 500 or re.search(r"[\x00-\x20\x7f\\]", href)):
                    continue
                key = (href, next(iter(programmes)) if len(programmes) == 1 else None,
                       next(iter(observations)) if len(observations) == 1 else None)
                if key in seen:
                    continue
                seen.add(key)
                locations.append({"archive": "MAST", "url": href, "section": "Data availability",
                                  "section_id": section.get("id"), "paragraph": number,
                                  "programme": key[1], "observation": key[2],
                                  "reuse_status": "unverified"})
                if len(locations) >= 4:
                    return locations
    return locations


_LINK = "{http://www.w3.org/1999/xlink}href"
_ALI_LICENSE_REF = "{http://www.niso.org/schemas/ali/1.0/}license_ref"


def _licence_links(node):
    return (node.attrib[key] for key in ("href", _LINK) if key in node.attrib)


def _jats_licence(root):
    """Prefer authoritative article licence declarations to links in licence prose."""
    licences = root.findall('./front/article-meta/permissions/license')
    declared = [url for node in licences for url in _licence_links(node)]
    declared += [(node.text or "").strip() for licence in licences
                 for node in licence.iter(_ALI_LICENSE_REF)]
    if declared:
        # An explicit restrictive/unknown declaration cannot be overwritten
        # by an incidental CC link in its prose, figure or supplement.
        if any(not ALLOWED_LICENSE.fullmatch(url) for url in declared):
            raise ConflictingLicense("Main-article reuse declaration is unsupported or conflicting.")
        eligible = declared
    else:
        # Some publisher JATS puts the only licence URL inside licence-p.
        # Limit the legacy representation to links explicitly marked as such.
        links = [url for node in licences for link in node.findall("./license-p//ext-link")
                 for url in _licence_links(link)]
        # Also accept the direct child ext-link used by legacy archive JATS.
        links += [url for node in licences for link in node.findall("./ext-link")
                  for url in _licence_links(link)]
        eligible = [url for url in links if ALLOWED_LICENSE.fullmatch(url)]
    unique = {urlsplit(url).path.casefold().rstrip("/") for url in eligible}
    if len(unique) > 1:
        raise ConflictingLicense("The article gives conflicting full-text licences.")
    if not unique:
        raise UnsupportedLicense("Full-text licence is missing or unsupported.")
    return eligible[0]


def _article_document(raw, pmcid, root):
    text = _text
    reported_ids = [text(node) for node in root.findall('./front/article-meta/article-id')
                    if node.get('pub-id-type', '').lower() in {'pmc', 'pmcid'}]
    normalized_ids = []
    for value in reported_ids:
        match = re.fullmatch(r'(?:PMC)?([0-9]{1,12})', value, re.I)
        if not match:
            raise DocumentIdentityError('Invalid article PMC identifier')
        normalized_ids.append('PMC' + match.group(1))
    if any(identifier != pmcid for identifier in normalized_ids):
        raise DocumentIdentityError('Article PMC identifier does not match the requested document')
    identity_status = 'matched' if normalized_ids else 'not_reported'
    license_url = _jats_licence(root)
    title = text(root.find('./front/article-meta/title-group/article-title'))
    if not title:
        title = text(root.find('./front/article-meta/article-title')) or pmcid
    chunks=[];locations=[];offset=0
    # Preserve normalized section text with location paths; original XML hash accompanies it.
    parts = root.findall('./front/article-meta/abstract') + root.findall('./body')
    for part in parts:
        for node in part.iter():
            if node.tag not in {'p','table-wrap'}:continue
            value=text(node)
            if not value:continue
            if offset+len(value)>250000:raise DocumentLimitError('Article exceeds 250000-character ingestion limit')
            chunks.append(value);locations.append({'id':node.get('id'),'kind':node.tag,'section':part.tag,'start':offset,'end':offset+len(value)})
            offset+=len(value)+2
    if not chunks:raise ValueError('No article body or abstract text')
    doi=next((text(n) for n in root.findall('./front/article-meta/article-id') if n.get('pub-id-type')=='doi'),None)
    refs=[]
    for node in root.findall('.//ref//pub-id'):
        if node.get('pub-id-type')=='pmcid' and re.fullmatch(r'PMC\d+',text(node)):refs.append(text(node))
    tables, tables_bounded = _jats_tables(parts + root.findall("./floats-group"))
    data_locations = _mast_data_locations(root)
    return {'title':title,'text':'\n\n'.join(chunks),'url':f'https://europepmc.org/articles/{pmcid}',
            'study_id':doi or pmcid,'license_status':license_url,'origin':'europepmc_fulltext',
            'document':{'original_sha256':hashlib.sha256(raw).hexdigest(),'original_xml_base64':base64.b64encode(raw).decode('ascii'),'locations':locations,'references':list(dict.fromkeys(refs))[:20], 'license':license_url,
                        'tables': tables, 'tables_bounded': tables_bounded,
                        'source_rights': rights_snapshot('europepmc_fulltext', licence=license_url),
                        'data_locations': data_locations,
                        'identity_status': identity_status, 'requested_pmcid': pmcid}}

def parse_bioc(raw: bytes, pmcid: str):
    import json
    if len(raw)>4_000_000:raise DocumentLimitError('BioC exceeds 4 MB budget')
    collections=json.loads(raw)
    if not isinstance(collections,list):raise ValueError('Unexpected BioC collection')
    documents=[d for collection in collections for d in collection.get('documents',[]) if d.get('id')==pmcid]
    if len(documents)!=1:raise DocumentIdentityError('BioC document identity mismatch')
    document=documents[0]
    license_name=document.get('infons',{}).get('license','').strip().upper()
    if license_name not in BIOC_LICENSES:raise UnsupportedLicense('Unsupported BioC reuse license')
    chunks=[];locations=[];offset=0;title=pmcid;doi=None
    for passage in document.get('passages',[]):
        info=passage.get('infons',{});value=passage.get('text','').strip()
        if not isinstance(value,str):raise ValueError('Invalid BioC text')
        if info.get('type')=='front':title=value or title
        doi=doi or info.get('article-id_doi')
        if not value or str(info.get('section_type','')).upper() in {'REF','REFERENCES'}:continue
        if offset+len(value)>250000:raise DocumentLimitError('Article text budget exceeded')
        chunks.append(value);locations.append({'kind':info.get('type','passage'),'section':info.get('section_type'),'source_offset':passage.get('offset'),'start':offset,'end':offset+len(value)})
        offset+=len(value)+2
    if not chunks:raise ValueError('No BioC text passages')
    return {'title':title[:500],'text':'\n\n'.join(chunks),'url':f'https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/',
            'study_id':doi or pmcid,'license_status':license_name+' (NCBI BioC license metadata)','origin':'ncbi_bioc_fulltext',
            'document':{'original_sha256':hashlib.sha256(raw).hexdigest(),'original_format':'bioc_json','original_content_base64':base64.b64encode(raw).decode('ascii'),'license':license_name,'locations':locations,'references':[],
                        'identity_status':'matched', 'requested_pmcid':pmcid,
                        'source_rights': rights_snapshot('ncbi_bioc_fulltext', licence=license_name)}}
