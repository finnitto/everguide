from app.place_identity_discovery import discover_council_place, MAX_PAGES


def test_private_crematorium_discovery_retains_only_a_point_inside_the_matched_site(monkeypatch):
    import io
    import json
    import pytest
    from app import overture_location_review as locations
    from app.website_checks import _extract_crematorium_contact_addresses, _extract_crematorium_directory_links

    root = 'https://example.gov.uk/'
    directory = root + 'funerals'
    operator = 'https://operator.example/venue/'
    name = 'Exampleview Crematorium'
    raw = {'name': name, 'latitude': 51.42, 'longitude': 0.42}
    directory_html = '<h3>Crematoriums</h3><ul><li><a href="http://operator.example/venue/">Example View Crematorium and Cemetery</a></li></ul><h3>Other venues</h3>'
    contact_html = '<p>Find Us</p><p>Example View Crematorium and Cemetery<br/>Gravesend Road<br/>Shorne<br/>Kent<br/>DA12 3JH</p>'
    tags = {'amenity': 'crematorium', 'name': 'Example View Crematorium', 'website': operator,
            'operator': 'Example Operator', 'addr:street': 'Gravesend Road', 'addr:city': 'Shorne', 'addr:postcode': 'DA12 3JH'}
    ring = [(0.419, 51.419), (0.421, 51.419), (0.421, 51.421), (0.419, 51.421)]
    elements = [{'type': 'node', 'id': n, 'lon': lon, 'lat': lat} for n, (lon, lat) in enumerate(ring, 1)]
    elements.append({'type': 'way', 'id': 9, 'nodes': [1, 2, 3, 4, 1], 'tags': tags})

    def map_response(url, timeout):
        assert url.startswith('https://api.openstreetmap.org/api/0.6/map.json?bbox=')
        response = io.BytesIO(json.dumps({'elements': elements}).encode())
        response.geturl = lambda: url
        return response

    def verify(url):
        return {'status': 'reachable', 'robots_allowed': True, 'final_url': url, 'content_sha256': 'digest',
                'crematorium_directory_links': _extract_crematorium_directory_links(directory_html) if url == directory else [],
                'crematorium_contact_addresses': _extract_crematorium_contact_addresses(contact_html) if url == operator else []}

    monkeypatch.setattr(locations, 'urlopen', map_response)
    monkeypatch.setattr(locations, 'verify_candidate', verify)
    monkeypatch.setattr(locations, 'council_sitemap_pages', lambda _: [directory])
    monkeypatch.setattr(locations, 'council_for_postcode', lambda _: {'name': 'Example Council', 'url': root})
    monkeypatch.setattr(locations, '_postcode_directory', lambda *args, **kwargs: [{'postcode': 'DA12 3JH'}])
    monkeypatch.setattr(locations, 'lookup_postcodes', lambda _: {'DA12 3JH': {'latitude': 51.42, 'longitude': 0.42, 'country': 'England'}})

    values, evidence = locations._discover_verified_location(raw, name, '', '')
    assert values == {'address_line_1': 'Gravesend Road', 'town_city': 'Shorne', 'postcode': 'DA12 3JH',
                      'latitude': 51.42, 'longitude': 0.42, 'website': operator}
    assert evidence['map_url'] == 'https://www.openstreetmap.org/way/9'
    assert evidence['discovery'] == {'council': 'source_point', 'operator': 'council_venue_link'}
    with pytest.raises(ValueError, match='No council-linked operator'):
        locations._discover_verified_location({**raw, 'longitude': 0.425}, name, '', '')


def test_council_operated_evidence_requires_current_listing_and_correlated_address(monkeypatch):
    from types import SimpleNamespace
    from app import council_cemetery_evidence as evidence
    from app.website_checks import _extract_place_page_evidence

    root = "https://example.gov.uk/"
    active_url = root + "burials/cemeteries"
    document_url = root + "downloads/cemeteries-regulations"
    markup = """<h2>Cemeteries</h2><p>We maintain four cemeteries.</p>
        <h3>Example Street Burial Ground</h3><p>Open every day.</p>
        <h3>Stone Cemetery</h3><p>Open every day.</p>
        <h3>Historic Hill Cemetery</h3><p>Closed to new graves.</p>"""
    pages = ["Cemeteries\nInformation and Regulations\nExample Street Cemetery\nExample Street\nDartford\nDA2 6AA",
             "Cemeteries\nExample Street      Example Street, Dartford\nStone Cemetery      St James Lane, Stone\n"
             "Historic Hill Cemetery      Old Road, Stone\nCemetery Opening Times:"]
    mock_pages = [SimpleNamespace(get_contents=lambda: SimpleNamespace(get_data=lambda: b"layout"),
                                  extract_text=lambda extraction_mode, page=page: page) for page in pages]
    monkeypatch.setattr(evidence, "PdfReader", lambda *args, **kwargs: SimpleNamespace(is_encrypted=False, pages=mock_pages))
    entries = evidence.cemetery_document_entries(b"%PDF-1.7")
    active = evidence.active_cemetery_entries(markup, _extract_place_page_evidence)
    assert [item["name"] for item in active] == ["Example Street Burial Ground", "Stone Cemetery"]

    def verify(url):
        return {"status": "reachable", "robots_allowed": True, "content_sha256": "html-digest", "final_url": url,
                "council_operated_cemetery_entries": active if url == active_url else []}

    def verify_document(url):
        assert url == document_url
        return {"status": "not_html", "robots_allowed": True, "content_sha256": "pdf-digest", "final_url": url,
                "cemetery_document_entries": entries}

    def check(name, postcode, address):
        return discover_council_place(name, postcode, address=address, lookup=lambda _: {"name": "Council", "url": root},
            verifier=verify, sitemap_lookup=lambda _: [document_url, active_url], document_verifier=verify_document)

    watling = check("Example Street Cemetery", "DA2 6AA", "Example St")
    assert watling["source"] == "council_operated" and watling["matched_postcode"] == "DA26AA"
    assert watling["activity_url"] == active_url and watling["source_url"] == document_url
    stone = check("Stone Cemetery", "DA9 9DX", "66 St James' Ln")
    assert stone["source"] == "council_operated" and stone["matched_postcode"] == ""
    assert check("Example Street Cemetery", "DA2 6AB", "Example St")["status"] == "unconfirmed"
    assert check("Example Street Cemetery", "DA2 6AA", "Another Street")["status"] == "unconfirmed"
    assert check("Historic Hill Cemetery", "DA9 9DX", "Old Road")["status"] == "unconfirmed"


def test_verified_location_correction_preserves_original_and_holds_material_move(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import overture_location_review as locations, overture_tasks
    from app.models import AuditEvent, Base, OvertureCandidate
    from app.overture_corrections import effective_overture_record
    from app.routers.overture import _publication_decision
    from app.website_checks import _extract_place_correction_sections, _extract_structured_place_locations

    council = "https://example.gov.uk/cemeteries"
    council_root = "https://example.gov.uk/"
    operator = "https://operator.example/venue"
    current_operator = "https://new-operator.example/venue"
    council_html = '''<button class="accordion-title">Example Park Cemetery and Crematorium</button>
        <div class="accordion-content"><p>Owned and maintained by <a href="https://operator.example/">Operator</a>.</p>
        <li>Address: Example Road, Leatherhead, Surrey, KT22 0AG</li></div>'''
    operator_html = '''<script type="application/ld+json">{"name":"Example Park Crematorium & Cemetery",
        "url":"https://new-operator.example/venue","address":{"streetAddress":"Example Road",
        "addressLocality":"Leatherhead","postalCode":"KT22 0AG"},"geo":{"latitude":51.3,"longitude":-0.34}}</script>'''
    pages = {
        council_root: {"final_url": council_root},
        council: {"final_url": council, "place_correction_sections": _extract_place_correction_sections(council_html)},
        current_operator: {"final_url": current_operator, "structured_place_locations": _extract_structured_place_locations(operator_html)},
    }
    calls = []

    def verify(url):
        calls.append(url)
        if url == operator:
            return {"status": "redirect_requires_review", "robots_allowed": True, "permanent_redirect_url": current_operator}
        return {"status": "reachable", "robots_allowed": True, "content_sha256": "digest", **pages[url]}

    postcode_results = {"KT22 0AG": {"country": "England", "latitude": 51.3, "longitude": -0.34}}
    monkeypatch.setattr(locations, "verify_candidate", verify)
    monkeypatch.setattr(locations, "lookup_postcodes", lambda _: postcode_results)
    def directory(path, **params):
        if path == "places":
            assert params["q"] == "Leatherhead"
            return [{"name_1": "Leatherhead", "country": "England", "local_type": "Town", "latitude": 51.3, "longitude": -0.34}]
        return [{"postcode": "KT22 0AG"}]

    def operator_sitemap(root, *, match_path):
        assert root == "https://operator.example/"
        assert match_path("/crematoria/example-park-crematorium-cemetery")
        assert not match_path("/crematoria/unrelated-crematorium")
        return [operator]

    monkeypatch.setattr(locations, "_postcode_directory", directory)
    monkeypatch.setattr(locations, "council_for_postcode", lambda _: {"name": "Example Council", "url": council_root})
    monkeypatch.setattr(locations, "council_sitemap_pages", lambda _: [council])
    monkeypatch.setattr(locations, "site_sitemap_pages", operator_sitemap)
    monkeypatch.setattr(overture_tasks.process_overture_candidates, "delay", lambda *args: None)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(locations, "SessionLocal", factory)
    original = {"name": "Example Park Crematorium, Leatherhead", "address": "Grays", "town_city": "Grays",
                "postcode": "", "latitude": 51.48, "longitude": 0.33, "taxonomy_primary": "park"}
    with factory() as db:
        place = OvertureCandidate(gers_id="original", candidate_name=original["name"], raw_data=original,
                                  status="exception_review", outcome="exception_review")
        db.add(place)
        db.commit()
        candidate_id = place.id

    result = locations.verify_overture_place_location.run(candidate_id)
    assert result["status"] == "corrected" and result["requires_publication_review"]
    assert result["evidence"]["discovery"] == {"council": "named_locality", "operator": "council_linked_operator_sitemap"}
    assert calls == [council_root, council, operator, current_operator]
    with factory() as db:
        place = db.get(OvertureCandidate, candidate_id)
        assert place.raw_data == original and place.postcode == "KT22 0AG"
        assert effective_overture_record(place)["latitude"] == 51.3
        assert not place.approved_corrections.get("fields")
        assert 45_000 < place.approved_corrections["automatic_location"]["source_point_distance_m"] < 55_000
        assert db.query(AuditEvent).one().actor == "system:overture_location"
        assert "material_verified_location_change_requires_review" in _publication_decision(db, place, postcode_results)["reasons"]
    assert locations.verify_overture_place_location.run(candidate_id)["status"] == "already_verified"
    engine.dispose()


def test_location_workflow_leaves_uncertain_duplicates_unchanged(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import overture_location_review as locations
    from app.models import AuditEvent, Base, Branch, OvertureCandidate, Provider

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(locations, "SessionLocal", factory)

    def unexpected_fetch(*_):
        raise AssertionError("No source fetch is needed to hold a known collision")

    monkeypatch.setattr(locations, "verify_candidate", unexpected_fetch)
    with factory() as db:
        first = OvertureCandidate(gers_id="first", candidate_name="Northfleet Cemerty", status="exception_review")
        peer = OvertureCandidate(gers_id="peer", candidate_name="Northfleet Cemetery", postcode="DA11 8HN")
        provider = Provider(trading_name="Northfleet Cemetery", status="published")
        branch = Branch(branch_name="Northfleet Cemetery", postcode="DA11 9QT", address_line_1="Springhead Road",
                        town_city="Northfleet", status="published")
        provider.branches.append(branch)
        db.add_all([first, peer, provider]); db.commit()
        first_id, peer_id, branch_id = first.id, peer.id, branch.id

    assert locations.verify_overture_place_location.run(first_id) == {
        "status": "duplicate_review", "candidate_ids": [peer_id], "branch_ids": [branch_id]}
    with factory() as db:
        assert db.get(OvertureCandidate, first_id).approved_corrections is None
        assert db.get(Branch, branch_id).status == "published"
        assert db.query(AuditEvent).count() == 0
    engine.dispose()


def test_council_discovery_requires_same_page_exact_name_and_postcode():
    lookup = lambda _: {'name': 'Example Council', 'url': 'https://example.gov.uk/'}
    def verify(url):
        if url.endswith('/'):
            return {'status': 'reachable', 'robots_allowed': True, 'place_links': [
                {'name': 'Watling Street Cemetery', 'url': 'https://example.gov.uk/watling'},
                {'name': 'Watling Street Cemetery', 'url': 'https://impostor.example/watling'}]}
        return {'status': 'reachable', 'robots_allowed': True, 'final_url': url,
                'place_identity_evidence': [{'name': 'Watling Street Cemetery', 'postcode': 'DA2 6AA'}]}
    result = discover_council_place('Watling Street Cemetery', 'DA2 6AA', lookup=lookup, verifier=verify, sitemap_lookup=lambda _: [])
    assert result['status'] == 'matched' and result['source_url'] == 'https://example.gov.uk/watling'
    assert result['pages_checked'] == 2
    assert discover_council_place('Watling Street Cemetery', 'DA2 6AB', lookup=lookup, verifier=verify, sitemap_lookup=lambda _: [])['status'] == 'unconfirmed'
    assert discover_council_place('Other Cemetery', 'DA2 6AA', lookup=lookup, verifier=verify, sitemap_lookup=lambda _: [])['status'] == 'unconfirmed'


def test_discovery_respects_robots_and_bounded_crawl():
    lookup = lambda _: {'name': 'Council', 'url': 'https://example.gov.uk/'}
    def verify(url):
        return {'status': 'reachable', 'robots_allowed': True, 'place_links': [
            {'name': 'Burial grounds', 'url': f'https://example.gov.uk/{n}'} for n in range(100)]}
    result = discover_council_place('Unknown Cemetery', 'DA2 6AA', lookup=lookup, verifier=verify, sitemap_lookup=lambda _: [])
    assert result['status'] == 'unconfirmed' and result['pages_checked'] <= MAX_PAGES
    blocked = discover_council_place('Unknown Cemetery', 'DA2 6AA', lookup=lookup,
                                     verifier=lambda _: {'status': 'robots_disallowed', 'robots_allowed': False})
    assert blocked['status'] == 'check_failed' and blocked['pages_checked'] == 1


def test_ambiguous_authority_is_not_guessed():
    assert discover_council_place('Example Cemetery', 'DA2 6AA', lookup=lambda _: None)['status'] == 'unconfirmed'


def test_discovery_uses_only_same_host_sitemap_pages_and_matches_row():
    lookup = lambda _: {'name': 'Council', 'url': 'https://example.gov.uk/'}
    def verify(url):
        if url.endswith('/'):
            return {'status': 'reachable', 'robots_allowed': True}
        return {'status': 'reachable', 'robots_allowed': True, 'final_url': url, 'place_identity_evidence': [
            {'name': 'West Thurrock Cemetery', 'postcode': 'RM20 4BH', 'source_type': 'operator_table_row'},
            {'name': 'Grays New Cemetery', 'postcode': 'RM17 6SY', 'source_type': 'operator_table_row'}]}
    sitemap = lambda _: ['https://attacker.example/cemeteries', 'https://example.gov.uk/cemeteries']
    matched = discover_council_place('West Thurrock Cemetery', 'RM20 4BH', lookup=lookup, verifier=verify, sitemap_lookup=sitemap)
    assert matched['status'] == 'matched' and matched['source_url'] == 'https://example.gov.uk/cemeteries'
    mismatch = discover_council_place('West Thurrock Cemetery', 'RM17 6SY', lookup=lookup, verifier=verify, sitemap_lookup=sitemap)
    assert mismatch['status'] == 'unconfirmed'


def test_discovery_task_records_matched_evidence_and_requeues_only_held_candidate(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base, OvertureCandidate, OvertureImportRun
    from app import database, place_identity_discovery
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(place_identity_discovery, 'discover_council_place', lambda name, postcode, **kwargs: {
        'status': 'matched', 'source_url': 'https://example.gov.uk/cemetery', 'matched_name': name, 'matched_postcode': postcode})
    with factory() as db:
        candidate = OvertureCandidate(gers_id='place', candidate_name='Example Cemetery', postcode='DA2 6AA',
            status='enrichment_approved', outcome='enrichment_approved', raw_data={'name': 'Example Cemetery', 'taxonomy_primary': 'cemetery'},
            assessment={'publication_gate': {'status': 'held', 'checked_at': '2026-01-01', 'reasons': ['place_identity_not_independently_confirmed']}})
        db.add(candidate); db.flush()
        run = OvertureImportRun(status='queued', records_received=1, records_processed=0, outcomes={'_meta': {'candidate_ids': [candidate.id]}})
        db.add(run); db.commit(); run_id, candidate_id = run.id, candidate.id
    result = place_identity_discovery.discover_held_place_identities.run(run_id)
    with factory() as db:
        candidate = db.get(OvertureCandidate, candidate_id)
        assert result['matched'] == 1
        assert candidate.first_party_evidence['independent_place_identity']['status'] == 'matched'
        assert 'checked_at' not in candidate.assessment['publication_gate']
        assert candidate.assessment['previous_place_identity_gate']['checked_at'] == '2026-01-01'
        from app.overture_publication import publication_retry_due
        assert publication_retry_due(candidate)
        candidate.assessment = {**candidate.assessment, 'publication_gate': {'status': 'held', 'checked_at': '2026-12-07T12:00:00Z', 'reasons': ['place_identity_not_independently_confirmed']}}
        assert not publication_retry_due(candidate)
    engine.dispose()


def test_street_and_alias_require_same_item_and_no_postcode_conflict():
    from app.place_identity_discovery import _match_place_evidence
    row = {'name': 'Watling Street Burial Ground', 'address_text': 'Watling Street, Dartford', 'postcode': '', 'source_type': 'operator_table_row'}
    assert _match_place_evidence('Watling Street Cemetery', 'DA2 6AA', 'Watling St', row) == 'name_and_street'
    assert _match_place_evidence('Watling Street Cemetery', 'DA2 6AA', 'Other Street', row) is None
    assert _match_place_evidence('Cemetery', 'DA2 6AA', 'Watling St', row) is None
    assert _match_place_evidence('Watling Street Cemetery', 'DA2 6AA', 'Watling St', {**row, 'postcode': 'DA2 6AB'}) is None
    assert _match_place_evidence('Grays New Cemetery', 'RM17 6DU', 'Chadwell Road', {'name': 'Grays Old Cemetery', 'address_text': 'Chadwell Road'}) is None


def test_council_table_extracts_name_and_street_without_postcode():
    from app.website_checks import _extract_place_page_evidence
    result = _extract_place_page_evidence('<table><tr><td>Stone Cemetery, St James Lane, Stone</td></tr></table>')
    assert result[0]['name'] == 'Stone Cemetery'
    assert result[0]['address_text'] == 'St James Lane, Stone'
    assert result[0]['postcode'] == ''


def test_prose_section_cannot_combine_name_and_unrelated_street():
    from app.place_identity_discovery import _match_place_evidence
    item = {'name': 'Stone Cemetery', 'address_text': 'For Swanscombe visit St James Lane', 'source_type': 'operator_page_section'}
    assert _match_place_evidence('Stone Cemetery', 'DA9 9DX', 'St James Lane', item) is None


def test_candidate_can_be_checked_before_publication_and_requires_a_usable_postcode():
    from types import SimpleNamespace
    from app.place_identity_discovery import place_identity_check_eligible
    candidate = SimpleNamespace(outcome='exception_review', postcode='DA10 0BP', assessment={}, first_party_evidence={})
    assert place_identity_check_eligible(candidate, 'cemetery')
    candidate.postcode = ''
    assert not place_identity_check_eligible(candidate, 'cemetery')
    candidate.postcode = 'DA10 0BP'
    assert not place_identity_check_eligible(candidate, 'funeral_director_candidate')
    candidate.first_party_evidence = {'independent_place_identity': {'status': 'matched'}}
    assert not place_identity_check_eligible(candidate, 'cemetery')
    candidate.first_party_evidence = {}
    candidate.assessment = {'publication_gate': {'checked_at': '2026-12-07', 'reasons': ['postcode_coordinate_mismatch']}}
    assert not place_identity_check_eligible(candidate, 'cemetery')


def test_nearby_place_duplicates_with_missing_or_different_postcodes_are_held():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models import Base, OvertureCandidate
    from app.overture_tasks import _overture_identity_collision_flags
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    def place(gers, name, postcode, lat, lon):
        return OvertureCandidate(gers_id=gers, candidate_name=name, postcode=postcode,
            raw_data={'name': name, 'taxonomy_primary': 'cemetery', 'latitude': lat, 'longitude': lon},
            assessment={'service_class': 'cemetery'}, status='exception_review', outcome='exception_review')
    with Session(engine) as db:
        first = place('a', 'Northfleet Cemetery', 'DA11 8HN', 51.4356, 0.3352)
        second = place('b', 'Northfleet Cemerty', '', 51.4357, 0.3352)
        distant = place('c', 'Northfleet Cemetery', 'DA11 9QT', 51.45, 0.34)
        different = place('d', 'Northfleet Old Cemetery', '', 51.4356, 0.3352)
        db.add_all([first, second, distant, different]); db.commit()
        assert _overture_identity_collision_flags(db, first)[0]
        assert _overture_identity_collision_flags(db, second)[0]
        assert not _overture_identity_collision_flags(db, distant)[0]
        assert not _overture_identity_collision_flags(db, different)[0]
    engine.dispose()


def test_section_entrance_street_is_explicit_and_rejects_conflicting_postcode():
    from app.place_identity_discovery import _match_place_evidence
    item = {'name': 'Swanscombe Cemetery', 'postcode': '', 'source_type': 'operator_page_section',
            'address_text': 'Entrance at the Swanscombe Street end is via a traditional gate.'}
    assert _match_place_evidence('Swanscombe Cemetery', 'DA10 0BP', 'Swanscombe St', item) == 'name_and_entrance_street'
    assert _match_place_evidence('Swanscombe Cemetery', 'DA10 0BP', 'Swanscombe St', {**item, 'postcode':'DA10 0AA'}) is None
    assert _match_place_evidence('Swanscombe Cemetery', 'DA10 0BP', 'Swanscombe St', {**item, 'address_text':'Swanscombe Street is nearby.'}) is None


def test_council_table_name_and_address_separate_cells_keep_rows_isolated():
    from app.website_checks import _extract_place_page_evidence
    html = '<table><tr><td>Stone Cemetery</td><td>St James Lane, Stone, DA9 9DX</td></tr><tr><td>Swanscombe Cemetery</td><td>Swanscombe Street, DA10 0BP</td></tr></table>'
    result = _extract_place_page_evidence(html)
    assert result[0]['name'] == 'Stone Cemetery' and result[0]['postcode'] == 'DA99DX'
    assert result[1]['name'] == 'Swanscombe Cemetery' and result[1]['postcode'] == 'DA100BP'
    assert 'Swanscombe' not in result[0]['address_text']


def test_reviewed_duplicate_keeps_lineage_and_no_longer_blocks_canonical():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models import Base, OvertureCandidate, AuditEvent
    from app.overture_tasks import _overture_identity_collision_flags
    from app.routers.overture import resolve_candidate_duplicate, DuplicateResolutionPayload
    engine = create_engine('sqlite://'); Base.metadata.create_all(engine)
    with Session(engine) as db:
        def make(gers):
            return OvertureCandidate(gers_id=gers, candidate_name='Northfleet Cemetery', postcode='DA11 8HW',
                raw_data={'name':'Northfleet Cemetery','taxonomy_primary':'cemetery','latitude':51.4356,'longitude':0.3352},
                assessment={'service_class':'cemetery'}, outcome='exception_review', status='exception_review')
        primary, duplicate = make('primary'), make('duplicate')
        db.add_all([primary, duplicate]);db.commit()
        assert _overture_identity_collision_flags(db, primary)[0]
        resolve_candidate_duplicate(duplicate.id, DuplicateResolutionPayload(canonical_candidate_id=primary.id, reason='Council name and matching location'), reviewer='admin', db=db)
        assert not _overture_identity_collision_flags(db, primary)[0]
        assert db.get(OvertureCandidate, duplicate.id).gers_id == 'duplicate'
        assert duplicate.assessment['duplicate_review']['canonical_gers_id'] == 'primary'
        assert db.query(AuditEvent).one().action == 'duplicate_candidate_linked'
    engine.dispose()


def test_duplicate_resolution_rejects_self_and_cross_category_without_changes():
    import pytest
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models import Base, OvertureCandidate, AuditEvent
    from app.routers.overture import resolve_candidate_duplicate, DuplicateResolutionPayload
    engine = create_engine('sqlite://'); Base.metadata.create_all(engine)
    with Session(engine) as db:
        a = OvertureCandidate(gers_id='cem', candidate_name='Northfleet Cemetery', postcode='DA11 8HW',
            raw_data={'name': 'Northfleet Cemetery', 'taxonomy_primary':'cemetery'}, outcome='exception_review', status='exception_review')
        b = OvertureCandidate(gers_id='fd', candidate_name='Example Funeral Directors', postcode='DA11 8HW',
            raw_data={'name': 'Example Funeral Directors', 'taxonomy_primary':'funeral_service'}, outcome='exception_review', status='exception_review')
        db.add_all([a,b]); db.commit()
        with pytest.raises(HTTPException):
            resolve_candidate_duplicate(a.id, DuplicateResolutionPayload(canonical_candidate_id=a.id, reason='Same location'), reviewer='admin', db=db)
        with pytest.raises(HTTPException):
            resolve_candidate_duplicate(a.id, DuplicateResolutionPayload(canonical_candidate_id=b.id, reason='Same location'), reviewer='admin', db=db)
        assert not (a.assessment or {}).get('duplicate_review')
        assert db.query(AuditEvent).count() == 0
    engine.dispose()
