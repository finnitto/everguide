from app.models import OvertureCandidate
from app.pricing_enrichment import _place_price_is_relevant


def test_place_price_requires_identified_place_and_burial_fee_on_same_page():
    candidate = OvertureCandidate(candidate_name='Watling Street Cemetery', postcode='DA2 6AA', gers_id='watling')
    price = {'source_page_url': 'https://council.gov.uk/page', 'source_page_number': None,
             'source_quote': 'Warm Home Discount £150', 'service_name': 'Warm Home Discount'}
    page = {'url': price['source_page_url'], 'source_page_number': None, 'title': 'Cost of living support',
            'text': 'The Warm Home Discount offers £150.'}
    assert not _place_price_is_relevant(candidate, price, [page])
    page.update(title='Watling Street Cemetery', text='Watling Street Cemetery, DA2 6AA. Burial fee £500.')
    assert not _place_price_is_relevant(candidate, price, [page])
    price.update(source_quote='Burial fee £500', service_name='Burial fee')
    assert _place_price_is_relevant(candidate, price, [page])
    page['text'] = 'Watling Street Cemetery, DA2 6AB. Burial fee £500.'
    assert not _place_price_is_relevant(candidate, price, [page])


def test_place_specific_pdf_page_can_be_used():
    candidate = OvertureCandidate(candidate_name='Example Crematorium', postcode='SS1 1AA', gers_id='site')
    page = {'url': 'https://example.gov.uk/fees.pdf', 'source_page_number': 1, 'source_format': 'pdf',
            'title': 'PDF price list', 'text': 'Example Crematorium SS1 1AA Cremation fee £700'}
    price = {'source_page_url': page['url'], 'source_page_number': 1, 'source_quote': 'Cremation fee £700'}
    assert _place_price_is_relevant(candidate, price, [page])
    price['source_page_number'] = 2
    assert not _place_price_is_relevant(candidate, price, [page])
