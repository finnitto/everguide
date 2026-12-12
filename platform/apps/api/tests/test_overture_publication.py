import io
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

from app.overture_corrections import effective_overture_record, location_fingerprint, relocation_review_matches, verified_location
from app.overture_publication import lookup_postcodes, postcode_location_reason, publish_eligible_draft, publication_retry_due


def test_relocation_review_is_bound_to_verified_evidence():
    location = {"source_observation_id": 14, "values": {"postcode": "KT22 0AG", "latitude": 51.302386}}
    candidate = SimpleNamespace(source_observation_id=14, approved_corrections={
        "automatic_location": location,
        "relocation_review": {"location_fingerprint": location_fingerprint(location)},
    })
    assert relocation_review_matches(candidate, verified_location(candidate))

    candidate.approved_corrections["automatic_location"] = {**location, "values": {"postcode": "KT22 0AJ"}}
    assert not relocation_review_matches(candidate, verified_location(candidate))
    candidate.source_observation_id = 15
    assert not relocation_review_matches(candidate, verified_location(candidate))


def test_council_draft_website_is_bound_to_source_observation():
    candidate = SimpleNamespace(source_observation_id=14, raw_data={"website": "https://original.example"},
                                first_party_evidence={"council_draft_repair": {
                                    "source_observation_id": 14, "website": "https://council.example",
                                }})
    assert effective_overture_record(candidate)["website"] == "https://council.example"
    assert candidate.raw_data["website"] == "https://original.example"
    candidate.source_observation_id = 15
    assert effective_overture_record(candidate)["website"] == "https://original.example"


def test_postcode_location_checks_distance_and_country():
    raw = {"postcode": "RM17 5LS", "latitude": 51.4862, "longitude": 0.3246}
    assert postcode_location_reason(raw, {"country": "England", "latitude": 51.486, "longitude": 0.325}) is None
    assert postcode_location_reason(raw, {"country": "England", "latitude": 52.0, "longitude": 0.325}) == "postcode_coordinate_mismatch"
    assert postcode_location_reason(raw, {"country": "Scotland"}) == "postcode_outside_england"


def test_postcode_location_holds_unknown_and_invalid_coordinates():
    raw = {"postcode": "RM17 5LS", "latitude": float("nan"), "longitude": 0.3246}
    assert postcode_location_reason(raw, None) == "postcode_lookup_unavailable_or_not_found"
    assert postcode_location_reason(raw, {"country": "England", "latitude": 51.486, "longitude": 0.325}) == "postcode_or_candidate_coordinates_missing"
    assert postcode_location_reason({"postcode": "Grays"}, {}) == "invalid_or_missing_uk_postcode"


def test_bulk_lookup_matches_normalised_queries_and_fails_closed():
    def success(request, timeout):
        assert timeout == 20
        return io.BytesIO(b'{"status":200,"result":[{"query":"RM17 5LS","result":{"country":"England"}}]}')

    assert lookup_postcodes([" rm17 5ls ", "RM17 5LS"], opener=success) == {"RM17 5LS": {"country": "England"}}
    assert lookup_postcodes(["RM17 5LS"], opener=lambda *_args, **_kwargs: io.BytesIO(b"bad json")) == {"RM17 5LS": None}
    assert lookup_postcodes(["RM17 5LS"], opener=lambda *_args, **_kwargs: io.BytesIO(b"[]")) == {"RM17 5LS": None}


def test_lookup_diagnostics_distinguish_unavailable_from_not_found():
    raw = {"postcode": "RM17 5LS"}
    missing = lambda *_args, **_kwargs: io.BytesIO(b'{"status":200,"result":[{"query":"RM17 5LS","result":null}]}')
    invalid = lambda *_args, **_kwargs: io.BytesIO(b'bad json')
    assert postcode_location_reason(raw, lookup_postcodes(["RM17 5LS"], opener=missing, include_diagnostics=True)["RM17 5LS"]) == "postcode_not_found"
    assert postcode_location_reason(raw, lookup_postcodes(["RM17 5LS"], opener=invalid, include_diagnostics=True)["RM17 5LS"]) == "postcode_lookup_unavailable"
    assert lookup_postcodes(["RM17 5LS"], opener=invalid) == {"RM17 5LS": None}


def test_publication_only_changes_the_selected_eligible_branch():
    events = []
    db = SimpleNamespace(add=events.append)
    candidate = SimpleNamespace(id=1, provider_id=2, branch_id=3, outcome="enrichment_approved", status="enrichment_approved", gers_id="gers", source_release="release")
    provider = SimpleNamespace(id=2, status="draft")
    branch = SimpleNamespace(id=3, provider_id=2, status="draft")
    sibling = SimpleNamespace(id=4, provider_id=2, status="draft")
    assert not publish_eligible_draft(db, candidate, provider, branch, [], enabled=False)
    assert not publish_eligible_draft(db, candidate, provider, branch, ["conflict"], enabled=True)
    assert publish_eligible_draft(db, candidate, provider, branch, [], enabled=True)
    assert (provider.status, branch.status, sibling.status) == ("published", "published", "draft")
    assert candidate.outcome == "auto_approved_published" and len(events) == 1
    assert not publish_eligible_draft(db, candidate, provider, branch, [], enabled=True)


def test_publication_rejects_mismatched_and_suspended_records():
    db = SimpleNamespace(add=lambda event: None)
    candidate = SimpleNamespace(id=1, provider_id=2, branch_id=3, outcome="enrichment_approved")
    provider = SimpleNamespace(id=2, status="draft")
    branch = SimpleNamespace(id=3, provider_id=99, status="draft")
    assert not publish_eligible_draft(db, candidate, provider, branch, [], enabled=True)
    branch.provider_id = 2
    provider.status = "suspended"
    assert not publish_eligible_draft(db, candidate, provider, branch, [], enabled=True)


def test_periodic_publication_does_not_run_when_disabled(monkeypatch):
    from app import overture_tasks
    monkeypatch.setattr(overture_tasks.settings, "overture_auto_publish", False)
    assert overture_tasks.schedule_overture_publication.run() == {"status": "disabled"}


def test_scheduled_retry_skips_permanent_holds_and_bounds_transient_failures():
    now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    gate = {"status": "held", "checked_at": now.isoformat(), "reasons": ["existing_provider_or_branch_conflict"]}
    candidate = SimpleNamespace(assessment={"publication_gate": gate}, last_checked_at=now - timedelta(days=1))
    assert not publication_retry_due(candidate, now=now + timedelta(days=7))
    gate["reasons"] = ["postcode_lookup_unavailable_or_not_found"]
    assert not publication_retry_due(candidate, now=now + timedelta(hours=5))
    assert publication_retry_due(candidate, now=now + timedelta(hours=6))
    gate["attempt_count"] = 4
    assert not publication_retry_due(candidate, now=now + timedelta(days=1))
    candidate.last_checked_at = now + timedelta(minutes=1)
    assert publication_retry_due(candidate, now=now + timedelta(days=1))


def test_initial_publication_placeholders_are_eligible_for_first_check():
    for reason in ("awaiting_publication_check", "automatic_publication_disabled"):
        candidate = SimpleNamespace(assessment={"publication_gate": {"status": "held", "reason": reason}}, last_checked_at=None)
        assert publication_retry_due(candidate)
