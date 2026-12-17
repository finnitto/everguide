"""Discover fresh evidence for linked drafts and plan private branch moves."""
import re
from collections import deque

from sqlalchemy import select

from app.candidate_quality import is_valid_uk_postcode, normalise_identity_name, normalise_postcode, website_domain
from app.models import AuditEvent, Branch, OvertureCandidate, Provider, SourceObservation
from app.overture_service_evidence import (
    SERVICE_SIGNALS, SPECIALIST_CLASSES, VENUE_CLASSES, _street, named_branch_proof,
)
from app.website_checks import verify_candidate

FUNERAL = "funeral_director_candidate"


def visible_address_proof(page, row, category):
    """Tie the named service to a short exact address on a checked page."""
    if category in SPECIALIST_CLASSES:
        return None
    street = _street(row.get("address_line_1"))
    code = normalise_postcode(row.get("postcode"))
    name = normalise_identity_name(row.get("name"))
    if not name or len(street) < 6 or not is_valid_uk_postcode(code):
        return None
    for window in page.get("postal_text_windows") or []:
        normalized = _street(window)
        found = {normalise_postcode(match) for match in re.findall(
            r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", window, re.I)}
        if found != {code} or not re.search(r"(?<!\w)" + re.escape(street) + r"(?!\w)", normalized):
            continue
        if re.search(r"\b(?:permanently closed|no longer operating|former)\b", window, re.I):
            continue
        if name not in normalise_identity_name(window):
            continue
        return {"service_class": category, "name": name, "postcode": code, "street": street,
                "source_url": page["final_url"], "content_sha256": page["content_sha256"],
                "service_url": page["final_url"], "service_sha256": page["content_sha256"]}
    return None


def discover_linked_branch(raw, row, category):
    """Check a bounded set of operator pages, then the council for venues."""
    if category not in VENUE_CLASSES | SPECIALIST_CLASSES | {FUNERAL}:
        return {}
    from app.overture_tasks import _candidate_name_matches, _is_non_first_party_url, _overture_website_urls
    from app.place_identity_discovery import discover_council_place

    seeds = [url for url in _overture_website_urls(raw) if not _is_non_first_party_url(url)][:3]
    urls = deque(seeds)
    seen = set()
    pages = []
    checks = []
    for _ in range(6):
        if not urls:
            break
        url = urls.popleft()
        if url in seen:
            continue
        seen.add(url)
        try:
            page = verify_candidate(url)
        except (OSError, ValueError):
            checks.append({"url": url, "status": "unavailable"})
            continue
        final = page.get("final_url")
        checks.append({"url": url, "status": page.get("status")})
        if (page.get("status") != "reachable" or page.get("robots_allowed") is not True
                or not page.get("content_sha256") or not final
                or website_domain(final) != website_domain(url) or _is_non_first_party_url(final)):
            continue
        pages.append(page)
        proof = visible_address_proof(page, row, category)
        if proof:
            return {"service_branch_evidence": proof, "linked_source_checks": checks}
        if category == FUNERAL:
            entries = [page.get("extracted_data") or {}, *(page.get("named_postal_blocks") or [])]
            matched = next((entry for entry in entries if _candidate_name_matches(raw, entry)
                            and normalise_postcode(entry.get("postcode")) == normalise_postcode(row.get("postcode"))
                            and _street(entry.get("street")) == _street(row.get("address_line_1"))
                            and _street(entry.get("street"))
                            and entry.get("branch_status") not in {"closed", "permanently_closed"}), None)
            if matched:
                return {"service_branch_evidence": {
                    "service_class": category, "name": _candidate_identity(row),
                    "postcode": normalise_postcode(row["postcode"]), "street": _street(row["address_line_1"]),
                    "source_url": final, "content_sha256": page["content_sha256"],
                    "service_url": final, "service_sha256": page["content_sha256"],
                }}
        else:
            for address_page in pages:
                for service_page in pages:
                    if website_domain(address_page["final_url"]) != website_domain(service_page["final_url"]):
                        continue
                    proof = named_branch_proof(row, category, address_page, service_page)
                    if proof:
                        return {"service_branch_evidence": proof}
        links = page.get("place_links") or []
        priority = [link["url"] for link in links if (
            _candidate_name_matches(raw, link)
            or (category in SPECIALIST_CLASSES and SERVICE_SIGNALS[category].search(link.get("name", "")))
            or (category == FUNERAL and str(row.get("town_city") or "").lower() in link.get("name", "").lower()
                and row.get("town_city"))
        )]
        for follow in dict.fromkeys([*priority[:3], *(page.get("contact_links") or [])]):
            if follow not in seen and follow not in urls and website_domain(follow) == website_domain(final):
                urls.append(follow)

    if category not in VENUE_CLASSES:
        return {"linked_source_checks": checks}
    from app.overture_location_review import _discover_verified_location
    if raw.get("geography_scope") == "england":
        try:
            values, evidence = _discover_verified_location(raw, row["name"], "", "")
        except (KeyError, OSError, TypeError, ValueError):
            pass
        else:
            return {"location": {"values": values, "evidence": evidence}}
    council = discover_council_place(str(row.get("name") or ""), str(row.get("postcode") or ""),
                                     address=row.get("address_line_1"), service_class=category)
    if council.get("status") != "matched":
        return {"linked_source_checks": checks, "linked_council_status": council.get("status")}
    return {"independent_place_identity": council,
            **({"service_branch_evidence": council["service_branch_evidence"]} if council.get("service_branch_evidence") else {})}


def _candidate_identity(row):
    from app.candidate_quality import normalise_identity_name
    return normalise_identity_name(row.get("name"))


def reattachment_plan(db, candidate, provider, branch, proof, *, lock=False):
    """Return a unique published parent and a hold reason for dependent data."""
    from app.overture_tasks import _provider_identity_key

    if (not proof or not provider or not branch or branch.provider_id != provider.id
            or provider.status != "draft" or branch.status != "draft" or provider.provider_type != "funeral_director"):
        return None, None
    host = website_domain(proof.get("source_url"))
    brand = _provider_identity_key(provider.trading_name)
    if not host or not brand or host != website_domain(provider.website):
        return None, None
    parents = [parent for parent in db.query(Provider).filter_by(status="published", provider_type="funeral_director")
               if website_domain(parent.website) == host and _provider_identity_key(parent.trading_name) == brand]
    if len(parents) != 1:
        return None, "verified_branch_parent_ambiguous" if parents else None
    parent = parents[0]
    if lock:
        db.refresh(parent, with_for_update=True)
    postcode = normalise_postcode(branch.postcode)
    if (parent.status != "published" or not postcode or not parent.branches
            or any(not normalise_postcode(peer.postcode) or normalise_postcode(peer.postcode) == postcode
                   for peer in parent.branches)):
        return None, "verified_branch_location_conflict"
    if (db.query(Branch.id).filter(Branch.provider_id == provider.id, Branch.id != branch.id).first()
            or db.query(OvertureCandidate.id).filter(OvertureCandidate.provider_id == provider.id,
                                                     OvertureCandidate.id != candidate.id).first()):
        return None, "draft_provider_has_other_listings"
    if db.query(SourceObservation.id).filter(SourceObservation.provider_id == provider.id,
            (SourceObservation.branch_id.is_(None)) | (SourceObservation.branch_id != branch.id)).first():
        return None, "draft_provider_has_other_evidence"
    # Provider-scoped permissions, prices and access must retain their owner.
    allowed = {Branch.__table__, OvertureCandidate.__table__, SourceObservation.__table__}
    for table in Provider.metadata.tables.values():
        if table in allowed:
            continue
        for fk in table.foreign_keys:
            if fk.target_fullname == "providers.id" and db.execute(
                select(fk.parent).where(fk.parent == provider.id).limit(1)
            ).first():
                return None, "draft_branch_has_provider_scoped_dependencies"
    return parent, None


def attach_private_branch(db, candidate, provider, branch, parent, proof):
    previous_provider = provider.id
    branch.provider = parent
    candidate.provider_id = parent.id
    for observation in db.query(SourceObservation).filter_by(provider_id=previous_provider, branch_id=branch.id):
        observation.provider_id = parent.id
    evidence = dict(candidate.first_party_evidence or {})
    approval = evidence.get("enrichment_approval")
    if isinstance(approval, dict):
        evidence["enrichment_approval"] = {**approval, "provider_id": parent.id}
        candidate.first_party_evidence = evidence
    db.add(AuditEvent(entity_type="overture_candidate", entity_id=candidate.id,
                      action="verified_draft_branch_reattached", actor="system:overture_publication",
                      detail={"old_provider_id": previous_provider, "provider_id": parent.id,
                              "branch_id": branch.id, "source_url": proof["source_url"],
                              "content_sha256": proof["content_sha256"]}))
    db.flush()
