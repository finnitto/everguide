"""Read-only comparison of stored Overture classifications with current rules.

Run in the API container: python -m app.overture_classification_audit
This report does not reassess status, update candidates, or unpublish branches.
"""
import argparse
import json
from collections import Counter
from sqlalchemy import func
from app.candidate_quality import classify_service
from app.database import SessionLocal
from app.models import Branch, OvertureCandidate, Provider


def classification_impact(db, *, include_related=False):
    rows = (db.query(OvertureCandidate, Branch, Provider)
            .outerjoin(Branch, OvertureCandidate.branch_id == Branch.id)
            .outerjoin(Provider, Provider.id == func.coalesce(OvertureCandidate.provider_id, Branch.provider_id)).all())
    transitions = Counter()
    outcomes = Counter()
    actions = Counter()
    changes = []
    for candidate, branch, provider in rows:
        raw = candidate.raw_data or {}
        current = (candidate.assessment or {}).get("service_class")
        proposed = classify_service(name=raw.get("name", ""), basic_category=raw.get("basic_category", ""),
            taxonomy_primary=raw.get("taxonomy_primary", ""), description=raw.get("description", ""), include_related=include_related)
        if current == proposed:
            continue
        public = bool(branch and provider and branch.status == "published" and provider.status == "published"
                      and provider.provider_type == "funeral_director")
        transitions[(str(current), proposed)] += 1
        outcomes[candidate.outcome or "unknown"] += 1
        if branch or provider or candidate.provider_id or candidate.branch_id:
            action = "review_linked_listing_before_any_reclassification"
        elif proposed == "service_category_conflict":
            action = "review_conflicting_category_evidence"
        elif proposed in {"florist", "stationery", "caterer", "musician", "audio_visual"}:
            action = "reassess_unlinked_candidate_with_related_evidence"
        else:
            action = "review_classification_before_change"
        actions[action] += 1
        changes.append({"recommended_action": action,
"candidate_id": candidate.id, "name": candidate.candidate_name, "postcode": candidate.postcode,
            "stored_class": current, "current_rule_class": proposed, "stored_outcome": candidate.outcome,
            "branch_id": branch.id if branch else None, "provider_id": provider.id if provider else None,
            "published_funeral_director_link": public})
    return {"include_related": include_related, "candidate_count": len(rows), "changed_count": len(changes),
        "transitions": [{"stored": a, "current_rule": b, "count": n} for (a,b),n in sorted(transitions.items())],
        "stored_outcomes": dict(outcomes), "recommended_actions": dict(actions), "published_funeral_director_links": sum(c["published_funeral_director_link"] for c in changes),
        "changes": changes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-related", action="store_true", help="Simulate enabling related-service taxonomy rules")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        print(json.dumps(classification_impact(db, include_related=args.include_related), indent=2, default=str))
    finally:
        db.close()
