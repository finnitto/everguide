"""Verify the sources and location of a council-listed burial or cremation venue."""

import math
import re
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field, HttpUrl

from app.candidate_quality import is_valid_uk_postcode, normalise_postcode, normalise_text
from app.overture_publication import lookup_postcodes, postcode_location_reason
from app.website_checks import verify_candidate

CouncilService = Literal["cemetery", "crematorium", "woodland_burial"]
COUNCIL_VENUE_SOURCE = "council_venue"
VENUE_TYPES = ("cemetery", "crematorium", "woodland_burial")
_TERMS = {
    "cemetery": re.compile(r"\b(?:burials?|interments?|new graves?|cemeter(?:y|ies))\b", re.I),
    "crematorium": re.compile(r"\b(?:cremations?|crematori(?:um|a))\b", re.I),
    "woodland_burial": re.compile(r"\b(?:natural|woodland|green) burial\b", re.I),
}
_ACTIVE = re.compile(
    r"\b(?:book(?:ed|ings?)?|arrange|available|fees?|charges?|applications?|interment|offers?|takes? place|provided)\b", re.I
)
_INACTIVE = re.compile(
    r"\b(?:permanently closed|no longer (?:operating|functioning|accepting|providing)|"
    r"closed for (?:burials?|cremations?)|cannot be booked|no (?:new graves|burials|cremations) (?:are )?available)\b", re.I
)


class CouncilServiceEvidence(BaseModel):
    category: CouncilService
    url: HttpUrl
    excerpt: str = Field(min_length=15, max_length=500)


class CouncilVenueInput(BaseModel):
    name: str = Field(min_length=4, max_length=240)
    address_line_1: str = Field(default="", max_length=240)
    town_city: str = Field(min_length=2, max_length=120)
    postcode: str = Field(default="", max_length=12)
    location_url: HttpUrl
    location_excerpt: str = Field(min_length=12, max_length=500)
    map_url: HttpUrl | None = None
    services: list[CouncilServiceEvidence] = Field(min_length=1, max_length=3)


def venue_name_key(name):
    """Ignore service descriptors and word order when comparing local site names."""
    descriptors = {"and", "burial", "cemetery", "crematoria", "crematorium", "green", "ground", "natural", "nbg", "woodland"}
    return tuple(sorted(set(normalise_text(name).split()) - descriptors))


def council_host(url):
    parts = urlsplit(str(url))
    host = parts.hostname or ""
    if (parts.scheme != "https" or not host.endswith(".gov.uk") or parts.username or parts.password
            or parts.port not in (None, 443)):
        raise ValueError("Use an HTTPS local-authority .gov.uk source.")
    return host.removeprefix("www.")


def _has_text(fragment, body):
    return f" {normalise_text(fragment)} " in f" {normalise_text(body)} "


def _named_site(key, text):
    return set(key).issubset(normalise_text(text).split())


def _council_map_point(url, key):
    parts = urlsplit(str(url))
    path = unquote(parts.path)
    name, _, detail = path.removeprefix("/maps/place/").partition("/")
    match = re.search(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)", detail)
    if not match:
        match = re.match(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),", detail)
    if (parts.hostname not in ("www.google.com", "www.google.co.uk") or not path.startswith("/maps/place/")
            or not _named_site(key, name) or not match):
        raise ValueError("The council map link must name the venue and contain a usable point.")
    latitude, longitude = map(float, match.groups())
    return latitude, longitude


def verify_council_venue(payload, *, verifier=verify_candidate, postcode_lookup=lookup_postcodes):
    key = venue_name_key(payload.name)
    if not key or re.search(r"\b(?:pet|animal)\b", payload.name, re.I):
        raise ValueError("Identify a named human burial or cremation venue.")
    authority = council_host(payload.location_url)
    pages = {}

    def official(url):
        url = str(url)
        if council_host(url) != authority:
            raise ValueError("Location and service pages must be on the same authority's site.")
        if url not in pages:
            page = verifier(url, read_council_text=True)
            if (page.get("status") != "reachable" or page.get("robots_allowed") is not True
                    or not page.get("content_sha256") or not page.get("council_text")
                    or council_host(page.get("final_url") or "") != authority):
                raise ValueError("The official page could not be verified.")
            pages[url] = page
        return pages[url]

    location = official(payload.location_url)
    quote = payload.location_excerpt
    postcode = normalise_postcode(payload.postcode)
    venue_entry = any(venue_name_key(item.get("name")) == key and _has_text(payload.address_line_1, item.get("address_text") or "")
                      for item in location.get("place_identity_evidence") or [])
    has_street = bool(payload.address_line_1.strip() and _has_text(payload.address_line_1, quote))
    if (not _has_text(quote, location["council_text"])
            or (not has_street and (payload.address_line_1.strip() or not payload.map_url))
            or not _has_text(payload.town_city, location["council_text"])
            or not (_named_site(key, quote) or _named_site(key, location.get("page_title") or "") or venue_entry)
            or (postcode and (not is_valid_uk_postcode(postcode) or postcode not in normalise_postcode(quote)))):
        raise ValueError("The council venue and location could not be verified together.")

    service_sources = {}
    for evidence in payload.services:
        page = official(evidence.url)
        if evidence.category in service_sources:
            raise ValueError("Provide one source excerpt per service.")
        if (not _has_text(evidence.excerpt, page["council_text"]) or not _TERMS[evidence.category].search(evidence.excerpt)
                or not _ACTIVE.search(evidence.excerpt) or _INACTIVE.search(evidence.excerpt)
                or not (_named_site(key, evidence.excerpt) or _named_site(key, page.get("page_title") or ""))):
            raise ValueError(f"The excerpt does not corroborate an active {evidence.category} service at this venue.")
        service_sources[evidence.category] = {
            "url": page["final_url"], "excerpt": evidence.excerpt, "sha256": page["content_sha256"],
        }

    if not postcode and not payload.map_url:
        raise ValueError("Provide a council-verified postcode or a map link from the official venue page.")
    centre = postcode_lookup([postcode[: -3] + " " + postcode[-3:]]) if postcode else {}
    postcode = postcode[:-3] + " " + postcode[-3:] if postcode else ""
    postal = centre.get(postcode) or {}
    if payload.map_url:
        map_url = str(payload.map_url)
        if unquote(map_url) not in {unquote(link) for link in location.get("council_map_links") or []}:
            raise ValueError("The map link was not found on the verified council page.")
        latitude, longitude = _council_map_point(map_url, key)
        if postcode and postal and postcode_location_reason(
            {"postcode": postcode, "latitude": latitude, "longitude": longitude}, postal
        ):
            raise ValueError("The council map link conflicts with the verified postcode.")
        from app.overture_tasks import _get_ons_boundary, _inside_boundary

        if _inside_boundary(_get_ons_boundary("england"), longitude, latitude) is not True:
            raise ValueError("The council map point must be in England.")
        point_source = "council_map_link"
    else:
        latitude, longitude = postal.get("latitude"), postal.get("longitude")
        if (postal.get("country") != "England" or not isinstance(latitude, (int, float))
                or not isinstance(longitude, (int, float)) or not math.isfinite(latitude) or not math.isfinite(longitude)):
            raise ValueError("The council postcode could not be located in England.")
        map_url = None
        point_source = "official_address_postcode_centroid"

    return {
        "name": payload.name.strip(), "address_line_1": payload.address_line_1.strip(), "town_city": payload.town_city.strip(),
        "postcode": postcode, "latitude": latitude, "longitude": longitude, "point_source": point_source,
        "map_url": map_url, "authority": authority, "services": {category: True for category in service_sources},
        "service_sources": service_sources,
        "location_source": {"url": location["final_url"], "excerpt": quote, "sha256": location["content_sha256"]},
    }
