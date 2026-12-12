"""Bounded council-site discovery for Overture burial-place exceptions."""
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timezone
from urllib.robotparser import RobotFileParser

from app.website_checks import verify_candidate, _get, _get_with_safe_redirects, USER_AGENT
from app.candidate_quality import normalise_identity_name, normalise_postcode, is_valid_uk_postcode

GOV_AUTHORITY_API = 'https://www.gov.uk/api/local-authority?postcode='
MAX_PAGES = 8


def council_sitemap_pages(root_url):
    """Find a bounded set of same-host burial pages in permitted sitemaps."""
    return site_sitemap_pages(root_url, match_path=lambda path: re.search(r'cemeter|crematori|burial|bereave', path, re.I))


def site_sitemap_pages(root_url, *, match_path, priority=None):
    """Return up to five same-host sitemap URLs selected by the caller."""
    parsed = urllib.parse.urlsplit(root_url)
    origin = f'https://{parsed.netloc}'
    try:
        code, _, body, _ = _get(origin + '/robots.txt', 65536)
        if code not in (200, 404, 410):
            return []
        robots = RobotFileParser(); robots.parse([] if code in (404, 410) else body.decode('utf-8', 'replace').splitlines())
        pending = deque([origin + '/sitemap.xml']); visited = set(); found = []
        while pending and len(visited) < 3:
            url = pending.popleft()
            if url in visited or not robots.can_fetch(USER_AGENT, url):
                continue
            visited.add(url)
            status, _, xml, final_url, _, error = _get_with_safe_redirects(url, 1_000_000, 2)
            if status != 200 or error or b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():
                continue
            doc = ET.fromstring(xml)
            is_index = doc.tag.rsplit('}', 1)[-1] == 'sitemapindex'
            for node in doc.iter():
                if node.tag.rsplit('}', 1)[-1] != 'loc' or not node.text:
                    continue
                target = urllib.parse.urlsplit(node.text.strip())
                if target.scheme != 'https' or target.hostname != parsed.hostname or target.username or target.password or target.port not in (None, 443):
                    continue
                if is_index:
                    pending.append(node.text.strip())
                elif match_path(target.path):
                    found.append(node.text.strip())
        return sorted(set(found), key=lambda u: (
            not priority(u) if priority else False,
            not bool(re.search(r'cemeter|crematori', urllib.parse.urlsplit(u).path, re.I)), len(u), u
        ))[:5]
    except Exception:
        return []


def council_for_postcode(postcode):
    """Use only an unambiguous GOV.UK response; never guess an authority."""
    value = str(postcode or '').strip().upper()
    if not re.fullmatch(r'[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}', value):
        return None
    request = urllib.request.Request(GOV_AUTHORITY_API + urllib.parse.quote(value), headers={'Accept': 'application/json', 'User-Agent': 'WaylantaPlaceEvidence/1.0'})
    with urllib.request.urlopen(request, timeout=12) as response:
        if urllib.parse.urlsplit(response.geturl()).hostname != 'www.gov.uk':
            raise ValueError('Unexpected council lookup redirect')
        body = response.read(131073)
        if len(body) > 131072:
            raise ValueError('Council lookup response too large')
    authority = json.loads(body).get('local_authority')
    if not isinstance(authority, dict):
        return None
    parsed = urllib.parse.urlsplit(str(authority.get('homepage_url') or ''))
    host = (parsed.hostname or '').lower().rstrip('.')
    if not host.endswith('.gov.uk') or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
        return None
    return {'name': str(authority.get('name') or '')[:200], 'url': 'https://' + host + '/'}


def _place_name_key(value):
    """Normalise only interchangeable place descriptors, never directional words."""
    name = str(value or "").lower()
    name = re.sub(r"\b(?:cemetary|cemerty|burial ground)\b", "cemetery", name)
    return normalise_identity_name(name)


def _street_key(value):
    value = str(value or '').lower()
    value = re.sub(r"\b(?:street|st)\b", "street", value)
    value = re.sub(r"\b(?:road|rd)\b", "road", value)
    value = re.sub(r"\b(?:lane|ln)\b", "lane", value)
    value = re.sub(r"[^a-z0-9 ]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    match = re.search(r"\b([a-z]+(?: [a-z]+){0,3} (?:street|road|lane))\b", value)
    return match.group(1) if match else ''


def _match_place_evidence(name, postcode, address, item):
    target, found = _place_name_key(name), _place_name_key(item.get('name'))
    if not target or target in {'cemetery', 'crematorium'} or target != found:
        return None
    expected, observed = normalise_postcode(postcode), normalise_postcode(item.get('postcode'))
    if observed and expected and expected != observed:
        return None
    if expected and observed == expected:
        return 'name_and_postcode'
    street = _street_key(address)
    address_text = str(item.get('address_text') or '')
    if street and item.get('source_type') == 'operator_table_row' and street == _street_key(address_text):
        return 'name_and_street'
    # A section may mention another place's street. Only accept a street in
    # an explicit entrance sentence, and never reuse an unrelated postcode.
    if street and item.get('source_type') == 'operator_page_section':
        for sentence in re.split(r'[.!?;]', address_text):
            if re.search(r'\bentrance\b', sentence, re.I):
                words = re.sub(r'[^a-z0-9 ]', ' ', sentence.lower())
                words = re.sub(r'\b(?:street|st)\b', 'street', words)
                words = re.sub(r'\b(?:road|rd)\b', 'road', words)
                words = re.sub(r'\b(?:lane|ln)\b', 'lane', words)
                words = re.sub(r'\s+', ' ', words)
                if re.search(r'(?<![a-z0-9])' + re.escape(street) + r'(?![a-z0-9])', words):
                    return 'name_and_entrance_street'

    return None


def _register_document(url):
    return bool(re.search(r'cemeter(?:y|ies).*(?:regulation|policy|rules|locations)', urllib.parse.urlsplit(url).path, re.I))


def _read_cemetery_document(url):
    return verify_candidate(url, read_cemetery_document=True)


def _municipal_match(name, postcode, address, active, candidates, result):
    active_name = active['entry']['name']
    active_key = _place_name_key(active_name)
    if active_key in {'', 'cemetery', 'crematorium'} or _place_name_key(name) != active_key:
        return None
    approved_keys = {active_key, _place_name_key(re.sub(r'\b(?:cemetery|burial ground)$', '', active_name, flags=re.I))}
    matching = [(item, page) for item, page in candidates if _place_name_key(item['name']) in approved_keys]
    streets = {_street_key(item.get('address_text')) for item, _ in matching} - {''}
    postcodes = {normalise_postcode(item.get('postcode')) for item, _ in matching} - {''}
    street = _street_key(address)
    expected = normalise_postcode(postcode)
    if (len(streets) != 1 or not street or street not in streets or len(postcodes) > 1
            or (postcodes and expected not in postcodes)):
        return None
    chosen = sorted(matching, key=lambda item: bool(item[0].get('postcode')), reverse=True)[0]
    item, page = chosen
    return {**result, 'status': 'matched', 'source': 'council_operated',
            'source_url': page['final_url'], 'content_sha256': page['content_sha256'],
            'activity_url': active['page']['final_url'], 'activity_sha256': active['page']['content_sha256'],
            'site_status': 'operating', 'matched_name': active_name, 'matched_address': item['address_text'],
            'matched_street': street, 'matched_postcode': next(iter(postcodes), ''),
            'match_method': 'council_name_street_and_postcode' if postcodes else 'council_name_and_street'}


def discover_council_place(name, postcode, *, address=None, service_class=None, lookup=council_for_postcode, verifier=verify_candidate,
                           sitemap_lookup=council_sitemap_pages, document_verifier=_read_cemetery_document):
    """Match a distinctive name plus a corroborating postcode or same-entry street."""
    result = {'status': 'unconfirmed', 'checked_at': datetime.now(timezone.utc).isoformat(), 'authority_lookup': GOV_AUTHORITY_API, 'pages_checked': 0}
    try:
        council = lookup(postcode)
        if not council:
            result['detail'] = 'Council could not be identified unambiguously.'
            return result
        result['authority'] = council['name']
        queue = deque([(council['url'], 0)])
        if service_class:
            slug = re.sub(r'[^a-z0-9]+', '-', str(name).lower()).strip('-')
            if slug and len(slug) <= 100:
                queue.append((urllib.parse.urljoin(council['url'], slug), 1))
        seen = set()
        documents = []
        active = None
        municipal_entries = []
        legacy_match = None
        reachable = 0
        while queue and len(seen) < MAX_PAGES:
            url, depth = queue.popleft()
            if url in seen:
                continue
            seen.add(url)
            try:
                page = verifier(url)
            except Exception:
                continue
            result['pages_checked'] = len(seen)
            if page.get('status') != 'reachable' or page.get('robots_allowed') is not True:
                continue
            reachable += 1
            result['pages_reachable'] = reachable
            if service_class == "crematorium":
                from app.overture_service_evidence import named_branch_proof

                # A named council venue page can establish the service and
                # address directly. Keep external redirects out of this path.
                page_host = urllib.parse.urlsplit(page.get("final_url") or "").hostname
                if page_host == urllib.parse.urlsplit(council["url"]).hostname:
                    proof = named_branch_proof({"name": name, "postcode": postcode, "address_line_1": address},
                                               service_class, page)
                    if proof:
                        return {**result, "status": "matched", "source": "council_venue",
                                "source_url": proof["source_url"], "service_branch_evidence": proof}
            municipal = [entry for entry in page.get('council_operated_cemetery_entries', [])
                         if _place_name_key(entry['name']) == _place_name_key(name)]
            if municipal and page.get('content_sha256') and page.get('final_url'):
                active = {'entry': municipal[0], 'page': page}
                municipal_entries.extend((entry, page) for entry in municipal if entry.get('source_type') == 'operator_table_row')
                confirmed = _municipal_match(name, postcode, address, active, municipal_entries, result)
                if confirmed:
                    return confirmed
            for item in page.get('place_identity_evidence') or []:
                if municipal and _place_name_key(item['name']) == _place_name_key(name):
                    continue
                method = _match_place_evidence(name, postcode, address, item)
                if method:
                    if legacy_match is None:
                        legacy_match = {'status': 'matched', 'source_url': page.get('final_url') or url,
                                        'source': 'council_website', 'matched_name': item.get('name'),
                                        'matched_postcode': item.get('postcode'), 'matched_address': item.get('address_text'),
                                        'match_method': method, 'content_sha256': page.get('content_sha256')}
            if depth < 2:
                if depth == 0:
                    # Prefer a candidate-specific location page to generic
                    # burial directories when the council publishes a sitemap.
                    if sitemap_lookup is council_sitemap_pages:
                        key = _place_name_key(name)
                        sitemap_targets = site_sitemap_pages(
                            council['url'],
                            match_path=lambda path: re.search(r'cemeter|crematori|burial|bereave', path, re.I),
                            priority=lambda url: bool(key and key in _place_name_key(urllib.parse.urlsplit(url).path)),
                        )
                    else:
                        sitemap_targets = sitemap_lookup(council['url'])
                    for target in sitemap_targets:
                        parsed_target = urllib.parse.urlsplit(target)
                        if parsed_target.scheme == 'https' and parsed_target.hostname == urllib.parse.urlsplit(council['url']).hostname:
                            if _register_document(target):
                                documents.append(target)
                            else:
                                queue.append((target, depth + 1))
                search = page.get('site_search') or {}
                if depth == 0 and search.get('url') and search.get('parameter'):
                    target = urllib.parse.urlsplit(search['url'])
                    root = urllib.parse.urlsplit(council['url'])
                    if target.scheme == 'https' and target.hostname == root.hostname and not target.query:
                        query = urllib.parse.urlencode({search['parameter']: str(name)[:100]})
                        queue.appendleft((search['url'] + '?' + query, depth + 1))
                links = page.get('place_links') or []
                exact = [link for link in links if normalise_identity_name(link.get('name')) == normalise_identity_name(name)]
                generic = [link for link in links if link not in exact]
                for link in (exact + generic)[:MAX_PAGES]:
                    target = urllib.parse.urlsplit(link.get('url') or '')
                    root = urllib.parse.urlsplit(council['url'])
                    if (target.scheme == 'https' and target.hostname == root.hostname
                            and not target.username and not target.password and target.port in (None, 443)
                            and link['url'] not in seen):
                        if _register_document(link['url']):
                            documents.append(link['url'])
                        else:
                            queue.append((link['url'], depth + 1))
        if active:
            for url in list(dict.fromkeys(documents))[:2]:
                try:
                    page = document_verifier(url)
                except (ValueError, OSError):
                    continue
                if page.get('robots_allowed') is True and page.get('content_sha256') and page.get('final_url'):
                    municipal_entries.extend((item, page) for item in page.get('cemetery_document_entries', []))
            confirmed = _municipal_match(name, postcode, address, active, municipal_entries, result)
            if confirmed:
                return confirmed
        elif legacy_match:
            return {**result, **legacy_match}
        if reachable:
            result['detail'] = 'No sufficiently corroborated name and location match found on checked council pages.'
        else:
            result.update(status='check_failed', detail='No council page could be checked with permission.')
    except Exception as exc:
        result.update(status='check_failed', detail=str(exc)[:300])
    return result


def place_identity_check_eligible(candidate, service_class):
    """Allow identity discovery before or after the first publication decision."""
    if not candidate or candidate.outcome not in {'exception_review', 'enrichment_approved'}:
        return False
    from app.overture_service_evidence import SPECIALIST_CLASSES, VENUE_CLASSES

    if service_class not in VENUE_CLASSES | SPECIALIST_CLASSES or not is_valid_uk_postcode(candidate.postcode):
        return False
    evidence = candidate.first_party_evidence or {}
    if evidence.get('service_branch_evidence') or (evidence.get('independent_place_identity') or {}).get('status') == 'matched':
        return False
    gate = (candidate.assessment or {}).get('publication_gate') or {}
    if gate.get('checked_at'):
        return bool(set(gate.get('reasons') or []) & {
            'place_identity_not_independently_confirmed', 'specialist_service_and_branch_not_confirmed',
        })
    return True


def discover_candidate_service_identity(raw, row, service_class, *, operator_lead=None):
    """Use existing source URLs and bounded council discovery for unresolved venues."""
    from app.overture_service_evidence import VENUE_CLASSES
    from app.overture_tasks import _verify_overture_supplied_sites

    search_record = raw
    if service_class == "crematorium" and operator_lead:
        # The directory link supplies a place to look. Proof still requires a
        # robots-verified operator page with the candidate's own address.
        from app.overture_tasks import _overture_website_urls

        search_record = {**raw, "website": operator_lead, "websites_json": _overture_website_urls(raw)}
    _, site, _, _, _ = _verify_overture_supplied_sites(search_record, service_class)
    if proof := site.get("service_branch_evidence"):
        return {"status": "matched", "source": "first_party_branch", "source_url": proof["source_url"],
                "service_branch_evidence": proof}
    if service_class in VENUE_CLASSES:
        return discover_council_place(row["name"], row.get("postcode"), address=row.get("address_line_1"),
                                      service_class=service_class)
    return {"status": "unconfirmed", "detail": "No verified service and matching branch address found."}


from app.celery_app import celery_app


@celery_app.task(name='everguide.overture.discover_place_identity')
def discover_held_place_identities(run_id):
    from app.database import SessionLocal
    from app.models import AuditEvent, OvertureCandidate, OvertureImportRun
    from app.overture_corrections import effective_overture_record
    from app.overture_location_review import location_duplicate_matches
    from app.overture_tasks import _normalised_assessment_row, _overture_candidate_service_class
    with SessionLocal() as db:
        run = db.get(OvertureImportRun, run_id)
        if not run or run.status != 'queued':
            return {'status': 'not_queued'}
        ids = list(((run.outcomes or {}).get('_meta') or {}).get('candidate_ids') or [])[:25]
        run.status = 'running'; run.started_at = datetime.now(timezone.utc); db.commit()
        try:
            counts = {'matched': 0, 'unconfirmed': 0, 'check_failed': 0, 'skipped': 0}
            for candidate_id in ids:
                db.refresh(run)
                if run.status == 'cancelled':
                    return {'status': 'cancelled', 'run_id': run_id}
                candidate = db.get(OvertureCandidate, candidate_id)
                if (not candidate or not place_identity_check_eligible(candidate, _overture_candidate_service_class(candidate))
                        or any(location_duplicate_matches(db, candidate).values())):
                    counts['skipped'] += 1
                else:
                    corrections = candidate.approved_corrections
                    observation_id = candidate.source_observation_id
                    raw = effective_overture_record(candidate)
                    row = _normalised_assessment_row(raw)
                    found = discover_candidate_service_identity(raw, row, _overture_candidate_service_class(candidate))
                    db.refresh(candidate, with_for_update=True)
                    if (candidate.approved_corrections != corrections or candidate.source_observation_id != observation_id
                            or candidate.status == 'processing' or candidate.outcome == 'auto_approved_published'
                            or any(location_duplicate_matches(db, candidate).values())):
                        found = {'status': 'skipped', 'detail': 'Candidate changed during the council check.'}
                    evidence = dict(candidate.first_party_evidence or {})
                    if found['status'] != 'skipped':
                        if found.get('service_branch_evidence'):
                            evidence['service_branch_evidence'] = found['service_branch_evidence']
                            evidence.pop('service_identity_last_check', None)
                        else:
                            if found['status'] == 'matched':
                                evidence['independent_place_identity'] = found
                            else:
                                evidence['service_identity_last_check'] = found
                        candidate.first_party_evidence = evidence
                    counts[found['status']] += 1
                    if found['status'] == 'matched':
                        assessment = dict(candidate.assessment or {})
                        previous_gate = dict(assessment.get('publication_gate') or {})
                        assessment['previous_place_identity_gate'] = dict(previous_gate)
                        previous_gate.pop('checked_at', None)
                        assessment['publication_gate'] = previous_gate
                        candidate.assessment = assessment
                    db.add(AuditEvent(entity_type='overture_candidate', entity_id=candidate.id,
                                      action='council_place_identity_checked', detail=found))
                run.records_processed = int(run.records_processed or 0) + 1
                run.outcomes = {**counts, '_meta': (run.outcomes or {}).get('_meta', {})}
                db.commit()
            run.status = 'completed'; run.completed_at = datetime.now(timezone.utc); db.commit()
            return {'status': 'completed', 'run_id': run_id, **counts}
        except Exception as exc:
            db.rollback(); run = db.get(OvertureImportRun, run_id)
            run.status = 'failed'; run.error_message = str(exc)[:1000]; run.completed_at = datetime.now(timezone.utc); db.commit()
            raise
