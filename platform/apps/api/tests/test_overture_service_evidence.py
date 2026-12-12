from app.candidate_quality import classify_service
from app.overture_service_evidence import branch_proof_matches, named_branch_proof
from app.website_checks import _extract_contact_links, _extract_fbca_crematoria, _extract_named_postal_blocks


def _page(title, blocks):
    return {
        "status": "reachable", "robots_allowed": True, "page_title": title,
        "final_url": "https://operator.example/find-us", "content_sha256": "a" * 64,
        "named_postal_blocks": blocks,
    }


def test_named_cemetery_contact_proof_requires_matching_street_and_postcode():
    html = """
    <p><span>Address</span></p><p><span>Ford Park Cemetery Trust</span></p>
    <p>Ford Park Road</p><p>Plymouth</p><p>PL4 6NT</p>
    """
    page = _page("Ford Park Cemetery - Find Us", _extract_named_postal_blocks(html))
    row = {"name": "Ford Park Cemetery", "address_line_1": "Ford Park Rd", "postcode": "PL4 6NT"}
    proof = named_branch_proof(row, "cemetery", page)
    assert branch_proof_matches(proof, row, "cemetery")
    assert not branch_proof_matches(proof, {**row, "address_line_1": "Ford Park Avenue"}, "cemetery")
    assert not named_branch_proof({**row, "postcode": "PL4 6NY"}, "cemetery", page)
    assert not named_branch_proof(row, "cemetery", {**page, "robots_allowed": False})


def test_specialist_requires_service_and_branch_evidence():
    row = {"name": "Example Repatriation", "address_line_1": "12 High Street", "postcode": "DA1 1HP"}
    block = {"name": row["name"], "street": row["address_line_1"], "postcode": row["postcode"]}
    contact = _page("Contact Us", [block])
    assert not named_branch_proof(row, "repatriation_specialist", contact, _page("Medical Repatriation", []))
    proof = named_branch_proof(row, "repatriation_specialist", contact, _page("Funeral Repatriation Services", []))
    assert branch_proof_matches(proof, row, "repatriation_specialist")
    assert not named_branch_proof(row, "repatriation_specialist", {**contact, "named_postal_blocks": []},
                                  _page("Funeral Repatriation Services", []))
    direct_contact = _page("Affordable Unattended Cremations", [block])
    assert branch_proof_matches(named_branch_proof(row, "direct_cremation_provider", direct_contact),
                                row, "direct_cremation_provider")
    assert not named_branch_proof(row, "direct_cremation_provider", _page("Local Crematorium", [block]))


def test_contact_navigation_stays_on_the_same_site():
    html = '<a href="/find-us">Find Us</a><a href="https://else.example/contact">Contact Us</a>'
    assert _extract_contact_links(html, "https://operator.example/") == ["https://operator.example/find-us"]


def test_venue_and_specialist_classification_excludes_unrelated_names():
    assert classify_service(name="Cemetery Road, PR8", taxonomy_primary="cemetery") == "likely_irrelevant"
    assert classify_service(name="Cemetery Road Cemetery", taxonomy_primary="cemetery") == "cemetery"
    assert classify_service(name="Repatriation Memorial") == "likely_irrelevant"
    assert classify_service(name="The Park Crematorium", taxonomy_primary="cemetery") == "crematorium"


def test_fbca_operator_lead_stays_in_its_venue_entry():
    html = """
    <div class="directory__item"><h3>First Crematorium</h3>
    <p>First Road<br>DA1 1HP<br>Tel: 01234 111111</p></div>
    <div class="directory__item"><h3>Second Crematorium</h3>
    <p>Second Lane<br>DA1 4HH<br>Tel: 01234 222222
    <a href="http://operator.example/second">Operator website</a></p></div>
    """
    assert _extract_fbca_crematoria(html) == [
        {"name": "First Crematorium", "postcode": "DA11HP", "operator_url": None},
        {"name": "Second Crematorium", "postcode": "DA14HH", "operator_url": "http://operator.example/second"},
    ]
