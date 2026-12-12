"""Code-owned scholarly source routes and auditable rights decisions.

A catalogue record is only a discovery lead. Source rights and scientific
eligibility are separate: a reuse licence never verifies a claim or independence.
"""
from dataclasses import dataclass
from enum import StrEnum
import re
from types import MappingProxyType
from urllib.parse import urlencode


POLICY_VERSION = "scholarly-source-rights-v1"
ALLOWED_LICENSE = re.compile(
    r"https?://creativecommons.org/(?:licenses/(?:by|by-sa)/[134]\.0|publicdomain/zero/1\.0)/?", re.I
)
BIOC_LICENSES = frozenset({"CC BY", "CC BY-SA", "CC0"})
CROSSREF_ABSTRACT_LICENSE = "https://creativecommons.org/licenses/by/4.0/"


class Content(StrEnum):
    METADATA = "metadata_only"
    ABSTRACT = "abstract_only"
    ARCHIVE = "licensed_original"


@dataclass(frozen=True, slots=True)
class Route:
    provider: str
    endpoint: str
    content: Content
    basis: str
    origin: str | None = None
    pmcid_slot: bool = False

    def url(self, params=None, *, pmcid=None):
        if self.pmcid_slot:
            if not isinstance(pmcid, str) or not re.fullmatch(r"PMC[0-9]{1,12}", pmcid):
                raise ValueError("Invalid PMC identifier for a source route")
            endpoint = self.endpoint.format(pmcid=pmcid)
        else:
            if pmcid is not None:
                raise ValueError("This source route does not take a path identifier")
            endpoint = self.endpoint
        return endpoint + ("?" + urlencode(params) if params else "")


ROUTES = MappingProxyType({
    "europe_search": Route("Europe PMC", "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                           Content.METADATA, "catalogue_fields_only", "europepmc_metadata"),
    "europe_archive": Route("Europe PMC", "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML",
                            Content.ARCHIVE, "article_level_jats_licence", "europepmc_fulltext", True),
    "ncbi_search": Route("NCBI E-Utilities", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                         Content.METADATA, "catalogue_fields_only", "ncbi_metadata"),
    "ncbi_titles": Route("NCBI E-Utilities", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                         Content.METADATA, "catalogue_fields_only", "ncbi_summary_metadata"),
    "ncbi_id": Route("NCBI PMC ID Converter", "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/",
                     Content.METADATA, "identifier_only"),
    "ncbi_oai": Route("NCBI PMC OAI", "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/",
                      Content.ARCHIVE, "article_level_jats_licence", "ncbi_oai_fulltext"),
    "ncbi_bioc": Route("NCBI BioC", "https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/pmcoa.cgi/BioC_json/{pmcid}/unicode",
                       Content.ARCHIVE, "article_level_bioc_licence", "ncbi_bioc_fulltext", True),
    "crossref": Route("Crossref", "https://api.crossref.org/works",
                      Content.ABSTRACT, "publisher_deposit_active_open_vor", "crossref_abstract"),
})
BY_ORIGIN = MappingProxyType({route.origin: route for route in ROUTES.values() if route.origin is not None})
ARCHIVE_ORIGINS = frozenset(key for key, route in BY_ORIGIN.items() if route.content == Content.ARCHIVE)


def rights_snapshot(origin, *, licence=None, version=None):
    """Called only after the provider parser establishes this route's reuse basis."""
    route = BY_ORIGIN[origin]
    if route.content == Content.ARCHIVE:
        allowed = (isinstance(licence, str) and licence in BIOC_LICENSES if origin == "ncbi_bioc_fulltext"
                   else isinstance(licence, str) and ALLOWED_LICENSE.fullmatch(licence) is not None)
    elif route.content == Content.ABSTRACT:
        allowed = licence == CROSSREF_ABSTRACT_LICENSE and version == "vor"
    else:
        allowed = licence is None
    if not allowed:
        raise ValueError("A rights snapshot requires the registered reuse basis")
    return {
        "policy": POLICY_VERSION,
        "provider": route.provider,
        "content": route.content.value,
        "reuse_basis": route.basis,
        "licence": licence,
        "version": version,
        "version_basis": ({"crossref_abstract": "content_version", "ncbi_oai_fulltext": "archive_datestamp"}
                          .get(origin) if version is not None else None),
        "publication_status": "not_checked",
    }


def validated_snapshot(origin, recorded, *, licence=None):
    """Present only recognized parser receipts, never user-provided rights claims."""
    if origin not in BY_ORIGIN or not isinstance(recorded, dict):
        return None
    version = recorded.get("version")
    if version is not None and (not isinstance(version, str) or len(version) > 40):
        return None
    try:
        expected = rights_snapshot(origin, licence=licence, version=version)
    except (ValueError, TypeError):
        return None
    return expected if recorded == expected else None
