"""Verify the sources and location of a council-listed burial or cremation venue."""

import math
import re
from typing import Literal
from urllib.parse import parse_qs, unquote, urlsplit

from pydantic import BaseModel, Field, HttpUrl

from app.candidate_quality import is_valid_uk_postcode, normalise_postcode, normalise_text
from app.overture_publication import lookup_postcodes, postcode_location_reason
from app.website_checks import council_website_host_key, verify_candidate

CouncilService = Literal["cemetery", "crematorium", "woodland_burial"]
COUNCIL_VENUE_SOURCE = "council_venue"
VENUE_TYPES = ("cemetery", "crematorium", "woodland_burial")
_TERMS = {
    "cemetery": re.compile(
        r"\b(?:burials?|interments?|new (?:lawn |traditional )?graves?|cremated remains graves|cemeter(?:y|ies))\b", re.I
    ),
    "crematorium": re.compile(r"\b(?:cremations?|crematori(?:um|a))\b", re.I),
    "woodland_burial": re.compile(r"\b(?:natural|woodland|green) burial\b", re.I),
}
_ACTIVE = re.compile(
    r"\b(?:book(?:ed|ings?)?|arrange|available|fees?|charges?|applications?|interment|offers?|takes? place|provided|"
    r"new burial space available|new (?:lawn |traditional )?graves?|cremated remains graves|cremation (?:services?|ceremonies)|"
    r"cemeteries are (?:currently )?(?:in use|open for (?:new )?burials|operational)|"
    r"(?:active|operational) cemeteries|burial services?|(?:natural|woodland|green) burial plots)\b", re.I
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
    return tuple(sorted(set(normalise_text(clean_venue_name(str(name or ""))).split()) - descriptors))


def clean_venue_name(name):
    """Collapse a complete title repeated by council page markup."""
    name = re.sub(r"^\s*(?:cemeteries(?: and crematoria)?|crematoria|burial grounds)\s*[:\-–—]\s*", "",
                  name, flags=re.I)
    words = name.split()
    half = len(words) // 2
    if half and len(words) == 2 * half and normalise_text(" ".join(words[:half])) == normalise_text(" ".join(words[half:])):
        words = words[:half]
    return " ".join(words)


def council_host(url):
    parts = urlsplit(str(url))
    host = parts.hostname or ""
    if (parts.scheme != "https" or not host.endswith(".gov.uk") or parts.username or parts.password
            or parts.port not in (None, 443)):
        raise ValueError("Use an HTTPS local-authority .gov.uk source.")
    return council_website_host_key(host)


def _has_text(fragment, body):
    return f" {normalise_text(fragment)} " in f" {normalise_text(body)} "


def _named_site(key, text):
    return set(key).issubset(normalise_text(text).split())


def _at_named_entry(page, key, fragment, field):
    return any(venue_name_key(entry.get("name")) == key and _has_text(fragment, entry.get(field) or "")
               for entry in page.get("council_venue_entries", page.get("place_identity_evidence")) or [])


def _council_map_point(url, key, *, scoped=False, allow_viewport=True):
    parts = urlsplit(str(url))
    path = unquote(parts.path)
    if (parts.scheme != "https" or parts.username or parts.password
            or parts.hostname not in ("www.google.com", "www.google.co.uk", "maps.google.com", "maps.google.co.uk",
                                      "www.openstreetmap.org", "openstreetmap.org", "www.bing.com")):
        raise ValueError("The council map link is not a supported HTTPS map.")
    coordinate = r"(-?\d+(?:\.\d+)?)"
    if parts.hostname in {"www.openstreetmap.org", "openstreetmap.org", "www.bing.com"}:
        query = parse_qs(parts.query)
        matches = set()
        if scoped and parts.hostname.endswith("openstreetmap.org") and path in {"", "/"}:
            latitude, longitude = query.get("mlat", []), query.get("mlon", [])
            if len(latitude) == len(longitude) == 1:
                matches.add((latitude[0], longitude[0]))
        if scoped and parts.hostname == "www.bing.com" and path.rstrip("/") == "/maps":
            markers = query.get("sp", [])
            if len(markers) == 1 and (marker := re.fullmatch(rf"point\.{coordinate}_{coordinate}(?:_.*)?", markers[0])):
                matches.add(marker.groups())
    elif path.startswith("/maps/place/"):
        name, _, detail = path.removeprefix("/maps/place/").partition("/")
        matches = set(re.findall(rf"!3d{coordinate}!4d{coordinate}", detail))
        if not matches and allow_viewport:
            viewport = re.match(rf"@{coordinate},{coordinate},", detail)
            if viewport:
                matches.add(viewport.groups())
        if not _named_site(key, name):
            matches.clear()
    elif scoped and (path in {"/maps", "/maps/", "/maps/search", "/maps/search/", "/maps/dir", "/maps/dir/"}
                     or (path == "/" and parts.hostname.startswith("maps."))):
        query = parse_qs(parts.query)
        if path.rstrip("/") == "/maps/dir":
            values = query.get("destination", [])
        else:
            values = query.get("q", []) + query.get("query", [])
        matches = {match.groups() for value in values
                   if (match := re.fullmatch(rf"\s*{coordinate}\s*,\s*{coordinate}\s*", value))}
        if len(values) != 1:
            matches.clear()
    else:
        matches = set()
    if len(matches) != 1:
        raise ValueError("The council map link must identify one usable venue point.")
    latitude, longitude = map(float, matches.pop())
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("The council map point is outside the coordinate range.")
    return latitude, longitude


def council_venue_map_links(page, key, *, allow_viewport=False):
    """Read points from the named address section or a dedicated venue page."""
    scoped = {
        link for entry in page.get("council_venue_entries", [])
        if venue_name_key(entry.get("name")) == key
        for link in entry.get("map_links", [])
    }
    named_entries = {venue_name_key(entry.get("name")) for entry in page.get("council_venue_entries", [])}
    if venue_name_key(page.get("council_main_heading")) == key and named_entries <= {key}:
        scoped.update(page.get("council_map_links", []))
    points = {}
    for link in page.get("council_map_links", []):
        try:
            point = _council_map_point(link, key, scoped=link in scoped, allow_viewport=allow_viewport)
        except ValueError:
            continue
        points[link] = point
    return points


def verify_council_venue(payload, *, verifier=verify_candidate, postcode_lookup=lookup_postcodes, gis_point=None):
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
                      for item in [*(location.get("council_venue_entries", location.get("place_identity_evidence")) or []), *(location.get("named_postal_blocks") or [])])
    has_street = bool(payload.address_line_1.strip() and _has_text(payload.address_line_1, quote))
    if (not _has_text(quote, location["council_text"])
            or (not has_street and (payload.address_line_1.strip() or not payload.map_url))
            or not _has_text(payload.town_city, location["council_text"])
            or not (_named_site(key, quote) or _named_site(key, location.get("page_title") or "")
                    or _named_site(key, location.get("council_main_heading") or "") or venue_entry)
            or (postcode and (not is_valid_uk_postcode(postcode) or postcode not in normalise_postcode(quote)))):
        raise ValueError("The council venue and location could not be verified together.")

    service_sources = {}
    for evidence in payload.services:
        page = official(evidence.url)
        if evidence.category in service_sources:
            raise ValueError("Provide one source excerpt per service.")
        if (not _has_text(evidence.excerpt, page["council_text"]) or not _TERMS[evidence.category].search(evidence.excerpt)
                or not _ACTIVE.search(evidence.excerpt) or _INACTIVE.search(evidence.excerpt)
                or not (_named_site(key, evidence.excerpt) or _named_site(key, page.get("page_title") or "")
                        or _named_site(key, page.get("council_main_heading") or "")
                        or _at_named_entry(page, key, evidence.excerpt, "service_text")
                        or _at_named_entry(page, key, evidence.excerpt, "address_text"))):
            raise ValueError(f"The excerpt does not corroborate an active {evidence.category} service at this venue.")
        service_sources[evidence.category] = {
            "url": page["final_url"], "excerpt": evidence.excerpt, "sha256": page["content_sha256"],
        }

    if not postcode and not payload.map_url and not gis_point:
        raise ValueError("Provide a council-verified postcode or a map link from the official venue page.")
    centre = postcode_lookup([postcode[: -3] + " " + postcode[-3:]]) if postcode else {}
    postcode = postcode[:-3] + " " + postcode[-3:] if postcode else ""
    postal = centre.get(postcode) or {}
    map_url = None
    if gis_point:
        from app.council_gis import matching_council_gis

        named_official_address = (
            has_street and _has_text(payload.town_city, quote)
            and (venue_entry or normalise_text(location.get("council_main_heading") or "") == normalise_text(payload.name))
        )
        matched, _ = matching_council_gis(
            {key: [gis_point]}, payload.name, payload.address_line_1, payload.town_city,
            named_official_address=named_official_address,
        )
        if (not matched or venue_name_key(gis_point["name"]) != key or not gis_point["sha256"]):
            raise ValueError("The council GIS feature does not corroborate the venue address.")
        latitude, longitude = gis_point["latitude"], gis_point["longitude"]
        map_url = gis_point["url"]
        point_source = "council_gis_boundary" if gis_point.get("boundary_sha256") else "council_gis"
    elif payload.map_url:
        map_url = str(payload.map_url)
        if unquote(map_url) not in {unquote(link) for link in location.get("council_map_links") or []}:
            raise ValueError("The map link was not found on the verified council page.")
        maps = council_venue_map_links(location, key, allow_viewport=True)
        point = next((point for link, point in maps.items() if unquote(link) == unquote(map_url)), None)
        if point is None or len(set(maps.values())) != 1:
            raise ValueError("The official page must identify one unambiguous map point for the venue.")
        latitude, longitude = point
        point_source = "council_map_link"
    if map_url:
        if postcode and postal and postcode_location_reason(
            {"postcode": postcode, "latitude": latitude, "longitude": longitude}, postal
        ):
            raise ValueError("The council map link conflicts with the verified postcode.")
        from app.overture_tasks import _get_ons_boundary, _inside_boundary

        if _inside_boundary(_get_ons_boundary("england"), longitude, latitude) is not True:
            raise ValueError("The council map point must be in England.")
    else:
        latitude, longitude = postal.get("latitude"), postal.get("longitude")
        if (postal.get("country") != "England" or not isinstance(latitude, (int, float))
                or not isinstance(longitude, (int, float)) or not math.isfinite(latitude) or not math.isfinite(longitude)):
            raise ValueError("The council postcode could not be located in England.")
        point_source = "official_address_postcode_centroid"

    return {
        "name": payload.name.strip(), "address_line_1": payload.address_line_1.strip(), "town_city": payload.town_city.strip(),
        "postcode": postcode, "latitude": latitude, "longitude": longitude, "point_source": point_source,
        "map_url": map_url, **({"gis_source": gis_point} if gis_point else {}), "authority": authority, "services": {category: True for category in service_sources},
        "service_sources": service_sources,
        "location_source": {"url": location["final_url"], "excerpt": quote, "sha256": location["content_sha256"]},
    }
