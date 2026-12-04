"""Recheck first-party related-service structured evidence, without publication.

The default is read-only. --apply records bounded factual evidence and an audit
entry, only if the candidate is still enrichment-approved and its URL unchanged.
"""
import argparse
import json
from collections import Counter
from urllib.parse import urlsplit
from app.database import SessionLocal
from app.models import AuditEvent, OvertureCandidate
from app.website_checks import verify_candidate


def _host(url):
    host=(urlsplit(url or "").hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def recheck(run_id, apply=False):
    db=SessionLocal()
    try:
        ids=[r.id for r in db.query(OvertureCandidate).filter_by(last_import_run_id=run_id,outcome="enrichment_approved").order_by(OvertureCandidate.id).all()]
    finally: db.close()
    if len(ids)>100: raise ValueError("Use a bounded pilot of at most 100 approved candidates")
    counts=Counter()
    for candidate_id in ids:
        db=SessionLocal()
        try:
            row=db.get(OvertureCandidate,candidate_id)
            old=dict(row.first_party_evidence or {})
            url=old.get("website_url")
            if not url: counts["no_website"]+=1;continue
            try: checked=verify_candidate(url)
            except Exception: counts["website_recheck_failed"]+=1;continue
            if checked.get("status")!="reachable" or checked.get("robots_allowed") is not True or _host(checked.get("final_url"))!=_host(url):
                counts["website_not_safely_reachable"]+=1;continue
            facts=checked.get("related_business_evidence") or []
            counts["checked"]+=1
            if facts: counts["with_structured_evidence"]+=1
            if not apply: continue
            row=db.query(OvertureCandidate).filter_by(id=candidate_id).with_for_update().one()
            evidence=dict(row.first_party_evidence or {})
            if row.outcome!="enrichment_approved" or evidence.get("website_url")!=url:
                counts["changed_during_check"]+=1;continue
            evidence["related_business_evidence"]=facts
            evidence["related_business_evidence_source_url"]=checked.get("final_url")
            evidence["related_business_evidence_sha256"]=checked.get("content_sha256")
            row.first_party_evidence=evidence
            db.add(AuditEvent(entity_type="overture_candidate",entity_id=row.id,action="related_structured_identity_checked",actor="system:related_pilot",detail={"source_url":checked.get("final_url"),"entity_count":len(facts),"sha256":checked.get("content_sha256")}))
            db.commit();counts["recorded"]+=1
        finally:db.close()
    return {"source_run_id":run_id,"candidates":len(ids),"apply":apply,"outcomes":dict(counts)}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id",type=int,required=True)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    print(json.dumps(recheck(args.run_id,args.apply),indent=2))
