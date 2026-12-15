import socket
import pytest
from app import website_checks


def test_only_https_is_accepted():
    with pytest.raises(ValueError, match="Only HTTPS"):
        website_checks._validate_public_https("http://example.org")


def test_nonstandard_port_is_rejected():
    with pytest.raises(ValueError, match="standard HTTPS port"):
        website_checks._validate_public_https("https://example.org:8443")


def test_private_dns_address_is_rejected(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="non-public"):
        website_checks._validate_public_https("https://example.org")


def test_public_dns_address_is_accepted(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    parsed, host = website_checks._validate_public_https("https://example.org/page")
    assert parsed.scheme == "https"
    assert host == "example.org"


def test_follows_bounded_same_provider_https_redirect_and_rechecks_robots(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(website_checks.settings, "website_max_redirects", 3)
    calls = []

    def fake_get(url, limit):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return 200, {}, b"", None
        if url == "https://example.org/start":
            return 301, {"Location": "/home"}, b"", "/home"
        if url == "https://example.org/home":
            return 200, {"Content-Type": "text/html"}, b"<html><title>Example Funeral Directors</title></html>", None
        raise AssertionError(f"Unexpected request: {url}")

    monkeypatch.setattr(website_checks, "_get", fake_get)
    result = website_checks.verify_candidate("https://example.org/start")

    assert result["status"] == "reachable"
    assert result["final_url"] == "https://example.org/home"
    assert result["redirect_count"] == 1
    assert calls == [
        "https://example.org/robots.txt", "https://example.org/start",
        "https://example.org/robots.txt", "https://example.org/home",
    ]


def test_redirect_limit_stops_before_fetching_excess_destination(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(website_checks.settings, "website_max_redirects", 1)
    page_requests = []

    def fake_get(url, limit):
        if url.endswith("/robots.txt"):
            return 200, {}, b"", None
        page_requests.append(url)
        if url.endswith("/one"):
            return 301, {"Location": "/two"}, b"", "/two"
        if url.endswith("/two"):
            return 302, {"Location": "/three"}, b"", "/three"
        raise AssertionError(f"Excess destination was fetched: {url}")

    monkeypatch.setattr(website_checks, "_get", fake_get)
    result = website_checks.verify_candidate("https://example.org/one")

    assert result["status"] == "redirect_limit_exceeded"
    assert result["redirect_count"] == 1
    assert page_requests == ["https://example.org/one", "https://example.org/two"]


def test_cross_domain_redirect_is_not_followed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(website_checks.settings, "website_max_redirects", 3)
    requests = []

    def fake_get(url, limit):
        requests.append(url)
        if url.endswith("/robots.txt"):
            return 200, {}, b"", None
        return 301, {"Location": "https://other.example/home"}, b"", "https://other.example/home"

    monkeypatch.setattr(website_checks, "_get", fake_get)
    result = website_checks.verify_candidate("https://example.org/start")

    assert result["status"] == "redirect_requires_review"
    assert "Cross-domain" in result["detail"]
    assert requests == ["https://example.org/robots.txt", "https://example.org/start"]


def test_redirect_without_location_fails_closed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(website_checks.settings, "website_max_redirects", 3)

    def fake_get(url, limit):
        if url.endswith("/robots.txt"):
            return 200, {}, b"", None
        return 301, {}, b"", None

    monkeypatch.setattr(website_checks, "_get", fake_get)
    result = website_checks.verify_candidate("https://example.org/start")

    assert result["status"] == "redirect_requires_review"
    assert "no usable Location" in result["detail"]


def test_extracts_explicit_business_status_from_branch_scoped_structured_data():
    decoded = """
    <html><head><title>Example Funeral Directors</title></head>
    <body>Funeral directors and funeral services.
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "FuneralHome",
      "name": "Example Funeral Directors",
      "description": "Funeral directors",
      "businessStatus": "https://schema.org/ClosedPermanently",
      "address": {
        "@type": "PostalAddress",
        "streetAddress": "1 High Street",
        "addressLocality": "Tilbury",
        "postalCode": "RM18 7QX",
        "addressCountry": "GB"
      }
    }
    </script></body></html>
    """
    extracted = website_checks._extract_funeral_provider_data(decoded)
    assert extracted is not None
    assert extracted["branch_status"] == "permanently_closed"
    assert extracted["street"] == "1 High Street"
    assert extracted["town"] == "Tilbury"


def test_unknown_or_unscoped_business_status_is_not_treated_as_branch_closure():
    decoded = """
    <html><head><title>Example Funeral Directors</title></head>
    <body>Funeral directors and funeral services.
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "Organization",
      "name": "Example Funeral Directors",
      "description": "Funeral directors",
      "businessStatus": "https://schema.org/ClosedPermanently",
      "address": {
        "@type": "PostalAddress",
        "streetAddress": "1 High Street",
        "addressLocality": "Tilbury",
        "postalCode": "RM18 7QX",
        "addressCountry": "GB"
      }
    }
    </script></body></html>
    """
    extracted = website_checks._extract_funeral_provider_data(decoded)
    assert extracted is not None
    assert extracted["branch_status"] is None

@pytest.mark.parametrize("robots_status", [404, 410])
def test_absent_robots_file_has_no_rules_and_is_recorded(monkeypatch, robots_status):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    def fake_get(url, limit):
        if url.endswith("/robots.txt"):
            return robots_status, {}, b"not found", None
        return 200, {"Content-Type":"text/html"}, b"<title>Example</title>", None
    monkeypatch.setattr(website_checks, "_get", fake_get)
    result = website_checks.verify_candidate("https://example.org/")
    assert result["status"] == "reachable"
    assert result["robots_rules"] == "not_found"
    assert result["robots_http_status"] == robots_status


@pytest.mark.parametrize("robots_status", [403, 429, 500])
def test_robots_denied_or_unavailable_remains_blocked(monkeypatch, robots_status):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(website_checks, "_get", lambda url, limit: (robots_status, {}, b"", None))
    with pytest.raises(ValueError, match="robots.txt could not be checked"):
        website_checks.verify_candidate("https://example.org/")

def test_related_structured_identity_requires_specific_type_and_first_party_url():
    from app.website_checks import _extract_related_business_data
    import json
    def page(data):
        return '<script type="application/ld+json">' + json.dumps(data) + '</script>'
    record = {"@type":"Florist", "name":"Petal House", "url":"https://petal.example/", "address":{"postalCode":"RM17 5LS"}}
    assert _extract_related_business_data(page(record), "https://petal.example/")[0]["categories"] == ["florist"]
    assert _extract_related_business_data(page({**record, "url":"https://other.example/"}), "https://petal.example/") == []
    assert _extract_related_business_data(page({**record, "@type":"LocalBusiness"}), "https://petal.example/") == []
    assert _extract_related_business_data(page({**record, "businessStatus":"ClosedPermanently"}), "https://petal.example/") == []


def test_related_generic_schema_requires_specific_service_description():
    from app.website_checks import _extract_related_business_data
    import json
    def page(row): return '<script type="application/ld+json">' + json.dumps(row) + '</script>'
    row={"@type":"LocalBusiness","name":"Example Print","url":"https://example.org/","address":{"postalCode":"RM17 5LS"},"description":"Funeral stationery and orders of service printing"}
    assert _extract_related_business_data(page(row),row["url"])[0]["categories"] == ["stationery"]
    assert _extract_related_business_data(page({**row,"description":"Funeral printing equipment supplier"}),row["url"]) == []
    assert _extract_related_business_data(page({**row,"description":"Business printing"}),row["url"]) == []
def test_place_evidence_requires_a_named_section_with_one_postcode():
    from app.website_checks import _extract_place_page_evidence
    html = '<h1>Watling Street Cemetery</h1><p>Watling Street, DA2 6AA</p><h2>Other locations</h2><p>RM1 1AA</p>'
    assert _extract_place_page_evidence(html) == [{'name': 'Watling Street Cemetery', 'postcode': 'DA26AA', 'address_text': 'Watling Street, DA2 6AA', 'source_type': 'operator_page_section'}]
    assert _extract_place_page_evidence('<h1>Cemetery</h1><p>DA2 6AA and DA1 1AA</p>') == []


def test_council_table_identity_is_bound_to_its_own_row():
    from app.website_checks import _extract_place_page_evidence
    page = '<table><tr><td>West Thurrock Cemetery, Sandy Lane, RM20&nbsp;4BH</td><td>1914</td></tr><tr><td>Grays New Cemetery, Chadwell Road, RM17 6SY</td></tr></table>'
    assert _extract_place_page_evidence(page) == [
        {'name': 'West Thurrock Cemetery', 'postcode': 'RM204BH', 'address_text': 'Sandy Lane, RM20 4BH', 'source_type': 'operator_table_row'},
        {'name': 'Grays New Cemetery', 'postcode': 'RM176SY', 'address_text': 'Chadwell Road, RM17 6SY', 'source_type': 'operator_table_row'}]


def test_place_links_are_same_host_and_location_specific():
    from app.website_checks import _extract_place_links
    html = '<a href="/watling">Watling Street Cemetery</a><a href="https://other.test/c">Other Cemetery</a>'
    assert _extract_place_links(html, 'https://council.gov.uk/') == [{'name': 'Watling Street Cemetery', 'url': 'https://council.gov.uk/watling'}]


def test_search_forms_only_allow_same_site_get_search():
    from app.website_checks import _extract_same_site_search
    form = '<form action="/search" method="get"><input type="search" name="q"></form>'
    assert _extract_same_site_search(form, 'https://council.gov.uk/') == {'url': 'https://council.gov.uk/search', 'parameter': 'q'}
    assert _extract_same_site_search(form.replace('method="get"', 'method="post"'), 'https://council.gov.uk/') is None
    assert _extract_same_site_search(form.replace('/search', 'https://other.test/search'), 'https://council.gov.uk/') is None



def test_funeral_provider_structured_identity_can_mention_cemetery_without_being_rejected():
    import json
    record = {'@type': 'FuneralHome', 'name': 'Example Funeral Directors',
              'address': {'streetAddress': '1 High Street', 'addressLocality': 'Grays', 'postalCode': 'RM17 5LS'}}
    page = '<title>Example Funeral Directors</title><p>We arrange funerals at the local cemetery.</p><script type="application/ld+json">' + json.dumps(record) + '</script>'
    assert website_checks._extract_funeral_provider_data(page)['postcode'] == 'RM17 5LS'
    assert website_checks._extract_funeral_provider_data(page.replace('Example Funeral Directors</title>', 'Local Cemetery</title>')) is None

def test_council_site_migration_rechecks_robots_on_verified_new_host(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: [
        (None, None, None, None, ("93.184.216.34", 443))])
    requests = []
    destination = "https://new.borough.gov.uk/cemeteries"

    def get(url, _):
        requests.append(url)
        if url.endswith("/robots.txt"):
            return 200, {}, b"", None
        if url == "https://www.borough.gov.uk/cemeteries":
            return 301, {}, b"", destination
        if url == destination:
            return 200, {"Content-Type": "text/html"}, b"<main><h1>Cemeteries</h1></main>", None
        raise AssertionError(url)

    monkeypatch.setattr(website_checks, "_get", get)
    row = website_checks.verify_candidate("https://www.borough.gov.uk/cemeteries", read_council_text=True)
    assert row["status"] == "reachable"
    assert row["final_url"] == destination
    assert requests[-2:] == ["https://new.borough.gov.uk/robots.txt", destination]
    assert website_checks.verify_candidate("https://www.borough.gov.uk/cemeteries")["status"] == "redirect_requires_review"
