import json

from decimal import Decimal
from email.message import Message
from io import BytesIO

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import (
    Branch,
    OvertureCandidate,
    PricingEvidence,
    Provider,
    SourcePermission,
)
from app.pricing_enrichment import (
    _VisiblePageParser,
    _extract_rule_based_prices,
    _fetch_price_pages,
    _extract_positioned_pdf_prices,
    _reconcile_legacy_price_artifacts,
    _validate_extracted_prices,
    enrich_overture_candidate_prices,
)
from app.routers.evidence import EvidenceDecisionIn, decide_pricing
from app.routers.providers import public_search


def _factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _price_payload(url, amount=3250):
    return {
        "has_explicit_prices": True,
        "prices": [{
            "service_name": "Standard funeral service",
            "service_category": "funeral",
            "fee_type": "package",
            "amount": amount,
            "amount_upper": None,
            "currency": "GBP",
            "price_basis": "fixed",
            "includes": ["Local collection"],
            "excludes": [],
            "source_page_url": url,
            "source_page_number": None,
            "source_quote": "Standard funeral service: \u00a33,250, including local collection.",
            "confidence": 0.94,
        }],
        "notes": "",
    }


@pytest.mark.parametrize("source_format", ["html", "pdf"])
def test_standard_price_automatic_approval_and_source_change(source_format):
    from app.pricing_enrichment import _persist_extracted_prices
    from app.models import AuditEvent

    engine, factory = _factory()
    db = factory()
    provider, branch, candidate, permission = _seed_approved_candidate(db)
    page = {"url": "https://example-funerals.co.uk/prices", "title": "Standardised price list",
            "text": "Attended funeral £2,400\nUnattended funeral\nCremation £1,200",
            "source_format": source_format, "sha256": "a" * 64}
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    _persist_extracted_prices(db, candidate, provider, [page], prices, source_permission=permission)
    db.commit()
    approved = db.query(PricingEvidence).filter_by(review_status="auto_approved").all()
    assert approved
    assert all(row.expires_at is not None for row in approved)
    assert db.query(AuditEvent).filter_by(action="price_automatically_approved").count() == len(approved)
    public = public_search("RM17", limit=50, db=db)["items"][0]["prices"]
    assert any(row["verification_status"] == "automatically_checked" for row in public)
    from datetime import datetime, timedelta, timezone
    from app.routers.evidence import list_pricing
    approved[0].expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    exceptions = list_pricing(review_status="exceptions", limit=100, offset=0, db=db)
    assert approved[0].id in {row["id"] for row in exceptions["items"]}
    assert approved[0].id not in {row["id"] for row in public_search("RM17", limit=50, db=db)["items"][0]["prices"]}
    _persist_extracted_prices(db, candidate, provider, [page], prices, source_permission=permission)
    db.commit()
    assert approved[0].expires_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
    changed_page = {**page, "text": "Attended funeral £2,500", "sha256": "b" * 64}
    changed_prices = _validate_extracted_prices(_extract_rule_based_prices([changed_page]), [changed_page])
    _persist_extracted_prices(db, candidate, provider, [changed_page], changed_prices, source_permission=permission)
    db.commit()
    assert all(row.review_status == "requires_update" for row in approved)
    assert db.query(AuditEvent).filter_by(action="automatic_price_requires_update").count() == len(approved)
    from fastapi import HTTPException
    exceptions = list_pricing(review_status="exceptions", limit=100, offset=0, db=db)
    assert {row["id"] for row in exceptions["items"]}.issuperset(row.id for row in approved)
    with pytest.raises(HTTPException) as exc:
        decide_pricing(approved[0].id, EvidenceDecisionIn(review_status="approved"), reviewer="test", db=db)
    assert exc.value.status_code == 409
    db.close()
    engine.dispose()


def test_automatic_price_rules_hold_ambiguous_and_unapproved_sources():
    from app.pricing_enrichment import _price_auto_approval_reason

    engine, factory = _factory()
    db = factory()
    provider, _, _, permission = _seed_approved_candidate(db)
    quote = "Attended funeral £2,400"
    page = {"url": "https://example-funerals.co.uk/prices", "title": "Standardised price list", "text": quote}
    price = {"source_page_url": page["url"], "currency": "GBP", "fee_type": "package",
             "price_basis": "fixed", "amount": Decimal("2400.00"), "amount_upper": None,
             "standard_price_list_section": "attended_funeral", "service_category": "attended_funeral",
             "source_quote": quote}
    assert _price_auto_approval_reason(price, [page], permission, provider) is None
    assert _price_auto_approval_reason({**price, "source_quote": "Attended funeral from £2,400"}, [page], permission, provider)
    assert _price_auto_approval_reason({**price, "amount": Decimal("0")}, [page], permission, provider)
    assert _price_auto_approval_reason(price, [{**page, "text": "Other content"}], permission, provider)
    permission.permission_status = "blocked"
    assert _price_auto_approval_reason(price, [page], permission, provider) == "source_permission_or_domain"
    db.close()
    engine.dispose()


@pytest.mark.parametrize('section,category,quote', [
    ('attended_funeral', 'attended_funeral', 'ATTENDED FUNERAL (funeral director’s charges only) | £2,995'),
    ('attended_funeral', 'attended_funeral', "Attended Funeral (funeral director's charge only) | £2,995"),
    ('unattended_funeral', 'unattended_cremation', 'Cremation (funeral director’s charges plus the cremation fee) | £2,995'),
    ('unattended_funeral', 'unattended_burial', 'Burial (funeral director’s charges only) | £2,995'),
])
def test_standard_package_qualifiers_auto_approve_only_when_source_row_preserved(section, category, quote):
    from app.pricing_enrichment import _price_auto_approval_reason
    engine, factory = _factory(); db = factory()
    provider, _, _, permission = _seed_approved_candidate(db)
    page = {'url': 'https://example-funerals.co.uk/prices', 'title': 'Standardised price list', 'text': quote, 'lines': [quote]}
    price = {'source_page_url': page['url'], 'currency': 'GBP', 'fee_type': 'package', 'price_basis': 'fixed',
             'amount': Decimal('2995'), 'amount_upper': None, 'standard_price_list_section': section,
             'service_category': category, 'source_quote': quote}
    assert _price_auto_approval_reason(price, [page], permission, provider) is None
    assert _price_auto_approval_reason({**price, 'source_quote': quote.replace('£2,995', 'from £2,995')}, [page], permission, provider)
    assert _price_auto_approval_reason(price, [{**page, 'lines': ['Different row']}], permission, provider) == 'source_row_not_independently_preserved'
    db.close(); engine.dispose()


def test_automatic_pdf_package_requires_unique_positioned_source_row():
    from app.pricing_enrichment import _pdf_quote_has_single_positioned_row
    quote = 'ATTENDED FUNERAL (funeral director’s charges only) | £2,995'
    page = {'positioned_fragments': [
        {'x': 10, 'y': 100, 'text': 'ATTENDED FUNERAL'},
        {'x': 130, 'y': 100, 'text': '(funeral director’s charges only)'},
        {'x': 500, 'y': 100, 'text': '£2,995'}]}
    assert _pdf_quote_has_single_positioned_row(page, quote)
    assert not _pdf_quote_has_single_positioned_row({'positioned_fragments': page['positioned_fragments'] + [{'x': 600, 'y': 100, 'text': '£500'}]}, quote)
    assert not _pdf_quote_has_single_positioned_row({'positioned_fragments': page['positioned_fragments'] + [{'x': 510, 'y': 100, 'text': '9'}]}, quote)
    assert not _pdf_quote_has_single_positioned_row({'positioned_fragments': page['positioned_fragments'] + [{'x': 300, 'y': 100, 'text': '*'}]}, quote)
    assert not _pdf_quote_has_single_positioned_row({'positioned_fragments': [*page['positioned_fragments'][:2], {'x': 500, 'y': 80, 'text': '£2,995'}]}, quote)


@pytest.mark.parametrize('name,amount', [('Embalming', '215'), ('Collection and delivery of ashes', '60'), ('Memorial book', '75')])
def test_additional_service_auto_approval_requires_unambiguous_owned_source(name, amount):
    from app.pricing_enrichment import _price_auto_approval_reason
    engine, factory = _factory(); db = factory(); provider, _, _, permission = _seed_approved_candidate(db)
    quote = f'{name} | £{amount}'
    page = {'url': 'https://example-funerals.co.uk/list.pdf', 'source_format': 'pdf', 'source_page_number': 1,
            'title': 'Standardised price list', 'text': quote, 'lines': [quote]}
    price = {'source_page_url': page['url'], 'source_page_number': 1, 'currency': 'GBP', 'fee_type': 'item',
             'price_basis': 'fixed', 'amount': Decimal(amount), 'amount_upper': None, 'service_name': name,
             'standard_price_list_section': 'additional_products', 'service_category': 'additional_product_service',
             'option_group_name': 'Additional funeral director products and services', 'source_quote': quote}
    assert _price_auto_approval_reason(price, [page], permission, provider, all_prices=[price]) is None
    assert _price_auto_approval_reason(price, [page], permission, provider, all_prices=[price, {**price, 'amount': Decimal('999')}]) == 'conflicting_service_amounts'
    assert _price_auto_approval_reason({**price, 'service_name': name+'*', 'source_quote': name+'* | £'+amount}, [page], permission, provider) == 'additional_service_conditions_or_unclear'
    assert _price_auto_approval_reason({**price, 'service_name': 'Out of working hours transfer', 'source_quote': 'Out of working hours transfer | £'+amount}, [page], permission, provider) == 'additional_service_conditions_or_unclear'
    assert _price_auto_approval_reason({**price, 'service_name': 'Vehicle for disabled clients', 'source_quote': 'Vehicle for disabled clients | £'+amount}, [page], permission, provider) == 'additional_service_conditions_or_unclear'
    assert _price_auto_approval_reason({**price, 'price_basis': 'from'}, [page], permission, provider) == 'variable_or_zero_price'
    assert _price_auto_approval_reason(price, [{**page, 'lines': ['Different row']}], permission, provider) == 'source_row_not_independently_preserved'
    permission.permission_status = 'blocked'
    assert _price_auto_approval_reason(price, [page], permission, provider) == 'source_permission_or_domain'
    db.close(); engine.dispose()


def test_price_page_parser_captures_price_link_anchor_text():
    parser = _VisiblePageParser()
    parser.feed('<html><title>Example</title><a href="/services">Our services</a><a href="/fees">Our price list</a></html>')
    assert {"href": "/fees", "text": "Our price list"} in parser.links
    assert parser.title_parts == ["Example"]


def test_failed_price_retry_creates_tracked_run_and_updates_terminal_progress(monkeypatch):
    from datetime import datetime, timezone
    from app.models import OvertureImportRun, AuditEvent
    from app.pricing_enrichment import _set_candidate_pricing_status
    from app.routers.overture import FailedPriceRetryPayload, _run_dict, retry_failed_price_enrichment

    engine, factory = _factory()
    db = factory()
    monkeypatch.setattr("app.routers.overture.settings.price_enrichment_enabled", True)
    dispatched = []
    monkeypatch.setattr("app.routers.overture.dispatch_queued_price_enrichment",
                        lambda ids, **kwargs: (dispatched.extend(ids) or len(ids)))
    provider = Provider(trading_name="Example Funeral Directors", display_name="Example Funeral Directors",
                        website="https://example-funerals.co.uk", provider_type="funeral_director",
                        status="draft", verification_status="pending")
    db.add(provider); db.flush()
    branch = Branch(provider_id=provider.id, branch_name="Example", address_line_1="1 High Street",
                    town_city="Grays", postcode="RM17 5LS", website="https://example-funerals.co.uk",
                    status="draft")
    db.add(branch); db.flush()
    candidate = OvertureCandidate(
        gers_id="gers-retry-test", candidate_name="Example Funeral Directors", postcode="RM17 5LS",
        provider_id=provider.id, branch_id=branch.id, outcome="enrichment_approved", status="enrichment_approved",
        first_party_evidence={"website_url":"https://example-funerals.co.uk/", "verification_status":"reachable",
                              "robots_allowed":True, "pricing_enrichment":{"status":"failed","last_error":"TimeoutError"}},
    )
    db.add(candidate); db.flush()
    no_price_candidate = OvertureCandidate(
        gers_id="gers-recheck-test", candidate_name="Example Funeral Directors", postcode="RM17 5LS",
        provider_id=provider.id, branch_id=branch.id, outcome="enrichment_approved", status="enrichment_approved",
        first_party_evidence={"website_url":"https://example-funerals.co.uk/", "verification_status":"reachable",
                              "robots_allowed":True, "pricing_enrichment":{"status":"no_prices_found","last_error":"No prices on previous check"}},
    )
    db.add(no_price_candidate); db.flush()
    source_run = OvertureImportRun(status="completed", records_received=1, records_processed=1,
        outcomes={"_meta":{"run_type":"enrichment_retry","candidate_ids":[candidate.id,no_price_candidate.id],"target_count":2}})
    db.add(source_run); db.flush()
    source_evidence = dict(candidate.first_party_evidence)
    source_evidence["pricing_enrichment"] = {**source_evidence["pricing_enrichment"], "overture_run_id": source_run.id}
    candidate.first_party_evidence = source_evidence
    sample_evidence = dict(no_price_candidate.first_party_evidence)
    sample_evidence["pricing_enrichment"] = {**sample_evidence["pricing_enrichment"], "overture_run_id": source_run.id}
    no_price_candidate.first_party_evidence = sample_evidence
    db.commit()

    result = retry_failed_price_enrichment(
        FailedPriceRetryPayload(source_run_id=source_run.id, recheck_no_price_sample=True), reviewer="reviewer-test", db=db,
    )
    assert result["candidates_queued"] == result["tasks_dispatched"] == 2
    assert result["no_price_sample_rechecked"] == 1
    assert dispatched == [candidate.id, no_price_candidate.id]
    candidate = db.get(OvertureCandidate, candidate.id)
    retry_id = candidate.first_party_evidence["pricing_enrichment"]["overture_run_id"]
    assert candidate.first_party_evidence["pricing_enrichment"]["status"] == "queued"
    assert candidate.first_party_evidence["pricing_enrichment"]["previous_error"] == "TimeoutError"
    no_price_candidate = db.get(OvertureCandidate, no_price_candidate.id)
    assert no_price_candidate.first_party_evidence["pricing_enrichment"]["status"] == "queued"
    assert no_price_candidate.first_party_evidence["pricing_enrichment"]["previous_error"] == "No prices on previous check"
    retry_run = db.get(OvertureImportRun, retry_id)
    assert retry_run.outcomes["_meta"]["run_type"] == "price_retry"
    assert _run_dict(retry_run, db)["progress"]["prices_queued"] == 2

    _set_candidate_pricing_status(db, candidate, "completed", extra={"price_records_created":1})
    db.commit()
    _set_candidate_pricing_status(db, no_price_candidate, "no_prices_found", extra={"price_records_created":0})
    db.commit()
    progress = _run_dict(retry_run, db)
    assert retry_run.status == "completed"
    assert progress["progress"]["prices_terminal"] == 2
    assert progress["progress"]["price_outcomes"] == {"completed":1,"no_prices_found":1}
    db.close(); engine.dispose()


def test_visible_html_parser_keeps_price_table_rows_and_normalizes_inline_whitespace():
    parser = _VisiblePageParser()
    parser.feed("<table><tr><th>Direct cremation</th><td>From</td><td>£1,250</td></tr></table>")
    parser.close()
    assert parser.lines == ["Direct cremation | From | £1,250"]


def test_crawler_follows_same_site_price_link_even_when_homepage_has_no_prices(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    def fake_get(url, limit):
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        if url == "https://example-funerals.co.uk/":
            body = b'<html><a href="/fees">View our funeral price list</a></html>'
        elif url == "https://example-funerals.co.uk/fees":
            body = ("<html><title>Funeral fees</title><p>Standard funeral service: " + chr(163) + "3,250.</p></html>").encode("utf-8")
        else:
            raise AssertionError(f"Unexpected URL: {url}")
        return 200, headers, body, None

    monkeypatch.setattr(
        pricing_enrichment,
        "_validate_public_https",
        lambda url: (urlsplit(url), "example-funerals.co.uk"),
    )
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)

    diagnostics = {}
    pages = _fetch_price_pages("https://example-funerals.co.uk/", max_pages=6, diagnostics=diagnostics)
    assert len(pages) == 1
    assert pages[0]["url"] == "https://example-funerals.co.uk/fees"
    assert chr(163) + "3,250" in pages[0]["text"]
    assert diagnostics["pages_attempted"] == 2
    assert diagnostics["pages_fetched"] == 2
    assert chr(163) + "3,250" in pages[0]["text"]


def test_price_extraction_requires_amount_to_appear_in_exact_source_quote():
    page = {
        "url": "https://example-funerals.co.uk/prices",
        "title": "Funeral prices",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "a" * 64,
    }
    assert len(_validate_extracted_prices(_price_payload(page["url"]), [page])) == 1

    fabricated = _price_payload(page["url"], amount=3590)
    assert _validate_extracted_prices(fabricated, [page]) == []

    wrong_page = _price_payload("https://example-funerals.co.uk/other")
    assert _validate_extracted_prices(wrong_page, [page]) == []


def test_deterministic_parser_extracts_explicit_fixed_and_range_prices_and_skips_ambiguous_rows():
    page = {
        "url": "https://example-funerals.co.uk/prices.pdf",
        "title": "Funeral price list",
        "text": "Direct cremation £1,250\nTraditional funeral £2,500 to £3,200\nFrom £1,000 plus £250 optional flowers",
        "lines": [
            "Direct cremation £1,250",
            "Traditional funeral £2,500 to £3,200",
            "From £1,000 plus £250 optional flowers",
        ],
        "sha256": "f" * 64,
        "source_format": "pdf",
        "source_page_number": 2,
    }
    result = _extract_rule_based_prices([page])
    prices = _validate_extracted_prices(result, [page])
    assert [(p["service_name"], p["amount"], p["amount_upper"], p["price_basis"]) for p in prices] == [
        ("Direct cremation", Decimal("1250.00"), None, "fixed"),
        ("Traditional funeral", Decimal("2500.00"), Decimal("3200.00"), "range"),
    ]
    assert all(p["source_format"] == "pdf" and p["source_page_number"] == 2 for p in prices)


def test_deterministic_parser_keeps_option_group_tied_to_price_quote():
    page = {
        "url": "https://example-funerals.co.uk/prices",
        "title": "Funeral prices",
        "text": "Simple Funeral\nSimple funeral service £1,850",
        "lines": ["Simple Funeral", "Simple funeral service £1,850"],
        "sha256": "a" * 64,
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    assert len(prices) == 1
    assert prices[0]["option_group_name"] == "Simple Funeral"


def test_pdf_misread_price_column_recovers_items_only_when_columns_align():
    lines = [
        "Coffins & Caskets", "Traditional", "Poplar Foil", "Bow or Sapele Bow",
        "Upton", "Bromley", "Limehouse", "Chelsea", "Camden", "Mayfair (Solid Oak)",
        "ouf", "£ 525.00", "675.00", "845.00", "750.00", "835.00", "845.00",
        "990.00", "1435.00",
    ]
    page = {
        "url": "https://example-funerals.co.uk/coffin-prices.pdf",
        "title": "Coffins and caskets", "text": " ".join(lines), "lines": lines,
        "sha256": "d" * 64, "source_format": "pdf", "source_page_number": 1,
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    by_name = {price["service_name"]: price for price in prices}
    assert len(prices) == 8
    assert by_name["Poplar Foil"]["amount"] == Decimal("525.00")
    assert by_name["Bow or Sapele Bow"]["amount"] == Decimal("675.00")
    assert by_name["Mayfair (Solid Oak)"]["amount"] == Decimal("1435.00")
    assert all(price["option_group_name"] == "Traditional" for price in prices)


def test_pdf_misread_price_column_preserves_from_price_basis():
    lines = ["Personalised", "Named Bow from", "ouf", "£ 845.00"]
    page = {
        "url": "https://example-funerals.co.uk/coffin-prices.pdf",
        "text": " ".join(lines), "lines": lines, "sha256": "f" * 64,
        "source_format": "pdf", "source_page_number": 1,
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    assert len(prices) == 1
    assert prices[0]["service_name"] == "Named Bow"
    assert prices[0]["price_basis"] == "from"


def test_pdf_misread_price_column_does_not_guess_when_column_counts_differ():
    lines = ["Traditional", "Poplar Foil", "Bow", "ouf", "£525.00"]
    page = {
        "url": "https://example-funerals.co.uk/coffin-prices.pdf",
        "text": " ".join(lines), "lines": lines, "sha256": "e" * 64,
        "source_format": "pdf", "source_page_number": 1,
    }
    assert _validate_extracted_prices(_extract_rule_based_prices([page]), [page]) == []


def test_package_heading_does_not_claim_nearby_generic_promotional_price():
    page = {
        "url": "https://example-funerals.co.uk/packages",
        "text": "Bespoke Funeral Package Trusted and affordable from £1,095",
        "lines": ["Bespoke Funeral Package", "Trusted and affordable from £1,095"],
        "sha256": "b" * 64,
    }
    assert _validate_extracted_prices(_extract_rule_based_prices([page]), [page]) == []


def test_package_heading_can_supply_label_for_adjacent_explicit_from_price():
    page = {
        "url": "https://example-funerals.co.uk/packages",
        "text": "Bespoke Funeral Package From £1,095",
        "lines": ["Bespoke Funeral Package", "From £1,095"],
        "sha256": "b" * 64,
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    assert len(prices) == 1
    assert prices[0]["service_name"] == "Bespoke Funeral Package"
    assert prices[0]["fee_type"] == "package"
    assert prices[0]["price_basis"] == "from"


def test_poa_disclosure_keeps_explicit_starting_price_tied_to_named_item():
    line = (
        "Flowers – POA *Please note flowers are supplied by 3rd party companies and prices vary by area. "
        "We obtain quotes upon your request. Prices starting from £30"
    )
    page = {
        "url": "https://example-funerals.co.uk/standardised-price-list/",
        "text": line, "lines": [line], "sha256": "d" * 64,
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    assert len(prices) == 1
    assert (prices[0]["service_name"], prices[0]["amount"], prices[0]["price_basis"]) == (
        "Flowers", Decimal("30.00"), "from"
    )


def test_generic_pdf_text_never_turns_prices_on_request_into_a_numeric_price():
    line = "Prices on request £1,645"
    page = {
        "url": "https://example-funerals.co.uk/standardised-price-list.pdf",
        "text": line, "lines": [line], "sha256": "e" * 64, "source_format": "pdf",
    }
    assert _validate_extracted_prices(_extract_rule_based_prices([page]), [page]) == []


def test_positioned_pdf_rows_pair_price_to_same_row_description():
    page = {
        "url": "https://example-funerals.co.uk/standardised-price-list.pdf",
        "text": "ATTENDED FUNERAL Taking care of all necessary legal arrangements £870",
        "lines": [], "sha256": "a" * 64, "source_format": "pdf", "source_page_number": 1,
        "positioned_fragments": [
            {"x": 34.0, "y": 200.0, "text": "ATTENDED FUNERAL (funeral director’s charges only)"},
            {"x": 532.0, "y": 200.0, "text": "£3,195"},
            {"x": 39.7, "y": 180.0, "text": "Taking care of all necessary legal and administrative arrangements"},
            {"x": 538.0, "y": 180.0, "text": "£870"},
        ],
    }
    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    assert [(p["service_name"], p["service_category"], p["fee_type"], p["amount"]) for p in prices] == [
        ("Attended funeral", "attended_funeral", "package", Decimal("3195.00")),
        ("Taking care of all necessary legal and administrative arrangements",
         "attended_funeral_component", "included_component", Decimal("870.00")),
    ]


def test_positioned_crematorium_pdf_maps_values_to_fee_columns_and_range():
    page = {
        "url": "https://example-funerals.co.uk/crematoria-price-list.pdf",
        "text": "CREMATORIUM NAME STANDARD FEE UNATTENDED FEE REDUCED FEE",
        "lines": [], "sha256": "b" * 64, "source_format": "pdf", "source_page_number": 1,
        "positioned_fragments": [
            {"x": 34.0, "y": 200.0, "text": "CREMATORIUM NAME"},
            {"x": 112.0, "y": 200.0, "text": "STANDARD FEE"},
            {"x": 283.5, "y": 200.0, "text": "UNATTENDED FEE"},
            {"x": 394.0, "y": 200.0, "text": "REDUCED FEE"},
            {"x": 34.0, "y": 150.0, "text": "Southend-on-Sea"},
            {"x": 34.0, "y": 142.0, "text": "Crematorium"},
            {"x": 112.0, "y": 150.0, "text": "£1100 -"},
            {"x": 112.0, "y": 142.0, "text": "£1200"},
            {"x": 283.5, "y": 150.0, "text": "£545"},
            {"x": 394.0, "y": 150.0, "text": "£880"},
        ],
    }
    rows = _extract_positioned_pdf_prices(page)
    assert [(p["service_name"], p["amount"], p["amount_upper"]) for p in rows] == [
        ("Southend-on-Sea Crematorium — Standard Fee", Decimal("1100.00"), Decimal("1200.00")),
        ("Southend-on-Sea Crematorium — Unattended Fee", Decimal("545.00"), None),
        ("Southend-on-Sea Crematorium — Reduced Fee", Decimal("880.00"), None),
    ]
    assert len(_validate_extracted_prices({"prices": rows}, [page])) == 3


def test_positioned_pdf_does_not_assign_single_tier_price_to_three_tier_heading():
    page = {
        "url": "https://example-funerals.co.uk/additional-options.pdf",
        "text": "Silver Funeral Gold Funeral Platinum Funeral FROM £1,745",
        "lines": [], "sha256": "c" * 64, "source_format": "pdf", "source_page_number": 1,
        "positioned_fragments": [
            {"x": 34.0, "y": 150.0, "text": "Silver Funeral Gold Funeral Platinum Funeral"},
            {"x": 101.0, "y": 150.0, "text": "FROM £1,745"},
        ],
    }
    assert _extract_positioned_pdf_prices(page) == []


def test_reconcile_legacy_artifacts_is_candidate_scoped_and_preserves_reviewed_rows():
    engine, factory = _factory()
    db = factory()
    provider = Provider(trading_name="Legacy Parser Funeral", provider_type="funeral_director", status="draft")
    db.add(provider)
    db.flush()
    candidate = OvertureCandidate(
        gers_id="gers-legacy-parser-001", candidate_name="Legacy Parser Funeral",
        postcode="RM1 1AA", provider_id=provider.id,
    )
    db.add(candidate)
    db.flush()

    def evidence(name, row_candidate_id, review_status="pending", version="deterministic-price-parser-v2"):
        return PricingEvidence(
            provider_id=provider.id, branch_id=None, service_category="other", service_name=name,
            fee_type="other", amount=Decimal("1095.00"), currency="GBP", price_basis="from",
            source_name="Legacy Parser Funeral", source_url="https://legacy.example/prices",
            source_rights_basis="First-party source", evidence_sha256="a" * 64,
            evidence_excerpt="Trusted and affordable from £1,095",
            evidence_payload={"provenance": {"overture_candidate_id": row_candidate_id,
                                                "parser_version": version}},
            review_status=review_status,
        )

    old_headline = evidence("Trusted affordable", candidate.id)
    other_candidate = evidence("Prices on request", candidate.id + 1)
    reviewed = evidence("Prices on request", candidate.id, review_status="approved")
    db.add_all([old_headline, other_candidate, reviewed])
    db.commit()

    counts = _reconcile_legacy_price_artifacts(db, candidate, provider)
    db.commit()
    assert counts == {"rejected": 0, "requires_update": 1}
    assert old_headline.review_status == "requires_update"
    assert other_candidate.review_status == "pending"
    assert reviewed.review_status == "approved"
    db.close()
    engine.dispose()


def test_standardised_price_list_rows_map_to_standard_services_and_components():
    lines = [
        "ATTENDED FUNERAL (funeral director’s charges only)",
        "£2,450",
        "Taking care of all necessary legal and administrative arrangements £300",
        "Collecting and transporting the deceased person into the funeral director’s care £225",
        "UNATTENDED FUNERAL",
        "Burial (funeral director charges only) £1,495",
        "Cremation (funeral director charges plus cremation fee) £1,495",
        "FEES YOU MUST PAY",
        "For an Attended or Unattended burial funeral, the burial fee is £678 - £1,239",
        "For an Attended cremation funeral, the cremation fee is £1,034 - £1,149",
        "ADDITIONAL FUNERAL DIRECTOR PRODUCTS AND SERVICES",
        "Embalming £195",
    ]
    page = {
        "url": "https://example-funerals.co.uk/standardised-price-list.pdf",
        "title": "Standardised Price List",
        "text": " ".join(lines),
        "lines": lines,
        "sha256": "c" * 64,
        "source_format": "pdf",
        "source_page_number": 1,
    }

    prices = _validate_extracted_prices(_extract_rule_based_prices([page]), [page])
    by_name = {price["service_name"]: price for price in prices}

    assert by_name["Attended funeral"]["service_category"] == "attended_funeral"
    assert by_name["Attended funeral"]["fee_type"] == "package"
    assert by_name["Taking care of all necessary legal and administrative arrangements"]["service_category"] == "attended_funeral_component"
    assert by_name["Taking care of all necessary legal and administrative arrangements"]["option_group_name"] == "Attended funeral"
    assert by_name["Unattended burial"]["service_category"] == "unattended_burial"
    assert by_name["Unattended cremation"]["service_category"] == "unattended_cremation"
    assert by_name["For an Attended or Unattended burial funeral, the burial fee is"]["service_category"] == "burial_fee"
    assert by_name["For an Attended cremation funeral, the cremation fee is"]["service_category"] == "cremation_fee"
    assert by_name["Embalming"]["service_category"] == "additional_product_service"
    assert all(price["option_group_name"] for price in prices)


def _build_text_pdf(lines):
    """Build a tiny real, text-searchable PDF without a fixture-generation dependency."""
    commands = [b"BT /F1 9 Tf 36 760 Td"]
    for line in lines:
        literal = line.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        commands.append(b"(" + literal + b") Tj 0 -14 Td")
    commands.append(b"ET")
    stream = b"\n".join(commands)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))
    return bytes(pdf)


def test_real_text_pdf_with_standardised_price_list_layout_is_fetched_and_mapped(monkeypatch):
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    pdf_body = _build_text_pdf([
        "ATTENDED FUNERAL (funeral director’s charges only)",
        "£2,450",
        "Taking care of all necessary legal and administrative arrangements £300",
        "UNATTENDED FUNERAL",
        "Burial (funeral director charges only) £1,495",
        "Cremation (funeral director charges plus cremation fee) £1,495",
        "FEES YOU MUST PAY",
        "For an Attended or Unattended burial funeral, the burial fee is £678 - £1,239",
    ])

    def fake_get(url, limit):
        headers = Message()
        if url == "https://example-funerals.co.uk/":
            headers["Content-Type"] = "text/html; charset=utf-8"
            return 200, headers, b'<a href="https://docs.example-cdn.co.uk/prices/list?id=42">Standardised Price List PDF</a>', None
        assert url == "https://docs.example-cdn.co.uk/prices/list?id=42"
        headers["Content-Type"] = "application/pdf"
        return 200, headers, pdf_body, None

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), urlsplit(url).hostname))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)

    pages = _fetch_price_pages("https://example-funerals.co.uk/")
    prices = _validate_extracted_prices(_extract_rule_based_prices(pages), pages)

    assert pages[0]["source_format"] == "pdf"
    assert pages[0]["source_page_number"] == 1
    assert {price["service_category"] for price in prices} >= {
        "attended_funeral", "attended_funeral_component", "unattended_burial",
        "unattended_cremation", "burial_fee",
    }


def test_fetcher_follows_bounded_same_provider_redirects_and_records_them(monkeypatch):
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    def fake_get(url, limit):
        headers = Message()
        if url == "https://example-funerals.co.uk/":
            return 302, headers, b"", "/home"
        if url == "https://example-funerals.co.uk/home":
            headers["Content-Type"] = "text/html; charset=utf-8"
            return 200, headers, b"<p>Contact our funeral directors</p>", None
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), urlsplit(url).hostname))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)

    diagnostics = {}
    pages = _fetch_price_pages("https://example-funerals.co.uk/", diagnostics=diagnostics)

    assert pages == []
    assert diagnostics["redirects_followed"] == 1
    assert diagnostics["pages_fetched"] == 1


def test_pdf_price_source_requires_matching_page_and_exact_quote():
    page = {
        "url": "https://example-funerals.co.uk/prices.pdf",
        "title": "PDF page 2",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "d" * 64,
        "source_format": "pdf",
        "source_page_number": 2,
    }
    payload = _price_payload(page["url"])
    payload["prices"][0]["source_page_number"] = 2
    assert _validate_extracted_prices(payload, [page])[0]["source_page_number"] == 2

    wrong_page = _price_payload(page["url"])
    wrong_page["prices"][0]["source_page_number"] = 1
    assert _validate_extracted_prices(wrong_page, [page]) == []

    wrong_quote = _price_payload(page["url"])
    wrong_quote["prices"][0]["source_page_number"] = 2
    wrong_quote["prices"][0]["source_quote"] = "Standard funeral service: Â£3,590."
    assert _validate_extracted_prices(wrong_quote, [page]) == []


def test_crawler_extracts_price_text_from_linked_pdf(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    class _PdfPage:
        def extract_text(self):
            return "Standard funeral service: Â£3,250, including local collection."

    class _Pdf:
        is_encrypted = False
        pages = [_PdfPage()]

        def __init__(self, *args, **kwargs):
            pass

    def fake_get(url, limit):
        headers = Message()
        if url.endswith("/"):
            headers["Content-Type"] = "text/html; charset=utf-8"
            return 200, headers, b'<a href="/price-list.pdf">Download our price list</a>', None
        assert url == "https://example-funerals.co.uk/price-list.pdf"
        headers["Content-Type"] = "application/pdf"
        return 200, headers, b"%PDF-test", None

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), "example-funerals.co.uk"))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)
    monkeypatch.setattr(pricing_enrichment, "PdfReader", _Pdf)

    pages = _fetch_price_pages("https://example-funerals.co.uk/", max_pages=6)
    assert len(pages) == 1
    assert pages[0]["source_format"] == "pdf"
    assert pages[0]["source_page_number"] == 1
    assert chr(163) + "3,250" in pages[0]["text"]


def test_crawler_percent_encodes_spaces_in_same_site_pdf_links(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    class _PdfPage:
        def extract_text(self):
            return "Simple funeral service: £1,850"

    class _Pdf:
        is_encrypted = False
        pages = [_PdfPage()]

        def __init__(self, *args, **kwargs):
            pass

    def fake_get(url, limit):
        headers = Message()
        if url == "https://example-funerals.co.uk/":
            headers["Content-Type"] = "text/html; charset=utf-8"
            return 200, headers, b'<a href="/Standardised Price List.pdf">Download price list</a>', None
        assert url == "https://example-funerals.co.uk/Standardised%20Price%20List.pdf"
        headers["Content-Type"] = "application/pdf"
        return 200, headers, b"%PDF-test", None

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), "example-funerals.co.uk"))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)
    monkeypatch.setattr(pricing_enrichment, "PdfReader", _Pdf)

    pages = _fetch_price_pages("https://example-funerals.co.uk/")
    assert len(pages) == 1
    assert pages[0]["source_format"] == "pdf"


def test_crawler_reports_bounded_oversize_responses_without_aborting(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    calls = []

    def fake_get(url, limit):
        calls.append(url)
        if url == "https://example-funerals.co.uk/":
            raise ValueError("Response exceeded the configured safety size limit.")
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        return 200, headers, b"", None

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), "example-funerals.co.uk"))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)
    diagnostics = {}

    assert _fetch_price_pages("https://example-funerals.co.uk/", diagnostics=diagnostics) == []
    assert calls == ["https://example-funerals.co.uk/"]
    assert diagnostics["pages_attempted"] == 1
    assert diagnostics["pages_skipped"]["response_size_limit"] == 1


def test_crawler_marks_antibot_interstitial_as_challenge_not_price_content(monkeypatch):
    from email.message import Message
    from urllib.parse import urlsplit
    from app import pricing_enrichment

    class _Robots:
        def can_fetch(self, agent, url):
            return True

    def fake_get(url, limit):
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        return 200, headers, b"<html><title>Pardon Our Interruption</title><p>Automated requests detected</p></html>", None

    monkeypatch.setattr(pricing_enrichment, "_validate_public_https",
                        lambda url: (urlsplit(url), "example-funerals.co.uk"))
    monkeypatch.setattr(pricing_enrichment, "_read_robots", lambda origin: _Robots())
    monkeypatch.setattr(pricing_enrichment, "_get", fake_get)
    diagnostics = {}

    assert _fetch_price_pages("https://example-funerals.co.uk/", diagnostics=diagnostics) == []
    assert diagnostics["access_challenge_pages"] == 1
    assert diagnostics["pages_fetched"] == 1


def _seed_approved_candidate(db, *, with_permission=True):
    provider = Provider(
        trading_name="Example Funeral Directors",
        display_name="Example Funeral Directors",
        website="https://example-funerals.co.uk",
        provider_type="funeral_director",
        status="published",
        verification_status="approved",
    )
    db.add(provider)
    db.flush()
    branch = Branch(
        provider_id=provider.id,
        branch_name="Example Funeral Directors",
        address_line_1="1 High Street",
        town_city="Grays",
        postcode="RM17 5LS",
        website="https://example-funerals.co.uk",
        status="published",
    )
    db.add(branch)
    db.flush()
    candidate = OvertureCandidate(
        gers_id="gers-price-test-001",
        candidate_name="Example Funeral Directors",
        postcode="RM17 5LS",
        raw_data={
            "name": "Example Funeral Directors",
            "postcode": "RM17 5LS",
            "address_line_1": "1 High Street",
            "town_city": "Grays",
        },
        provider_id=provider.id,
        branch_id=branch.id,
        first_party_evidence={
            "website_url": "https://example-funerals.co.uk",
            "verification_status": "reachable",
            "robots_allowed": True,
            "pricing_enrichment": {"status": "queued", "attempt_count": 0},
        },
    )
    db.add(candidate)
    db.flush()
    permission = None
    if with_permission:
        permission = SourcePermission(
            provider_id=provider.id,
            source_url="https://example-funerals.co.uk",
            source_domain="example-funerals.co.uk",
            permission_status="approved",
            permission_basis="Reviewer-approved provider-owned website factual price extraction.",
            approved_by="reviewer-test",
        )
        db.add(permission)
    db.commit()
    return provider, branch, candidate, permission


def test_cemetery_enrichment_rejects_unrelated_council_price_and_requests_review(monkeypatch):
    from app import pricing_enrichment
    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, 'SessionLocal', factory)
    monkeypatch.setattr(pricing_enrichment.settings, 'price_enrichment_enabled', True)
    monkeypatch.setattr(pricing_enrichment, 'verify_candidate', lambda url: {
        'status': 'reachable', 'final_url': url, 'robots_allowed': True, 'extracted_data': None})
    page = {'url': 'https://example-funerals.co.uk/support', 'title': 'Cost of living support',
            'text': 'Warm Home Discount: £150', 'sha256': 'b' * 64}
    monkeypatch.setattr(pricing_enrichment, '_fetch_price_pages', lambda url, limit, **kwargs: [page])
    with factory() as db:
        provider, _, candidate, _ = _seed_approved_candidate(db)
        provider.provider_type = 'cemetery'; candidate.candidate_name = 'Watling Street Cemetery'; candidate.postcode = 'DA2 6AA'
        candidate_id = candidate.id; db.commit()
    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)
    with factory() as db:
        assert result['status'] == 'review_required'
        assert db.query(PricingEvidence).count() == 0
        assert db.get(OvertureCandidate, candidate_id).first_party_evidence['pricing_enrichment']['unmatched_prices_skipped'] == 1
    engine.dispose()


def test_enrichment_persists_rule_prices_as_pending_unverified_and_publicly_disclosed(monkeypatch):
    from app import pricing_enrichment

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, "SessionLocal", factory)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", True)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_max_pages", 6)

    page_url = "https://example-funerals.co.uk/prices"
    page = {
        "url": page_url,
        "title": "Funeral prices",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "b" * 64,
    }
    monkeypatch.setattr(pricing_enrichment, "verify_candidate", lambda url: {
        "status": "reachable",
        "final_url": url,
        "robots_allowed": True,
        "extracted_data": {"name": "Example Funeral Directors", "postcode": "RM17 5LS"},
    })
    monkeypatch.setattr(pricing_enrichment, "_fetch_price_pages", lambda url, limit, **kwargs: [page])

    db = factory()
    _, _, candidate, permission = _seed_approved_candidate(db)
    candidate_id = candidate.id
    permission_id = permission.id
    db.close()

    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)
    assert result["status"] == "completed"
    assert result["prices_extracted"] == 1

    db = factory()
    candidate = db.get(OvertureCandidate, candidate_id)
    price = db.query(PricingEvidence).one()
    assert candidate.first_party_evidence["pricing_enrichment"]["status"] == "completed"
    assert price.review_status == "pending"
    assert price.amount == 3250
    assert price.source_permission_id == permission_id
    assert price.evidence_excerpt == page["text"]
    provenance = price.evidence_payload["provenance"]
    assert provenance["extraction_method"] == "deterministic_rules"
    assert provenance["verification_status"] == "unverified"
    assert provenance["label"] == "Rule-extracted " + chr(183) + " Not verified"

    # Pending rule-extracted prices are visible to the public with a clear label.
    public = public_search("RM17", limit=50, db=db)
    assert len(public["items"]) == 1
    assert public["items"][0]["prices"][0]["verification_status"] == "unverified"
    assert public["items"][0]["prices"][0]["verification_label"] == "Rule-extracted " + chr(183) + " Not verified"

    # Only a reviewer decision changes the displayed label to verified.
    verified = decide_pricing(
        price.id,
        EvidenceDecisionIn(review_status="approved", review_notes="Amount checked on source page."),
        reviewer="reviewer-test",
        db=db,
    )
    assert verified["verification_status"] == "verified"
    assert verified["verification_label"] == "Verified by Everguide reviewer"
    public_after_review = public_search("RM17", limit=50, db=db)
    assert public_after_review["items"][0]["prices"][0]["verification_status"] == "verified"
    db.close()
    engine.dispose()


def test_overture_verified_website_is_auto_permitted_for_enrichment(monkeypatch):
    from app import pricing_enrichment

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, "SessionLocal", factory)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", True)
    page_url = "https://example-funerals.co.uk/prices"
    page = {
        "url": page_url,
        "title": "Funeral prices",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "e" * 64,
    }
    monkeypatch.setattr(pricing_enrichment, "verify_candidate", lambda url: {
        "status": "reachable",
        "final_url": url,
        "robots_allowed": True,
        "extracted_data": {"name": "Example Funeral Directors", "postcode": "RM17 5LS"},
    })
    monkeypatch.setattr(pricing_enrichment, "_fetch_price_pages", lambda url, limit, **kwargs: [page])

    db = factory()
    provider, branch, candidate, _ = _seed_approved_candidate(db, with_permission=False)
    provider.status = "draft"
    branch.status = "draft"
    candidate_id = candidate.id
    db.close()

    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)
    assert result["status"] == "completed"

    db = factory()
    candidate = db.get(OvertureCandidate, candidate_id)
    assert candidate.first_party_evidence["pricing_enrichment"]["status"] == "completed"
    permission = db.query(SourcePermission).one()
    assert permission.permission_status == "approved"
    assert permission.approved_by == "system:overture_verified_website"
    assert "Overture-supplied website URL" in permission.permission_basis
    assert db.query(PricingEvidence).one().source_permission_id == permission.id
    db.close()
    engine.dispose()


def test_overture_price_fetch_allows_reachable_site_without_extracted_identity(monkeypatch):
    from app import pricing_enrichment

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, "SessionLocal", factory)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", True)
    page = {
        "url": "https://example-funerals.co.uk/prices",
        "title": "Funeral prices",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "f" * 64,
    }
    monkeypatch.setattr(pricing_enrichment, "verify_candidate", lambda url: {
        "status": "reachable", "final_url": url, "robots_allowed": True,
        "extracted_data": None,
    })
    monkeypatch.setattr(pricing_enrichment, "_fetch_price_pages", lambda url, limit, **kwargs: [page])

    db = factory()
    _, _, candidate, _ = _seed_approved_candidate(db, with_permission=False)
    candidate_id = candidate.id
    db.close()

    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)

    db = factory()
    candidate = db.get(OvertureCandidate, candidate_id)
    assert result["status"] == "completed"
    assert candidate.first_party_evidence["pricing_enrichment"]["status"] == "completed"
    permission = db.query(SourcePermission).one()
    assert permission.permission_status == "approved"
    assert permission.approved_by == "system:overture_verified_website"
    assert db.query(PricingEvidence).one().amount == 3250
    db.close()
    engine.dispose()


def test_overture_price_worker_records_anti_automation_page_as_blocked(monkeypatch):
    from app import pricing_enrichment

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, "SessionLocal", factory)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", True)
    monkeypatch.setattr(pricing_enrichment, "verify_candidate", lambda url: {
        "status": "reachable", "final_url": url, "robots_allowed": True, "extracted_data": None,
    })

    def challenge_fetch(url, limit, *, diagnostics=None):
        diagnostics.update({"pages_attempted":1,"pages_fetched":1,
                            "pages_skipped":{"access_challenge":1},"access_challenge_pages":1})
        return []

    monkeypatch.setattr(pricing_enrichment, "_fetch_price_pages", challenge_fetch)
    db = factory()
    _, _, candidate, _ = _seed_approved_candidate(db, with_permission=False)
    candidate_id = candidate.id
    db.close()

    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)
    assert result["status"] == "blocked"
    db = factory()
    candidate = db.get(OvertureCandidate, candidate_id)
    marker = candidate.first_party_evidence["pricing_enrichment"]
    assert marker["status"] == "blocked"
    assert marker["pages_checked"] == 1
    assert "no access controls were bypassed" in marker["last_error"]
    db.close(); engine.dispose()


def test_verified_site_conflict_requires_positive_same_branch_evidence():
    from app.pricing_enrichment import _verified_site_has_explicit_branch_conflict

    engine, factory = _factory()
    db = factory()
    _, _, candidate, _ = _seed_approved_candidate(db)
    assert not _verified_site_has_explicit_branch_conflict(candidate, None)
    assert not _verified_site_has_explicit_branch_conflict(candidate, {
        "name": "Different Provider", "postcode": "RM17 5LS",
    })
    assert _verified_site_has_explicit_branch_conflict(candidate, {
        "name": "Different Provider", "street": "1 High Street", "town": "Grays",
        "postcode": "RM17 5LS", "has_complete_branch_address": True,
    })
    assert _verified_site_has_explicit_branch_conflict(candidate, {
        "name": "Example Funeral Directors", "street": "1 High Street", "town": "Grays",
        "postcode": "RM17 6LS", "has_complete_branch_address": True,
    })
    db.close()
    engine.dispose()


def test_explicitly_blocked_overture_source_remains_blocked(monkeypatch):
    from app import pricing_enrichment

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment, "SessionLocal", factory)
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", True)
    monkeypatch.setattr(pricing_enrichment, "verify_candidate", lambda url: {
        "status": "reachable",
        "final_url": url,
        "robots_allowed": True,
        "extracted_data": {"name": "Example Funeral Directors", "postcode": "RM17 5LS"},
    })
    monkeypatch.setattr(pricing_enrichment, "_fetch_price_pages", lambda *args, **kwargs: pytest.fail("Blocked source must not be fetched"))

    db = factory()
    _, _, candidate, permission = _seed_approved_candidate(db)
    permission.permission_status = "blocked"
    candidate_id = candidate.id
    db.commit()
    db.close()

    result = pricing_enrichment.enrich_overture_candidate_prices.run(candidate_id)
    assert result["status"] == "blocked"

    db = factory()
    candidate = db.get(OvertureCandidate, candidate_id)
    assert candidate.first_party_evidence["pricing_enrichment"]["status"] == "blocked"
    assert db.query(PricingEvidence).count() == 0
    db.close()
    engine.dispose()


def test_rule_price_cannot_be_verified_after_source_permission_is_revoked():
    from fastapi import HTTPException
    from app.routers.evidence import decide_pricing
    from app.pricing_enrichment import _persist_extracted_prices

    engine, factory = _factory()
    db = factory()
    provider, branch, candidate, permission = _seed_approved_candidate(db)
    page = {
        "url": "https://example-funerals.co.uk/prices",
        "title": "Funeral prices",
        "text": "Standard funeral service: \u00a33,250, including local collection.",
        "sha256": "c" * 64,
    }
    prices = __import__("app.pricing_enrichment", fromlist=["_validate_extracted_prices"])._validate_extracted_prices(
        _price_payload(page["url"]), [page]
    )
    _persist_extracted_prices(db, candidate, provider, [page], prices, source_permission=permission)
    db.commit()
    price = db.query(PricingEvidence).one()
    permission.permission_status = "blocked"
    db.commit()

    with pytest.raises(HTTPException) as exc:
        decide_pricing(
            price.id,
            EvidenceDecisionIn(review_status="approved"),
            reviewer="reviewer-test",
            db=db,
        )
    assert exc.value.status_code == 409
    public = public_search("RM17", limit=50, db=db)
    assert public["items"][0]["prices"] == []
    db.close()
    engine.dispose()


def test_approving_source_requeues_candidates_waiting_for_source_permission(monkeypatch):
    from app import pricing_enrichment
    from app.routers.enrichment import approve_source

    engine, factory = _factory()
    monkeypatch.setattr(pricing_enrichment.settings, "price_enrichment_enabled", False)
    db = factory()
    provider = Provider(
        trading_name="Waiting Funeral Directors",
        provider_type="funeral_director",
        status="published",
    )
    db.add(provider)
    db.flush()
    source = SourcePermission(
        provider_id=provider.id,
        source_url="https://waiting-funerals.example",
        source_domain="waiting-funerals.example",
        permission_status="automated_check",
        permission_basis="Reviewer-reviewed factual price research basis.",
    )
    db.add(source)
    candidate = OvertureCandidate(
        gers_id="gers-waiting-permission-001",
        candidate_name="Waiting Funeral Directors",
        postcode="RM17 5LS",
        provider_id=provider.id,
        first_party_evidence={
            "website_url": "https://waiting-funerals.example",
            "verification_status": "reachable",
            "robots_allowed": True,
            "pricing_enrichment": {
                "status": "awaiting_permission",
                "last_error": "Waiting for reviewer source approval",
            },
        },
    )
    db.add(candidate)
    db.commit()
    candidate_id = candidate.id
    source_id = source.id

    result = approve_source(source_id, reviewer="reviewer-test", db=db)

    assert result["permission_status"] == "approved"
    assert result["pricing_candidates_requeued"] == 1
    assert result["pricing_tasks_dispatched"] == 0
    candidate = db.get(OvertureCandidate, candidate_id)
    marker = candidate.first_party_evidence["pricing_enrichment"]
    assert marker["status"] == "queued"
    assert marker["permission_id"] == source_id
    assert marker["permission_approved_by"] == "reviewer-test"
    db.close()
    engine.dispose()

def test_price_robots_missing_is_distinct_from_denied(monkeypatch):
    from app import pricing_enrichment
    monkeypatch.setattr(pricing_enrichment, "_get_with_safe_redirects", lambda *args: (404, {}, b"not found", "https://example.org/robots.txt", 0, None))
    assert pricing_enrichment._read_robots("https://example.org").can_fetch("EverguideEvidenceBot", "https://example.org/prices")
    monkeypatch.setattr(pricing_enrichment, "_get_with_safe_redirects", lambda *args: (403, {}, b"", "https://example.org/robots.txt", 0, None))
    with pytest.raises(pricing_enrichment.PricePageBlocked):
        pricing_enrichment._read_robots("https://example.org")

def test_public_prices_hide_stale_unreviewed_and_collapse_exact_duplicates_only():
    from datetime import datetime, timedelta, timezone
    from app.routers.providers import _public_price_rows
    engine,factory=_factory();db=factory();provider,branch,candidate,permission=_seed_approved_candidate(db)
    now=datetime.now(timezone.utc)
    def price(name, *, age=0, quote="Simple service £1,000", status="pending", group="Service"):
        return PricingEvidence(provider_id=provider.id,branch_id=branch.id,service_category="funeral",service_name=name,
            option_group_name=group,fee_type="package",amount=Decimal("1000"),price_basis="fixed",currency="GBP",
            includes=[],excludes=[],applicability={},source_name="Example",source_url="https://example.org/prices",
            source_rights_basis="First party",source_permission_id=permission.id,source_retrieved_at=now-timedelta(days=age),
            evidence_sha256="a"*64,evidence_excerpt=quote,evidence_payload={"provenance":{"extraction_method":"deterministic_rules","source_page_number":1}},review_status=status)
    db.add_all([price("Simple service"),price("Simple service"),price("Simple service",group="Different option"),price("Old service",age=181),price("Reviewed service",age=181,status="approved")]);db.commit()
    result=_public_price_rows(db,provider,branch)
    assert [r["service_name"] for r in result].count("Simple service")==2
    assert "Old service" not in [r["service_name"] for r in result]
    assert "Reviewed service" in [r["service_name"] for r in result]
    assert db.query(PricingEvidence).count()==5
    db.close();engine.dispose()


def test_explicit_nonstandard_unattended_package_does_not_treat_fees_as_packages():
    from app.pricing_enrichment import _explicit_unattended_package
    line="01 Unattended Cremation For families who want care without a ceremony. £1,644 What’s included"
    page={"url":"https://example.org/prices","title":"Packages", "text":line,"lines":[line],"sha256":"a"*64,"source_format":"html"}
    rows=_validate_extracted_prices(_extract_rule_based_prices([page]),[page])
    assert any(row["service_category"]=="unattended_cremation" and row["fee_type"]=="package" for row in rows)
    assert _explicit_unattended_package("Unattended cremation fee £500 what is included") is None
    assert _explicit_unattended_package("Unattended cremation £500") is None

def test_pdf_positioned_parser_rejects_split_amounts_and_unlabelled_columns():
    page={"url":"https://example.org/prices.pdf","title":"Price list","sha256":"a"*64,"source_format":"pdf","source_page_number":1,"text":"Coffin £499 Service £295 Other fee £400",
          "positioned_fragments":[{"x":10,"y":100,"text":"Coffin"},{"x":100,"y":100,"text":"£4"},{"x":111,"y":100,"text":"9"},{"x":117,"y":100,"text":"9"},{"x":10,"y":80,"text":"Service"},{"x":100,"y":80,"text":"£295"},{"x":200,"y":80,"text":"Other fee"},{"x":300,"y":80,"text":"£400"}]}
    assert _extract_positioned_pdf_prices(page)==[]
    assert _extract_rule_based_prices([page])["prices"]==[]


def test_unreviewed_old_pdf_evidence_is_hidden_but_reviewed_or_refreshed_remains():
    from app.routers.providers import _public_price_rows
    from app.pricing_enrichment import PRICE_PARSER_VERSION
    engine,factory=_factory();db=factory();provider,branch,candidate,permission=_seed_approved_candidate(db)
    def price(name,version,status):
        return PricingEvidence(provider_id=provider.id,branch_id=branch.id,service_category="funeral",service_name=name,fee_type="item",amount=Decimal("100"),price_basis="fixed",currency="GBP",includes=[],excludes=[],applicability={},source_name="Example",source_url="https://example.org/prices.pdf",source_rights_basis="First party",source_permission_id=permission.id,evidence_sha256="a"*64,evidence_excerpt=name+" £100",evidence_payload={"provenance":{"extraction_method":"deterministic_rules","source_format":"pdf","parser_version":version}},review_status=status)
    db.add_all([price("Old pending","deterministic-price-parser-v4","pending"),price("New pending",PRICE_PARSER_VERSION,"pending"),price("Reviewed","deterministic-price-parser-v4","approved")]);db.commit()
    names={x["service_name"] for x in _public_price_rows(db,provider,branch)}
    assert names=={"New pending","Reviewed"}
    assert db.query(PricingEvidence).count()==3
    db.close();engine.dispose()


def test_unreviewed_zero_price_is_held_without_erasing_evidence():
    from app.routers.providers import _public_price_rows
    engine,factory=_factory();db=factory();provider,branch,candidate,permission=_seed_approved_candidate(db)
    row=PricingEvidence(provider_id=provider.id,branch_id=branch.id,service_category="other",service_name="Special charge",fee_type="item",amount=Decimal("0"),price_basis="fixed",currency="GBP",includes=[],excludes=[],applicability={},source_name="Example",source_url="https://example.org/prices",source_rights_basis="First party",source_permission_id=permission.id,evidence_sha256="a"*64,evidence_excerpt="Special charge £0",evidence_payload={"provenance":{"extraction_method":"deterministic_rules","source_format":"html"}},review_status="pending")
    db.add(row);db.commit()
    assert _public_price_rows(db,provider,branch)==[]
    row.review_status="approved";db.commit()
    assert _public_price_rows(db,provider,branch)[0]["amount"]=="0.00"
    db.close();engine.dispose()


def test_from_in_descriptive_prose_does_not_imply_starting_price():
    lines=["Simple Funeral A service without a procession from home £2,999", "Direct cremation from £1,100"]
    page={"url":"https://example.org/prices","title":"Prices","text":" ".join(lines),"lines":lines,"sha256":"a"*64,"source_format":"html"}
    prices=_validate_extracted_prices(_extract_rule_based_prices([page]),[page])
    assert [r["price_basis"] for r in prices]==["fixed","from"]


def test_old_ambiguous_html_is_held_but_clear_and_reviewed_prices_remain():
    from app.routers.providers import _public_price_rows
    engine,factory=_factory();db=factory();provider,branch,candidate,permission=_seed_approved_candidate(db)
    def price(name, quote, basis="fixed", status="pending"):
        return PricingEvidence(provider_id=provider.id,branch_id=branch.id,service_category="funeral",service_name=name,fee_type="package",amount=Decimal("1000"),price_basis=basis,currency="GBP",includes=[],excludes=[],applicability={},source_name="Example",source_url="https://example.org/prices",source_rights_basis="First party",source_permission_id=permission.id,evidence_sha256="a"*64,evidence_excerpt=quote,evidence_payload={"provenance":{"extraction_method":"deterministic_rules","source_format":"html","parser_version":"deterministic-price-parser-v1"}},review_status=status)
    db.add_all([price("Prose", "Procession from home £1,000", "from"),price("Clear", "Funeral from £1,000", "from"),price("Combined", "Funeral £1,000 or cremation £500"),price("Reviewed", "Funeral £1,000 or cremation £500",status="approved")]);db.commit()
    assert {row["service_name"] for row in _public_price_rows(db,provider,branch)}=={"Clear","Reviewed"}
    assert db.query(PricingEvidence).count()==4
    db.close();engine.dispose()


def test_unrelated_unreviewed_prose_is_not_public_but_remains_reviewable():
    from app.routers.providers import _public_price_rows
    engine, factory = _factory(); db = factory(); provider, branch, _, permission = _seed_approved_candidate(db)
    def row(name, quote, category='funeral', status='pending'):
        return PricingEvidence(provider_id=provider.id, branch_id=branch.id, service_category=category, service_name=name,
            fee_type='package', amount=Decimal('1000'), price_basis='fixed', currency='GBP', includes=[], excludes=[], applicability={},
            source_name='Example', source_url='https://example.org/prices', source_rights_basis='First party',
            source_permission_id=permission.id, evidence_sha256='a'*64, evidence_excerpt=quote,
            evidence_payload={'provenance': {'extraction_method': 'deterministic_rules', 'source_format': 'html', 'parser_version': 'deterministic-price-parser-v6'}}, review_status=status)
    db.add_all([row('Charity fundraising', 'Charity fundraising reached £1,000', 'other'),
                row('Excludes third party fees', '£1,000 Excludes third party fees'),
                row('Attended funeral', 'Attended funeral £1,000'),
                row('Reviewed item', 'Charity £1,000', status='approved')]); db.commit()
    assert {r['service_name'] for r in _public_price_rows(db, provider, branch)} == {'Attended funeral', 'Reviewed item'}
    assert db.query(PricingEvidence).count() == 4
    db.close(); engine.dispose()


def test_bulk_price_archive_is_reversible_audited_and_does_not_change_publication():
    from app.models import AuditEvent
    from app.routers.evidence import PriceReviewArchiveIn, archive_pricing, list_pricing
    from app.routers.providers import _public_price_rows
    engine, factory = _factory(); db = factory(); provider, branch, _, permission = _seed_approved_candidate(db)
    def make(name):
        return PricingEvidence(provider_id=provider.id, branch_id=branch.id, service_category='funeral', service_name=name,
            fee_type='package', amount=Decimal('1000'), price_basis='fixed', currency='GBP', includes=[], excludes=[], applicability={},
            source_name='Example', source_url='https://example-funerals.co.uk/prices', source_rights_basis='First party',
            source_permission_id=permission.id, evidence_sha256='a'*64, evidence_excerpt=f'{name} £1,000',
            evidence_payload={'provenance': {'extraction_method':'deterministic_rules','source_format':'html','parser_version':'deterministic-price-parser-v6'}}, review_status='pending')
    rows=[make('Simple service'),make('Another service')]; db.add_all(rows); db.commit(); ids=[r.id for r in rows]
    before=[r['id'] for r in _public_price_rows(db,provider,branch)]
    archive_pricing(PriceReviewArchiveIn(evidence_ids=ids,action='archive',reason='Reviewed together'),reviewer='reviewer',db=db)
    assert list_pricing(review_status='exceptions',limit=100,offset=0,db=db)['count']==0
    archived=list_pricing(review_status='exceptions',archive_state='archived',limit=100,offset=0,db=db)
    assert archived['count']==2 and all(r['archive']['reason']=='Reviewed together' for r in archived['items'])
    assert [r['id'] for r in _public_price_rows(db,provider,branch)]==before
    archive_pricing(PriceReviewArchiveIn(evidence_ids=ids,action='unarchive',reason='Review again'),reviewer='reviewer',db=db)
    assert list_pricing(review_status='exceptions',limit=100,offset=0,db=db)['count']==2
    assert db.query(AuditEvent).filter(AuditEvent.action.in_(['price_review_archive','price_review_unarchive'])).count()==4
    db.close();engine.dispose()


def test_bulk_price_archive_rejects_stale_selection_atomically():
    from fastapi import HTTPException
    from app.models import PriceReviewArchive
    from app.routers.evidence import PriceReviewArchiveIn, archive_pricing
    engine, factory = _factory(); db = factory(); provider, branch, _, permission = _seed_approved_candidate(db)
    row=PricingEvidence(provider_id=provider.id, branch_id=branch.id, service_category='funeral', service_name='Service',
        fee_type='package', amount=Decimal('1000'), price_basis='fixed', currency='GBP', includes=[], excludes=[], applicability={},
        source_name='Example', source_url='https://example-funerals.co.uk/prices', source_rights_basis='First party',
        source_permission_id=permission.id, evidence_sha256='a'*64, evidence_payload={}, review_status='pending')
    db.add(row);db.commit()
    with pytest.raises(HTTPException):
        archive_pricing(PriceReviewArchiveIn(evidence_ids=[row.id,9999],action='archive',reason='Reviewed'),reviewer='reviewer',db=db)
    assert db.query(PriceReviewArchive).count()==0
    db.close();engine.dispose()


def test_bounded_crawler_follows_funeral_navigation_and_prioritizes_standard_list(monkeypatch):
    from urllib.parse import urlsplit
    from app import pricing_enrichment as pricing

    pages = {
        "/": '<a href="/brochure.pdf">Brochure</a><a href="/arranging">Arranging a funeral</a>',
        "/arranging": '<a href="/information">Prices and information</a>'
                      '<a href="/standardised">Standardised price list</a>',
        "/standardised": "<h1>Standardised price list</h1><p>Attended funeral | £2,195</p>",
    }
    fetched = []
    def fetch(url, **kwargs):
        path = urlsplit(url).path
        fetched.append(path)
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        return 200, headers, pages[path].encode(), url, None, 0

    monkeypatch.setattr(pricing, "_validate_public_https", lambda url: (urlsplit(url), urlsplit(url).hostname))
    monkeypatch.setattr(pricing, "_read_robots", lambda _: object())
    monkeypatch.setattr(pricing, "_fetch_price_document", fetch)
    monkeypatch.setattr(pricing.time, "sleep", lambda _: None)
    source = _fetch_price_pages("https://example-funerals.co.uk/", max_pages=3)
    assert fetched == ["/", "/arranging", "/standardised"]
    assert source[0]["lines"][-1] == "Attended funeral | £2,195"


@pytest.mark.parametrize("quote", [
    "Cremation (funeral directors charges plus the cremation fee) £1,425",
    "Cremation (funeral director’s charges plus the cremation fee) | [£1,425]",
    "Cremation (funeral director’s charges plus the cremation fee) | £1425.",
])
def test_exact_standard_cremation_price_accepts_source_typography(quote):
    from app.pricing_enrichment import _price_auto_approval_reason
    provider = Provider(id=1, trading_name="Example")
    permission = SourcePermission(provider_id=1, source_domain="example.co.uk", permission_status="approved")
    url = "https://example.co.uk/prices"
    price = {"source_page_url": url, "source_quote": quote, "currency": "GBP",
             "fee_type": "package", "price_basis": "fixed", "amount": Decimal("1425"),
             "standard_price_list_section": "unattended_funeral", "service_category": "unattended_cremation"}
    page = {"url": url, "title": "Standardised price list", "lines": [quote]}
    assert _price_auto_approval_reason(price, [page], permission, provider) is None
    assert _price_auto_approval_reason({**price, "source_quote": quote + " excluding cremation fees"},
                                       [page], permission, provider) == "ambiguous_service_or_price"
