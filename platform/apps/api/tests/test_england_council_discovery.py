import pytest

import re
from io import BytesIO
from http.client import InvalidURL

from app.england_council_discovery import discover_authority_venues, english_councils
from app.website_checks import _extract_place_page_evidence
from app.council_venues import verify_council_venue


def test_live_directory_selection_uses_english_codes_and_the_authoritys_site():
    csv = b"""Authority Name,GSS,Description,URL
Example Borough,E07000123,Council tax,http://example.gov.uk/council-tax
Example Borough,E07000123,Burial services,https://www.example.gov.uk/cemeteries
Example Borough,E07000123,Funerals,https://commercial.example/funerals
Welsh Council,W06000001,Cemeteries,https://not-england.gov.uk/cemeteries
Missing domain,E06000022,Services,https://commercial.example/
"""
    found = english_councils(lambda *_args, **_kwargs: BytesIO(csv))
    assert set(found) == {"E07000123", "E06000022"}
    assert found["E07000123"]["root"] == "https://example.gov.uk/"
    assert found["E07000123"]["leads"] == ["https://www.example.gov.uk/cemeteries"]
    assert found["E06000022"]["root"] is None


def test_crawl_confirms_named_active_cemetery_without_overture_or_per_council_rules():
    root = "https://borough.gov.uk/"
    burial = root + "services/cemeteries"
    open_row = "Cemeteries - Riverside Cemetery Riverside Cemetery, Mill Lane, Southtown, DA1 1HP"
    closed_row = "Hill Cemetery, High Road, Southtown, DA1 1HP"
    markup = f"""<table>
    <tr><td>{open_row}</td><td>1920</td><td>new lawn graves, memorial garden</td></tr>
    <tr><td>{closed_row}</td><td>1900</td><td>closed to new burials</td></tr>
    </table>"""
    requested = []

    def fetch(url, **_):
        requested.append(url)
        page = {"status": "reachable", "robots_allowed": True, "final_url": url, "content_sha256": "verified",
                "council_text": "Council burial information"}
        if url == root:
            page["place_links"] = [{"url": "https://elsewhere.gov.uk/cemeteries"}, {"url": burial}]
        else:
            page["place_identity_evidence"] = _extract_place_page_evidence(markup)
            page["council_text"] = f"{open_row} 1920 new lawn graves, memorial garden {closed_row} 1900 closed to new burials"
        return page

    def verify(payload, *, verifier):
        return verify_council_venue(payload, verifier=verifier, postcode_lookup=lambda _: {
            "DA1 1HP": {"country": "England", "latitude": 51.4, "longitude": 0.2},
        })

    found = discover_authority_venues({"root": root, "leads": []}, verifier=fetch, sitemap=lambda _: [],
                                      verify_venue=verify)
    assert requested == [root, burial]
    assert found["pages_checked"] == found["reachable"] == 2
    assert found["named_entries"] == 2
    assert [v["name"] for v in found["venues"]] == ["Riverside Cemetery"]
    assert found["venues"][0]["services"] == {"cemetery": True}


def test_malformed_redirect_does_not_stop_other_authority_pages():
    root = "https://borough.gov.uk/"
    requested = []

    def fetch(url, **_):
        requested.append(url)
        if url.endswith("/redirect"):
            raise InvalidURL("A council redirect contains a space")
        return {"status": "reachable", "robots_allowed": True, "final_url": url,
                "place_links": [{"url": root + "Cemetery Regulations.docx"}, {"url": root + "Burial grounds"}]}

    result = discover_authority_venues({"root": root, "leads": [root + "redirect"]},
                                      verifier=fetch, sitemap=lambda _: [])
    assert set(requested) == {root + "redirect", root, root + "Burial%20grounds"}
    assert result["pages_checked"] == 3 and result["reachable"] == 2


def test_dedicated_crematorium_combines_multiline_address_and_booking_page():
    root = "https://borough.gov.uk/"
    venue = root + "riverside-crematorium"
    booking = venue + "/cremation-services"
    name = "Riverside Crematorium"
    address = "Mill Lane Southtown Kent DA1 1HP"
    service = "Families can book a cremation service at Riverside Crematorium on weekdays."

    def fetch(url, **_):
        page = {"status": "reachable", "robots_allowed": True, "final_url": url, "content_sha256": "verified"}
        if url == root:
            page["place_links"] = [{"url": venue}]
        elif url == venue:
            page.update(council_text=f"{name} {address}", council_main_heading=name,
                        named_postal_blocks=[{"name": name, "street": "Mill Lane", "town": "Southtown",
                                              "postcode": "DA1 1HP", "address_text": address}],
                        place_links=[{"url": booking}])
        else:
            page.update(page_title=f"Cremation services - {name}", council_main_heading="Cremation services",
                        council_main_text=service, council_text=service)
        return page

    def verify(payload, *, verifier):
        return verify_council_venue(payload, verifier=verifier, postcode_lookup=lambda _: {
            "DA1 1HP": {"country": "England", "latitude": 51.4, "longitude": 0.2},
        })

    found = discover_authority_venues({"root": root, "leads": []}, verifier=fetch, sitemap=lambda _: [], verify_venue=verify)
    assert found["venues"][0]["services"] == {"crematorium": True}
    assert found["venues"][0]["service_sources"]["crematorium"]["url"] == booking


def test_directory_label_does_not_split_venue_identity():
    from app.council_venues import clean_venue_name, venue_name_key

    source_heading = "Cemeteries – Riverside Cemetery"
    assert clean_venue_name(source_heading) == "Riverside Cemetery"
    assert venue_name_key(source_heading) == venue_name_key("Riverside Cemetery")

@pytest.mark.parametrize("address", [
    "Mill Lane, Southtown",
    "Mill Lane, Southtown, DA1 1HP",
])
def test_council_map_disambiguates_a_named_active_venue(monkeypatch, address):
    from app import overture_tasks
    from app.website_checks import _extract_council_map_links

    url = "https://borough.gov.uk/cemeteries"
    marker = "https://www.google.com/maps?q=51.4,0.2"
    markup = f"""
        <h1>Council cemeteries</h1>
        <h2>Riverside Cemetery</h2>
        <p>{address}</p>
        <a href="{marker}">Map</a>
        <p>Apply for new lawn graves and burial services. Office: DA1 2HX.</p>
        <h2>Hill Cemetery</h2>
        <p>High Road, Southtown</p><p>Apply for new lawn graves and burial services.</p>
        <h2>Valley Cemetery</h2>
        <p>Low Road, Southtown</p><p>Apply for new lawn graves and burial services.</p>
        <a href="https://www.google.com/maps?q=51.41,0.21">Entrance one</a>
        <a href="https://www.google.com/maps?q=51.42,0.22">Entrance two</a>
    """
    page = {
        "status": "reachable", "robots_allowed": True, "final_url": url, "content_sha256": "verified",
        "council_text": re.sub(r"<[^>]+>", " ", markup), "council_main_heading": "Council cemeteries",
        "council_map_links": _extract_council_map_links(markup),
        "council_venue_entries": _extract_place_page_evidence(markup, council=True),
    }
    monkeypatch.setattr(overture_tasks, "_get_ons_boundary", lambda _: object())
    monkeypatch.setattr(overture_tasks, "_inside_boundary", lambda _, lon, lat: (lat, lon) == (51.4, 0.2))

    def verify(payload, *, verifier):
        def postcodes(_):
            # The wrongly associated office postcode cannot geolocate a venue.
            return {}
        return verify_council_venue(payload, verifier=verifier, postcode_lookup=postcodes)

    found = discover_authority_venues({"root": url, "leads": []}, verifier=lambda *_, **__: page,
                                      sitemap=lambda _: [], verify_venue=verify)
    assert [venue["name"] for venue in found["venues"]] == ["Riverside Cemetery"], found
    venue = found["venues"][0]
    assert venue["address_line_1"] == "Mill Lane"
    assert venue["town_city"] == "Southtown"
    assert venue["postcode"] == ""
    assert venue["map_url"] == marker
    assert venue["point_source"] == "council_map_link"
    assert found["rejections"]["missing_or_ambiguous_postcode"] == 2

def test_council_gis_needs_an_official_address_and_active_service(monkeypatch):
    from app import england_council_discovery, overture_tasks
    from app.council_gis import load_council_gis

    url = "https://borough.gov.uk/cemeteries"
    gis_url = "https://maps.borough.gov.uk/cemeteries.geojson"
    markup = """
    <h1>Cemeteries in Southtown</h1>
    <p>Three cemeteries are in use in Southtown:</p>
    <ul>
      <li>Riverside, Mill Lane, Southtown.</li>
      <li>Valley, High Road, Southtown.</li>
      <li>Hillside, Hill Street, Southtown.</li>
    </ul>
    <p>Closed cemeteries</p><ul><li>Old Cemetery, Church Lane, Southtown.</li></ul>
    """
    def point(name, address, longitude):
        return {"properties": {"NAME": name, "ADDRESS": address},
                "geometry": {"type": "Point", "coordinates": [longitude, 51.4]}}
    features = {"type": "FeatureCollection", "features": [
        point("Riverside Cemetery", "Mill Lane, Southtown", 0.2),
        point("Valley Cemetery", "Other Road, Southtown", 0.2),
        point("Hillside Cemetery", "Hill Street, Southtown", 0.21),
        point("Hillside Cemetery", "Hill Street, Southtown", 0.22),
        point("Old Cemetery", "Church Lane, Southtown", 0.2),
    ]}
    catalogue = {"southtown": [{"url": gis_url, "format": "GeoJSON"}]}
    def read(url):
        assert url == gis_url
        return features, gis_url, "dataset-digest"
    def gis(authority, pages, catalogue, diagnostics, **kwargs):
        return load_council_gis(authority, pages, catalogue, diagnostics, read_json=read, **kwargs)
    monkeypatch.setattr(england_council_discovery, "load_council_gis", gis)
    monkeypatch.setattr(overture_tasks, "_get_ons_boundary", lambda _: object())
    monkeypatch.setattr(overture_tasks, "_inside_boundary", lambda _, lon, lat: (lat, lon) == (51.4, 0.2))
    page = {"status": "reachable", "robots_allowed": True, "final_url": url, "content_sha256": "official",
            "council_text": re.sub(r"<[^>]+>", " ", markup),
            "council_venue_entries": _extract_place_page_evidence(markup, council=True)}
    def verify(payload, *, verifier, gis_point):
        def forbidden(_):
            pytest.fail("GIS fallback must not geocode an absent postcode")
        return verify_council_venue(payload, verifier=verifier, postcode_lookup=forbidden, gis_point=gis_point)

    found = discover_authority_venues({"name": "Southtown Council", "root": url, "leads": []},
        verifier=lambda *_, **__: page, sitemap=lambda _: [], gis_catalogue=catalogue, verify_venue=verify)
    assert [(venue["name"], venue["postcode"], venue["point_source"]) for venue in found["venues"]] == [
        ("Riverside Cemetery", "", "council_gis")]
    assert found["venues"][0]["gis_source"]["sha256"] == "dataset-digest"
    assert found["rejections"]["gis_address_not_corroborated"] == 1
    assert found["rejections"]["conflicting_gis_points"] == 1


def test_council_gis_reprojects_british_national_grid():
    from app.council_gis import _features

    dataset = {"type": "FeatureCollection", "crs": {"properties": {"name": "EPSG:27700"}},
               "features": [{"properties": {"NAME": "Brighouse Cemetery", "ADDRESS": "Lightcliffe Road, Brighouse"},
                             "geometry": {"type": "Point", "coordinates": [414274.37485, 424200]}}]}
    point, = _features(dataset, "https://data.calderdale.gov.uk/cemeteries.json", "digest")
    assert point["longitude"] == pytest.approx(-1.785, abs=0.005)
    assert point["latitude"] == pytest.approx(53.714, abs=0.005)

def test_gis_inventory_seeds_official_detail_before_general_pages(monkeypatch):
    from app import england_council_discovery

    root = "https://borough.gov.uk/"
    linked = root + "venues/riverside"
    foreign = "https://other.gov.uk/riverside"
    monkeypatch.setattr(england_council_discovery, "load_council_gis", lambda *args, **kwargs: {
        ("riverside",): [{"name": "Riverside Cemetery", "detail_url": linked},
                         {"name": "Riverside Cemetery", "detail_url": foreign}],
    })
    visited = []

    def fetch(url, **_):
        visited.append(url)
        return {"status": "reachable", "robots_allowed": True, "final_url": url}

    result = discover_authority_venues({"root": root, "leads": [root + "funerals"]},
                                       verifier=fetch, sitemap=lambda _: [])
    assert visited == [root, linked, root + "funerals"]
    assert result["inventory_venues"] == 1
    assert result["venues"] == []

def test_council_boundary_stays_inside_site_and_requires_named_address():
    from shapely.geometry import Point, shape
    from app.council_gis import _features, matching_council_gis

    geometry = {"type": "Polygon", "coordinates": [
        [[0.19, 51.39], [0.21, 51.39], [0.21, 51.41], [0.19, 51.41], [0.19, 51.39]],
        [[0.195, 51.395], [0.195, 51.405], [0.205, 51.405], [0.205, 51.395], [0.195, 51.395]],
    ]}
    data = {"type": "FeatureCollection", "features": [
        {"properties": {"name": "Riverside Cemetery"}, "geometry": geometry},
    ]}
    boundary, = _features(data, "https://borough.gov.uk/sites.geojson", "digest")
    assert boundary["boundary_sha256"]
    assert shape(geometry).contains(Point(boundary["longitude"], boundary["latitude"]))
    inventory = {("riverside",): [boundary]}
    assert matching_council_gis(inventory, "Riverside Cemetery", "Mill Lane", "Southtown") == (None, 0)
    assert matching_council_gis(inventory, "Riverside Cemetery", "Mill Lane", "Southtown",
                                 named_official_address=True) == (boundary, 1)
    assert matching_council_gis(inventory, "Riverside Burial Ground", "Mill Lane", "Southtown",
                                 named_official_address=True) == (None, 0)


def test_repeated_blockers_are_reported_once_per_council_venue():
    url = "https://borough.gov.uk/cemeteries"
    entry = {"name": "Riverside Cemetery", "postcode": "", "address_text": "Mill Lane, Southtown"}
    page = {"status": "reachable", "robots_allowed": True, "final_url": url,
            "council_venue_entries": [entry, dict(entry)]}
    found = discover_authority_venues({"root": url, "leads": []}, verifier=lambda *_, **__: page, sitemap=lambda _: [])
    assert found["rejections"]["missing_or_ambiguous_postcode"] == 2
    review, = found["venue_reviews"]
    assert review["mentions"] == 2
    assert review["blockers"] == ["no_venue_location_point"]
    assert review["source_pages"] == [url]
