"""Positive first-party evidence for a specific service and branch."""

import re

from app.candidate_quality import is_valid_uk_postcode, normalise_identity_name, normalise_postcode, normalise_text

VENUE_CLASSES = frozenset({"cemetery", "crematorium", "woodland_burial"})
SPECIALIST_CLASSES = frozenset({"direct_cremation_provider", "repatriation_specialist"})
SERVICE_SIGNALS = {
    "direct_cremation_provider": re.compile(r"\b(?:direct|unattended) cremations?\b", re.I),
    "repatriation_specialist": re.compile(r"\b(?:funeral|body) repatriation\b|\brepatriation of (?:the deceased|human remains)\b", re.I),
}


def _service_name(value, category):
    value = str(value or "")
    if category == "cemetery":
        value = re.sub(r"\b(cemetery) trust$", r"\1", value, flags=re.I)
    return normalise_identity_name(value)


def _street(value):
    aliases = {"rd": "road", "ln": "lane", "st": "street", "ave": "avenue", "dr": "drive"}
    return " ".join(aliases.get(word, word) for word in normalise_text(value).split())


def named_branch_proof(row, category, page, service_page=None):
    """Require one exact name, postcode and street on a checked source."""
    service_page = service_page or page
    if not all(p.get("status") == "reachable" and p.get("robots_allowed") is True
               and p.get("content_sha256") and p.get("final_url") for p in (page, service_page)):
        return None
    if category in SPECIALIST_CLASSES and not SERVICE_SIGNALS[category].search(str(service_page.get("page_title") or "")):
        return None
    name = _service_name(row.get("name"), category)
    postcode = normalise_postcode(row.get("postcode"))
    street = _street(row.get("address_line_1"))
    if not name or not is_valid_uk_postcode(postcode) or not street:
        return None
    if category in VENUE_CLASSES:
        titles = [str(source.get("page_title") or "") for source in (page, service_page)]
        if (not any(name in normalise_identity_name(title) for title in titles)
                or any(re.search(r"\b(?:permanently closed|no longer operating|former)\b", title, re.I) for title in titles)):
            return None
    entries = list(page.get("named_postal_blocks") or [])
    if category in VENUE_CLASSES:
        entries.extend(page.get("crematorium_contact_addresses") or [])
        entries.extend(page.get("structured_place_locations") or [])
        from app.place_identity_discovery import _street_key
        entries.extend({**item, "street": _street_key(item.get("address_text"))}
                       for item in page.get("place_identity_evidence") or [])
    elif page.get("extracted_data"):
        entries.append(page["extracted_data"])
    same_name = [entry for entry in entries if _service_name(entry.get("name"), category) == name]
    if any("closed" in str(item.get("branch_status") or "").lower()
           or (is_valid_uk_postcode(item.get("postcode")) and normalise_postcode(item["postcode"]) != postcode)
           for item in same_name):
        return None
    if not any(normalise_postcode(entry.get("postcode")) == postcode and _street(entry.get("street")) == street
               for entry in same_name):
        return None
    return {
        "service_class": category, "name": name, "postcode": postcode, "street": street,
        "source_url": page["final_url"], "content_sha256": page["content_sha256"],
        "service_url": service_page["final_url"], "service_sha256": service_page["content_sha256"],
    }


def branch_proof_matches(proof, row, category):
    return bool(proof and proof.get("service_class") == category and proof.get("source_url")
                and proof.get("content_sha256") and proof.get("service_sha256")
                and proof.get("name") == _service_name(row.get("name"), category)
                and proof.get("postcode") == normalise_postcode(row.get("postcode"))
                and proof.get("street") == _street(row.get("address_line_1")))


def transferred_branch_evidence(evidence, row, category):
    """Validate persisted first-party branch facts on the destination."""
    if evidence.get("conflicting_identity_or_branch_evidence"):
        return False
    proof = evidence.get("service_branch_evidence")
    if branch_proof_matches(proof, row, category):
        return True
    if category != "funeral_director_candidate" or evidence.get("identity_evidence_status") != "matched":
        return False
    extracted = evidence.get("extracted_identity_evidence") or {}
    return bool(evidence.get("verification_status") == "reachable" and evidence.get("robots_allowed") is True
                and evidence.get("content_sha256") and evidence.get("website_url")
                and _service_name(extracted.get("name"), category) == _service_name(row.get("name"), category)
                and normalise_postcode(extracted.get("postcode")) == normalise_postcode(row.get("postcode"))
                and _street(extracted.get("street")) and _street(extracted.get("street")) == _street(row.get("address_line_1")))
