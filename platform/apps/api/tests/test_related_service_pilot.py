import json
from app.related_service_pilot import assess_rows
from app.candidate_quality import classify_service, OVERTURE_IMPORT_SERVICE_TYPES
from app.overture_feed import discovery_sql


def test_pilot_counts_category_leads_and_preserves_uncertainty():
    rows = [
        ("Example Flowers", "florist", json.dumps([{"postcode": "RM17 5LS"}]), json.dumps(["https://example.org"]), json.dumps([{"license":"CDLA-Permissive-2.0"}])),
        ("Example Printers", "printing_service", "[]", "[]", "[]"),
    ]
    report = assess_rows(rows)
    assert report["florist"]["leads"] == 1
    assert report["florist"]["valid_uk_postcode"] == 1
    assert report["florist"]["website_present"] == 1
    assert report["florist"]["recognised_source_licences"] == 1
    assert report["printing_stationery"]["leads"] == 1
    assert report["printing_stationery"].get("valid_uk_postcode", 0) == 0
    assert report["crematorium"].get("leads", 0) == 0


def test_related_taxonomy_is_exact_and_feed_expansion_requires_opt_in():
    assert classify_service(name="Petal House", taxonomy_primary="florist", include_related=True) == "florist"
    assert classify_service(name="Petal House", taxonomy_primary="florist") == "uncertain"
    assert OVERTURE_IMPORT_SERVICE_TYPES["florist"] == "florist"
    assert classify_service(name="Example Printers", taxonomy_primary="printing_service", include_related=True) == "stationery"
    assert classify_service(name="Gift Shop", taxonomy_primary="flowers_and_gifts_store", include_related=True) == "uncertain"
    assert "'florist'" not in discovery_sql(False)
    assert "'florist'" in discovery_sql(True)


def test_conflicting_director_name_and_related_taxonomy_is_reviewed():
    from app.overture_approval import assess_overture_candidate
    row = {"name": "Lilley Funeral Directors Ltd.", "taxonomy_primary": "florist"}
    assert classify_service(**row, include_related=True) == "service_category_conflict"
    result = assess_overture_candidate(row, include_related=True)
    assert result["outcome"] == "exception_review"
    assert "conflicting_service_category_evidence" in result["reasons"]
from app.related_service_import import valid_record


def test_pilot_requires_exact_category_and_point_inside_both_bounds():
    boundary = {"type": "Polygon", "coordinates": [[[0.2,51.42],[0.57,51.42],[0.57,51.59],[0.2,51.59],[0.2,51.42]]]}
    record = {"gers_id":"abc", "name":"Example florist", "taxonomy_primary":"florist", "longitude":0.3, "latitude":51.5}
    assert valid_record(record, boundary)
    assert not valid_record({**record, "longitude":0.7}, boundary)
    assert not valid_record({**record, "taxonomy_primary":"restaurant"}, boundary)


def test_pilot_publication_requires_matching_name_and_rejects_vehicle_wraps():
    from app.service_categories import pilot_category_name_supported
    assert pilot_category_name_supported("florist", "Thurrock Florist")
    assert pilot_category_name_supported("stationery", "East Saxon Printing")
    assert not pilot_category_name_supported("stationery", "Car wrapping essex")
    assert not pilot_category_name_supported("stationery", "Grayers Graphics - Van Graphics And Printing Shop")
    assert not pilot_category_name_supported("audio_visual", "The Only Way Is Bounce Essex Face Painting")
