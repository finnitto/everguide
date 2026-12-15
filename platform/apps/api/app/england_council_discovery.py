"""Discover and verify venues on English local-authority websites."""

import csv
import io
import re
import urllib.request
from collections import Counter, defaultdict, deque
from http.client import HTTPException as HTTPTransportError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from app.candidate_quality import normalise_postcode, normalise_text
from app.council_venues import (
    CouncilVenueInput, clean_venue_name, council_host, council_venue_map_links, venue_name_key, verify_council_venue,
)
from app.council_gis import load_council_gis, matching_council_gis
from app.place_identity_discovery import site_sitemap_pages
from app.website_checks import verify_candidate

DIRECTORY_URL = (
    "https://govuk-app-assets-production.s3.eu-west-1.amazonaws.com/data/local-links-manager/"
    "links_to_services_provided_by_local_authorities.csv"
)
MAX_DIRECTORY_BYTES = 18_000_000
HISTORICAL_URL = DIRECTORY_URL.replace("authorities.csv", "authorities_historic_2024_03_06.csv")
MAX_COUNCIL_PAGES = 13
ENGLISH_AUTHORITY = re.compile(r"E(?:06|07|08|09|10)\d{6}")
POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", re.I)
BURIAL_PAGE = re.compile(r"cemeter|cremat|burial|bereave|funeral", re.I)
INACTIVE = re.compile(
    r"\b(?:permanently closed|closed (?:cemetery|churchyard|to new burials|for burials)|"
    r"no longer (?:in use|operating|accepting|functioning|providing)|no new (?:graves|burials)|"
    r"no (?:burial|cremation) services?|proposed|former|historic graveyard)\b", re.I
)
ACTIVE_TERMS = {
    "cemetery": re.compile(r"\b(?:new burial space available|new (?:lawn |traditional )?graves?|cremated remains graves|"
                           r"cemeteries are (?:currently )?(?:in use|open for (?:new )?burials|operational)|"
                           r"(?:active|operational) cemeteries|burial (?:services?|fees|applications?|bookings?)|interment fees)\b", re.I),
    "crematorium": re.compile(r"\b(?:cremation (?:services?|fees|bookings?|ceremonies)|"
                               r"cremations? (?:can|take|are offered)|(?:book|hold|arrange) (?:a |an )?cremation)\b", re.I),
    "woodland_burial": re.compile(r"\b(?:natural|woodland|green) burial\s+(?:fees|services|plots|applications?)\b", re.I),
}


def _link_priority(url):
    path = urlsplit(url).path.casefold()
    if re.search(r"archive|history|memorial|register.a.death|public.health|news|consultation", path):
        return 4
    if re.search(r"cemeter|crematori|(?:natural|woodland).?burial", path):
        return 0
    if BURIAL_PAGE.search(path):
        return 1
    return 3


def _sitemap(root):
    return site_sitemap_pages(root, match_path=lambda path: bool(BURIAL_PAGE.search(path)),
                              priority=lambda url: _link_priority(url) == 0)
VENUE_TERMS = {
    "cemetery": re.compile(r"\b(?:cemetery|burial ground)\b", re.I),
    "crematorium": re.compile(r"\bcrematorium\b", re.I),
    "woodland_burial": re.compile(r"\b(?:natural|woodland|green) burial\b", re.I),
}


def _site_url(value):
    try:
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            return None
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or parts.port not in (None, 80, 443):
            return None
        if parts.username or parts.password or not parts.hostname:
            return None
        if re.search(r"\.(?:pdf|docx?|xlsx?|zip|odt)$", parts.path, re.I):
            return None
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
        query = quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
        url = urlunsplit(("https", parts.hostname, path, query, ""))
        if council_host(url) in {"gov.uk", "service.gov.uk", "publishing.service.gov.uk", "assets.publishing.service.gov.uk"}:
            return None
        return url
    except ValueError:
        return None


def _directory_rows(url, opener):
    with opener(url, timeout=20) as response:
        data = response.read(MAX_DIRECTORY_BYTES + 1)
    if len(data) > MAX_DIRECTORY_BYTES:
        raise ValueError("The council directory exceeds its download limit.")
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    if not {"GSS", "Authority Name", "URL", "Description"}.issubset(rows.fieldnames or ()):
        raise ValueError("The council directory schema has changed.")
    return rows


def english_councils(opener=urllib.request.urlopen):
    """Take authority codes and hosts from the live directory; use legacy links only as leads."""
    authorities = defaultdict(list)
    for row in _directory_rows(DIRECTORY_URL, opener):
        code = (row["GSS"] or "").strip()
        if ENGLISH_AUTHORITY.fullmatch(code):
            authorities[code].append((row["Authority Name"], _site_url(row["URL"] or ""), row["Description"] or ""))
    if not authorities:
        raise ValueError("The directory supplied no English council codes.")
    historical = defaultdict(set)
    try:
        for row in _directory_rows(HISTORICAL_URL, opener):
            code = (row["GSS"] or "").strip()
            url = _site_url(row["URL"] or "")
            if code in authorities and url and BURIAL_PAGE.search(urlsplit(url).path):
                historical[code].add(url)
    except (OSError, ValueError, HTTPTransportError):
        pass
    result = {}
    for code, entries in sorted(authorities.items()):
        hosts = Counter(council_host(url) for _, url, _ in entries if url)
        if not hosts:
            result[code] = {"name": entries[0][0], "root": None, "leads": []}
            continue
        host = hosts.most_common(1)[0][0]
        same_host = [(url, description) for _, url, description in entries if url and council_host(url) == host]
        root = f"https://{Counter(urlsplit(url).hostname for url, _ in same_host).most_common(1)[0][0]}/"
        leads = {url for url, description in same_host if BURIAL_PAGE.search(urlsplit(url).path + " " + description)}
        leads.update(url for url in historical[code] if council_host(url) == host)
        leads = sorted(leads, key=lambda url: (_link_priority(url), len(url), url))
        result[code] = {"name": entries[0][0], "root": root, "leads": leads}
    return result


def _venue_input(entry, page, pages, diagnostics, gis_points):
    name = clean_venue_name(entry["name"])
    if not venue_name_key(name) or re.search(r"\b(?:pet|animal)\b", name, re.I):
        diagnostics["generic_or_non_human_name"] += 1
        return None
    body = entry.get("address_text") or ""
    detail = entry.get("service_text") or body
    if INACTIVE.search(f"{name} {body} {detail}"):
        diagnostics["inactive_or_restricted"] += 1
        return None
    postcodes = {normalise_postcode(match[0]) for match in POSTCODE.finditer(body)}
    postcode = POSTCODE.search(body) if len(postcodes) == 1 and normalise_postcode(entry.get("postcode")) in postcodes else None
    map_url = None
    key = venue_name_key(name)
    maps = {}
    gis_point = None
    if not postcode:
        maps = council_venue_map_links(page, key)
        if not maps and key not in gis_points:
            diagnostics["missing_or_ambiguous_postcode"] += 1
            reason = "no_venue_location_point"
            if page.get("council_map_links") or page.get("council_map_references"):
                reason = "map_present_without_usable_venue_pin"
            diagnostics[reason] += 1
            return None
        if len(set(maps.values())) > 1:
            diagnostics["missing_or_ambiguous_postcode"] += 1
            diagnostics["conflicting_venue_map_pins"] += 1
            return None
        map_url = next(iter(maps), None)
        body = entry.get("map_address_text") or body
    address_code = POSTCODE.search(body)
    address = body[:address_code.start()].strip(", ") if address_code else body.strip(", ")
    street_pattern = re.compile(r"\b(?:road|street|lane|avenue|way|drive|hill|close|rd|st|ln)\b", re.I)
    blocks = [block for block in page.get("named_postal_blocks", [])
              if venue_name_key(block.get("name")) == venue_name_key(name)
              and postcode and normalise_postcode(block.get("postcode")) == normalise_postcode(postcode[0])]
    addresses = {(block["street"], block["town"]) for block in blocks}
    if len(addresses) > 1:
        diagnostics["conflicting_address"] += 1
        return None
    if addresses:
        street, town = addresses.pop()
    else:
        prefix = re.sub(rf"^(?:address\s*:\s*)?{re.escape(name)}[\s,]+", "", address, flags=re.I)
        prefix = re.sub(r"^address\s*:\s*", "", prefix, flags=re.I)
        parts = [part.strip() for part in prefix.split(",") if part.strip()]
        if len(parts) >= 2:
            street, town = parts[0], parts[1] if not postcode else parts[-1]
            town = town.rstrip(".")
        else:
            line = re.fullmatch(r"(.{2,80}?\b(?:road|street|lane|avenue|way|drive|hill|close))\s+([A-Za-z][A-Za-z .'-]{1,70})",
                                prefix, flags=re.I)
            if not line:
                diagnostics["unstructured_address"] += 1
                return None
            street, town = line.groups()
    if not street_pattern.search(street) or (map_url and not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,70}", town)):
        diagnostics["unstructured_address"] += 1
        return None
    if not map_url and (not postcode or entry.get("source_type") in {
        "council_active_venue_list", "council_labelled_venue_address",
    }):
        gis_point, count = matching_council_gis(
            gis_points, name, street, town,
            named_official_address=entry.get("source_type") == "council_labelled_venue_address",
        )
        if count > 1 or (not gis_point and not postcode):
            diagnostics["missing_or_ambiguous_postcode"] += 1
            diagnostics["conflicting_gis_points" if count > 1 else "gis_address_not_corroborated"] += 1
            return None
    services = []
    # Address pages and service pages can differ. Reuse whole main content
    # only when the page heading or title identifies this exact venue.
    scoped = [(page, detail)]
    for candidate_page in pages:
        heading = candidate_page.get("council_main_heading") or ""
        title = candidate_page.get("page_title") or ""
        if heading and (venue_name_key(heading) == key
                        or re.search(r"\b" + re.escape(name) + r"\b", title, re.I)):
            main = candidate_page.get("council_main_text") or ""
            if main and not INACTIVE.search(main):
                scoped.append((candidate_page, main))
    for category, active in ACTIVE_TERMS.items():
        if not VENUE_TERMS[category].search(name):
            continue
        for evidence_page, content in scoped:
            activity = active.search(content)
            if not activity:
                continue
            if entry.get("service_text") and content == detail:
                quote = detail
            else:
                start = content.rfind(" ", 0, max(0, activity.start() - 25))
                end = content.find(" ", activity.end() + 45)
                quote = content[start + 1:end if end != -1 else len(content)]
            if len(quote.strip()) >= 15 and not INACTIVE.search(quote):
                services.append({"category": category, "url": evidence_page["final_url"], "excerpt": quote.strip()[:500]})
                break
    if not services:
        diagnostics["no_confirmed_active_service"] += 1
        return None
    return CouncilVenueInput(name=name, address_line_1=street, town_city=town, postcode=postcode[0] if postcode else "", map_url=map_url,
                            location_url=page["final_url"], location_excerpt=body[:postcode.end()] if postcode else address,
                            services=services), gis_point


def discover_authority_venues(authority, *, verifier=verify_candidate, sitemap=_sitemap,
                              verify_venue=verify_council_venue, gis_catalogue=None):
    """Crawl only the directory-listed council domain, then verify named entries."""
    root = authority["root"]
    if not root:
        return {"pages_checked": 0, "reachable": 0, "venues": [], "reason": "No official .gov.uk website in the directory."}
    host = council_host(root)
    pending = deque(dict.fromkeys([root, *authority["leads"][:4], *sitemap(root)]))
    attempted = set()
    pages = {}
    venues = {}
    conflicts = set()
    searched = False
    sitemap_hosts = {urlsplit(root).hostname}
    diagnostics = Counter()
    gis_checked = set()
    gis_points = load_council_gis(authority, [], gis_catalogue or {}, diagnostics, checked=gis_checked)
    inventory_names = {key: records[0]["name"] for key, records in gis_points.items()}
    inventory_urls = set()

    def add_inventory_urls(points):
        for records in points.values():
            for record in records:
                inventory_names.setdefault(venue_name_key(record["name"]), record["name"])
                target = _site_url(record.get("detail_url", ""))
                if target and council_host(target) == host and urlsplit(target).path != "/":
                    inventory_urls.add(target)
                    if target not in pending and target not in attempted:
                        pending.append(target)

    add_inventory_urls(gis_points)

    def checked(url, **_):
        if url in pages:
            return pages[url]
        if council_host(url) != host:
            raise ValueError("The authority link changed to another domain.")
        page = verifier(url, read_council_text=True)
        if (page.get("status") != "reachable" or page.get("robots_allowed") is not True
                or council_host(page.get("final_url", "")) != host):
            diagnostics[f"page_{page.get('status', 'unavailable')}"] += 1
            raise ValueError("The authority page could not be verified.")
        pages[url] = pages[page["final_url"]] = page
        return page

    while pending and len(attempted) < MAX_COUNCIL_PAGES + (5 if gis_points else 0):
        url = _site_url(pending.popleft())
        if not url or url in attempted:
            continue
        attempted.add(url)
        try:
            page = checked(url)
        except (ValueError, OSError, HTTPTransportError):
            continue
        final = urlsplit(page["final_url"])
        if final.hostname not in sitemap_hosts:
            sitemap_hosts.add(final.hostname)
            pending.extend(sitemap(f"https://{final.hostname}/"))
        if page.get("council_gis_links"):
            linked_points = load_council_gis(authority, [page], {}, diagnostics, checked=gis_checked)
            add_inventory_urls(linked_points)
            for key, records in linked_points.items():
                gis_points[key].extend(records)
        search = page.get("site_search") or {}
        if not searched and search.get("url") and search.get("parameter"):
            target = _site_url(search["url"])
            if target and council_host(target) == host and not urlsplit(target).query:
                searched = True
                for term in ("crematorium", "cemeteries", *list(inventory_names.values())[:4]):
                    search_url = target + "?" + urlencode({search["parameter"]: term})
                    pending.append(search_url)
                    if term in inventory_names.values():
                        inventory_urls.add(search_url)
        for link in page.get("place_links", []):
            target = _site_url(link["url"])
            if target and council_host(target) == host and target not in attempted and target not in pending:
                pending.append(target)
                key = venue_name_key(link.get("name"))
                if key and any(term.search(link.get("name", "")) for term in VENUE_TERMS.values()):
                    if re.search(r"\b(?:cemetery|crematorium|burial ground)$", link["name"], re.I):
                        inventory_names.setdefault(key, link["name"])
                        inventory_urls.add(target)
        pending = deque(sorted(pending, key=lambda target: (-1 if target in inventory_urls else _link_priority(target))))
    unique_pages = {page["final_url"]: page for page in pages.values()}
    mentions = defaultdict(list)
    for page in unique_pages.values():
        entries = (page.get("council_venue_entries") or page.get("place_identity_evidence") or []).copy()
        entries.extend(block for block in page.get("named_postal_blocks", []) if block.get("address_text")
                       and any(term.search(block["name"]) for term in VENUE_TERMS.values()))
        for entry in entries:
            name_key = venue_name_key(entry["name"])
            named = name_key and any(term.search(entry["name"]) for term in VENUE_TERMS.values())
            if named:
                inventory_names.setdefault(name_key, entry["name"])
            blockers = Counter()
            payload = venue = None
            try:
                parsed = _venue_input(entry, page, unique_pages.values(), blockers, gis_points)
                if parsed:
                    payload, gis_point = parsed
                    venue = verify_venue(payload, verifier=checked, **({"gis_point": gis_point} if gis_point else {}))
                    if gis_point:
                        diagnostics["verified_council_gis"] += 1
                        if gis_point.get("boundary_sha256"):
                            diagnostics["verified_council_gis_boundary"] += 1
                    elif payload.map_url and not payload.postcode:
                        diagnostics["verified_map_without_postcode"] += 1
            except (ValueError, OSError, HTTPTransportError) as exc:
                blockers["evidence_verification_failed"] += 1
                if isinstance(exc, ValueError):
                    message = str(exc)
                    if "active" in message:
                        blockers["service_evidence_not_verified"] += 1
                    elif "conflicts" in message:
                        blockers["location_evidence_conflict"] += 1
                    elif "England" in message:
                        blockers["point_or_postcode_not_verified_in_england"] += 1
            diagnostics.update(blockers)
            if named:
                mentions[name_key].append({
                    "source": page["final_url"], "postcode": normalise_postcode(entry.get("postcode")),
                    "blockers": [code for code in blockers if code != "missing_or_ambiguous_postcode"],
                })
            if venue is None:
                continue
            key = (name_key, normalise_postcode(payload.postcode)
                   or (normalise_text(venue["town_city"]), normalise_text(venue["address_line_1"])))
            previous = venues.get(key)
            if previous and (previous["address_line_1"].casefold() != venue["address_line_1"].casefold()
                             or (not payload.postcode and (previous["latitude"], previous["longitude"])
                                 != (venue["latitude"], venue["longitude"]))):
                conflicts.add(key)
            elif previous:
                previous["services"].update(venue["services"])
                previous["service_sources"].update(venue["service_sources"])
            else:
                venues[key] = venue
    verified = {}
    for key, venue in sorted(venues.items(), key=lambda item: not item[1]["postcode"]):
        if key in conflicts:
            continue
        # Fold map-only evidence into an already identified postal site only
        # where both the street and town agree and there is one postal match.
        if not venue["postcode"]:
            same_address = [record for other_key, record in verified.items()
                            if other_key[0] == key[0] and record["postcode"]
                            and all(normalise_text(record[field]) == normalise_text(venue[field])
                                    for field in ("town_city", "address_line_1"))]
            if len(same_address) > 1:
                conflicts.add(key)
                continue
            if same_address:
                prior = same_address[0]
                from app.overture_tasks import _overture_coordinate_distance_metres
                if _overture_coordinate_distance_metres(
                    (prior["longitude"], prior["latitude"]), (venue["longitude"], venue["latitude"]),
                ) <= 250:
                    prior["services"].update(venue["services"])
                    prior["service_sources"].update(venue["service_sources"])
                else:
                    conflicts.add(key)
                continue
        verified[key] = venue
    reviews = []
    reviewed_locations = defaultdict(list)
    conflict_names = {key[0] for key in conflicts}
    for (name_key, _), venue in verified.items():
        reviewed_locations[name_key].append({
            "street": venue["address_line_1"], "town": venue["town_city"], "postcode": venue["postcode"],
            "point_source": venue["point_source"],
        })
    for name_key, name in sorted(inventory_names.items()):
        observed = mentions[name_key]
        locations = reviewed_locations[name_key]
        explicit_postcodes = sorted({row["postcode"] for row in observed if row["postcode"]})
        reasons = sorted({code for row in observed for code in row["blockers"]})
        if name_key in conflict_names:
            reasons.append("conflicting_location_evidence")
        if len(explicit_postcodes) > 1:
            reasons.append("multiple_postcodes_across_mentions")
        if not locations and not reasons:
            reasons.append("no_verifiable_named_address_and_service_page")
        reviews.append({
            "key": list(name_key), "name": name, "mentions": len(observed),
            "source_pages": list(dict.fromkeys(row["source"] for row in observed))[:5],
            "location_variants": locations, "observed_postcodes": explicit_postcodes, "blockers": reasons,
        })
    return {"pages_checked": len(attempted), "reachable": len(unique_pages),
            "named_entries": sum(len(page.get("council_venue_entries", page.get("place_identity_evidence", []))) for page in unique_pages.values()),
            "venues": list(verified.values()), "venue_reviews": reviews,
            "inventory_venues": len(inventory_names), "conflicting_entries": len(conflicts), "rejections": dict(diagnostics)}
