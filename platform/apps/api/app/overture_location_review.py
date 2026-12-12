"""Discover and corroborate burial-place locations from official sources."""
import json
import math
import re
from collections import deque
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import urlopen

from sqlalchemy import func, or_, text

from app.candidate_quality import is_valid_uk_postcode, normalise_postcode, normalise_identity_name
from app.celery_app import celery_app
from app.database import SessionLocal
from app.models import AuditEvent, Branch, OvertureCandidate, Provider
from app.overture_publication import lookup_postcodes, postcode_location_reason
from app.place_identity_discovery import council_for_postcode, council_sitemap_pages, site_sitemap_pages
from app.website_checks import verify_candidate


def _host(url):
    parts = urlsplit(url or "")
    if parts.scheme == "https" and not parts.username and not parts.password:
        return (parts.hostname or "").lower().removeprefix("www.")
    return ""


def _venue_key(name):
    name = str(name or "").split(",", 1)[0].strip().lower()
    match = re.fullmatch(r"(.+?)\s+(crematorium|cemetery|cemetary|cemerty|burial ground)(?:\s*(?:&|and)\s*(crematorium|cemetery))?", name)
    if not match:
        return "", set()
    types = {value if value == "crematorium" else "cemetery" for value in match.groups()[1:] if value}
    return match[1], types


def _same_place(first, second):
    label, kinds = _venue_key(first)
    other_label, other_kinds = _venue_key(second)
    return bool(label and normalise_identity_name(label) == normalise_identity_name(other_label) and kinds & other_kinds)


def location_duplicate_matches(db, candidate, *, values=None):
    """Surface same-site or ambiguous same-name records without linking them."""
    name = (candidate.raw_data or {}).get("name") or candidate.candidate_name
    label, _ = _venue_key(name)
    tokens = re.findall(r"[a-z0-9]+", label)
    if not tokens:
        return {"candidate_ids": [], "branch_ids": []}
    pattern = f"%{max(tokens, key=len)}%"
    candidates = db.query(OvertureCandidate).filter(OvertureCandidate.id != candidate.id,
                                                   OvertureCandidate.candidate_name.ilike(pattern)).all()
    branches = db.query(Branch, Provider.trading_name).join(Provider).filter(or_(
        Branch.branch_name.ilike(pattern), Provider.trading_name.ilike(pattern))).all()
    postcode = normalise_postcode((values or {}).get("postcode"))
    street = normalise_identity_name((values or {}).get("address_line_1"))
    candidate_ids = {peer.id for peer in candidates if _same_place(name, peer.candidate_name)}
    if postcode and street:
        # A generic or abbreviated listing name can still occupy the exact corrected address.
        from app.overture_corrections import effective_overture_record
        from app.overture_tasks import _normalised_assessment_row

        at_candidate_postcode = db.query(OvertureCandidate).filter(OvertureCandidate.id != candidate.id,
            func.replace(func.upper(OvertureCandidate.postcode), " ", "") == postcode).all()
        candidate_ids.update(peer.id for peer in at_candidate_postcode if normalise_identity_name(
            _normalised_assessment_row(effective_overture_record(peer)).get("address_line_1")) == street)
        at_postcode = db.query(Branch, Provider.trading_name).join(Provider).filter(
            func.replace(func.upper(Branch.postcode), " ", "") == postcode).all()
        branches.extend((branch, brand) for branch, brand in at_postcode
                        if normalise_identity_name(branch.address_line_1) == street)
    return {
        "candidate_ids": sorted(candidate_ids),
        "branch_ids": sorted({branch.id for branch, brand in branches if branch.id != candidate.branch_id and (
            _same_place(name, branch.branch_name) or _same_place(name, brand)
            or (postcode and street and normalise_postcode(branch.postcode) == postcode
                and normalise_identity_name(branch.address_line_1) == street))}),
    }


def _verified_page(url):
    page = verify_candidate(url)
    if page.get("status") != "reachable" or page.get("robots_allowed") is not True or not page.get("content_sha256"):
        raise ValueError("Evidence page could not be verified")
    return page


def _postcode_directory(path, **params):
    with urlopen(f"https://api.postcodes.io/{path}?{urlencode(params)}", timeout=10) as response:
        if _host(response.geturl()) != "api.postcodes.io":
            raise ValueError("Unexpected postcode directory redirect")
        body = response.read(131073)
    if len(body) > 131072:
        raise ValueError("Postcode directory response too large")
    result = json.loads(body).get("result")
    return result if isinstance(result, list) else []


def _discover_council(raw, name):
    from app.overture_tasks import _overture_coordinate

    postcode = raw.get("postcode")
    if is_valid_uk_postcode(postcode):
        council = council_for_postcode(postcode)
        if council:
            return council, "source_postcode"
    # An explicit locality in the venue name takes precedence over the source
    # point and address, which may identify an entirely different town.
    locality = name.partition(",")[2].strip() or str(raw.get("town_city") or raw.get("locality") or "").strip()
    if not locality:
        point = _overture_coordinate(raw)
        if not point:
            raise ValueError("No postcode, locality or source point for council discovery")
        return _nearby_council(*point), "source_point"
    expected = normalise_identity_name(locality)
    places = [item for item in _postcode_directory("places", q=locality[:100], limit=10)
              if normalise_identity_name(item.get("name_1")) == expected and item.get("country") == "England"
              and item.get("local_type") in {"City", "Town", "Village", "Hamlet", "Suburban Area"}]
    if len(places) != 1:
        raise ValueError("The named locality did not resolve to one settlement in England")
    point = places[0]
    return _nearby_council(point["longitude"], point["latitude"]), "named_locality"


def _nearby_council(longitude, latitude):
    nearby = _postcode_directory("postcodes", lon=longitude, lat=latitude, limit=3, radius=1000)
    authorities = {}
    for item in nearby[:3]:
        if not is_valid_uk_postcode(item.get("postcode")):
            continue
        council = council_for_postcode(item["postcode"])
        if council:
            authorities[_host(council["url"])] = council
    if len(authorities) != 1:
        raise ValueError("GOV.UK did not identify one authority near the discovery point")
    return next(iter(authorities.values()))


def _council_sections(page, name):
    entries = page.get("place_correction_sections", [])
    matches = [entry for entry in entries if _same_place(name, entry["name"])]
    return matches or [entry for entry in page.get("crematorium_directory_links", []) if _same_place(name, entry["name"])]


def _discover_council_page(root, name):
    root_page = _verified_page(root)
    if _council_sections(root_page, name):
        return root_page
    links = [item["url"] for item in root_page.get("place_links", []) if _host(item.get("url")) == _host(root)]
    queue = deque(council_sitemap_pages(root) + links)
    seen = {root}
    while queue and len(seen) < 10:
        url = queue.popleft()
        if url in seen or _host(url) != _host(root):
            continue
        seen.add(url)
        try:
            page = _verified_page(url)
        except (ValueError, OSError):
            continue
        if _council_sections(page, name):
            return page
        for link in page.get("place_links", [])[:8]:
            if re.search(r'\bcremation|crematori', link.get("name", ""), re.I):
                queue.appendleft(link["url"])
    raise ValueError("No official council page identified the venue and its operator")


def _operator_leads(operator_root, name):
    label, kinds = _venue_key(name)
    if not label:
        return []

    def venue_path(path):
        slug = unquote(path.rstrip("/").rsplit("/", 1)[-1]).lower().replace("-", " ")
        slug = re.sub(r"\s+\d+$", "", slug)
        slug = re.sub(r"\b(crematorium|cemetery)\s+(crematorium|cemetery)$", r"\1 and \2", slug)
        return _same_place(name, slug) and bool(kinds & _venue_key(slug)[1])

    leads = site_sitemap_pages(operator_root, match_path=venue_path)
    if venue_path(urlsplit(operator_root).path):
        leads.insert(0, operator_root)
    return list(dict.fromkeys(leads))[:3]


def _mapped_crematorium(raw, name, operator_url, place):
    """Corroborate an existing Overture pin with an independently mapped venue boundary."""
    from app.overture_tasks import _overture_coordinate, _point_in_ring

    point = _overture_coordinate(raw)
    if not point:
        raise ValueError("No existing map point to corroborate")
    lon, lat = point
    bbox = ','.join(f'{coordinate:.6f}' for coordinate in (lon - .006, lat - .004, lon + .006, lat + .004))
    with urlopen(f'https://api.openstreetmap.org/api/0.6/map.json?bbox={bbox}', timeout=15) as response:
        if _host(response.geturl()) != 'api.openstreetmap.org':
            raise ValueError("Unexpected map service redirect")
        body = response.read(2_000_001)
    if len(body) > 2_000_000:
        raise ValueError("Map response too large")
    elements = json.loads(body).get('elements', [])
    nodes = {item['id']: (item['lon'], item['lat']) for item in elements if item['type'] == 'node'}
    matches = []
    for item in elements:
        tags = item.get('tags', {})
        if (item['type'] != 'way' or tags.get('amenity') != 'crematorium' or not _same_place(name, tags.get('name'))
                or _host(tags.get('website')) != _host(operator_url) or not tags.get('operator')
                or normalise_postcode(tags.get('addr:postcode')) != normalise_postcode(place['postcode'])
                or normalise_identity_name(tags.get('addr:city')) != normalise_identity_name(place['town'])
                or normalise_identity_name(tags.get('addr:street')) != normalise_identity_name(place['street'])):
            continue
        ring = item.get('nodes', [])
        if len(ring) >= 4 and ring[0] == ring[-1] and all(node in nodes for node in ring) and _point_in_ring(lon, lat, [nodes[node] for node in ring]):
            matches.append(item)
    if len(matches) != 1:
        raise ValueError("The source point was not inside one independently mapped, matching crematorium")
    match = matches[0]
    return {'latitude': lat, 'longitude': lon}, {'map_url': f'https://www.openstreetmap.org/way/{match["id"]}',
        'map_operator': match['tags']['operator'], 'map_source': 'OpenStreetMap contributors', 'map_match': 'source_point_inside_site'}


def cemetery_boundary(name, way_id):
    """Read one named cemetery boundary from a fixed public map API."""
    with urlopen(f'https://api.openstreetmap.org/api/0.6/way/{int(way_id)}/full.json', timeout=12) as response:
        if _host(response.geturl()) != 'api.openstreetmap.org':
            raise ValueError('Unexpected map service redirect')
        body = response.read(250001)
    if len(body) > 250000:
        raise ValueError('Cemetery boundary exceeds the response limit')
    elements = json.loads(body).get('elements', [])
    way = next((item for item in elements if item['type'] == 'way' and item['id'] == way_id), {})
    tags = way.get('tags', {})
    if tags.get('landuse') != 'cemetery' or not _same_place(name, tags.get('name')):
        raise ValueError('Mapped boundary does not identify the named cemetery')
    nodes = {item['id']: (item['lon'], item['lat']) for item in elements if item['type'] == 'node'}
    ring = way.get('nodes', [])
    if len(ring) < 4 or ring[0] != ring[-1] or not all(node in nodes for node in ring):
        raise ValueError('Mapped site lacks a complete closed boundary')
    return [nodes[node] for node in ring], {'map_url': f'https://www.openstreetmap.org/way/{way_id}',
        'map_source': 'OpenStreetMap contributors', 'map_version': way.get('version')}


def duplicate_recommendation(db, candidate, council_url, postcode, way_id):
    """Compare possible duplicates with the independently identified cemetery boundary."""
    from app.overture_tasks import _overture_coordinate, _point_in_ring

    authority = council_for_postcode(postcode)
    if not authority or _host(authority['url']) != _host(council_url):
        raise ValueError('Council page is outside the postcode authority')
    page = _verified_page(council_url)
    name = (candidate.raw_data or {}).get('name') or candidate.candidate_name
    entries = [item for item in page.get('place_identity_evidence', []) if _same_place(name, item['name'])
               and normalise_postcode(item.get('postcode')) == normalise_postcode(postcode)]
    if len(entries) != 1:
        raise ValueError('Council did not identify one matching cemetery at the supplied postcode')
    ring, map_evidence = cemetery_boundary(entries[0]['name'], way_id)
    matches = location_duplicate_matches(db, candidate)
    candidates = db.query(OvertureCandidate).filter(OvertureCandidate.id.in_([candidate.id, *matches['candidate_ids']])).all()
    branch_ids = set(matches['branch_ids']) | {row.branch_id for row in candidates if row.branch_id}
    branches = db.query(Branch).filter(Branch.id.in_(branch_ids)).order_by(Branch.id).all()

    def inside(raw):
        point = _overture_coordinate(raw)
        return _point_in_ring(*point, ring) if point else None

    candidate_results = [{'id': row.id, 'source_id': row.gers_id, 'name': row.candidate_name, 'postcode': row.postcode,
        'inside_boundary': inside(row.raw_data or {}), 'branch_id': row.branch_id, 'outcome': row.outcome} for row in candidates]
    branch_results = [{'id': row.id, 'name': row.branch_name, 'postcode': row.postcode, 'status': row.status,
        'inside_boundary': inside({'longitude': row.longitude, 'latitude': row.latitude})} for row in branches]
    supported = [row for row in candidate_results if row['inside_boundary'] is True]
    canonical = None
    if len(supported) == 1 and all(row['inside_boundary'] is not None for row in candidate_results):
        chosen = supported[0]
        if (normalise_postcode(chosen['postcode']) == normalise_postcode(postcode)
                and all(row['status'] != 'published' and (row['id'] == chosen['branch_id'] or row['inside_boundary'] is False)
                        for row in branch_results)):
            canonical = chosen['id']
    return {'status': 'recommendation' if canonical else 'duplicate_review', 'canonical_candidate_id': canonical,
        'candidates': candidate_results, 'branches': branch_results, 'official_postcode': postcode,
        'official_address': entries[0].get('address_text'), 'council_url': page['final_url'], **map_evidence}


def _verify_location(name, council_url, operator_url, *, council=None, raw=None):
    council_host = _host(council_url)
    if not council_host.endswith(".gov.uk"):
        raise ValueError("Council evidence requires an official HTTPS council page")
    council = council or _verified_page(council_url)
    sections = _council_sections(council, name)
    if len(sections) != 1:
        raise ValueError("Council page did not identify one matching place and its operator")
    section = sections[0]
    operator_host = _host(operator_url)
    if not operator_host or operator_host != _host(section["operator_url"]):
        raise ValueError("The operator lead does not match the operator linked by the council")
    operator = verify_candidate(operator_url)
    # An operator explicitly linked by the council can delegate to its new site
    # through one permanent redirect. The destination gets its own robots check.
    delegated = operator.get("permanent_redirect_url") if operator.get("robots_allowed") is True else None
    if delegated:
        operator = _verified_page(delegated)
    elif operator.get("status") != "reachable" or operator.get("robots_allowed") is not True or not operator.get("content_sha256"):
        raise ValueError("Operator evidence could not be verified")
    locations = [item for item in operator.get("structured_place_locations", []) if _same_place(name, item["name"])
                 and _host(item.get("url")) == _host(operator.get("final_url"))]
    map_evidence = {}
    if not section['address']:
        contacts = [item for item in operator.get('crematorium_contact_addresses', []) if _same_place(name, item['name'])]
        if len(contacts) != 1:
            raise ValueError("Operator did not identify one venue contact address")
        point, map_evidence = _mapped_crematorium(raw or {}, name, operator['final_url'], contacts[0])
        locations = [{**contacts[0], **point}]
    if len(locations) != 1:
        raise ValueError("Operator page did not identify one matching place with a structured point")
    place = locations[0]
    street, town, postcode = (str(place.get(key) or "").strip() for key in ("street", "town", "postcode"))
    postcode = " ".join(postcode.upper().split())
    compact = normalise_postcode(postcode)
    parts = [normalise_identity_name(part) for part in section["address"].split(",")]
    if (not street or len(street) > 240 or not town or len(town) > 120 or not is_valid_uk_postcode(postcode)
            or (section['address'] and (parts[:2] != [normalise_identity_name(street), normalise_identity_name(town)]
                or normalise_postcode(section["address"].split(",")[-1]) != compact))):
        raise ValueError("Council and operator did not corroborate the same complete address")
    latitude, longitude = float(place["latitude"]), float(place["longitude"])
    if not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Operator point is invalid")
    postcode = f"{compact[:-3]} {compact[-3:]}"
    authority = council_for_postcode(postcode)
    if not authority or _host(authority["url"]) != council_host:
        raise ValueError("GOV.UK did not confirm the council for the corrected postcode")
    values = {"address_line_1": street, "town_city": town, "postcode": postcode,
              "latitude": latitude, "longitude": longitude}
    if postcode_location_reason(values, lookup_postcodes([postcode]).get(postcode), max_distance_km=0.5 if map_evidence else 5):
        raise ValueError("Operator point failed the corrected postcode location check")
    if map_evidence:
        values['website'] = operator['final_url']
    return values, {"council_url": council["final_url"], "council_digest": council["content_sha256"],
                    "operator_url": operator["final_url"], "operator_digest": operator["content_sha256"],
                    "operator_lead": operator_url, "authority": authority["name"], "matched_name": place["name"], **map_evidence}


def _discover_verified_location(raw, name, council_url, operator_url):
    discovery = {}
    if council_url:
        council = _verified_page(council_url)
    else:
        authority, method = _discover_council(raw, name)
        council = _discover_council_page(authority["url"], name)
        council_url = council["final_url"]
        discovery["council"] = method
    sections = _council_sections(council, name)
    if len(sections) != 1:
        raise ValueError("Council page did not identify one matching place and its operator")
    direct_link = not sections[0]['address']
    leads = [operator_url] if operator_url else ([sections[0]['operator_url']] if direct_link else _operator_leads(sections[0]["operator_url"], name))
    if not operator_url:
        discovery["operator"] = "council_venue_link" if direct_link else "council_linked_operator_sitemap"
    results = []
    for lead in leads:
        try:
            results.append(_verify_location(name, council_url, lead, council=council, raw=raw))
        except (TypeError, ValueError, OSError):
            continue
    if not results:
        raise ValueError("No council-linked operator venue page corroborated the location")
    values, evidence = results[0]
    if any(other != values for other, _ in results[1:]):
        raise ValueError("Official operator pages disagree about the location")
    return values, {**evidence, "discovery": discovery}


def _editable(candidate):
    return (candidate.status in {"exception_review", "awaiting_enrichment", "enrichment_approved"}
            and candidate.outcome != "auto_approved_published" and not candidate.provider_id and not candidate.branch_id
            and not (candidate.assessment or {}).get("duplicate_review"))


@celery_app.task(name="everguide.overture.verify_place_location")
def verify_overture_place_location(candidate_id: int, council_url: str = "", operator_url: str = ""):
    """Resolve only unlinked, unambiguous candidates. Never merge or publish."""
    from app.overture_tasks import _overture_coordinate, _overture_coordinate_distance_metres, process_overture_candidates

    with SessionLocal() as db:
        candidate = db.get(OvertureCandidate, candidate_id)
        if not candidate:
            return {"status": "not_found"}
        matches = location_duplicate_matches(db, candidate)
        if any(matches.values()):
            return {"status": "duplicate_review", **matches}
        if not _editable(candidate):
            return {"status": "protected_candidate"}
        raw = dict(candidate.raw_data or {})
        name = raw.get("name") or candidate.candidate_name
        observation_id = candidate.source_observation_id
        initial_corrections = candidate.approved_corrections
    try:
        values, evidence = _discover_verified_location(raw, name, council_url, operator_url)
    except (TypeError, ValueError, OSError) as exc:
        return {"status": "unconfirmed", "reason": str(exc)[:240]}

    distance = _overture_coordinate_distance_metres(_overture_coordinate(raw), _overture_coordinate(values))
    decision = {"values": values, "evidence": evidence, "source_observation_id": observation_id,
                "requires_publication_review": distance is None or distance > 5000,
                "source_point_distance_m": round(distance) if distance is not None else None}
    with SessionLocal() as db:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
        candidate = db.query(OvertureCandidate).filter_by(id=candidate_id).with_for_update().one_or_none()
        if (not candidate or not _editable(candidate) or candidate.source_observation_id != observation_id
                or candidate.raw_data != raw or candidate.approved_corrections != initial_corrections):
            return {"status": "candidate_changed"}
        matches = location_duplicate_matches(db, candidate, values=values)
        if any(matches.values()):
            return {"status": "duplicate_review", **matches}
        corrections = candidate.approved_corrections or {}
        if any(field in values and entry["value"] != values[field] for field, entry in corrections.get("fields", {}).items()):
            return {"status": "conflicting_reviewed_correction"}
        previous = corrections.get("automatic_location") or {}
        if (previous and all(previous.get(key) == decision[key] for key in (
                "values", "source_observation_id", "source_point_distance_m", "requires_publication_review"))
                and (previous.get("evidence") or {}).get("discovery", {}) == evidence["discovery"]):
            return {"status": "already_verified", "candidate_id": candidate_id}
        db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate_id, actor="system:overture_location",
                         action="location_corrected_from_official_evidence", detail={**decision, "gers_id": candidate.gers_id,
                             "previous_assessment": candidate.assessment, "previous_first_party_evidence": candidate.first_party_evidence}))
        candidate.approved_corrections = {**corrections, "revision": corrections.get("revision", 0) + 1,
                                          "automatic_location": decision}
        candidate.postcode = values["postcode"]
        candidate.status = candidate.outcome = "awaiting_enrichment"
        candidate.last_checked_at = None
        candidate.assessment = {"reasons": "candidate_correction_requires_reassessment"}
        candidate.first_party_evidence = {"independent_place_identity": {"status": "matched", "source": "council_and_operator",
            "source_url": evidence["council_url"], "authority": evidence["authority"], "matched_postcode": values["postcode"],
            "matched_name": evidence["matched_name"]}}
        db.commit()
    try:
        process_overture_candidates.delay(None, 1, candidate_id)
    except Exception:
        return {"status": "corrected_awaiting_reassessment", "candidate_id": candidate_id}
    return {"status": "corrected", "candidate_id": candidate_id, "values": values, "evidence": evidence,
            "requires_publication_review": decision["requires_publication_review"]}
