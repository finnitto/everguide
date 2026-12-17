"""Council publication lane for the new-listing workflow."""

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from http.client import HTTPException as HTTPTransportError

from fastapi import HTTPException

from app.celery_app import celery_app
from app.config import settings
from app.council_venues import CouncilVenueInput, council_host, venue_name_key, verify_council_venue
from app.database import SessionLocal
from app.council_gis import council_gis_catalogue
from app.england_council_discovery import discover_authority_venues, english_councils
from app.models import OvertureImportRun
from app.website_checks import verify_candidate

BRISTOL = "https://www.bristol.gov.uk/residents/births-deaths-marriages/deaths/"
COLEFORD = "https://www.colefordtowncouncil.gov.uk/cemetery-natural-burial-ground"
POSTCODE = r"[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}"


def _entry(page, name):
    key = venue_name_key(name)
    matches = [item for item in page.get("place_identity_evidence", []) if venue_name_key(item["name"]) == key]
    if len(matches) != 1:
        raise ValueError("The council page does not contain a unique named venue entry.")
    return matches[0]


def _excerpt(page, expression):
    body = re.sub(r"\s+", " ", page["council_text"]).strip()
    match = re.search(expression, body, re.I)
    if not match:
        raise ValueError("The expected council address or operating-service evidence is missing.")
    return match


def _south_bristol(fetch):
    location_url = BRISTOL + "cemeteries-and-crematoria"
    page = fetch(location_url)
    entry = _entry(page, "South Bristol Cemetery and Crematorium")
    address = re.match(rf"([^,]+),\s*[^,]+,\s*([^,]+),\s*({POSTCODE})\b", entry["address_text"], re.I)
    if not address:
        raise ValueError("South Bristol no longer has a structured council address.")
    burial = BRISTOL + "arranging-a-funeral-without-using-a-funeral-director"
    cremation = BRISTOL + "cremation"
    maps = [url for url in page.get("council_map_links", [])
            if re.search(r"/maps/place/South[+%\w]*Bristol[+%\w]*Crematorium", url, re.I)]
    return CouncilVenueInput(
        name=entry["name"], address_line_1=address[1], town_city=address[2], postcode=address[3],
        location_url=location_url, location_excerpt=address[0], map_url=maps[0] if len(maps) == 1 else None,
        services=[
            dict(category="cemetery", url=burial, excerpt=_excerpt(
                fetch(burial), r"New graves are only available at South Bristol Cemetery"
            )[0]),
            dict(category="crematorium", url=cremation, excerpt=_excerpt(
                fetch(cremation), r"Cremations can only take place at either of our crematoriums\s+South Bristol crematorium"
            )[0]),
        ],
    )


def _coleford(fetch):
    page = fetch(COLEFORD)
    entry = _entry(page, "Coleford Cemetery and Natural Burial Ground")
    address = _excerpt(
        page, rf"The Cemetery and Natural Burial Ground is located in ([^,]{{3,100}}),\s*({POSTCODE})\b",
    )
    return CouncilVenueInput(
        name=re.sub(r"\s*\(NBG\)$", "", entry["name"], flags=re.I), address_line_1=address[1],
        town_city="Coleford", postcode=address[2], location_url=COLEFORD, location_excerpt=address[0],
        services=[
            dict(category="cemetery", url=COLEFORD, excerpt=_excerpt(
                page, r"For application forms relating to burials, erecting a memorial, burial fees etc see documents section below"
            )[0]),
            dict(category="woodland_burial", url=COLEFORD, excerpt=_excerpt(
                page, r"Natural Burial Ground\s*\(NBG\)\s*Application Form to Purchase Exclusive Right of Burial\s*\(ERoB\)"
            )[0]),
        ],
    )


VENUE_SOURCES = {"south_bristol": _south_bristol, "coleford": _coleford}


@celery_app.task(name="everguide.council.publish_venues", bind=True)
def publish_council_sources(self, authority_limit=None):
    from app.routers.council_venues import publish_verified_council_venue

    if not (settings.new_listing_workflow_enabled and settings.council_venue_auto_publish):
        return {"status": "disabled"}
    pages = {}

    def fetch(url, **_):
        if url not in pages:
            page = verify_candidate(url, read_council_text=True)
            if (page.get("status") != "reachable" or page.get("robots_allowed") is not True
                    or not page.get("council_text") or council_host(page.get("final_url") or "") != council_host(url)):
                raise ValueError("The configured local authority page could not be verified.")
            pages[url] = page
        return pages[url]

    with SessionLocal() as db:
        task_id = self.request.id
        run = db.query(OvertureImportRun).filter_by(celery_task_id=task_id).first() if task_id else None
        if run and run.status == "completed":
            return {"status": "completed", "run_id": run.id, **run.outcomes}
        if not run:
            run = OvertureImportRun(celery_task_id=task_id, records_received=0, records_processed=0,
                                    outcomes={"_meta": {"run_type": "council_venue_publication",
                                                       "ingestion_method": "council_venue_publication"}})
            db.add(run)
        run.status = "running"
        run.started_at = run.started_at or datetime.now(timezone.utc)
        db.commit()
        run_id = run.id
        results = dict(run.outcomes.get("venues") or {})
        authorities_done = dict(run.outcomes.get("authorities") or {})

        def record_progress():
            statuses = [result["status"] for result in results.values()]
            for result in authorities_done.values():
                statuses.extend(result.get("venue_statuses", ()))
            run.records_processed = len(results) + len(authorities_done)
            run.outcomes = {
                **run.outcomes, "venues": dict(results), "authorities": dict(authorities_done),
                "published": statuses.count("published"), "already_published": statuses.count("already_published"),
                "held": statuses.count("held"),
            }
            db.commit()

        try:
            coverage_error = None
            try:
                authorities = english_councils()
                if authority_limit is not None:
                    authorities = dict(sorted(authorities.items())[:authority_limit])
            except (OSError, ValueError, HTTPTransportError) as exc:
                authorities = {}
                coverage_error = str(exc)[:300]
            fixed_sources = VENUE_SOURCES if authority_limit is None else {}
            run.records_received = len(fixed_sources) + len(authorities.keys() | authorities_done.keys())
            run.outcomes = {**run.outcomes, "authority_directory_error": coverage_error, "authorities_in_scope": len(authorities)}
            db.commit()
            for name, extract in fixed_sources.items():
                if name in results:
                    continue
                try:
                    venue = verify_council_venue(extract(fetch), verifier=fetch)
                    results[name] = publish_verified_council_venue(db, venue, actor="system:council_publication")
                except (ValueError, OSError, HTTPTransportError, HTTPException) as exc:
                    db.rollback()
                    results[name] = {"status": "held", "reason": str(exc.detail if isinstance(exc, HTTPException) else exc)[:300]}
                record_progress()
            try:
                gis_catalogue = council_gis_catalogue()
            except (OSError, ValueError, HTTPTransportError) as exc:
                gis_catalogue = {}
                run.outcomes = {**run.outcomes, "gis_catalogue_error": str(exc)[:300]}
                db.commit()
            with ThreadPoolExecutor(max_workers=8 if authority_limit is None else 1) as pool:
                pending = {pool.submit(discover_authority_venues, authority, gis_catalogue=gis_catalogue): code
                           for code, authority in authorities.items() if code not in authorities_done}
                for future in as_completed(pending):
                    code = pending[future]
                    try:
                        discovered = future.result()
                    except (OSError, ValueError, HTTPTransportError) as exc:
                        discovered = {"pages_checked": 0, "reachable": 0, "venues": [], "reason": str(exc)[:300]}
                    statuses = []
                    review_by_name = {tuple(row["key"]): row for row in discovered.get("venue_reviews", [])}
                    for venue in discovered.pop("venues"):
                        review = review_by_name.get(venue_name_key(venue["name"]))
                        try:
                            result = publish_verified_council_venue(
                                db, venue, actor="system:council_publication", additional_evidence=True,
                            )
                            status = result["status"]
                        except HTTPException as exc:
                            db.rollback()
                            status = "held"
                            if review is not None:
                                review.setdefault("publication_blockers", []).append(str(exc.detail)[:240])
                        statuses.append(status)
                        if review is not None:
                            review.setdefault("publication_outcomes", []).append(status)
                    authorities_done[code] = {**discovered, "name": authorities[code]["name"], "venue_statuses": statuses}
                    record_progress()
            run.status = "failed" if coverage_error else "completed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = coverage_error
            db.commit()
            return {"status": run.status, "run_id": run_id, **run.outcomes}
        except Exception as exc:
            db.rollback()
            run = db.get(OvertureImportRun, run_id)
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            run.error_message = str(exc)[:300]
            db.commit()
            raise
