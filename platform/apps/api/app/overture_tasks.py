"""Persist and process Overture Places observations through the evidence-led pipeline.

The worker never treats Overture existence confidence as field verification.
Only first-party website evidence, source-level licence metadata, an official
ONS boundary check and collision checks can permit automatic publication.
"""
from __future__ import annotations

import json
import math
import os
import re
import ssl
import tempfile
import time
import hashlib
import urllib.error
import urllib.parse
import urllib.request
from http.client import IncompleteRead
from pathlib import Path
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from datetime import datetime, timezone, timedelta

from sqlalchemy import func, or_, text
from sqlalchemy.orm import object_session

from app.celery_app import celery_app
from app.config import settings
from app.overture_corrections import effective_overture_record, verified_location
from app.database import SessionLocal
from app.models import (
    AuditEvent, Branch, OvertureCandidate, OvertureImportRun, Provider,
    SourceObservation,
)
from app.overture_approval import assess_overture_candidate, resolve_overture_service_class
from app.overture_location_review import location_duplicate_matches
from app.candidate_quality import (
    DIRECTORY_DOMAINS, OVERTURE_IMPORT_SERVICE_TYPES, classify_service, normalise_identity_name, normalise_phone,
    normalise_postcode, website_domain, OVERTURE_CORE_SERVICE_CLASSES,
)
from app.website_checks import verify_candidate
from app.pricing_enrichment import (
    queue_overture_candidate_for_pricing,
    dispatch_queued_price_enrichment,
)


@celery_app.task(name="everguide.overture.publish_drafts", bind=True)
def publish_overture_drafts(self, run_id: int):
    """Reassess and publish the snapshot of drafts in a tracked run."""
    from app.overture_publication import lookup_postcodes, publish_eligible_draft
    from app.routers.overture import _publication_decision

    db = SessionLocal()
    try:
        while True:
            run = db.query(OvertureImportRun).filter_by(id=run_id).with_for_update().one()
            if run.status in {"completed", "failed"}:
                return {"status": run.status, "run_id": run_id}
            if not settings.overture_auto_publish:
                raise RuntimeError("Overture automatic publication is disabled")
            meta = dict((run.outcomes or {}).get("_meta") or {})
            ids = [int(value) for value in meta.get("candidate_ids", [])]
            offset = int(run.records_processed or 0)
            batch = ids[offset:offset + 50]
            if not batch:
                run.status = "completed"
                run.completed_at = _now()
                db.commit()
                return {"status": "completed", "run_id": run_id}
            run.status = "processing"
            run.started_at = run.started_at or _now()
            # Serialise publication runs and lock each candidate before the
            # final assessment and write, including its linked records.
            db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
            candidates = db.query(OvertureCandidate).filter(OvertureCandidate.id.in_(batch)).order_by(OvertureCandidate.id).with_for_update().all()
            postcode_results = lookup_postcodes([c.postcode for c in candidates], include_diagnostics=True)
            outcomes = dict(run.outcomes or {})
            for candidate in candidates:
                provider = db.query(Provider).filter_by(id=candidate.provider_id).with_for_update().one_or_none()
                branch = db.query(Branch).filter_by(id=candidate.branch_id).with_for_update().one_or_none()
                decision = _publication_decision(db, candidate, postcode_results, discover_evidence=True,
                                                 lock_reattachment=True)
                if decision["eligible"] and branch and provider and branch.status == provider.status == "draft":
                    from app.overture_linked_drafts import attach_private_branch
                    if decision["discovered_evidence"]:
                        candidate.first_party_evidence = {**(candidate.first_party_evidence or {}),
                                                          **decision["discovered_evidence"]}
                    proposal = decision["location_proposal"]
                    if proposal:
                        corrections = candidate.approved_corrections or {}
                        candidate.approved_corrections = {**corrections, "revision": corrections.get("revision", 0) + 1,
                                                          "automatic_location": proposal}
                        previous = {field: getattr(branch, field) for field in proposal["values"]}
                        for field, value in proposal["values"].items():
                            setattr(branch, field, value)
                        candidate.postcode = branch.postcode
                        db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                                          action="linked_draft_location_verified", actor="system:overture_publication",
                                          detail={**proposal, "previous": previous}))
                    if decision["reattach_provider_id"]:
                        parent = db.get(Provider, decision["reattach_provider_id"])
                        attach_private_branch(db, candidate, provider, branch, parent,
                                              candidate.first_party_evidence["service_branch_evidence"])
                        provider = parent
                if decision["eligible"] and not candidate.provider_id and not candidate.branch_id:
                    row = _normalised_assessment_row(effective_overture_record(candidate))
                    provider, branch, draft_error = _ensure_overture_draft_branch(db, candidate, row, row.get("website"))
                    if draft_error:
                        decision["reasons"].append(draft_error)
                published = publish_eligible_draft(db, candidate, provider, branch, decision["reasons"], enabled=settings.overture_auto_publish)
                key = "published" if published else "held"
                outcomes[key] = int(outcomes.get(key, 0)) + 1
                assessment = dict(candidate.assessment or {})
                previous_gate = dict(assessment.get("publication_gate") or {})
                from app.overture_publication import _timestamp
                previous_checked = _timestamp(previous_gate.get("checked_at"))
                last_assessed = _timestamp(candidate.last_checked_at)
                attempts = 0 if previous_checked and last_assessed and last_assessed > previous_checked else int(previous_gate.get("attempt_count") or 0)
                assessment["outcome"] = candidate.outcome
                assessment["publication_gate"] = {"status": key, "reasons": decision["reasons"], "run_id": run_id, "checked_at": _now().isoformat(), "attempt_count": attempts + 1,
                                                  **({"source": "handoff"} if decision.get("handoff") else {})}
                candidate.assessment = assessment
            outcomes["missing"] = int(outcomes.get("missing", 0)) + len(batch) - len(candidates)
            run.records_processed = offset + len(batch)
            run.outcomes = outcomes
            db.commit()
    except Exception as exc:
        db.rollback()
        run = db.get(OvertureImportRun, run_id)
        if run:
            run.status = "failed"
            run.error_message = str(exc)[:1000]
            run.completed_at = _now()
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="everguide.overture.schedule_publication")
def schedule_overture_publication():
    """Queue the same tracked publication workflow used by administrators."""
    if not settings.overture_auto_publish:
        return {"status": "disabled"}
    from app.routers.overture import start_publication_run
    db = SessionLocal()
    try:
        return start_publication_run(retry_held=False, reviewer="system:overture_publication", db=db)
    finally:
        db.close()

ONS_QUERY_URL = (
    "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
    "Counties_and_Unitary_Authorities_December_2025_Boundaries_UK_BFE/"
    "FeatureServer/0/query"
)
ONS_BOUNDARY_CODE = "E06000034"
MAX_ENRICHMENT_ATTEMPTS = 4  # first assessment plus at most three scheduled retries
ENRICHMENT_RETRY_DELAYS_DAYS = (2, 7, 21)


def _now():
    return datetime.now(timezone.utc)


def _float_or_none(value):
    try:
        parsed = float(value) if value not in (None, "") else None
        return parsed if parsed is None or math.isfinite(parsed) else None
    except (TypeError, ValueError):
        return None


def _as_sources(value):
    if isinstance(value, str):
        try:
            return json.loads(value or "[]")
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def _enforce_publication_safety_gate(
    assessment: dict,
    *,
    auto_approval_enabled: bool,
    hold_reason: str = "automatic_publication_disabled",
) -> str:
    """Keep a publication hold out of enrichment review reasons."""
    outcome = assessment.get("outcome")
    if outcome == "auto_approved_eligible" and not auto_approval_enabled:
        assessment["publication_gate"] = {"status": "held", "reason": hold_reason}
        assessment["outcome"] = "awaiting_enrichment"
        return "awaiting_enrichment"
    return outcome


def _point_on_segment(lon, lat, a, b, *, epsilon=1e-10):
    """Return True when a point lies on a segment, within coordinate tolerance."""
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    cross = (lon - ax) * (by - ay) - (lat - ay) * (bx - ax)
    scale = max(1.0, abs(bx - ax), abs(by - ay))
    if abs(cross) > epsilon * scale:
        return False
    return (min(ax, bx) - epsilon <= lon <= max(ax, bx) + epsilon
            and min(ay, by) - epsilon <= lat <= max(ay, by) + epsilon)


def _point_in_ring(lon, lat, ring):
    """Ray casting with explicit boundary inclusion (OGC covers semantics)."""
    inside = False
    if not ring or len(ring) < 4:
        return False
    j = len(ring) - 1
    for i in range(len(ring)):
        current, previous = ring[i], ring[j]
        xi, yi = float(current[0]), float(current[1])
        xj, yj = float(previous[0]), float(previous[1])
        if _point_on_segment(lon, lat, current, previous):
            return True
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _point_on_ring(lon, lat, ring):
    if not ring or len(ring) < 4:
        return False
    return any(_point_on_segment(lon, lat, ring[index], ring[index - 1]) for index in range(len(ring)))


def _point_in_polygon(lon, lat, polygon, bounds=None):
    if not polygon:
        return False
    if bounds is not None:
        min_lon, min_lat, max_lon, max_lat = bounds
        if lon < min_lon or lon > max_lon or lat < min_lat or lat > max_lat:
            return False
    if not _point_in_ring(lon, lat, polygon[0]):
        return False
    for hole in polygon[1:]:
        # A hole's interior is excluded, but its boundary belongs to the polygon.
        if _point_on_ring(lon, lat, hole):
            return True
        if _point_in_ring(lon, lat, hole):
            return False
    return True


# ONS boundary cache is stored on a dedicated Docker named volume and read once
# per 20-record task batch. Expired/corrupt data is never trusted.
ONS_BOUNDARY_CACHE_TTL_HOURS = int(os.getenv("ONS_BOUNDARY_CACHE_TTL_HOURS", "720"))
ONS_BOUNDARY_CACHE_DIR = Path(os.getenv("ONS_BOUNDARY_CACHE_DIR", "/var/lib/everguide/cache"))


def _validate_boundary_geometry(geometry: dict, *, minimum_polygons: int = 1) -> None:
    if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise RuntimeError("ONS boundary cache has an unsupported geometry type.")
    coords = geometry.get("coordinates")
    polygons = [coords] if geometry["type"] == "Polygon" else coords
    if not isinstance(polygons, list) or len(polygons) < minimum_polygons:
        raise RuntimeError("ONS boundary cache geometry is incomplete.")
    authority_codes = geometry.get("authority_codes")
    authority_names = geometry.get("authority_names")
    if authority_codes is not None and (not isinstance(authority_codes, list) or len(authority_codes) != len(polygons)
            or any(not isinstance(code, str) or not code.startswith("E") for code in authority_codes)):
        raise RuntimeError("ONS authority-code provenance does not match the boundary polygons.")
    if authority_names is not None and (not isinstance(authority_names, list) or len(authority_names) != len(polygons)
            or any(not isinstance(name, str) for name in authority_names)):
        raise RuntimeError("ONS authority-name provenance does not match the boundary polygons.")
    if authority_codes is not None:
        try:
            feature_count = int(geometry.get("ons_feature_count"))
        except (TypeError, ValueError):
            raise RuntimeError("ONS authority feature count is missing or invalid.")
        if feature_count != len(set(authority_codes)) or feature_count < minimum_polygons:
            raise RuntimeError("ONS authority feature count does not match the cached provenance.")
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise RuntimeError("ONS boundary contains an invalid polygon.")
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise RuntimeError("ONS boundary contains an invalid or unclosed ring.")
            for coordinate in ring:
                if not isinstance(coordinate, (list, tuple)) or len(coordinate) < 2:
                    raise RuntimeError("ONS boundary contains an invalid coordinate.")
                lon, lat = float(coordinate[0]), float(coordinate[1])
                if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                    raise RuntimeError("ONS boundary contains an out-of-range coordinate.")


def _boundary_cache_path(scope: str) -> Path:
    safe_scope = "england" if scope == "england" else "thurrock"
    return ONS_BOUNDARY_CACHE_DIR / f"ons-{safe_scope}-boundary-v2.json"


def _read_boundary_cache(scope: str):
    path = _boundary_cache_path(scope)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != 2 or payload.get("scope") != scope or payload.get("source") != ONS_QUERY_URL:
            return None
        geometry = payload["geometry"]
        fetched_at = datetime.fromisoformat(payload["retrieved_at"].replace("Z", "+00:00"))
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        age = (_now() - fetched_at).total_seconds()
        digest = hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if payload.get("sha256") != digest or age < 0 or age > ONS_BOUNDARY_CACHE_TTL_HOURS * 3600:
            return None
        _validate_boundary_geometry(geometry, minimum_polygons=100 if scope == "england" else 1)
        return geometry
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return None


def _write_boundary_cache(scope: str, geometry: dict) -> None:
    _validate_boundary_geometry(geometry, minimum_polygons=100 if scope == "england" else 1)
    ONS_BOUNDARY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _boundary_cache_path(scope)
    encoded_geometry = json.dumps(geometry, sort_keys=True, separators=(",", ":"))
    payload = {
        "schema_version": 2, "scope": scope, "source": ONS_QUERY_URL,
        "retrieved_at": _now().isoformat(), "sha256": hashlib.sha256(encoded_geometry.encode()).hexdigest(),
        "geometry": geometry,
    }
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _index_boundary_geometry(geometry: dict) -> dict:
    """Cache each exterior ring's bounds for fast point-in-polygon rejection."""
    coords = geometry.get("coordinates") or []
    polygons = [coords] if geometry.get("type") == "Polygon" else coords
    bounds = []
    for polygon in polygons:
        ring = polygon[0] if polygon else []
        longitudes = [float(point[0]) for point in ring]
        latitudes = [float(point[1]) for point in ring]
        bounds.append((min(longitudes), min(latitudes), max(longitudes), max(latitudes)))
    geometry["_polygon_bounds"] = bounds
    return geometry


def _get_ons_boundary(scope: str):
    scope = "england" if scope == "england" else "thurrock"
    cached = _read_boundary_cache(scope)
    if cached is not None:
        return _index_boundary_geometry(cached)
    fetcher = _fetch_ons_england_geometry if scope == "england" else _fetch_ons_geometry
    geometry = fetcher()
    _validate_boundary_geometry(geometry, minimum_polygons=100 if scope == "england" else 1)
    _write_boundary_cache(scope, geometry)
    return _index_boundary_geometry(geometry)


def _fetch_ons_json(url: str, *, timeout: int, attempts: int = 3) -> dict:
    """Fetch ONS JSON with verified TLS and bounded retries for transient failures."""
    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers={"User-Agent": "EverguideBoundaryCheck/2.0", "Accept": "application/geo+json,application/json"})
        try:
            # urllib's default SSL context verifies the certificate chain and hostname.
            with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("error"):
                raise RuntimeError("ONS returned an error or malformed JSON response.")
            return payload
        except (IncompleteRead, urllib.error.URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"ONS boundary request failed after {attempts} verified-TLS attempts: {last_error}") from last_error


def _fetch_ons_geometry():
    params = urllib.parse.urlencode({
        "where": f"CTYUA25CD='{ONS_BOUNDARY_CODE}'",
        "outFields": "CTYUA25CD,CTYUA25NM",
        "returnGeometry": "true", "outSR": "4326", "f": "geojson",
    })
    payload = _fetch_ons_json(ONS_QUERY_URL + "?" + params, timeout=30)
    features = payload.get("features") or []
    if len(features) != 1 or (features[0].get("properties") or {}).get("CTYUA25CD") != ONS_BOUNDARY_CODE:
        raise RuntimeError("ONS did not return exactly the expected Thurrock boundary E06000034.")
    geometry = features[0].get("geometry") or {}
    if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise RuntimeError("ONS Thurrock boundary geometry has an unsupported type.")
    coords = geometry.get("coordinates")
    polygons = [coords] if geometry.get("type") == "Polygon" else coords
    if not isinstance(polygons, list) or not polygons:
        raise RuntimeError("ONS Thurrock boundary geometry contains no polygon coordinates.")
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise RuntimeError("ONS Thurrock boundary contains an invalid polygon.")
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise RuntimeError("ONS Thurrock boundary contains an invalid or unclosed ring.")
            for coordinate in ring:
                if not isinstance(coordinate, (list, tuple)) or len(coordinate) < 2:
                    raise RuntimeError("ONS Thurrock boundary contains an invalid coordinate.")
                lon, lat = float(coordinate[0]), float(coordinate[1])
                if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                    raise RuntimeError("ONS Thurrock boundary contains an out-of-range coordinate.")
    return geometry



def _fetch_ons_england_geometry():
    """Fetch every England authority polygon and retain its ONS identity.

    A count-only request establishes the expected feature total. Stable,
    ordered offset pagination then retrieves every feature; any short page,
    duplicate code, missing feature, or transfer-limit inconsistency fails closed.
    """
    base = {
        "where": "CTYUA25CD LIKE 'E%'", "outFields": "CTYUA25CD,CTYUA25NM",
        "returnGeometry": "true", "outSR": "4326", "f": "geojson",
        "orderByFields": "CTYUA25CD",
    }
    count_params = urllib.parse.urlencode({**base, "f": "json", "returnCountOnly": "true", "returnGeometry": "false"})
    count_payload = _fetch_ons_json(ONS_QUERY_URL + "?" + count_params, timeout=45)
    try:
        expected_count = int(count_payload.get("count"))
    except (TypeError, ValueError):
        raise RuntimeError("ONS England boundary count response was missing or invalid.")
    if expected_count < 100:
        raise RuntimeError("ONS England boundary count was below the expected authority minimum.")

    page_size = 500
    offset = 0
    features = []
    seen_codes = set()
    while offset < expected_count:
        params = urllib.parse.urlencode({**base, "resultRecordCount": page_size, "resultOffset": offset})
        payload = _fetch_ons_json(ONS_QUERY_URL + "?" + params, timeout=45)
        page = payload.get("features")
        if not isinstance(page, list) or not page:
            raise RuntimeError("ONS England boundary pagination ended before the expected feature count.")
        if payload.get("exceededTransferLimit") is True and len(page) < page_size:
            raise RuntimeError("ONS England boundary page was truncated by the transfer limit.")
        for feature in page:
            properties = feature.get("properties") or {}
            code = str(properties.get("CTYUA25CD") or "")
            if not code.startswith("E") or code in seen_codes:
                raise RuntimeError("ONS England boundary response contains an invalid or repeated authority code.")
            seen_codes.add(code)
            features.append(feature)
        offset += len(page)
        if len(page) > page_size or offset > expected_count:
            raise RuntimeError("ONS England boundary pagination returned an inconsistent feature count.")
    if len(features) != expected_count or len(seen_codes) != expected_count:
        raise RuntimeError("ONS England boundary response did not match the authoritative feature count.")

    polygons, authority_codes, authority_names = [], [], []
    for feature in features:
        properties = feature.get("properties") or {}
        code = str(properties.get("CTYUA25CD") or "")
        name = str(properties.get("CTYUA25NM") or "").strip()
        geometry = feature.get("geometry") or {}
        if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise RuntimeError("ONS England boundary response contains an unsupported feature geometry.")
        coordinates = geometry.get("coordinates") or []
        feature_polygons = [coordinates] if geometry.get("type") == "Polygon" else coordinates
        if not feature_polygons:
            raise RuntimeError("ONS England boundary contains an empty authority geometry.")
        for polygon in feature_polygons:
            if not isinstance(polygon, list) or not polygon:
                raise RuntimeError("ONS England boundary contains an invalid polygon.")
            for ring in polygon:
                if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                    raise RuntimeError("ONS England boundary contains an invalid or unclosed ring.")
                for coordinate in ring:
                    if not isinstance(coordinate, (list, tuple)) or len(coordinate) < 2:
                        raise RuntimeError("ONS England boundary contains an invalid coordinate.")
                    lon, lat = float(coordinate[0]), float(coordinate[1])
                    if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                        raise RuntimeError("ONS England boundary contains an out-of-range coordinate.")
            polygons.append(polygon)
            authority_codes.append(code)
            authority_names.append(name)
    result = {"type": "MultiPolygon", "coordinates": polygons,
              "authority_codes": authority_codes, "authority_names": authority_names,
              "ons_feature_count": expected_count}
    _validate_boundary_geometry(result, minimum_polygons=100)
    return _index_boundary_geometry(result)


def _authority_codes_for_point(geometry, lon, lat):
    """Return all ONS authorities whose polygons cover the supplied point."""
    if not isinstance(geometry, dict) or geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        return []
    coords = geometry.get("coordinates")
    polygons = [coords] if geometry["type"] == "Polygon" else coords
    codes = geometry.get("authority_codes") or []
    matches = []
    bounds = geometry.get("_polygon_bounds") or []
    for index, polygon in enumerate(polygons):
        polygon_bounds = bounds[index] if index < len(bounds) else None
        if _point_in_polygon(lon, lat, polygon, polygon_bounds):
            code = codes[index] if index < len(codes) else None
            if code and code not in matches:
                matches.append(code)
    return matches

def _inside_boundary(geometry, lon, lat):
    if lon is None or lat is None:
        return None
    try:
        lon, lat = float(lon), float(lat)
    except (TypeError, ValueError):
        return None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    kind, coords = geometry["type"], geometry["coordinates"]
    polygons = [coords] if kind == "Polygon" else coords
    bounds = geometry.get("_polygon_bounds") or []
    return any(_point_in_polygon(lon, lat, polygon, bounds[index] if index < len(bounds) else None)
               for index, polygon in enumerate(polygons))


def _https_website(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    parsed = urllib.parse.urlsplit(raw if "://" in raw else "https://" + raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    return urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path or "/", parsed.query, ""))


def _uses_related_classification(candidate):
    """Use the opt-in flag or the candidate's audited bounded-pilot run."""
    if settings.overture_related_services_enabled:
        return True
    session = object_session(candidate) if candidate is not None else None
    if not session or not candidate.last_import_run_id:
        return False
    source_run = session.get(OvertureImportRun, candidate.last_import_run_id)
    return bool(source_run and ((source_run.outcomes or {}).get("_meta") or {}).get("ingestion_method") == "thurrock_related_pilot")


def _provider_identity_key(value):
    generic = {"and", "the", "funeral", "director", "directors", "service", "services",
               "undertaker", "undertakers", "limited", "ltd"}
    return "".join(token for token in re.findall(r"[a-z0-9]+", str(value or "").lower()) if token not in generic)


class PublicationMatchIndex:
    """Index only the provider and branch keys used by the live duplicate rules."""

    def __init__(self, db):
        self.names = defaultdict(list)
        self.brands = defaultdict(list)
        self.phones = defaultdict(list)
        for provider in db.query(Provider):
            self.names[normalise_identity_name(provider.trading_name)].append(provider)
            self.brands[_provider_identity_key(provider.trading_name)].append(provider)
        for branch, provider_type in db.query(Branch, Provider.provider_type).join(Provider):
            self.phones[(normalise_postcode(branch.postcode), normalise_phone(branch.telephone))].append((branch, provider_type))

    def providers(self, name, brand, provider_type):
        matches = {}
        for key, index in ((name, self.names), (brand, self.brands)):
            if key:
                matches.update((provider.id, provider) for provider in index.get(key, ())
                               if not provider_type or provider.provider_type == provider_type)
        return matches.values()


def _existing_provider_match(db, row, candidate=None, *, verified_website=False, verified_location=False, evidence=None,
                             match_index=None, strict=False, verified_distinct_branch=False):
    """Return (conflict, safe_parent_provider) without merging or overwriting."""
    name_key = normalise_identity_name(row.get("name"))
    postcode_key = normalise_postcode(row.get("postcode"))
    phone_key = normalise_phone(row.get("phone"))
    if name_key and postcode_key:
        # Registration and Overture may classify the same business under
        # different categories. A same-name, same-postcode branch is a review
        # conflict regardless of provider type; never merge it automatically.
        possible_branches = (db.query(Branch)
            .filter(func.replace(func.upper(Branch.postcode), " ", "") == postcode_key)
            .all())
        for branch in possible_branches:
            if candidate is not None and branch.id == candidate.branch_id:
                continue
            if name_key in {normalise_identity_name(branch.branch_name),
                            normalise_identity_name(branch.provider.trading_name)}:
                return True, None
    website = _https_website(row.get("website")) or ""
    domain = (urllib.parse.urlsplit(website).hostname or "").lower().removeprefix("www.")
    if evidence is None and candidate is not None:
        evidence = candidate.first_party_evidence
    service_class, resolution = resolve_overture_service_class(row, evidence, include_related=_uses_related_classification(candidate))
    provider_type = OVERTURE_IMPORT_SERVICE_TYPES.get(service_class)
    from app.council_venues import COUNCIL_VENUE_SOURCE, VENUE_TYPES, venue_name_key

    if provider_type in VENUE_TYPES and (council_key := venue_name_key(row.get("name"))):
        coordinate = _overture_coordinate(row)
        same_place = [func.upper(func.replace(Branch.postcode, " ", "")) == postcode_key] if postcode_key else []
        town = str(row.get("town_city") or "").strip().lower()
        if town:
            same_place.append(func.lower(Branch.town_city) == town)
        if coordinate:
            same_place.append(Branch.latitude.between(coordinate[1] - 0.004, coordinate[1] + 0.004))
        if same_place:
            council_branches = db.query(Branch).join(SourceObservation, SourceObservation.branch_id == Branch.id).filter(
                SourceObservation.source_type == COUNCIL_VENUE_SOURCE, SourceObservation.review_status == "accepted",
                or_(*same_place),
            )
            for branch in council_branches:
                if venue_name_key(branch.branch_name) != council_key:
                    continue
                distance = _overture_coordinate_distance_metres(
                    coordinate, _overture_coordinate({"longitude": branch.longitude, "latitude": branch.latitude})
                )
                if ((postcode_key and normalise_postcode(branch.postcode) == postcode_key)
                        or (town and branch.town_city.lower() == town)
                        or (distance is not None and distance <= 250)):
                    return True, None
    candidate_brand = _provider_identity_key(row.get("name"))
    if match_index is None:
        providers = db.query(Provider)
        if provider_type:
            providers = providers.filter(Provider.provider_type == provider_type)
    else:
        providers = match_index.providers(name_key, candidate_brand, provider_type)
    parent_provider = None
    for provider in providers:
        provider_name_key = normalise_identity_name(provider.trading_name)
        purl = _https_website(provider.website) or ""
        pdomain = (urllib.parse.urlsplit(purl).hostname or "").lower().removeprefix("www.")
        same_name = bool(name_key and provider_name_key == name_key)
        provider_brand = _provider_identity_key(provider.trading_name)
        same_brand = bool(candidate_brand and provider_brand and candidate_brand == provider_brand)
        same_domain = bool(domain and pdomain and (domain == pdomain or domain.endswith("." + pdomain) or pdomain.endswith("." + domain)))
        if same_domain and (same_name or same_brand):
            if resolution and not verified_distinct_branch and (candidate is None or candidate.provider_id != provider.id):
                # Confirming this address does not establish that an existing
                # listing on the same operator site is a separate active branch.
                return True, None
            if (strict or settings.new_listing_workflow_enabled or verified_distinct_branch) and (candidate is None or candidate.provider_id != provider.id):
                # A known brand can have different branches. Hold same or
                # unknown locations; a distinct postcode may become a new,
                # separate provider record without changing the existing one.
                # Continue checking all matching providers for a same-location
                # conflict before allowing creation.
                if (not postcode_key or not provider.branches or
                        any(not normalise_postcode(branch.postcode) or normalise_postcode(branch.postcode) == postcode_key
                            for branch in provider.branches)):
                    return True, None
                path_key = re.sub(r"[^A-Z0-9]", "", urllib.parse.unquote(urllib.parse.urlsplit(website).path).upper())
                if not verified_distinct_branch and (not verified_website or (postcode_key not in path_key and not verified_location)):
                    return True, None
                continue
            # Same provider identity and official domain: a distinct verified
            # postcode can be added as a new branch. Existing branch locations
            # are never overwritten or merged.
            for branch in provider.branches:
                if postcode_key and normalise_postcode(branch.postcode) == postcode_key:
                    if candidate is None or branch.id != candidate.branch_id:
                        return True, None
            # Keep the potential parent while checking other providers and branches.
            if parent_provider is not None:
                return True, None
            parent_provider = provider
        own_laptop_draft_without_site = (
            candidate is not None and candidate.provider_id == provider.id and not pdomain
            and bool((candidate.first_party_evidence or {}).get("laptop_publication"))
        )
        if same_name and not same_domain and not own_laptop_draft_without_site:
            # Exact name with an unrelated official domain is an identity
            # collision that needs review before linking.
            return True, None
    if not phone_key or not postcode_key:
        return False, parent_provider
    if match_index is not None:
        for branch, kind in match_index.phones.get((postcode_key, phone_key), ()):
            if ((not provider_type or kind == provider_type)
                    and (candidate is None or branch.id != candidate.branch_id)):
                return True, None
        return False, parent_provider
    branches = db.query(Branch).join(Provider)
    if provider_type:
        branches = branches.filter(Provider.provider_type == provider_type)
    for branch in branches.all():
        if candidate is not None and branch.id == candidate.branch_id:
            continue
        if postcode_key and normalise_postcode(branch.postcode) == postcode_key:
            if phone_key and normalise_phone(branch.telephone) == phone_key:
                return True, None
    return False, parent_provider


def _ensure_overture_draft_branch(db, candidate, row, website_url, *, verified_website=False, verified_location=False, evidence=None):
    """Create a private draft record to hold Overture-linked enrichment evidence."""
    if candidate.provider_id and candidate.branch_id:
        provider = db.get(Provider, candidate.provider_id)
        branch = db.get(Branch, candidate.branch_id)
        if provider and branch and provider.provider_type in set(OVERTURE_IMPORT_SERVICE_TYPES.values()):
            return provider, branch, None
    prior_evidence = evidence if evidence is not None else (candidate.first_party_evidence or {})
    verified_website = verified_website or (prior_evidence.get("verification_status") == "reachable" and prior_evidence.get("robots_allowed") is True)
    verified_location = verified_location or prior_evidence.get("identity_evidence_status") == "matched"
    conflict, provider = _existing_provider_match(db, row, candidate=candidate, verified_website=verified_website, verified_location=verified_location, evidence=prior_evidence)
    if conflict:
        return None, None, "existing_provider_or_branch_conflict"
    address = str(row.get("address_line_1") or "").strip()
    town = str(row.get("town_city") or "").strip()
    postcode = str(row.get("postcode") or candidate.postcode or "").strip()
    if not (row.get("name") and address and town and postcode):
        return None, None, "overture_branch_fields_incomplete"
    provider_type = OVERTURE_IMPORT_SERVICE_TYPES.get(_overture_candidate_service_class(candidate, evidence=prior_evidence))
    if provider_type is None:
        return None, None, "unsupported_overture_service_class"
    if provider is None:
        provider = Provider(
            trading_name=str(row["name"])[:240],
            display_name=str(row["name"])[:240],
            website=str(website_url)[:500] if website_url else None,
            provider_type=provider_type,
            status="draft",
            verification_status="unverified",
            quality_status="unassessed",
            notes="Draft created from Overture solely to hold source-linked enrichment; not approved for publication.",
        )
        db.add(provider)
        db.flush()
    branch = Branch(
        branch_name=str(row["name"])[:240],
        address_line_1=address[:240],
        town_city=town[:120],
        postcode=postcode[:12],
        telephone=str(row.get("phone") or "")[:40] or None,
        website=str(website_url)[:500] if website_url else None,
        latitude=_float_or_none(row.get("latitude")),
        longitude=_float_or_none(row.get("longitude")),
        status="draft",
        services=[],
    )
    provider.branches.append(branch)
    db.flush()
    candidate.provider_id = provider.id
    candidate.branch_id = branch.id
    return provider, branch, None


OVERTURE_LOCATION_CONFLICT_DISTANCE_METRES = 100.0


def _overture_candidate_service_class(candidate, *, evidence=None, include_related=False):
    row = _normalised_assessment_row(effective_overture_record(candidate))
    row["name"] = row.get("name") or candidate.candidate_name
    if evidence is None:
        evidence = candidate.first_party_evidence
    kind, _ = resolve_overture_service_class(
        row, evidence, include_related=include_related or _uses_related_classification(candidate))
    return kind


def _core_overture_candidate(candidate):
    return _overture_candidate_service_class(candidate, include_related=True) in OVERTURE_CORE_SERVICE_CLASSES


def _overture_coordinate(raw):
    try:
        longitude = float(raw.get("longitude"))
        latitude = float(raw.get("latitude"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(longitude) and math.isfinite(latitude)
            and -180 <= longitude <= 180 and -90 <= latitude <= 90):
        return None
    return longitude, latitude


def _overture_coordinate_distance_metres(first, second):
    """Haversine distance between two (longitude, latitude) WGS84 points."""
    if first is None or second is None:
        return None
    lon1, lat1 = map(math.radians, first)
    lon2, lat2 = map(math.radians, second)
    dlon, dlat = lon2 - lon1, lat2 - lat1
    value = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(value)))


def _nearby_same_named_place_collision(db, candidate):
    """Flag likely duplicate burial places even when source postcodes differ.

    This is a review signal only: no records, provenance or existing listings
    are merged or changed. Distinctive names and nearby points are both needed.
    """
    service_class = _overture_candidate_service_class(candidate)
    if service_class not in {'cemetery', 'crematorium'}:
        return False
    from app.place_identity_discovery import _place_name_key
    name_key = _place_name_key(candidate.candidate_name)
    tokens = re.findall(r'[a-z0-9]+', str(candidate.candidate_name or '').lower())
    meaningful = [t for t in tokens if t not in {'cemetery', 'cemetary', 'cemerty', 'crematorium', 'burial', 'ground', 'the'} and len(t) >= 4]
    coordinate = _overture_coordinate(effective_overture_record(candidate))
    if not meaningful or not coordinate or name_key in {'cemetery', 'crematorium'}:
        return False
    peers = db.query(OvertureCandidate).filter(
        OvertureCandidate.id != candidate.id,
        OvertureCandidate.candidate_name.ilike('%' + meaningful[0] + '%'),
    ).all()
    for peer in peers:
        if (peer.assessment or {}).get('duplicate_review', {}).get('canonical_candidate_id') == candidate.id:
            continue
        if _overture_candidate_service_class(peer) != service_class or _place_name_key(peer.candidate_name) != name_key:
            continue
        distance = _overture_coordinate_distance_metres(coordinate, _overture_coordinate(effective_overture_record(peer)))
        if distance is not None and distance <= 300:
            return True
    return False


def _overture_identity_collision_flags(db, candidate, *, evidence=None):
    """Return (same-location duplicate, material coordinate conflict).

    Only peers independently classified as funeral-director candidates can
    create a funeral-director duplicate signal. Same name and postcode remain
    a conservative collision key. Matching street, telephone or website
    domain supports identity; if a supported match is more than 100 metres
    away, it is recorded as a location conflict instead of an ordinary
    duplicate. The threshold is a review trigger, not proof of bad coordinates.
    """
    name_key = normalise_identity_name(candidate.candidate_name)
    postcode_key = normalise_postcode(candidate.postcode)
    if not name_key:
        return False, False
    nearby_place_collision = _nearby_same_named_place_collision(db, candidate)
    if not postcode_key:
        return nearby_place_collision, False
    candidate_service_class = _overture_candidate_service_class(candidate, evidence=evidence)
    if candidate_service_class not in OVERTURE_IMPORT_SERVICE_TYPES:
        return False, False

    raw = effective_overture_record(candidate)
    row = _normalised_assessment_row(raw)
    current_street = normalise_identity_name(row.get("address_line_1") or row.get("address"))
    current_phone = normalise_phone(row.get("phone") or raw.get("phone"))
    current_domain = website_domain(row.get("website"))
    current_coordinate = _overture_coordinate(raw)

    # Imported postcodes retain the source formatting. Compare a SQL-normalized
    # key so differences in case and whitespace cannot hide a same-postcode peer.
    peer_postcode_key = func.upper(OvertureCandidate.postcode)
    for whitespace in (" ", "\t", "\n", "\r", "\v", "\f"):
        peer_postcode_key = func.replace(peer_postcode_key, whitespace, "")
    peers = db.query(OvertureCandidate).filter(
        OvertureCandidate.id != candidate.id,
        peer_postcode_key == postcode_key,
    ).all()

    duplicate_conflict = nearby_place_collision
    location_conflict = False
    for peer in peers:
        if (peer.assessment or {}).get('duplicate_review', {}).get('canonical_candidate_id') == candidate.id:
            continue
        if normalise_identity_name(peer.candidate_name) != name_key:
            continue
        if _overture_candidate_service_class(peer) != candidate_service_class:
            continue

        peer_raw = effective_overture_record(peer)
        peer_row = _normalised_assessment_row(peer_raw)
        peer_street = normalise_identity_name(peer_row.get("address_line_1") or peer_row.get("address"))
        peer_phone = normalise_phone(peer_row.get("phone") or peer_raw.get("phone"))
        peer_domain = website_domain(peer_row.get("website"))

        supporting_identity_match = bool(
            (current_street and peer_street and current_street == peer_street)
            or (current_phone and peer_phone and current_phone == peer_phone)
            or (current_domain and peer_domain and current_domain == peer_domain)
        )
        distance = _overture_coordinate_distance_metres(
            current_coordinate, _overture_coordinate(peer_raw)
        )
        if (
            distance is not None
            and distance > OVERTURE_LOCATION_CONFLICT_DISTANCE_METRES
            and supporting_identity_match
        ):
            location_conflict = True
        else:
            # Retain a conservative review hold when a same-name/postcode peer
            # exists but there is insufficient evidence to classify it as a
            # coordinate conflict.
            duplicate_conflict = True

    return duplicate_conflict, location_conflict


def _overture_duplicate_conflict(db, candidate):
    """Backward-compatible same-location duplicate flag."""
    return _overture_identity_collision_flags(db, candidate)[0]


def _overture_website_urls(raw):
    """Return unique, normalized website URLs supplied on the Overture record."""
    urls = []
    primary = raw.get("website")
    if isinstance(primary, str) and primary.strip():
        urls.append(primary.strip())
    for item in _as_sources(raw.get("websites_json")):
        if isinstance(item, str):
            value = item
        elif isinstance(item, dict):
            value = item.get("url") or item.get("website") or item.get("value")
        else:
            value = None
        if isinstance(value, str) and value.strip():
            urls.append(value.strip())
    normalized = []
    seen = set()
    for value in urls:
        url = _https_website(value)
        if url and url not in seen:
            seen.add(url)
            normalized.append(url)
    return normalized[:10]


def _verify_overture_supplied_sites(raw, service_class=None):
    """Check only Overture-supplied sites; never search other sources for a replacement."""
    from app.overture_service_evidence import SPECIALIST_CLASSES, VENUE_CLASSES, named_branch_proof

    urls = _overture_website_urls(raw)
    attempts = []
    first_party_urls = [url for url in urls if not _is_non_first_party_url(url)]
    fallback = None
    service_pages = {}
    proof_row = _normalised_assessment_row(raw) if service_class in VENUE_CLASSES | SPECIALIST_CLASSES else None
    for url in first_party_urls:
        try:
            result = verify_candidate(url)
        except Exception as exc:
            result = {"status": "check_blocked_or_failed", "detail": str(exc)[:500], "robots_allowed": None, "final_url": url}
        extracted = (result or {}).get("extracted_data")
        if not _candidate_evidence_matches(raw, extracted):
            extracted = next((item for item in (result or {}).get("place_identity_evidence", [])
                              if normalise_identity_name(raw.get("name")) == normalise_identity_name(item.get("name"))
                              and _candidate_evidence_matches(raw, item)), extracted)
        matches = _candidate_evidence_matches(raw, extracted)
        attempt = {
            "url": url,
            "status": (result or {}).get("status"),
            "robots_allowed": (result or {}).get("robots_allowed"),
            "identity_match": bool(matches),
            "final_url": (result or {}).get("final_url"),
            "http_status": (result or {}).get("http_status"),
            "redirect_count": (result or {}).get("redirect_count", 0),
            "detail": str((result or {}).get("detail") or "")[:400],
        }
        attempts.append(attempt)
        reachable = result.get("status") == "reachable" and result.get("robots_allowed") is True
        proof = None
        if reachable and proof_row:
            final_url = result.get("final_url") or url
            service_page = service_pages.get(url) or result
            checked_host = (urllib.parse.urlsplit(final_url).hostname or "").removeprefix("www.")
            service_host = (urllib.parse.urlsplit(service_page.get("final_url") or final_url).hostname or "").removeprefix("www.")
            if checked_host == service_host and not _is_non_first_party_url(final_url):
                proof = named_branch_proof(proof_row, service_class, result, service_page)
            if not proof:
                for target in result.get("contact_links") or []:
                    if target not in first_party_urls and len(first_party_urls) < len(urls) + 3:
                        first_party_urls.append(target)
                        service_pages[target] = service_page
        if proof:
            result["service_branch_evidence"] = proof
        if reachable and (proof or (matches and service_class not in SPECIALIST_CLASSES)):
            result["overture_url_attempts"] = attempts
            return (result.get("final_url") or url), result, extracted, matches, attempts
        if fallback is None and (result or {}).get("status") == "reachable":
            fallback = (result.get("final_url") or url, result, extracted)
        if (result or {}).get("status") == "reachable" and (result or {}).get("robots_allowed") is True:
            for link in (result or {}).get("place_links", []):
                target = link.get("url")
                if (target and target not in first_party_urls
                        and normalise_identity_name(raw.get("name")) == normalise_identity_name(link.get("name"))
                        and len(first_party_urls) < len(urls) + 3):
                    first_party_urls.append(target)
    if fallback:
        url, result, extracted = fallback
        result["overture_url_attempts"] = attempts
        return url, result, extracted, False, attempts
    if urls:
        return urls[0], {"status": "website_not_verified", "final_url": urls[0], "robots_allowed": None}, None, False, attempts
    return None, {"status": "website_missing", "final_url": None, "robots_allowed": None}, None, False, attempts


def _preserved_candidate_evidence(previous):
    """Keep independent and administrative evidence across website reassessment.

    Website reachability and identity fields are always recalculated. Independent
    council evidence and pricing history must not disappear during a retry.
    """
    return {key: previous[key] for key in (
        "independent_place_identity", "pricing_enrichment", "enrichment_approval",
        "evidence_backed_corrections", "council_draft_repair",
    ) if key in previous}


def _normalised_assessment_row(raw):
    """Normalise Overture fields without replacing them with website data."""
    row = dict(raw)
    row["sources_json"] = _as_sources(row.get("sources_json"))
    row["website"] = next(
        (url for url in _overture_website_urls(raw) if not _is_non_first_party_url(url)),
        None,
    )
    addresses = _as_sources(raw.get("addresses_json"))
    address = addresses[0] if isinstance(addresses, list) and addresses and isinstance(addresses[0], dict) else {}
    street = (address.get("street") or address.get("street_address") or address.get("address_line_1")
              or row.get("address_line_1"))
    town = (address.get("locality") or address.get("town") or address.get("city")
            or row.get("town_city") or row.get("town") or row.get("locality"))
    freeform = str(address.get("freeform") or row.get("address") or "").strip()
    if not street and freeform:
        parts = [part.strip() for part in freeform.split(",") if part.strip()]
        if len(parts) >= 2:
            street = parts[0]
            if not town:
                town = parts[-1]
        else:
            street = freeform
    row["address_line_1"] = str(street or "").strip()
    row["town_city"] = str(town or "").strip()
    return row


def _same_asserted_branch_location(raw, extracted):
    """Whether website structured data identifies the same street and locality."""
    if not isinstance(extracted, dict) or extracted.get("has_complete_branch_address") is not True:
        return False
    asserted_street = normalise_identity_name(raw.get("address_line_1") or raw.get("address"))
    observed_street = normalise_identity_name(extracted.get("street"))
    asserted_town = normalise_identity_name(raw.get("town_city") or raw.get("town") or raw.get("locality"))
    observed_town = normalise_identity_name(extracted.get("town"))
    # A provider's other branch may legitimately have a different address.
    return bool(
        asserted_street and observed_street and asserted_street == observed_street
        and asserted_town and observed_town and asserted_town == observed_town
    )


def _same_asserted_branch_postcode_conflict(raw, extracted):
    """A different postcode is material only for the exact same street/locality."""
    if not _same_asserted_branch_location(raw, extracted):
        return False
    observed_postcode = normalise_postcode(extracted.get("postcode"))
    asserted_postcode = normalise_postcode(raw.get("postcode"))
    return bool(observed_postcode and asserted_postcode and observed_postcode != asserted_postcode)


def _candidate_name_matches(raw, extracted):
    """Compare provider names without requiring a branch page to repeat its postcode."""
    if not isinstance(extracted, dict):
        return False
    candidate_raw = str(raw.get("name") or "").lower()
    evidence_raw = str(extracted.get("name") or "").lower()
    candidate_name = normalise_identity_name(candidate_raw)
    evidence_name = normalise_identity_name(evidence_raw)
    stop = {"the", "and", "funeral", "funerals", "director", "directors", "service", "services", "limited", "ltd", "plc"}
    candidate_tokens = {token for token in re.findall(r"[a-z0-9]+", candidate_raw) if token not in stop}
    evidence_tokens = {token for token in re.findall(r"[a-z0-9]+", evidence_raw) if token not in stop}
    token_match = (len(candidate_tokens & evidence_tokens) / max(1, min(len(candidate_tokens), len(evidence_tokens)))) >= 0.8
    return bool(candidate_name and evidence_name and (
        SequenceMatcher(None, candidate_name, evidence_name).ratio() >= 0.88 or token_match
    ))


def _first_party_website_conflicts(raw, extracted, *, verified_first_party):
    """Return only explicit conflicts supported by verified first-party evidence."""
    if not verified_first_party or not isinstance(extracted, dict):
        return []
    conflicts = []
    branch_status = str(extracted.get("branch_status") or extracted.get("business_status") or "").strip().lower()
    if (branch_status in {"closed", "permanently_closed", "permanently closed",
                          "temporarily_closed", "temporarily closed"}
            and _same_asserted_branch_location(raw, extracted)):
        conflicts.append("official_site_branch_closed")
    if _same_asserted_branch_postcode_conflict(raw, extracted):
        conflicts.append("official_site_branch_postcode_mismatch")
    # A different trading name is only a positive conflict when the page
    # identifies this exact branch address. Group names and branch aliases are
    # common, so a name-only mismatch is insufficient evidence by itself.
    if (_same_asserted_branch_location(raw, extracted)
            and extracted.get("name") and raw.get("name")
            and not _candidate_name_matches(raw, extracted)):
        conflicts.append("official_site_different_operator_at_same_address")
    return conflicts


def _candidate_evidence_matches(raw, extracted):
    if not isinstance(extracted, dict) or not _candidate_name_matches(raw, extracted):
        return False
    candidate_postcode = normalise_postcode(raw.get("postcode"))
    evidence_postcode = normalise_postcode(extracted.get("postcode"))
    # A missing page postcode is unknown for enrichment, but does not establish
    # the stronger name+location match required to unlock public publication.
    return bool(candidate_postcode and evidence_postcode and candidate_postcode == evidence_postcode)


def _is_non_first_party_url(url: str | None) -> bool:
    """Reject obvious intermediaries and non-provider pages as identity sources.

    These URLs may still be useful discovery leads, but must never be treated as
    provider-owned websites for automatic approval.
    """
    domain = website_domain(url)
    if not domain:
        return True
    blocked = set(DIRECTORY_DOMAINS) | {
        "yell.com", "cylex-uk.co.uk", "cylex-uk.com", "thomsonlocal.com",
        "scoot.co.uk", "freeindex.co.uk", "hotfrog.co.uk", "yellowtom.co.uk",
        "mylocalservices.co.uk", "approvedbusiness.co.uk", "allinlondon.co.uk",
        "thefarewellguide.co.uk", "companieshouse.gov.uk",
        "find-and-update.company-information.service.gov.uk", "facebook.com",
        "instagram.com", "linkedin.com", "m.facebook.com", "wikipedia.org",
        "wikidata.org", "bristol247.com", "rossgazette.com", "funeral-notices.co.uk",
        "death-notices.co.uk", "muchloved.org", "findglocal.com", "endole.co.uk",
        "beyond.life", "funeralrelated.co.uk", "arrangingafuneral.co.uk",
        "uk-funerals.co.uk", "nextdoor.co.uk",
    }
    if any(domain == item or domain.endswith("." + item) for item in blocked):
        return True
    # Inspect the full hostname as website_domain() intentionally reduces it
    # to a registrable domain for identity comparison.
    parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    hostname = (parsed.hostname or "").lower()
    host_parts = hostname.split(".")
    if host_parts and host_parts[0] in {"jobs", "careers", "recruitment", "news", "blog"}:
        return True
    if any(token in host_parts for token in ("directory", "listings", "classifieds", "jobs", "careers")):
        return True
    path = parsed.path.lower()
    if any(token in path for token in ("/search/", "/directory/", "/listing/", "/businesses/", "/jobs/", "/careers/", "/officers/", "/wiki/", "/news/", "/features/", "/articles/")):
        return True
    if parsed.path.lower().endswith((".pdf", ".doc", ".docx")):
        return True
    return False


@celery_app.task(name="everguide.overture.import_records", bind=True)
def import_overture_records(self, run_id: int, records: list[dict], source_release: str | None = None, finalize: bool = True):
    db = SessionLocal()
    run = db.get(OvertureImportRun, run_id)
    if not run:
        db.close()
        return {"status": "missing", "run_id": run_id}
    run.status = "running"
    run.started_at = _now()
    ingestion_method = ((run.outcomes or {}).get("_meta", {}) or {}).get("ingestion_method", "manual_csv")
    if ingestion_method == "scheduled_parquet":
        run.records_received = (run.records_received or 0) + len(records)
    else:
        run.records_received = max(run.records_received or 0, len(records))
    db.commit()
    imported = updated = skipped_existing = 0
    try:
        for raw in records:
            gers_id = str(raw.get("gers_id") or raw.get("id") or "").strip()
            name = str(raw.get("name") or "").strip()
            if not gers_id or not name:
                continue
            if ingestion_method == "scheduled_parquet":
                row = _normalised_assessment_row(raw)
                kind = classify_service(name=row.get("name"), basic_category=row.get("basic_category"),
                    taxonomy_primary=row.get("taxonomy_primary"), website="", description=row.get("description", ""), include_related=True)
                # Explicitly out-of-scope services never enter the candidate
                # database. Ambiguous category conflicts remain reviewable.
                if kind not in OVERTURE_CORE_SERVICE_CLASSES | {"uncertain", "service_category_conflict"}:
                    continue
            incoming_release = str(source_release or raw.get("version") or "")[:80] or None
            candidate = db.query(OvertureCandidate).filter(OvertureCandidate.gers_id == gers_id).with_for_update().first()
            # A release scan is insert-only: never rewrite an existing candidate,
            # including held or previously published records. Redelivered batches
            # can safely skip their own already-inserted IDs as well.
            if ingestion_method == "scheduled_parquet" and candidate is not None:
                skipped_existing += 1
                continue
            if candidate is None:
                candidate = OvertureCandidate(gers_id=gers_id, candidate_name=name[:240], postcode=str(raw.get("postcode") or "")[:12])
                db.add(candidate)
                db.flush()
                imported += 1
                previous_run_id = None
                previous_release = None
            else:
                if candidate.approved_corrections and candidate.status == "processing":
                    continue
                previous_run_id = candidate.last_import_run_id
                previous_release = candidate.source_release
                if not (previous_run_id == run.id and previous_release == incoming_release):
                    updated += 1
            candidate.source_release = incoming_release
            candidate.raw_data = dict(raw)
            candidate.last_import_run_id = run.id
            # Keep prior approved/published outcome stable; a resumed delivery
            # must not append duplicate observations for the same GERS id/run.
            reviewed_duplicate_hold = bool((candidate.assessment or {}).get("duplicate_review"))
            if candidate.outcome != "auto_approved_published" and not reviewed_duplicate_hold:
                candidate.status = "awaiting_enrichment"
                candidate.outcome = "awaiting_enrichment"
                candidate.last_checked_at = None
            same_run_observation_exists = (
                previous_run_id == run.id and previous_release == candidate.source_release
                and candidate.source_observation_id is not None
            )
            if not same_run_observation_exists:
                observation = SourceObservation(
                    source_type="overture_places", source_name="Overture Places",
                    source_url="https://docs.overturemaps.org/guides/places/",
                    confidence=_float_or_none(raw.get("confidence")),
                    observed_data={"gers_id": gers_id, "source_release": candidate.source_release,
                        "sources": _as_sources(raw.get("sources_json")), "record": dict(raw),
                        "confidence_semantics": "place_existence_confidence_not_field_or_service_confidence"},
                    review_status="pending",
                    notes="Overture discovery observation. Contributor source/licence lineage retained; not proof of service type or field accuracy.",
                )
                db.add(observation)
                db.flush()
                candidate.source_observation_id = observation.id
            effective = effective_overture_record(candidate)
            candidate.candidate_name = str(effective["name"]).strip()[:240]
            candidate.postcode = str(effective.get("postcode") or "")[:12]
            db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                action="source_observation_reused" if same_run_observation_exists else "source_observation_imported",
                detail={"gers_id": gers_id, "source_release": candidate.source_release,
                "source_observation_id": candidate.source_observation_id, "import_run_id": run.id}))
            db.commit()
        run.records_imported = (run.records_imported or 0) + imported
        run.records_updated = (run.records_updated or 0) + updated
        if ingestion_method == "scheduled_parquet":
            metadata = dict((run.outcomes or {}).get("_meta") or {})
            metadata["skipped_existing"] = int(metadata.get("skipped_existing") or 0) + skipped_existing
            run.outcomes = {**(run.outcomes or {}), "_meta": metadata}
        run.status = "imported" if finalize else "running"
        if finalize:
            run.completed_at = _now()
            db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id,
                action="import_completed", detail={"received": run.records_received,
                "imported": run.records_imported, "updated": run.records_updated, "source_release": source_release}))
        db.commit()
        if finalize and settings.overture_auto_process:
            process_overture_candidates.delay(run.id, 20)
        return {"status": run.status, "run_id": run.id, "imported": imported, "updated": updated, "skipped_existing": skipped_existing}
    except Exception as exc:
        db.rollback()
        run = db.get(OvertureImportRun, run_id)
        run.status = "failed"
        run.error_message = str(exc)[:2000]
        run.completed_at = _now()
        db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id,
            action="import_failed", detail={"error": run.error_message}))
        db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="everguide.overture.process_candidates", bind=True)
def process_overture_candidates(self, run_id: int | None = None, limit: int = 20, candidate_id: int | None = None):
    db = SessionLocal()
    run = db.get(OvertureImportRun, run_id) if run_id else None
    if run and run.status == "cancelled":
        db.close()
        return {"status": "cancelled", "run_id": run_id}
    run_metadata = dict(((run.outcomes or {}).get("_meta") or {})) if run else {}
    enrichment_retry_run = run_metadata.get("run_type") == "enrichment_retry"
    track_run_prices = run_metadata.get("run_type") in {"enrichment_retry", "new_listing_scan", "new_listing_pilot"}
    retry_candidate_ids = [int(value) for value in (run_metadata.get("candidate_ids") or [])] if enrichment_retry_run else []
    counts = Counter()
    checked = 0
    claimed_ids = []
    try:
        # Recover claims left behind by a terminated worker, then atomically
        # claim this batch so concurrent Celery workers cannot publish the same
        # candidate twice.
        stale_before = _now() - timedelta(minutes=45)
        stale_claims = db.query(OvertureCandidate).filter(
            OvertureCandidate.status == "processing",
            OvertureCandidate.updated_at < stale_before,
        )
        if settings.new_listing_workflow_enabled:
            if enrichment_retry_run:
                stale_claims = stale_claims.filter(OvertureCandidate.id.in_(retry_candidate_ids))
            elif run_id:
                stale_claims = stale_claims.filter(OvertureCandidate.last_import_run_id == run_id)
            elif candidate_id:
                stale_claims = stale_claims.filter(OvertureCandidate.id == candidate_id)
            else:
                # Unscoped background processing must not touch old records.
                return {"status": "unscoped_processing_disabled", "run_id": run_id}
        stale_claims.update({"status": OvertureCandidate.outcome, "updated_at": _now()}, synchronize_session=False)
        db.commit()
        if run:
            run = (db.query(OvertureImportRun)
                .filter(OvertureImportRun.id == run.id)
                .with_for_update()
                .populate_existing()
                .one())
            run_metadata = dict(((run.outcomes or {}).get("_meta") or {}))
            if run_metadata.get("run_type") in {"new_listing_scan", "new_listing_pilot"}:
                run_metadata["phase"] = "assessing_candidates"
                run.outcomes = {**(run.outcomes or {}), "_meta": run_metadata}
            run.status = "processing"
            run.started_at = run.started_at or _now()
            if enrichment_retry_run or "processing_batches_queued" in run_metadata:
                run_metadata["processing_batches_queued"] = max(
                    0, int(run_metadata.get("processing_batches_queued") or 0) - 1,
                )
                run.outcomes = {**(run.outcomes or {}), "_meta": run_metadata}
            db.commit()
        if enrichment_retry_run:
            query = db.query(OvertureCandidate).filter(
                OvertureCandidate.id.in_(retry_candidate_ids),
                OvertureCandidate.outcome.in_(["awaiting_enrichment", "exception_review"]),
                OvertureCandidate.status.in_(["awaiting_enrichment", "exception_review"]),
                OvertureCandidate.last_checked_at.is_(None),
            )
        else:
            query = db.query(OvertureCandidate).filter(
                OvertureCandidate.outcome == "awaiting_enrichment",
                OvertureCandidate.status == "awaiting_enrichment",
                OvertureCandidate.last_checked_at.is_(None),
            )
        # SQLAlchemy does not allow filter() after limit()/offset(). Apply the
        # import-run scope first, then order and cap the batch. This is the
        # normal scheduled-feed path (run_id is supplied by the importer).
        if run_id and not enrichment_retry_run:
            query = query.filter(OvertureCandidate.last_import_run_id == run_id)
        if candidate_id:
            query = query.filter(OvertureCandidate.id == candidate_id)
        query = query.order_by(OvertureCandidate.id.asc()).limit(max(1, min(int(limit), 50)))
        candidates = query.with_for_update(skip_locked=True).all()
        claimed_ids = [candidate.id for candidate in candidates]
        for candidate in candidates:
            candidate.status = "processing"
            candidate.updated_at = _now()
        db.commit()
        boundary_cache = {}
        boundary_errors = {}
        boundary_error = None
        boundary = None

        for candidate in candidates:
            previous_evidence = dict(candidate.first_party_evidence or {})
            location_identity = previous_evidence.get("independent_place_identity") or {}
            if location_identity.get("source") == "council_and_operator" and not verified_location(candidate):
                previous_evidence.pop("independent_place_identity")
            raw = effective_overture_record(candidate)
            geography_scope = str(raw.get("geography_scope") or "thurrock").lower()
            if geography_scope not in boundary_cache and geography_scope not in boundary_errors:
                try:
                    boundary_cache[geography_scope] = _get_ons_boundary(geography_scope)
                except Exception as exc:
                    boundary_errors[geography_scope] = str(exc)[:500]
            boundary = boundary_cache.get(geography_scope)
            boundary_error = boundary_errors.get(geography_scope)
            row = _normalised_assessment_row(raw)
            classification = assess_overture_candidate(
                row, point_in_thurrock=None, point_in_england=None,
                geography_scope=geography_scope, auto_approval_enabled=False,
                include_related=_uses_related_classification(candidate),
                minimum_confidence=settings.auto_approval_min_confidence,
            )
            # Publication is performed only by the Overture publication task,
            # after the postcode and draft-branch checks have completed.
            automatic_publication_allowed = False
            manual_enrichment_approval = dict(previous_evidence.get("enrichment_approval") or {})
            manually_approved = manual_enrichment_approval.get("status") == "approved_by_reviewer"
            if classification["outcome"] == "excluded":
                assessment = classification
                outcome = "excluded"
                evidence = {"boundary_error": boundary_error} if boundary_error else {}
            else:
                point = _inside_boundary(boundary, raw.get("longitude"), raw.get("latitude")) if boundary else None
                authority_codes = (_authority_codes_for_point(boundary, float(raw.get("longitude")), float(raw.get("latitude")))
                    if boundary and geography_scope == "england" and point is True else [])
                overture_urls = _overture_website_urls(raw)
                discovery_url = overture_urls[0] if overture_urls else None
                verified_url, verification, extracted, site_identity_matches, url_attempts = (
                    _verify_overture_supplied_sites(raw, classification.get("service_class"))
                )
                site_is_reachable = bool(
                    verified_url and verification.get("status") == "reachable"
                    and verification.get("robots_allowed") is True
                )
                # An Overture-supplied first-party URL with a successful,
                # robots-permitted check is enough to enrich a draft. Website
                # extraction is corroborating evidence; its absence is not a
                # positive identity conflict. Explicit same-branch conflicts
                # below still route the candidate to manual review.
                verified_first_party = site_is_reachable
                automatic_publication_allowed = False
                # Companies House is deliberately not consulted by this Overture
                # assessment path. Overture is the import and branch-identity source.
                conflict_codes = []
                conflict_codes.extend(_first_party_website_conflicts(
                    row, extracted, verified_first_party=verified_first_party
                ))
                identity_conflict_codes = {
                    "official_site_branch_closed",
                    "official_site_branch_postcode_mismatch",
                    "official_site_different_operator_at_same_address",
                }
                identity_conflict = any(code in identity_conflict_codes for code in conflict_codes)
                if identity_conflict:
                    conflict_codes.append("first_party_identity_mismatch")
                if verified_first_party:
                    row["website"] = verified_url
                evidence = {
                    **_preserved_candidate_evidence(previous_evidence),
                    "source_type": "first_party_website" if verified_first_party else None,
                    "discovery_url": discovery_url,
                    "discovery_url_class": "third_party_lead" if discovery_url and _is_non_first_party_url(discovery_url) else "overture_website",
                    "website_url": verified_url if verified_first_party else None,
                    "identity_evidence_status": (
                        "conflicting" if identity_conflict else
                        "matched" if site_identity_matches else "unverified"
                    ),
                    "verification_status": (verification or {}).get("status", "not_checked"),
                    "verification_detail": (verification or {}).get("detail"),
                    "robots_allowed": (verification or {}).get("robots_allowed"),
                    "page_title": (verification or {}).get("page_title"),
                    "robots_http_status": (verification or {}).get("robots_http_status"),
                    "robots_rules": (verification or {}).get("robots_rules"),
                    "related_business_evidence": (verification or {}).get("related_business_evidence", []),
                    "content_sha256": (verification or {}).get("content_sha256"),
                    "service_branch_evidence": (verification or {}).get("service_branch_evidence"),
                    "overture_url_attempts": url_attempts,
                    "extracted_identity_evidence": ({k: extracted.get(k) for k in (
                        "name", "street", "town", "postcode", "telephone", "email", "website",
                        "source_type", "country", "confidence", "funeral_signals", "branch_status", "has_complete_branch_address")}
                        if extracted else None),
                    "conflicting_identity_or_branch_evidence": bool(conflict_codes),
                    "conflict_codes": sorted(set(conflict_codes)),
                    "ons_boundary_code": (authority_codes[0] if len(authority_codes) == 1 else None)
                        if geography_scope == "england" else ONS_BOUNDARY_CODE if boundary else None,
                    "ons_boundary_codes": authority_codes if geography_scope == "england" else ([ONS_BOUNDARY_CODE] if boundary else []),
                    "geography_scope": geography_scope,
                    "point_in_scope": point,
                }
                duplicate_conflict, location_conflict = _overture_identity_collision_flags(db, candidate, evidence=evidence)
                verified_place = verified_location(candidate)
                if verified_place and any(location_duplicate_matches(db, candidate, values=verified_place["values"]).values()):
                    duplicate_conflict = True
                duplicate = (
                    str(raw.get("possible_duplicate", "")).lower() in {"true", "1", "yes"}
                    or duplicate_conflict
                )
                existing_conflict, parent_provider = _existing_provider_match(db, row, candidate=candidate, verified_website=verified_first_party, verified_location=site_identity_matches, evidence=evidence)
                assessment = assess_overture_candidate(
                    row, first_party_evidence=evidence, point_in_thurrock=point if geography_scope != "england" else None,
                    point_in_england=point if geography_scope == "england" else None,
                    geography_scope=geography_scope,
                    include_related=_uses_related_classification(candidate),
                    duplicate_conflict=duplicate, location_conflict=location_conflict,
                    existing_provider_conflict=existing_conflict,
                    # An unverified but reachable Overture site can support
                    # draft enrichment; it cannot independently unlock public
                    # publication. Preserve the Overture-only publication path
                    # when there is no site to contradict the source record.
                    # Enrichment eligibility and public publication are separate
                    # decisions. Publication remains guarded immediately below.
                    auto_approval_enabled=True,
                    minimum_confidence=settings.auto_approval_min_confidence,
                )
                outcome = assessment["outcome"]
                if manually_approved and outcome != "excluded":
                    outcome = "awaiting_enrichment"
                    assessment["manual_enrichment_approval"] = {
                        "approved_by": manual_enrichment_approval.get("approved_by"),
                        "approved_at": manual_enrichment_approval.get("approved_at"),
                    }
                    assessment["outcome"] = outcome
                if (outcome in {"awaiting_enrichment", "auto_approved_eligible"} and not site_is_reachable
                        and not manually_approved and not automatic_publication_allowed):
                    outcome = "exception_review"
                    assessment["outcome"] = outcome
                    assessment["reasons"] = ";".join(filter(None, [
                        assessment.get("reasons", ""),
                        "overture_first_party_website_unavailable",
                    ]))
                if boundary_error:
                    assessment["reasons"] = ";".join(filter(None, [assessment.get("reasons", ""), "official_ons_boundary_unavailable"]))
                    if outcome == "auto_approved_eligible":
                        outcome = "awaiting_enrichment"
                        assessment["outcome"] = outcome
                # Defence in depth: re-check the live setting at the exact write
                # boundary, even if an assessor or future adapter regresses.
                outcome = _enforce_publication_safety_gate(
                    assessment,
                    auto_approval_enabled=automatic_publication_allowed,
                    hold_reason=(
                        "awaiting_publication_check"
                        if settings.overture_auto_publish
                        else "automatic_publication_disabled"
                    ),
                )
                if outcome == "auto_approved_eligible":
                    # Re-check conflicts immediately before the write. Provider,
                    # branch, source observations and audit events commit atomically.
                    conflict_now, parent_provider = _existing_provider_match(db, row, candidate=candidate, verified_website=verified_first_party, verified_location=site_identity_matches, evidence=evidence)
                    if conflict_now:
                        outcome = "exception_review"
                        assessment["outcome"] = outcome
                        assessment["reasons"] = ";".join(filter(None, [assessment.get("reasons", ""), "existing_provider_or_branch_conflict"]))
                    else:
                        provider_website = row.get("website")
                        provider = parent_provider
                        created_provider = provider is None
                        if created_provider:
                            provider = Provider(
                                trading_name=row["name"], display_name=row["name"],
                                website=provider_website,
                                provider_type=OVERTURE_IMPORT_SERVICE_TYPES.get(_overture_candidate_service_class(candidate), "funeral_director"),
                                status="published", verification_status="approved", quality_status="confirmed",
                                notes="Automatically approved from Overture Places location data under " + assessment["ruleset_version"],
                            )
                            db.add(provider)
                        branch = Branch(
                            branch_name=row["name"], address_line_1=row["address_line_1"],
                            town_city=row["town_city"], county=None,
                            postcode=row["postcode"], telephone=(str(row.get("phone"))[:40] if row.get("phone") else None),
                            email=None, website=provider_website,
                            latitude=_float_or_none(raw.get("latitude")),
                            longitude=_float_or_none(raw.get("longitude")),
                            status="published", services=[],
                        )
                        provider.branches.append(branch)
                        db.flush()
                        candidate.provider_id = provider.id
                        candidate.branch_id = branch.id
                        outcome = "auto_approved_published"
                        assessment["outcome"] = outcome
                        candidate.status = candidate.outcome = outcome
                        if candidate.source_observation_id:
                            source_obs = db.get(SourceObservation, candidate.source_observation_id)
                            if source_obs:
                                source_obs.provider_id = provider.id
                                source_obs.branch_id = branch.id
                                source_obs.review_status = "accepted"
                        first_party_obs = None
                        if verified_first_party and extracted:
                            first_party_obs = SourceObservation(
                                provider_id=provider.id, branch_id=branch.id,
                                source_type="provider_owned_website_structured_data",
                                source_name="Provider-owned website (optional corroborating evidence)",
                                source_url=evidence["website_url"],
                                confidence=_float_or_none(extracted.get("confidence")),
                                observed_data={k: extracted.get(k) for k in (
                                    "name", "street", "town", "postcode", "telephone", "email", "website",
                                    "source_type", "country", "confidence", "funeral_signals", "has_complete_branch_address")},
                                review_status="accepted",
                                notes="Optional corroborating evidence. Overture remains the published source for the branch record.",
                            )
                            db.add(first_party_obs)
                            db.flush()
                        db.add(AuditEvent(entity_type="provider", entity_id=provider.id,
                            action="auto_approved_published" if created_provider else "auto_approved_branch_added", detail={
                                "overture_candidate_id": candidate.id, "gers_id": candidate.gers_id,
                                "branch_id": branch.id, "overture_observation_id": candidate.source_observation_id,
                                "first_party_observation_id": first_party_obs.id if first_party_obs else None,
                                "overture_source_confidence": assessment.get("source_confidence"),
                                "ruleset_version": assessment.get("ruleset_version"),
                                "source_licences": assessment.get("source_licences"),
                                "ons_boundary_code": evidence.get("ons_boundary_code"),
                                "ons_boundary_codes": evidence.get("ons_boundary_codes", []),
                                "geography_scope": geography_scope,
                                "existing_parent_provider_reused": not created_provider,
                            }))
                        db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                            action="auto_approved_published", detail={"provider_id": provider.id, "branch_id": branch.id}))
            if manually_approved:
                evidence["enrichment_approval"] = manual_enrichment_approval
            if (outcome == "awaiting_enrichment" and evidence.get("website_url")
                    and evidence.get("robots_allowed") is True and (not boundary_error or manually_approved)):
                provider, branch, draft_error = _ensure_overture_draft_branch(
                    db, candidate, row, evidence["website_url"], verified_website=verified_first_party, verified_location=site_identity_matches, evidence=evidence,
                )
                if draft_error:
                    outcome = "exception_review"
                    assessment["reasons"] = ";".join(filter(None, [assessment.get("reasons", ""), draft_error]))
                    assessment["outcome"] = outcome
                else:
                    outcome = "enrichment_approved"
                    approval_status = "approved_by_reviewer" if manually_approved else "auto_approved"
                    evidence["enrichment_approval"] = {
                        "status": approval_status,
                        "approved_by": manual_enrichment_approval.get("approved_by") if manually_approved else "system:overture_no_obvious_conflict",
                        "approved_at": manual_enrichment_approval.get("approved_at") if manually_approved else _now().isoformat(),
                        "source": "overture_supplied_website_url",
                        "provider_id": provider.id,
                        "branch_id": branch.id,
                    }
                    assessment["enrichment_approval"] = approval_status
                    assessment["outcome"] = outcome
                    db.add(AuditEvent(
                        entity_type="overture_candidate",
                        entity_id=candidate.id,
                        action="enrichment_approved",
                        detail={"provider_id": provider.id, "branch_id": branch.id,
                                "approval_status": approval_status,
                                "website_url": evidence["website_url"]},
                        actor=evidence["enrichment_approval"]["approved_by"],
                    ))
            if outcome == "awaiting_enrichment":
                attempt_count = int(previous_evidence.get("enrichment_attempt_count") or 0) + 1
                evidence["enrichment_attempt_count"] = attempt_count
                if attempt_count < MAX_ENRICHMENT_ATTEMPTS:
                    delay_days = ENRICHMENT_RETRY_DELAYS_DAYS[min(attempt_count - 1, len(ENRICHMENT_RETRY_DELAYS_DAYS) - 1)]
                    evidence["next_retry_at"] = (_now() + timedelta(days=delay_days)).isoformat()
                else:
                    evidence["next_retry_at"] = None
                    evidence["retry_limit_reached"] = True
            else:
                evidence["enrichment_attempt_count"] = int(previous_evidence.get("enrichment_attempt_count") or 0)
                evidence["next_retry_at"] = None
            # A source refresh or enrichment retry must not erase a recorded
            # location/duplicate review; publication is checked separately.
            duplicate_review = (candidate.assessment or {}).get("duplicate_review")
            if duplicate_review:
                assessment["duplicate_review"] = duplicate_review
            resolution = assessment.get("service_category_resolution")
            if resolution and resolution != (candidate.assessment or {}).get("service_category_resolution"):
                db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                    action="service_category_resolved_from_first_party", actor="system:overture_assessment",
                    detail={"gers_id": candidate.gers_id, "source_observation_id": candidate.source_observation_id,
                            **resolution}))
            candidate.assessment = assessment
            candidate.first_party_evidence = evidence
            pricing_queued = False
            if outcome in {"auto_approved_published", "enrichment_approved"} and candidate.provider_id and candidate.branch_id:
                pricing_queued = queue_overture_candidate_for_pricing(
                    db,
                    candidate,
                    trigger=("reviewer_approved_enrichment" if manually_approved else
                             "automatic_approval" if outcome == "auto_approved_published" else
                             "automatic_overture_enrichment_approval"),
                    requested_by=(manual_enrichment_approval.get("approved_by") if manually_approved else "system"),
                    run_id=run.id if run else None,
                )
                if pricing_queued and track_run_prices:
                    run = (db.query(OvertureImportRun)
                        .filter(OvertureImportRun.id == run.id)
                        .with_for_update()
                        .populate_existing()
                        .one())
                    run_metadata = dict(((run.outcomes or {}).get("_meta") or {}))
                    run_metadata["pricing_enrichment_queued"] = int(run_metadata.get("pricing_enrichment_queued") or 0) + 1
                    run.outcomes = {**(run.outcomes or {}), "_meta": run_metadata}
            candidate.outcome = outcome
            candidate.status = outcome
            if outcome == "excluded" and candidate.source_observation_id:
                source_obs = db.get(SourceObservation, candidate.source_observation_id)
                if source_obs:
                    source_obs.review_status = "rejected"
            candidate.last_checked_at = _now()
            counts[outcome] += 1
            checked += 1
            db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                action="automated_assessment_completed", detail={"outcome": outcome,
                "reasons": assessment.get("reasons", ""), "ruleset_version": assessment.get("ruleset_version")}))
            db.commit()
            if pricing_queued:
                dispatch_queued_price_enrichment([candidate.id])

        if run:
            run = (db.query(OvertureImportRun)
                .filter(OvertureImportRun.id == run.id)
                .with_for_update()
                .populate_existing()
                .one())
            run_metadata = dict(((run.outcomes or {}).get("_meta") or {}))
            processed_total = (run.records_processed or 0) + checked
            if track_run_prices:
                latest_metadata = dict(((run.outcomes or {}).get("_meta") or {}))
                run_metadata["pricing_enrichment_queued"] = max(
                    int(run_metadata.get("pricing_enrichment_queued") or 0),
                    int(latest_metadata.get("pricing_enrichment_queued") or 0),
                )
                run_metadata["pricing_enrichment_terminal"] = max(
                    int(run_metadata.get("pricing_enrichment_terminal") or 0),
                    int(latest_metadata.get("pricing_enrichment_terminal") or 0),
                )
                run_metadata["pricing_enrichment_outcomes"] = latest_metadata.get(
                    "pricing_enrichment_outcomes", run_metadata.get("pricing_enrichment_outcomes", {}),
                )
            run.records_processed = processed_total
            previous = {k: int(v) for k, v in (run.outcomes or {}).items() if k != "_meta"}
            for key, value in counts.items():
                previous[key] = previous.get(key, 0) + int(value)
            run.outcomes = {**previous, "_meta": run_metadata}
            run_scope = (OvertureCandidate.id.in_(retry_candidate_ids)
                if enrichment_retry_run else OvertureCandidate.last_import_run_id == run.id)
            processable_outcomes = (["awaiting_enrichment", "exception_review"]
                if enrichment_retry_run else ["awaiting_enrichment"])
            unclaimed = db.query(OvertureCandidate).filter(
                run_scope,
                OvertureCandidate.outcome.in_(processable_outcomes),
                OvertureCandidate.status.in_(processable_outcomes),
                OvertureCandidate.last_checked_at.is_(None)).count()
            in_progress = db.query(OvertureCandidate).filter(
                run_scope,
                OvertureCandidate.outcome.in_(processable_outcomes),
                OvertureCandidate.status == "processing").count()
            pending_batches = int(run_metadata.get("processing_batches_queued") or 0)
            next_batch_count = 0
            if unclaimed and not in_progress and not pending_batches:
                next_batch_count = min(8, (unclaimed + 19) // 20)
                run_metadata["processing_batches_queued"] = next_batch_count
                pending_batches = next_batch_count
            if unclaimed or in_progress or pending_batches:
                run.status = "processing"
                run.completed_at = None
            elif track_run_prices and int(run_metadata.get("pricing_enrichment_queued") or 0) > int(run_metadata.get("pricing_enrichment_terminal") or 0):
                run.status = "price_enrichment"
                run_metadata["phase"] = "checking_prices"
                run.completed_at = None
            else:
                run.status = "completed"
                if run_metadata.get("run_type") in {"new_listing_scan", "new_listing_pilot"}:
                    run_metadata["phase"] = "complete"
                run.completed_at = _now()
            run.outcomes = {**(run.outcomes or {}), "_meta": run_metadata}
            db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id,
                action="processing_batch_completed", detail={"records_processed_this_batch": checked,
                "records_processed_total": run.records_processed, "unclaimed": unclaimed,
                "in_progress": in_progress, "outcomes_this_batch": dict(counts),
                "processing_batches_queued": pending_batches,
                "pricing_enrichment_queued": run_metadata.get("pricing_enrichment_queued", 0),
                "pricing_enrichment_terminal": run_metadata.get("pricing_enrichment_terminal", 0),
                "boundary_errors": boundary_errors}))
            db.commit()
            if next_batch_count:
                for _ in range(next_batch_count):
                    process_overture_candidates.delay(run.id, 20)
        elif checked and candidate_id is None:
            unprocessed = db.query(OvertureCandidate).filter(
                OvertureCandidate.outcome == "awaiting_enrichment",
                OvertureCandidate.status == "awaiting_enrichment",
                OvertureCandidate.last_checked_at.is_(None),
            ).count()
            if unprocessed:
                process_overture_candidates.delay(None, 20)
        return {"status": "completed", "run_id": run_id, "records_processed": checked,
            "outcomes": dict(counts), "boundary_verified": bool(boundary_cache) and not bool(boundary_errors)}
    except Exception as exc:
        db.rollback()
        if claimed_ids:
            db.query(OvertureCandidate).filter(
                OvertureCandidate.id.in_(claimed_ids),
                OvertureCandidate.status == "processing").update(
                    {"status": "awaiting_enrichment", "updated_at": _now()}, synchronize_session=False)
            db.commit()
        if run_id:
            run = db.get(OvertureImportRun, run_id)
            if run:
                run.status = "failed"
                run.error_message = str(exc)[:2000]
                run.completed_at = _now()
                db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id,
                    action="processing_failed", detail={"error": run.error_message}))
                db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="everguide.overture.retry_awaiting_enrichment", bind=True)
def retry_awaiting_enrichment(self):
    """Requeue due enrichment-only candidates only when scheduled processing is enabled."""
    if not settings.overture_scheduled_tasks_enabled:
        return {"status": "disabled", "requeued": 0, "retry_limits_reached": 0}
    db = SessionLocal()
    now = _now()
    requeued = 0
    exhausted = 0
    try:
        candidates = db.query(OvertureCandidate).filter(
            OvertureCandidate.outcome == "awaiting_enrichment",
            OvertureCandidate.status == "awaiting_enrichment",
            OvertureCandidate.last_checked_at.is_not(None),
        ).order_by(OvertureCandidate.last_checked_at.asc()).all()
        for candidate in candidates:
            evidence = dict(candidate.first_party_evidence or {})
            attempts = int(evidence.get("enrichment_attempt_count") or 1)
            if attempts >= MAX_ENRICHMENT_ATTEMPTS:
                if not evidence.get("retry_limit_reached"):
                    evidence["retry_limit_reached"] = True
                    evidence["next_retry_at"] = None
                    candidate.first_party_evidence = evidence
                    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                        action="enrichment_retry_limit_reached", detail={"attempt_count": attempts}))
                    exhausted += 1
                continue
            retry_at = evidence.get("next_retry_at")
            if retry_at:
                try:
                    due = datetime.fromisoformat(str(retry_at).replace("Z", "+00:00"))
                    if due.tzinfo is None:
                        due = due.replace(tzinfo=timezone.utc)
                except ValueError:
                    # Invalid retry metadata is not treated as permission to retry.
                    continue
            else:
                # Legacy candidates processed before retry metadata: wait at least
                # two days after their last assessment before the first retry.
                last_checked = candidate.last_checked_at
                if last_checked.tzinfo is None:
                    last_checked = last_checked.replace(tzinfo=timezone.utc)
                due = last_checked + timedelta(days=2)
            if due > now:
                continue
            candidate.last_checked_at = None
            candidate.updated_at = now
            evidence["retry_queued_at"] = now.isoformat()
            candidate.first_party_evidence = evidence
            db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                action="enrichment_retry_queued", detail={"attempt_count": attempts, "retry_due_at": due.isoformat()}))
            requeued += 1
        db.commit()
        if requeued:
            process_overture_candidates.delay(None, 20)
        return {"status": "completed", "requeued": requeued, "retry_limits_reached": exhausted}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@celery_app.task(name="everguide.overture.recover_stalled_processing_runs")
def recover_stalled_processing_runs():
    """Resume interrupted active runs after their claims and progress go stale."""
    db = SessionLocal()
    now = _now()
    cutoff = now - timedelta(minutes=45)
    resumed = []
    try:
        runs = (db.query(OvertureImportRun).filter(OvertureImportRun.status == "processing")
                .with_for_update(skip_locked=True).all())
        for run in runs:
            meta = dict((run.outcomes or {}).get("_meta") or {})
            is_retry = meta.get("run_type") == "enrichment_retry"
            if is_retry:
                ids = [int(value) for value in (meta.get("candidate_ids") or [])]
                if not ids:
                    continue
                scope = OvertureCandidate.id.in_(ids)
                eligible_outcomes = ["awaiting_enrichment", "exception_review"]
            else:
                scope = OvertureCandidate.last_import_run_id == run.id
                eligible_outcomes = ["awaiting_enrichment"]
            candidates = db.query(OvertureCandidate).filter(scope)
            recent_activity = (db.query(func.max(AuditEvent.created_at)).filter(
                AuditEvent.entity_type == "overture_import_run", AuditEvent.entity_id == run.id,
                AuditEvent.action.in_(["processing_batch_completed", "stalled_processing_run_resumed"])).scalar())
            recent_activity = recent_activity or run.started_at or run.created_at
            if recent_activity.tzinfo is None:
                recent_activity = recent_activity.replace(tzinfo=timezone.utc)
            if recent_activity > cutoff:
                continue
            if candidates.filter(OvertureCandidate.status == "processing",
                                 OvertureCandidate.updated_at >= cutoff).count():
                continue
            stale_claims = candidates.filter(OvertureCandidate.status == "processing",
                OvertureCandidate.outcome.in_(eligible_outcomes), OvertureCandidate.updated_at < cutoff).all()
            for candidate in stale_claims:
                candidate.status = candidate.outcome
                candidate.last_checked_at = None
                candidate.updated_at = now
            db.flush()
            waiting = candidates.filter(OvertureCandidate.outcome.in_(eligible_outcomes),
                OvertureCandidate.status.in_(eligible_outcomes), OvertureCandidate.last_checked_at.is_(None)).count()
            if not waiting:
                continue
            meta["processing_batches_queued"] = 0
            run.outcomes = {**(run.outcomes or {}), "_meta": meta}
            run.error_message = None
            db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id,
                action="stalled_processing_run_resumed", detail={"stale_claims_recovered": len(stale_claims),
                "unprocessed_candidates": waiting, "reconciled_at": now.isoformat()}))
            resumed.append(run.id)
        db.commit()
        for run_id in resumed:
            process_overture_candidates.delay(run_id, 20)
        return {"resumed_runs": resumed}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@celery_app.task(name="everguide.overture.reconcile_stale_import_runs", bind=True)
def reconcile_stale_overture_import_runs(self):
    """Recover stale batches only when scheduled processing is enabled."""
    if not settings.overture_scheduled_tasks_enabled:
        return {"status": "disabled", "resumed_runs": [], "completed_runs": [], "failed_runs": []}
    db = SessionLocal()
    now = _now()
    stale_run_before = now - timedelta(hours=24)
    stale_claim_before = now - timedelta(minutes=45)
    resumed_runs = []
    completed_runs = []
    failed_runs = []
    try:
        runs = db.query(OvertureImportRun).filter(
            OvertureImportRun.status.in_(["running", "processing"]),
        ).order_by(OvertureImportRun.id.asc()).all()
        for run in runs:
            started = run.started_at or run.created_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if started > stale_run_before:
                continue
            candidate_query = db.query(OvertureCandidate).filter(OvertureCandidate.last_import_run_id == run.id)
            candidate_count = candidate_query.count()
            stale_claims = candidate_query.filter(
                OvertureCandidate.status == "processing",
                OvertureCandidate.updated_at < stale_claim_before,
            ).update({
                "status": "awaiting_enrichment", "last_checked_at": None, "updated_at": now,
            }, synchronize_session=False)
            active_claims = candidate_query.filter(OvertureCandidate.status == "processing").count()
            unprocessed = candidate_query.filter(
                OvertureCandidate.outcome == "awaiting_enrichment",
                OvertureCandidate.status == "awaiting_enrichment",
                OvertureCandidate.last_checked_at.is_(None),
            ).count()
            if active_claims:
                continue
            linked_candidates = candidate_query.all()
            processed_candidates = [item for item in linked_candidates if item.last_checked_at is not None]
            outcome_counts = Counter(item.outcome for item in processed_candidates if item.outcome)
            run.records_processed = len(processed_candidates)
            metadata = (run.outcomes or {}).get("_meta", {}) if isinstance(run.outcomes, dict) else {}
            run.outcomes = {**dict(outcome_counts), "_meta": metadata}
            if unprocessed:
                run.status = "processing"
                run.error_message = None
                resumed_runs.append(run.id)
                action = "stale_import_run_resumed"
            elif candidate_count == 0:
                run.status = "failed"
                run.error_message = "Stale import run had no linked candidate records; closed by automated recovery."
                run.completed_at = now
                failed_runs.append(run.id)
                action = "stale_import_run_closed_without_candidates"
            else:
                run.status = "completed"
                run.completed_at = now
                run.error_message = None
                completed_runs.append(run.id)
                action = "stale_import_run_completed_after_reconciliation"
            db.add(AuditEvent(entity_type="overture_import_run", entity_id=run.id, action=action, detail={
                "candidate_count": candidate_count, "stale_claims_recovered": stale_claims,
                "unprocessed_candidates": unprocessed, "reconciled_at": now.isoformat(),
                "reason": "run exceeded 24-hour recovery threshold and had no active candidate claims",
            }))
        db.commit()
        for run_id in resumed_runs:
            process_overture_candidates.delay(run_id, 20)
        return {"status": "completed", "resumed_runs": resumed_runs,
            "completed_runs": completed_runs, "failed_orphaned_runs": failed_runs}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
