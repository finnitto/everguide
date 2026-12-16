"""Reviewer-controlled publication directly from verified local-authority sources."""

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import exists, func, or_, text
from sqlalchemy.orm import Session

from app.candidate_quality import normalise_postcode, normalise_text
from app.council_venues import COUNCIL_VENUE_SOURCE, VENUE_TYPES, CouncilVenueInput, clean_venue_name, venue_name_key, verify_council_venue
from app.database import get_db
from app.identity_review_auth import require_identity_reviewer
from app.models import AuditEvent, Branch, OvertureCandidate, Provider, ProviderAccessRequest, SourceObservation
from app.new_listing_handoff import CouncilSourceTransfer, PreparedCouncilVenue, _lock_destination_for_insert, _similar_name
from app.overture_tasks import _overture_coordinate_distance_metres

router = APIRouter(prefix="/api/v1/council-venues", tags=["council venues"])


class CouncilVenuePublish(CouncilVenueInput):
    preview_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


def _verify(payload):
    try:
        return verify_council_venue(payload)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)[:400]) from exc


def _matching_branch(db, venue):
    name_key = venue_name_key(venue["name"])
    town = normalise_text(venue["town_city"])
    postcode = normalise_postcode(venue["postcode"])
    point = venue["longitude"], venue["latitude"]
    local = [func.lower(Branch.town_city) == venue["town_city"].lower(),
             Branch.latitude.between(venue["latitude"] - 0.02, venue["latitude"] + 0.02)]
    if postcode:
        local.append(func.upper(func.replace(Branch.postcode, " ", "")) == postcode)
    matches = []
    overture_linked = exists().where(OvertureCandidate.branch_id == Branch.id)
    for branch, provider, imported in db.query(Branch, Provider, overture_linked).join(Provider).filter(
        Provider.provider_type.in_(VENUE_TYPES), or_(*local)
    ):
        if venue_name_key(branch.branch_name) != name_key:
            continue
        distance = None
        if branch.longitude is not None and branch.latitude is not None:
            distance = _overture_coordinate_distance_metres(point, (branch.longitude, branch.latitude))
        same_postcode = postcode and normalise_postcode(branch.postcode) == postcode
        near = distance is not None and distance <= 250
        if same_postcode or near:
            matches.append((branch, provider, imported))
        elif normalise_text(branch.town_city) == town:
            if imported and branch.status == "draft":
                continue
            raise HTTPException(409, "A same-name listing in this town has a conflicting location.")
    public = [match for match in matches if match[0].status == match[1].status == "published"]
    if len(public) == 1 and all(match in public or (match[2] and match[0].status == "draft") for match in matches):
        matches = public
    if len(matches) > 1 and all(imported and branch.status == "draft" and provider.status != "suspended"
                                and provider.status != "rejected" for branch, provider, imported in matches):
        # Create the official listing without merging or promoting competing
        # Overture drafts. Future Overture publication sees the council record.
        return None, None
    if len(matches) > 1:
        raise HTTPException(409, "Several directory branches match this venue.")
    if matches:
        branch, provider, _ = matches[0]
        if branch.status not in {"draft", "published"} or provider.status not in {
            "draft", "approved", "needs_review", "published",
        }:
            raise HTTPException(409, "The matching directory listing is suspended or unavailable.")
        return branch, provider
    return None, None


def _fingerprint(venue, branch_id):
    evidence = {
        **venue,
        "location_source": {k: v for k, v in venue["location_source"].items() if k != "sha256"},
        "service_sources": {category: {k: v for k, v in source.items() if k != "sha256"}
                            for category, source in venue["service_sources"].items()},
        "matched_branch_id": branch_id,
    }
    return hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@router.post("/preview")
def preview_council_venue(payload: CouncilVenueInput, reviewer: str = Depends(require_identity_reviewer),
                          db: Session = Depends(get_db)):
    venue = _verify(payload)
    branch, _ = _matching_branch(db, venue)
    branch_id = branch.id if branch else None
    return {"action": "update" if branch else "create", "branch_id": branch_id, "venue": venue,
            "preview_fingerprint": _fingerprint(venue, branch_id)}


@router.post("/publish")
def publish_council_venue(payload: CouncilVenuePublish, reviewer: str = Depends(require_identity_reviewer),
                          db: Session = Depends(get_db)):
    venue = _verify(payload)
    return publish_verified_council_venue(db, venue, actor=reviewer, preview_fingerprint=payload.preview_fingerprint)


@router.post("/drafts/{branch_id}/publish-verified")
def publish_laptop_verified_draft(
    branch_id: int, payload: PreparedCouncilVenue, reviewer: str = Depends(require_identity_reviewer),
    db: Session = Depends(get_db),
):
    """Apply a reviewer's fresh laptop evidence to the exact transferred draft."""
    from app.council_venues import council_host

    venue = payload.venue
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    _lock_destination_for_insert(db)
    branch = db.get(Branch, branch_id)
    if not branch or branch.status != "draft" or db.get(Provider, branch.provider_id).status != "draft":
        raise HTTPException(409, "The target must be an unpublished branch and provider.")
    observations = db.query(SourceObservation).filter_by(
        branch_id=branch_id, source_type=COUNCIL_VENUE_SOURCE, review_status="pending",
    ).limit(2).all()
    if len(observations) != 1 or not observations[0].observed_data.get("handoff_identity"):
        raise HTTPException(409, "The branch must have one pending council handoff observation.")
    original = observations[0].observed_data["venue"]
    for key in ("name", "authority", "postcode", "address_line_1", "town_city", "point_source", "services"):
        if original.get(key) != venue.get(key):
            raise HTTPException(409, f"Verification changed the transferred {key}.")
    for key in ("latitude", "longitude"):
        value = venue.get(key)
        if (type(value) not in (int, float) or not abs(original[key] - value) <= 0.00001
                or getattr(branch, key) is None or not abs(getattr(branch, key) - value) <= 0.00001):
            raise HTTPException(409, "Verification changed the transferred coordinates.")
    if any(getattr(branch, field) != venue[field] for field in ("address_line_1", "town_city", "postcode")) or branch.branch_name != venue["name"]:
        raise HTTPException(409, "Draft identity or address changed since transfer.")
    sources = venue.get("service_sources")
    if not isinstance(sources, dict) or set(sources) != set(original["services"]):
        raise HTTPException(422, "Provide fresh evidence for each transferred service.")
    try:
        for raw in [venue.get("location_source"), *sources.values()]:
            source = CouncilSourceTransfer.model_validate(raw)
            if (source.url.scheme != "https" or source.url.username or source.url.password
                    or council_host(str(source.url)) != venue["authority"]):
                raise ValueError("Council evidence must stay on the verified authority's site.")
    except ValueError as exc:
        raise HTTPException(422, "Invalid official council source evidence.") from exc

    matched, _ = _matching_branch(db, venue)
    if not matched or matched.id != branch_id:
        raise HTTPException(409, "Publication checks did not identify this exact draft.")
    postcode = normalise_postcode(venue["postcode"])
    lat, lon = venue["latitude"], venue["longitude"]
    nearby = [Branch.latitude.between(lat - .01, lat + .01) & Branch.longitude.between(lon - .02, lon + .02)]
    if postcode:
        nearby.append(func.replace(func.upper(Branch.postcode), " ", "") == postcode)
    possible_duplicates = db.query(Branch, Provider).join(Provider).filter(Branch.id != branch_id, or_(*nearby))
    for other, provider in possible_duplicates:
        if _similar_name(venue["name"], other.branch_name) or _similar_name(venue["name"], provider.trading_name):
            raise HTTPException(409, f"Possible duplicate branch #{other.id}.")
    for request in db.query(ProviderAccessRequest).filter_by(status="pending"):
        if (_similar_name(venue["name"], request.business_name)
                and (not request.business_postcode or normalise_postcode(request.business_postcode) == postcode)):
            raise HTTPException(409, "Possible duplicate pending business registration.")

    return publish_verified_council_venue(db, venue, actor=reviewer, preview_fingerprint=_fingerprint(venue, branch_id))


def publish_verified_council_venue(db, venue, *, actor, preview_fingerprint=None, additional_evidence=False):
    """Persist a live-verified venue through either configured publication path."""
    # Share the directory publication lock with the Overture workflow.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(196512031)"))
    branch, provider = _matching_branch(db, venue)
    if branch:
        latest = db.query(SourceObservation).filter_by(
            branch_id=branch.id, source_type=COUNCIL_VENUE_SOURCE, review_status="accepted",
        ).order_by(SourceObservation.id.desc()).first()
        prior = (latest.observed_data or {}) if latest else {}
        old_venue = prior.get("venue")
        if (additional_evidence and old_venue and old_venue["authority"] == venue["authority"]
                and (old_venue["postcode"] == venue["postcode"] or not venue["postcode"])
                and old_venue["address_line_1"].casefold() == venue["address_line_1"].casefold()):
            # A service page can corroborate one activity at a shared venue.
            # Keep the prior source for every service already verified there.
            venue = {**old_venue, "name": clean_venue_name(old_venue["name"]),
                     "services": {**venue["services"], **old_venue["services"]},
                     "service_sources": {**venue["service_sources"], **old_venue["service_sources"]}}
        if (latest and branch.status == provider.status == "published"
                and prior.get("venue")
                and (preview_fingerprint is None or prior.get("preview_fingerprint") == preview_fingerprint)
                and _fingerprint(venue, branch.id) == _fingerprint(prior["venue"], branch.id)
                and all(getattr(branch, field) == venue[field]
                        for field in ("address_line_1", "town_city", "postcode", "latitude", "longitude"))
                and branch.branch_name == venue["name"] and branch.website == venue["location_source"]["url"]):
            return {"status": "already_published", "provider_id": provider.id, "branch_id": branch.id}
    if preview_fingerprint is not None and _fingerprint(venue, branch.id if branch else None) != preview_fingerprint:
        raise HTTPException(409, "Venue evidence or its matching branch changed. Preview the listing again.")
    if not branch:
        provider_type = next(category for category in VENUE_TYPES if category in venue["services"])
        provider = Provider(trading_name=venue["name"], display_name=venue["name"], provider_type=provider_type)
        db.add(provider)
        db.flush()
        branch = Branch(provider_id=provider.id)
        db.add(branch)
    elif additional_evidence and old_venue and old_venue["name"] != venue["name"]:
        if provider.trading_name == old_venue["name"]:
            provider.trading_name = venue["name"]
        if provider.display_name == old_venue["name"]:
            provider.display_name = venue["name"]

    provider.status = "published"
    branch.status = "published"
    branch.branch_name = venue["name"]
    branch.website = venue["location_source"]["url"]
    for field in ("address_line_1", "town_city", "postcode", "latitude", "longitude"):
        setattr(branch, field, venue[field])
    db.flush()
    observation = SourceObservation(
        provider_id=provider.id, branch_id=branch.id, source_type=COUNCIL_VENUE_SOURCE,
        source_name=venue["authority"], source_url=venue["location_source"]["url"], review_status="accepted",
        observed_data={"services": venue["services"], "venue": venue, "preview_fingerprint": preview_fingerprint},
    )
    db.add(observation)
    db.flush()
    db.add(AuditEvent(entity_type="branch", entity_id=branch.id, action="council_venue_published", actor=actor,
                      detail={"observation_id": observation.id, "services": list(venue["services"])}))
    db.commit()
    return {"status": "published", "provider_id": provider.id, "branch_id": branch.id}
