"""Conservative, side-effect-free checks for publishing Overture drafts."""
from __future__ import annotations

import math
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from app.candidate_quality import is_valid_uk_postcode

TRANSIENT_PUBLICATION_REASONS = {"postcode_lookup_unavailable_or_not_found", "postcode_lookup_unavailable"}
PUBLICATION_RETRY_DELAY = timedelta(hours=6)
PUBLICATION_MAX_ATTEMPTS = 4


def _timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def publication_retry_due(candidate, *, now=None):
    """Retry transient holds within a bound, or when assessment evidence changes."""
    gate = dict((candidate.assessment or {}).get("publication_gate") or {})
    if gate.get("status") != "held":
        return True
    # Initial enrichment creates a placeholder, not an actual publication
    # decision. Older records used a misleading disabled label for this state.
    if not gate.get("checked_at") and gate.get("reason") in {"awaiting_publication_check", "automatic_publication_disabled"}:
        return True
    # A newly corroborated place explicitly clears the old check timestamp;
    # keep the prior gate for audit and allow one fresh publication decision.
    evidence = getattr(candidate, 'first_party_evidence', None) or {}
    identity = evidence.get('independent_place_identity') or {}
    if (not gate.get('checked_at') and (identity.get('status') == 'matched' or evidence.get('service_branch_evidence'))
            and (candidate.assessment or {}).get('previous_place_identity_gate')):
        return True
    checked = _timestamp(gate.get("checked_at"))
    assessed = _timestamp(candidate.last_checked_at)
    if checked and assessed and assessed > checked:
        return True
    reasons = set(gate.get("reasons") or [])
    if not reasons or not reasons.issubset(TRANSIENT_PUBLICATION_REASONS):
        return False
    if int(gate.get("attempt_count") or 1) >= PUBLICATION_MAX_ATTEMPTS:
        return False
    return checked is None or (now or datetime.now(timezone.utc)) >= checked + PUBLICATION_RETRY_DELAY


def lookup_postcodes(postcodes: list[str], *, opener=None, include_diagnostics=False) -> dict[str, dict | None]:
    """Look up at most 100 postcodes; failure leaves all results unknown."""
    normalized = list(dict.fromkeys(" ".join(str(p or "").upper().split()) for p in postcodes))
    normalized = [p for p in normalized if is_valid_uk_postcode(p)]
    if len(normalized) > 100:
        raise ValueError("postcode lookup accepts at most 100 postcodes")
    if not normalized:
        return {}
    results = {p: ({"_lookup_error": "unavailable"} if include_diagnostics else None) for p in normalized}
    request = urllib.request.Request(
        "https://api.postcodes.io/postcodes",
        data=json.dumps({"postcodes": normalized}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "Everguide postcode publication check"}, method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=20) as response:
            payload = json.loads(response.read())
        if not isinstance(payload, dict) or payload.get("status") != 200 or not isinstance(payload.get("result"), list):
            return results
        for item in payload["result"]:
            if not isinstance(item, dict):
                continue
            query = " ".join(str(item.get("query") or "").upper().split())
            if query in results:
                if isinstance(item.get("result"), dict):
                    results[query] = item["result"]
                elif item.get("result") is None and "result" in item:
                    results[query] = {"_lookup_error": "not_found"} if include_diagnostics else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, TypeError):
        pass
    return results


def postcode_location_reason(raw: dict, postcode_result: dict | None, *, max_distance_km: float = 5) -> str | None:
    """Compare the Overture point to the postcode centroid, holding unknowns.

    Postcode centroids can cover a substantial area, particularly in rural
    locations. The 5 km threshold is a review signal, not proof of an error.
    """
    if not is_valid_uk_postcode(raw.get("postcode")):
        return "invalid_or_missing_uk_postcode"
    if not postcode_result:
        return "postcode_lookup_unavailable_or_not_found"
    if postcode_result.get("_lookup_error") == "unavailable":
        return "postcode_lookup_unavailable"
    if postcode_result.get("_lookup_error") == "not_found":
        return "postcode_not_found"
    if postcode_result.get("country") != "England":
        return "postcode_outside_england"
    try:
        lat1, lon1 = float(raw["latitude"]), float(raw["longitude"])
        lat2, lon2 = float(postcode_result["latitude"]), float(postcode_result["longitude"])
        if not all(math.isfinite(n) for n in (lat1, lon1, lat2, lon2)):
            raise ValueError("non-finite coordinate")
        if not (-90 <= lat1 <= 90 and -90 <= lat2 <= 90 and -180 <= lon1 <= 180 and -180 <= lon2 <= 180):
            raise ValueError("invalid coordinate")
    except (KeyError, TypeError, ValueError):
        return "postcode_or_candidate_coordinates_missing"
    a = math.sin(math.radians(lat2-lat1)/2)**2 + math.cos(math.radians(lat1))*math.cos(math.radians(lat2))*math.sin(math.radians(lon2-lon1)/2)**2
    distance = 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(a)))
    return "postcode_coordinate_mismatch" if distance > max_distance_km * 1000 else None


def publish_eligible_draft(db, candidate, provider, branch, reasons: list[str], *, enabled: bool) -> bool:
    """Publish one assessed Overture branch, in the caller's transaction.

    The caller must lock and freshly assess the candidate and its linked
    records. Never publish sibling branches or change price evidence.
    """
    from app.models import AuditEvent

    if not enabled or reasons or candidate.outcome not in {"enrichment_approved", "exception_review"}:
        return False
    if not provider or not branch or candidate.provider_id != provider.id or candidate.branch_id != branch.id:
        return False
    if branch.provider_id != provider.id or provider.status not in {"draft", "published"} or branch.status != "draft":
        return False
    provider.status = "published"
    branch.status = "published"
    candidate.status = candidate.outcome = "auto_approved_published"
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                      action="auto_approved_published", actor="system:overture_publication",
                      detail={"provider_id": provider.id, "branch_id": branch.id,
                              "gers_id": candidate.gers_id, "source_release": candidate.source_release}))
    return True
