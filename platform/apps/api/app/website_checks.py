"""Conservative checks for independently discovered website candidates.
Selected structured identity fields, metadata and a digest are retained; bodies are discarded.
"""
import hashlib
import json
import html
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from urllib.robotparser import RobotFileParser
from app.config import settings

USER_AGENT = "EverguideEvidenceBot/0.8 (+https://everguide.example/contact)"
MAX_BYTES = 1_000_000
DEFAULT_MAX_REDIRECTS = 3

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

_opener = urllib.request.build_opener(NoRedirect)

def _validate_public_https(url: str):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Only HTTPS website URLs are eligible for automated checks.")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing embedded credentials are not eligible.")
    if parsed.port not in (None, 443):
        raise ValueError("Only the standard HTTPS port is eligible for automated checks.")
    host = parsed.hostname.encode("idna").decode("ascii")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Local or internal hostnames are not eligible.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("Website hostname could not be resolved.") from exc
    if not addresses:
        raise ValueError("Website hostname did not resolve to an address.")
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if not ip.is_global:
            raise ValueError("Website resolves to a non-public network address; check blocked for safety.")
    return parsed, host

def _get(url: str, limit: int = 4096):
    _validate_public_https(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/plain,text/html;q=0.9,*/*;q=0.1"})
    try:
        response = _opener.open(request, timeout=12)
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            return exc.code, exc.headers, b"", exc.headers.get("Location")
        return exc.code, exc.headers, b"", None
    with response:
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Response exceeded the configured safety size limit.")
        return response.status, response.headers, body, None


def _provider_host_key(host: str) -> str:
    """Treat only the apex and its www alias as the same provider host."""
    normalized = host.lower().rstrip(".").encode("idna").decode("ascii")
    return normalized[4:] if normalized.startswith("www.") else normalized


def council_website_host_key(host):
    normalized = _provider_host_key(host)
    if normalized.startswith("new.") and len(normalized.split(".")) == 4 and normalized.endswith(".gov.uk"):
        return normalized.removeprefix("new.")
    return normalized


def _get_with_safe_redirects(url: str, limit: int, max_redirects: int, *, host_key=_provider_host_key):
    """Follow a bounded same-provider HTTPS redirect chain, validating every hop."""
    current_url = url
    visited = {urllib.parse.urldefrag(current_url)[0]}
    redirects_followed = 0
    while True:
        code, headers, body, redirect = _get(current_url, limit)
        if not redirect:
            if 300 <= code < 400:
                return code, headers, b"", current_url, redirects_followed, "redirect_missing_location"
            return code, headers, body, current_url, redirects_followed, None

        destination = urllib.parse.urljoin(current_url, redirect)
        if redirects_followed >= max_redirects:
            return code, headers, b"", current_url, redirects_followed, "redirect_limit_exceeded"
        try:
            destination_parsed, destination_host = _validate_public_https(destination)
            current_host = urllib.parse.urlsplit(current_url).hostname or ""
        except (TypeError, ValueError) as exc:
            return code, headers, b"", current_url, redirects_followed, f"unsafe_redirect_destination: {str(exc)[:240]}"

        if host_key(current_host) != host_key(destination_host):
            return code, headers, b"", current_url, redirects_followed, "cross_domain_redirect_requires_review"
        normalized_destination = urllib.parse.urldefrag(destination)[0]
        if normalized_destination in visited:
            return code, headers, b"", current_url, redirects_followed, "redirect_loop"
        visited.add(normalized_destination)
        current_url = urllib.parse.urlunsplit((
            destination_parsed.scheme, destination_parsed.netloc,
            destination_parsed.path or "/", destination_parsed.query, "",
        ))
        redirects_followed += 1

def _extract_funeral_provider_data(decoded: str):
    """Extract factual provider identity only when page-level evidence is strong.

    Structured data is supporting evidence, never sufficient by itself. Directory,
    council, cemetery and generic account pages are excluded from provider approval.
    """
    scripts = re.findall(r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script\s*>', decoded, re.I | re.S)
    visible = html.unescape(re.sub(r'<(script|style|noscript)\b[^>]*>.*?</\1\s*>', ' ', decoded, flags=re.I | re.S))
    visible = re.sub(r'<[^>]+>', ' ', visible)
    visible = re.sub(r'\s+', ' ', visible).strip()
    title_match = re.search(r'<title\b[^>]*>(.*?)</title\s*>', decoded, re.I | re.S)
    title_text = html.unescape(re.sub(r'<[^>]+>', ' ', title_match.group(1))).strip() if title_match else ''
    context = (title_text + ' ' + visible).lower()
    # A funeral director may legitimately mention cemeteries, crematoria or
    # councils in its page body. Treat these as exclusions only when the page
    # identifies itself as that kind of site, not merely when it mentions one.
    directory_terms = ('funeral directory', 'funeral directories', 'compare funeral', 'funeral comparison',
        'find local funeral directors', 'put you in touch with local', 'jobs and careers',
        'vacancies', 'login', 'sign in', 'admin dashboard')
    title_only_terms = ('cemetery', 'cemeteries', 'burial ground', 'crematorium', 'crematoria',
        'borough council', 'city council', 'county council', 'local authority')
    if any(term in context for term in directory_terms) or any(term in title_text.lower() for term in title_only_terms):
        return None
    funeral_terms = ('funeral director', 'funeral directors', 'funeral service', 'funeral services',
        'funeral home', 'funeral homes', 'undertaker', 'undertakers', 'funeralcare', 'funeral care')
    context_hits = sorted({term for term in funeral_terms if term in context})
    # A generic account label is not a business identity.
    generic_names = {'admin', 'administrator', 'home', 'welcome', 'contact us', 'about us', 'funeral directors'}
    candidates = []
    for raw in scripts[:30]:
        try:
            payload = json.loads(html.unescape(raw.strip()))
        except Exception:
            continue
        stack = payload if isinstance(payload, list) else [payload]
        while stack:
            item = stack.pop(0)
            if not isinstance(item, dict):
                continue
            graph = item.get('@graph')
            if isinstance(graph, list): stack.extend(graph[:150])
            typ = item.get('@type', [])
            types = [typ] if isinstance(typ, str) else typ if isinstance(typ, list) else []
            type_names = [str(t).rsplit('/', 1)[-1].lower() for t in types]
            if not any(t in ('funeralhome', 'localbusiness', 'organization', 'professionalservice') for t in type_names):
                continue
            name = re.sub(r'\s+', ' ', str(item.get('name') or '')).strip()[:240]
            if not name or name.lower().strip(' .-') in generic_names or len(re.findall(r'[a-zA-Z]{2,}', name)) < 2:
                continue
            description = str(item.get('description') or '')[:1000]
            local_text = (name + ' ' + description).lower()
            hits = sorted(set(context_hits) | {term for term in funeral_terms if term in local_text})
            # Require explicit funeral-sector language on the fetched page, not just JSON-LD.
            if not hits:
                continue
            address = item.get('address') or {}
            if isinstance(address, list): address = address[0] if address else {}
            if not isinstance(address, dict): address = {}
            country = address.get('addressCountry') or ''
            if isinstance(country, dict): country = country.get('name', '')
            country_text = str(country).lower()
            if country_text and not any(x in country_text for x in ('gb', 'uk', 'united kingdom', 'england')):
                continue
            street = re.sub(r'\s+', ' ', str(address.get('streetAddress') or '')).strip()[:240]
            town = re.sub(r'\s+', ' ', str(address.get('addressLocality') or '')).strip()[:120]
            postcode = re.sub(r'\s+', ' ', str(address.get('postalCode') or '')).strip().upper()[:12]
            postcode_ok = bool(re.fullmatch(r'[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}', postcode))
            telephone = str(item.get('telephone') or '')[:40] or None
            email = str(item.get('email') or '')[:254] or None
            website = str(item.get('url') or '')[:1000] or None
            complete_address = bool(street and town and postcode_ok)
            # A closure status is retained only from an explicitly branch-scoped
            # LocalBusiness/FuneralHome node with a complete structured address.
            branch_status = None
            business_status = item.get('businessStatus')
            if isinstance(business_status, dict):
                business_status = business_status.get('@id') or business_status.get('name') or business_status.get('value')
            status_token = re.sub(r'[^a-z0-9]', '', str(business_status or '').rsplit('/', 1)[-1].lower())
            if complete_address and any(t in ('funeralhome', 'localbusiness') for t in type_names):
                if status_token == 'closedpermanently':
                    branch_status = 'permanently_closed'
                elif status_token == 'closedtemporarily':
                    branch_status = 'temporarily_closed'
            # At least one independent contact/location signal is mandatory.
            if not (complete_address or telephone or email):
                continue
            explicit_funeral_type = 'funeralhome' in type_names
            confidence = 0.94 if explicit_funeral_type and complete_address and telephone else 0.88 if complete_address and telephone else 0.84
            candidates.append({'name': name, 'street': street or None, 'town': town or None,
                'postcode': postcode if postcode_ok else None, 'telephone': telephone, 'email': email,
                'website': website, 'source_type': 'schema_org_funeralhome' if explicit_funeral_type else 'schema_org_' + (type_names[0] if type_names else 'business'),
                'country': country_text or 'unspecified', 'confidence': confidence,
                'funeral_signals': hits, 'branch_status': branch_status, 'has_complete_branch_address': complete_address})
    if not candidates:
        return None
    return sorted(candidates, key=lambda x: (x['confidence'], bool(x['telephone']), bool(x['email'])), reverse=True)[0]


def _structured_funeral_home_data(decoded: str):
    """Backward-compatible name for the expanded factual provider extractor."""
    return _extract_funeral_provider_data(decoded)

def _extract_related_business_data(decoded: str, checked_url: str) -> list[dict]:
    """Retain bounded, first-party structured business facts, never page bodies."""
    scripts = re.findall(r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script\s*>', decoded, re.I | re.S)
    checked_host = _provider_host_key(urllib.parse.urlsplit(checked_url).hostname or "")
    results = []
    allowed_types = {"florist": "florist", "caterer": "caterer", "printingservice": "stationery", "musician": "musician"}
    for raw in scripts[:30]:
        try:
            payload = json.loads(html.unescape(raw.strip()))
        except (TypeError, ValueError):
            continue
        stack = payload if isinstance(payload, list) else [payload]
        while stack and len(results) < 20:
            item = stack.pop(0)
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph[:100])
            types = item.get("@type") or []
            types = [types] if isinstance(types, str) else types if isinstance(types, list) else []
            type_names = {str(value).rsplit("/", 1)[-1].lower() for value in types}
            categories = {allowed_types[value] for value in type_names if value in allowed_types}
            # Generic schema types need a specific, affirmative description on
            # the same entity; page-wide mentions or a supplier are not enough.
            description = str(item.get("description") or "")[:1000].lower()
            if type_names & {"localbusiness", "professionalservice", "organization"}:
                if re.search(r"\b(?:funeral flowers|florist|flower shop|flower arrangements)\b", description):
                    categories.add("florist")
                if re.search(r"\b(?:funeral stationery|funeral printing|orders? of service printing)\b", description) and not re.search(r"\b(?:equipment|machinery|suppl(?:ier|ies))\b", description):
                    categories.add("stationery")
                if re.search(r"\b(?:funeral catering|wake catering|catering for funerals)\b", description):
                    categories.add("caterer")
            categories = sorted(categories)
            name = re.sub(r"\s+", " ", str(item.get("name") or "")).strip()[:240]
            address = item.get("address")
            address = address if isinstance(address, dict) else {}
            postcode = str(address.get("postalCode") or "").strip().upper()[:12]
            item_url = str(item.get("url") or "")[:1000]
            try:
                item_host = _provider_host_key(urllib.parse.urlsplit(item_url).hostname or "")
            except ValueError:
                continue
            status = str(item.get("businessStatus") or "").lower()
            if not categories or len(name) < 3 or not postcode or not checked_host or item_host != checked_host or "closed" in status:
                continue
            results.append({"name": name, "postcode": postcode, "categories": categories, "url": item_url, "source": "schema_org"})
    return results


def _extract_council_map_links(markup):
    links = []
    for href in re.findall(r"""href=["'](https://[^"']+)["']""", markup, re.I):
        url = html.unescape(href)
        parts = urllib.parse.urlsplit(url)
        if ((parts.hostname in ("www.google.com", "www.google.co.uk", "maps.google.com", "maps.google.co.uk")
                and (parts.path.startswith("/maps") or (parts.path == "/" and parts.hostname.startswith("maps."))))
                or parts.hostname in {"www.openstreetmap.org", "openstreetmap.org", "www.bing.com"}):
            links.append(url)
    return list(dict.fromkeys(links))[:50]


def _council_address_line(markup):
    candidates = []
    for raw in re.findall(r'<(?:p|address)\b[^>]*>(.*?)</(?:p|address)\s*>', markup, re.I | re.S):
        line = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', raw))).strip()
        if len(line) <= 180 and re.search(r'\b(?:road|street|lane|drive|avenue|way|hill|close)\b', line, re.I):
            if ',' in line or re.match(r'^address\s*:', line, re.I):
                candidates.append(line)
    return candidates[0] if len(set(candidates)) == 1 else None


def _extract_place_page_evidence(decoded: str, *, council=False) -> list[dict]:
    """Extract a named place and postcode only from the same headed section."""
    clean = re.sub(r'<(script|style|noscript)\b[^>]*>.*?</\1\s*>', ' ', decoded, flags=re.I | re.S)
    sections = re.split(r'(<h[1-3]\b[^>]*>.*?</h[1-3]\s*>)', clean, flags=re.I | re.S)
    evidence = []
    for index in range(1, len(sections) - 1, 2):
        heading = html.unescape(re.sub(r'<[^>]+>', ' ', sections[index]))
        heading = re.sub(r'\s+', ' ', heading).strip()
        if not re.search(r'\b(?:cemetery|crematorium|burial ground)\b', heading, re.I):
            continue
        markup = sections[index + 1][:8000]
        section = html.unescape(re.sub(r'<[^>]+>', ' ', markup))
        postcodes = {re.sub(r'\s+', '', p.upper()) for p in re.findall(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', section, re.I)}
        entry = {'name': heading[:240], 'postcode': next(iter(postcodes), '') if len(postcodes) <= 1 else '',
                 'address_text': re.sub(r'\s+', ' ', section).strip()[:800], 'source_type': 'operator_page_section'}
        if council:
            links = _extract_council_map_links(markup)
            if links:
                entry['map_links'] = links
            address_line = _council_address_line(markup)
            if address_line:
                entry['map_address_text'] = address_line
                if links and not any(code in re.sub(r'\s+', '', address_line.upper()) for code in postcodes):
                    entry['postcode'] = ''
        if len(postcodes) <= 1 or (council and entry.get('map_links')):
            evidence.append(entry)
    # Council pages frequently list several places in a table. Only extract
    # a name and postcode from the same first cell, never from adjacent rows.
    for row in re.findall(r'<tr\b[^>]*>.*?</tr\s*>', clean, re.I | re.S)[:500]:
        cells = re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]\s*>', row, re.I | re.S)
        if not cells:
            continue
        cell = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', cells[0]))).strip()
        name = cell.split(',')[0].strip()
        if not re.search(r'\b(?:cemetery|crematorium|burial ground)\b', name, re.I):
            continue
        # An official table may place name and address in separate cells.
        # Only combine the first two cells from this row, never neighbouring
        # rows or later cells containing dates, fees or other locations.
        address_cell = ''
        if len(cells) > 1:
            address_cell = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', cells[1]))).strip()
            if not re.search(r'\b(?:street|st|road|rd|lane|ln|avenue|ave|way|drive|dr|[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b', address_cell, re.I):
                address_cell = ''
        combined = (cell[len(name):].strip(' ,') + ' ' + address_cell).strip(' ,')
        postcodes = {re.sub(r'\s+', '', p.upper()) for p in re.findall(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', cell + ' ' + address_cell, re.I)}
        if len(postcodes) <= 1:
            service_text = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', ' '.join(cells[2:])))).strip()
            entry = {'name': name[:240], 'postcode': next(iter(postcodes), ''), 'address_text': combined[:500],
                     'source_type': 'operator_table_row'}
            if service_text:
                entry['service_text'] = service_text[:500]
            evidence.append(entry)
    for item in re.findall(r'<li\b[^>]*>(.*?)</li\s*>', clean, re.I | re.S)[:300]:
        line = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', item))).strip()
        name, separator, address = line.partition(',')
        if (separator and re.search(r'\b(?:cemetery|burial ground)$', name, re.I)
                and re.search(r'\b(?:street|road|lane|avenue|way|drive)\b', address, re.I)):
            postcodes = re.findall(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', address, re.I)
            if len(postcodes) <= 1:
                evidence.append({'name': name[:240], 'postcode': postcodes[0].upper() if postcodes else '',
                                 'address_text': address.strip()[:500], 'source_type': 'operator_table_row'})
    if council:
        for label, listing in re.findall(
            r'<p\b[^>]*>((?:(?!</p\s*>).)*)</p\s*>\s*<[uo]l\b[^>]*>(.*?)</[uo]l\s*>', clean, re.I | re.S,
        ):
            scope = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', label))).strip()
            if not re.fullmatch(
                r"(?:the following|[A-Za-z]+|\d+) cemeteries are (?:currently )?"
                r"(?:in use|open for (?:new )?burials|operational)(?: in [A-Za-z .-]+)?:"
                r"|(?:our |the council.s )?(?:currently )?(?:active|operational) cemeteries:",
                scope, re.I,
            ):
                continue
            for raw in re.findall(r'<li\b[^>]*>(.*?)</li\s*>', listing, re.I | re.S):
                row = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', raw))).strip()
                name, _, address = row.partition(',')
                address = address.strip()
                if not address or re.search(r'\b(?:contact|parish council|churchyard)\b', row, re.I):
                    continue
                code = re.search(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', address, re.I)
                evidence.append({"name": name if re.search(r'\b(?:cemetery|burial ground)\b', name, re.I)
                                 else f"{name} Cemetery", "postcode": code[0] if code else "",
                                 "address_text": address, "service_text": scope,
                                 "source_type": "council_active_venue_list"})
    return evidence[:100]


def _extract_place_links(decoded: str, checked_url: str) -> list[dict]:
    """Keep same-host place links for a bounded, robots-checked follow-up."""
    host = (urllib.parse.urlsplit(checked_url).hostname or '').lower().removeprefix('www.')
    links = []
    for href, label in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', decoded, re.I | re.S):
        label = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', label))).strip()
        url = urllib.parse.urldefrag(urllib.parse.urljoin(checked_url, html.unescape(href)))[0]
        parsed = urllib.parse.urlsplit(url)
        if not re.search(r'\b(?:cemeter(?:y|ies)|crematori(?:um|a)|cremations?|burials?|bereavement|deaths|funerals)\b',
                         label + " " + parsed.path.replace("_", " "), re.I):
            continue
        if parsed.scheme == 'https' and (parsed.hostname or '').lower().removeprefix('www.') == host:
            links.append({'name': label[:240], 'url': url[:1000]})
    return links[:50]


def _extract_fbca_crematoria(decoded):
    """Read an operator lead only from the entry containing the venue and postcode."""
    entries = []
    chunks = re.split(r'<div\b[^>]*class=["\']directory__item["\'][^>]*>', decoded, flags=re.I)
    for entry in chunks[1:]:
        heading = re.search(r'<h3\b[^>]*>(.*?)</h3\s*>', entry, re.I | re.S)
        address = re.search(r'<p\b[^>]*>(.*?)</p\s*>', entry, re.I | re.S)
        if not heading or not address:
            continue
        name = html.unescape(re.sub(r'<[^>]+>', ' ', heading[1])).strip()
        text = html.unescape(re.sub(r'<[^>]+>', ' ', address[1].split('Tel:')[0].split('Email:')[0]))
        codes = {re.sub(r'\s+', '', code.upper()) for code in re.findall(
            r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', text, re.I
        )}
        if not name or len(codes) != 1:
            continue
        urls = list(dict.fromkeys(html.unescape(url) for url in re.findall(
            r'href=["\'](https?://[^"\']+)["\']', address[1], re.I
        )))
        entries.append({"name": name, "postcode": codes.pop(), "operator_url": urls[0] if len(urls) == 1 else None})
    return entries[:50]


def _extract_contact_links(decoded, checked_url):
    """Collect labelled contact/location URLs from the same HTTPS site."""
    host = _provider_host_key(urllib.parse.urlsplit(checked_url).hostname or '')
    links = []
    for href, label in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', decoded, re.I | re.S):
        label = html.unescape(re.sub(r'<[^>]+>', ' ', label)).strip()
        if not re.fullmatch(r'contact(?: us| details)?|find us|how to find us|getting here|location|directions', label, re.I):
            continue
        url = urllib.parse.urldefrag(urllib.parse.urljoin(checked_url, html.unescape(href)))[0]
        try:
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme == 'https' and not parsed.username and not parsed.password
                    and parsed.port in (None, 443) and _provider_host_key(parsed.hostname or '') == host
                    and url not in links):
                links.append(url)
        except ValueError:
            continue
    return links[:3]


def _postal_text_windows(decoded):
    """Keep short visible address contexts, excluding navigation and scripts."""
    clean = re.sub(r"<(script|style|noscript|nav|footer)\b[^>]*>.*?</\1\s*>", " ", decoded, flags=re.I | re.S)
    visible = html.unescape(re.sub(r"<[^>]+>", " ", clean))
    visible = re.sub(r"\s+", " ", visible).strip()
    postcode = r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b"
    return [visible[max(0, match.start() - 260):match.end() + 40] for match in
            list(re.finditer(postcode, visible, flags=re.I))[:40]]


def _extract_named_postal_blocks(decoded):
    """Extract compact address blocks with an explicit name and postcode."""
    blocks = []
    clean = re.sub(r'<(script|style|nav|footer)\b[^>]*>.*?</\1\s*>', ' ', decoded, flags=re.I | re.S)
    # An address can be written as one paragraph with line breaks or as
    # consecutive paragraphs in a contact section.
    for marker in re.finditer(
        r'<(p|h[1-4]|address)\b[^>]*>(?:\s*<[^>]+>)*\s*(?:Address|Find Us)(?:\s*</(?:span|strong|b)>)*\s*</\1\s*>',
        clean, re.I,
    ):
        blocks.append(clean[marker.end():marker.end() + 3500])
    blocks.extend(re.findall(r'<(?:p|address)\b[^>]*>(.{1,800}?)</(?:p|address)\s*>', clean, re.I | re.S)[:300])
    results = []
    for block in blocks:
        separated = re.sub(r'<(?:br\s*/?|/p|/div|/li)\s*>', '\n', block, flags=re.I)
        lines = [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', line))).strip()
                 for line in separated.splitlines()]
        lines = [line for line in lines if line]
        for i, line in enumerate(lines[:12]):
            if i >= 3 and re.fullmatch(r'[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}', line, re.I):
                for width in (3, 4):
                    if i < width:
                        continue
                    name, street, town, *county = lines[i-width:i]
                    if (max(map(len, (name, street, town))) <= 120
                            and (not county or re.search(r"\b(?:cemetery|crematorium|burial ground)\b", name, re.I))):
                        results.append(dict(name=name, street=street, town=town, postcode=line,
                                            address_text=" ".join([street, town, *county, line])))
    return results[:25]


def _extract_same_site_search(decoded: str, checked_url: str):
    host = (urllib.parse.urlsplit(checked_url).hostname or '').lower().removeprefix('www.')
    for form in re.findall(r'<form\b[^>]*>.*?</form\s*>', decoded, re.I | re.S)[:30]:
        opening = form.split('>', 1)[0]
        method = re.search(r'\bmethod\s*=\s*["\']([^"\']+)', opening, re.I)
        if method and method.group(1).lower() != 'get':
            continue
        action = re.search(r'\baction\s*=\s*["\']([^"\']+)', opening, re.I)
        if not action:
            continue
        target = urllib.parse.urlsplit(urllib.parse.urljoin(checked_url, html.unescape(action.group(1))))
        if (target.scheme != 'https' or (target.hostname or '').lower().removeprefix('www.') != host
                or target.username or target.password or target.port not in (None, 443) or target.query):
            continue
        for element in re.findall(r'<input\b[^>]*>', form, re.I):
            typ = re.search(r'\btype\s*=\s*["\']([^"\']+)', element, re.I)
            name = re.search(r'\bname\s*=\s*["\']([^"\']+)', element, re.I)
            if typ and name and typ.group(1).lower() == 'search' and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,30}', name.group(1)):
                return {'url': urllib.parse.urlunsplit((target.scheme, target.netloc, target.path, '', '')), 'parameter': name.group(1)}
    return None


def _extract_place_correction_sections(decoded):
    """Retain explicit address and operator facts from individual place entries."""
    sections = re.finditer(
        r'<button\b[^>]*class=["\'][^"\']*\baccordion-title\b[^"\']*["\'][^>]*>(.*?)</button\s*>\s*'
        r'<div\b[^>]*class=["\'][^"\']*\baccordion-content\b[^"\']*["\'][^>]*>(.{0,6000}?)</div\s*>',
        decoded, re.I | re.S,
    )
    entries = []
    for section in sections:
        name = html.unescape(re.sub(r'<[^>]+>', ' ', section[1])).strip()
        if not re.search(r'\b(?:cemetery|crematorium|burial ground)\b', name, re.I):
            continue
        address = re.search(r'Address:\s*([^<]+)', section[2], re.I)
        operator = re.search(r'(?:owned and maintained|operated|managed) by\s*<a\b[^>]*href=["\']([^"\']+)', section[2], re.I)
        if address and operator:
            entries.append({"name": name[:240], "address": html.unescape(address[1]).strip()[:320],
                            "operator_url": html.unescape(operator[1])[:1000]})
    return entries[:30]


def _extract_structured_place_locations(decoded):
    """Keep coordinates only when supplied on the same named address entity."""
    entries = []
    scripts = re.findall(r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script\s*>', decoded, re.I | re.S)
    for script in scripts[:30]:
        try:
            payload = json.loads(html.unescape(script))
        except ValueError:
            continue
        nodes = payload if isinstance(payload, list) else [payload]
        for node in nodes[:60]:
            if not isinstance(node, dict):
                continue
            graph = node.get('@graph')
            for item in (graph[:100] if isinstance(graph, list) else [node]):
                if not isinstance(item, dict) or not isinstance(item.get('name'), str):
                    continue
                if not re.search(r'\b(?:cemetery|crematorium|burial ground)\b', item['name'], re.I):
                    continue
                address, geo = item.get('address'), item.get('geo')
                if not isinstance(address, dict) or not isinstance(geo, dict):
                    continue
                entries.append({"name": item['name'][:240], "url": item.get('url'),
                    "street": address.get('streetAddress'), "town": address.get('addressLocality'),
                    "postcode": address.get('postalCode'), "latitude": geo.get('latitude'), "longitude": geo.get('longitude')})
    return entries[:30]


def _extract_crematorium_directory_links(decoded):
    """Extract the direct venue links from a council's crematorium section."""
    section = re.search(r'<h[2-4]\b[^>]*>\s*(?:local\s+)?(?:crematoria|crematoriums)\s*</h[2-4]>(.*?)(?=<h[1-4]\b|\Z)', decoded, re.I | re.S)
    if not section:
        return []
    return [{"name": html.unescape(re.sub(r'<[^>]+>', ' ', label)).strip()[:240],
             "operator_url": re.sub(r'^http://', 'https://', html.unescape(url), flags=re.I), "address": ""}
            for url, label in re.findall(r'<a\b[^>]*href=["\'](https?://[^"\']+)["\'][^>]*>(.*?)</a\s*>', section[1][:6000], re.I | re.S)[:20]]


def _extract_crematorium_contact_addresses(decoded):
    """Read a venue address from its own labelled contact block."""
    results = []
    for block in re.findall(r'<p\b[^>]*>\s*(?:Find Us|Address)\s*</p>\s*<p\b[^>]*>(.{1,1000}?)</p>', decoded, re.I | re.S)[:10]:
        lines = [html.unescape(re.sub(r'<[^>]+>', '', line)).strip() for line in re.split(r'<br\s*/?>', block, flags=re.I)]
        if (len(lines) >= 4 and re.search(r'\bcrematorium\b', lines[0], re.I)
                and re.fullmatch(r'[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}', lines[-1], re.I)):
            results.append(dict(name=lines[0], street=lines[1], town=lines[2], postcode=lines[-1]))
    return results


def verify_candidate(url: str, *, read_cemetery_document=False, read_council_text=False):
    max_redirects = int(getattr(settings, "website_max_redirects", DEFAULT_MAX_REDIRECTS))
    max_redirects = max(0, min(max_redirects, 5))
    current_url = url
    host_key = council_website_host_key if read_council_text else _provider_host_key
    visited = {urllib.parse.urldefrag(current_url)[0]}
    redirects_followed = 0

    while True:
        parsed, _ = _validate_public_https(current_url)
        origin = f"https://{parsed.netloc}"
        robots_status, _, robots_body, robots_url, _, robots_issue = _get_with_safe_redirects(
            origin + "/robots.txt", 65536, max_redirects, host_key=host_key,
        )
        if robots_issue:
            raise ValueError(f"robots.txt redirect could not be safely checked ({robots_issue}); page was not fetched.")
        # A confirmed missing robots.txt has no rules. Other failures, including
        # access-denied and server errors, do not establish permission to crawl.
        if robots_status >= 400 and robots_status not in (404, 410):
            raise ValueError(f"robots.txt could not be checked (HTTP {robots_status}); page was not fetched.")
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse([] if robots_status in (404, 410) else robots_body.decode("utf-8", errors="replace").splitlines())
        if not parser.can_fetch(USER_AGENT, current_url):
            return {"status": "robots_disallowed", "final_url": current_url, "http_status": None,
                    "content_type": None, "page_title": None, "robots_allowed": False,
                    "content_sha256": None, "redirect_count": redirects_followed,
                    "detail": "robots.txt disallows this page; no page content fetched."}

        code, headers, body, redirect = _get(current_url, MAX_BYTES)
        if redirect:
            destination = urllib.parse.urljoin(current_url, redirect)
            if redirects_followed >= max_redirects:
                return {"status": "redirect_limit_exceeded", "final_url": current_url,
                        "http_status": code, "content_type": headers.get("Content-Type"),
                        "page_title": None, "robots_allowed": True, "content_sha256": None,
                        "redirect_count": redirects_followed,
                        "detail": f"Redirect limit ({max_redirects}) reached; destination was not fetched."}
            try:
                destination_parsed, destination_host = _validate_public_https(destination)
                current_host = urllib.parse.urlsplit(current_url).hostname or ""
            except (TypeError, ValueError) as exc:
                return {"status": "redirect_requires_review", "final_url": current_url,
                        "http_status": code, "content_type": headers.get("Content-Type"),
                        "page_title": None, "robots_allowed": True, "content_sha256": None,
                        "redirect_count": redirects_followed,
                        "detail": f"Unsafe redirect destination was not fetched: {str(exc)[:240]}"}
            if host_key(current_host) != host_key(destination_host):
                return {"status": "redirect_requires_review", "final_url": current_url,
                        "http_status": code, "content_type": headers.get("Content-Type"),
                        "page_title": None, "robots_allowed": True, "content_sha256": None,
                        "permanent_redirect_url": destination if code in (301, 308) else None,
                        "redirect_count": redirects_followed,
                        "detail": "Cross-domain redirect was not followed; manual review is required."}
            normalized_destination = urllib.parse.urldefrag(destination)[0]
            if normalized_destination in visited:
                return {"status": "redirect_requires_review", "final_url": current_url,
                        "http_status": code, "content_type": headers.get("Content-Type"),
                        "page_title": None, "robots_allowed": True, "content_sha256": None,
                        "redirect_count": redirects_followed,
                        "detail": "Redirect loop detected; manual review is required."}
            visited.add(normalized_destination)
            current_url = urllib.parse.urlunsplit((
                destination_parsed.scheme, destination_parsed.netloc,
                destination_parsed.path or "/", destination_parsed.query, "",
            ))
            redirects_followed += 1
            continue
        if 300 <= code < 400:
            return {"status": "redirect_requires_review", "final_url": current_url,
                    "http_status": code, "content_type": headers.get("Content-Type"),
                    "page_title": None, "robots_allowed": True, "content_sha256": None,
                    "redirect_count": redirects_followed,
                    "detail": "Redirect response had no usable Location header; manual review is required."}
        break

    content_type = headers.get("Content-Type", "")[:160]
    if code < 200 or code >= 300:
        return {"status": "http_error", "final_url": current_url, "http_status": code,
                "content_type": content_type, "page_title": None, "robots_allowed": True,
                "content_sha256": None, "redirect_count": redirects_followed,
                "detail": f"Website returned HTTP {code}."}
    if "text/html" not in content_type.lower():
        result = {"status": "not_html", "final_url": current_url, "http_status": code,
                "content_type": content_type, "page_title": None, "robots_allowed": True,
                "content_sha256": hashlib.sha256(body).hexdigest(),
                "redirect_count": redirects_followed,
                "detail": "Reachable response is not HTML; response body discarded."}
        if read_cemetery_document and "application/pdf" in content_type.lower():
            from app.council_cemetery_evidence import cemetery_document_entries
            result["cemetery_document_entries"] = cemetery_document_entries(body)
        return result
    decoded = body.decode("utf-8", errors="replace")
    match = re.search(r"<title\b[^>]*>(.*?)</title\s*>", decoded, re.I | re.S)
    title = html.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).strip() if match else None
    title = re.sub(r"\s+", " ", title or "")[:500] or None
    extracted = _extract_funeral_provider_data(decoded)
    related_extracted = _extract_related_business_data(decoded, current_url)
    place_extracted = _extract_place_page_evidence(decoded)
    final = urllib.parse.urlsplit(current_url)
    fbca = (final.hostname == "www.fbca.org.uk"
            and re.fullmatch(r"/crematoria/(?:page/\d+/)?", final.path))
    from app.council_cemetery_evidence import active_cemetery_entries
    result = {"status": "reachable", "final_url": current_url, "http_status": code,
            "content_type": content_type, "page_title": title, "robots_allowed": True,
            "content_sha256": hashlib.sha256(body).hexdigest(), "extracted_data": extracted,
            "robots_http_status": robots_status, "robots_rules": "not_found" if robots_status in (404, 410) else "checked",
            "related_business_evidence": related_extracted,
            "place_identity_evidence": place_extracted,
            "fbca_crematoria": _extract_fbca_crematoria(decoded) if fbca else [],
            "council_operated_cemetery_entries": active_cemetery_entries(decoded, _extract_place_page_evidence),
            "place_correction_sections": _extract_place_correction_sections(decoded),
            "crematorium_directory_links": _extract_crematorium_directory_links(decoded),
            "crematorium_contact_addresses": _extract_crematorium_contact_addresses(decoded),
            "structured_place_locations": _extract_structured_place_locations(decoded),
            "place_links": _extract_place_links(decoded, current_url),
            "contact_links": _extract_contact_links(decoded, current_url),
            "named_postal_blocks": _extract_named_postal_blocks(decoded),
            "postal_text_windows": _postal_text_windows(decoded),
            "site_search": _extract_same_site_search(decoded, current_url),
            "redirect_count": redirects_followed,
            "detail": ("Technical reachability and structured business identity signals were checked. "
                       "Only extracted identity fields and a content digest are retained; the page body is discarded." if extracted else
                       "Technical reachability confirmed, but no qualifying structured funeral-provider identity was extracted. "
                       "The page body is discarded and reachability alone is not identity verification.")}
    if read_council_text and final.hostname and final.hostname.endswith(".gov.uk"):
        clean = re.sub(r'<(script|style|noscript)\b[^>]*>.*?</\1\s*>', ' ', decoded, flags=re.I | re.S)
        result["council_text"] = html.unescape(re.sub(r"<[^>]+>", " ", clean))
        main = re.search(r"<main\b[^>]*>(.*?)</main\s*>", clean, re.S | re.I)
        main = main[1] if main else clean
        main = re.sub(r'<(nav|footer|aside)\b[^>]*>.*?</\1\s*>', ' ', main, flags=re.I | re.S)
        result["council_main_text"] = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", main))).strip()
        heading = re.search(r"<h1\b[^>]*>(.*?)</h1\s*>", main, re.S | re.I)
        if heading:
            result["council_main_heading"] = html.unescape(re.sub(r"<[^>]+>", " ", heading[1])).strip()
        result["council_map_links"] = _extract_council_map_links(main)
        map_hrefs = re.findall(r"""(?:href|src)=["']([^"']+)["']""", main, re.I)
        result["council_map_references"] = any(
            re.search(r"maps?\.app\.goo\.gl|goo\.gl/maps|what3words\.com|maps?[^/]*\.pdf|arcgis\.com", link, re.I)
            for link in map_hrefs
        )
        result["council_gis_links"] = list(dict.fromkeys(
            urllib.parse.urljoin(current_url, html.unescape(link)) for link in map_hrefs
            if re.search(r"geojson|(?:FeatureServer|MapServer)(?:/|\?|$)|/datasets/[a-f0-9]{32}_\d", link, re.I)
        ))[:30]
        entries = _extract_place_page_evidence(main, council=True)
        # A dedicated venue often puts its address below an unlabelled-as-venue
        # "Location" or "Contact" subheading.
        heading_text = result.get("council_main_heading", "")
        if (result["council_map_links"] and re.search(r'\b(?:cemetery|crematorium|burial ground)\b', heading_text, re.I)
                and all(entry["name"].casefold() == heading_text.casefold() for entry in entries)):
            if address := _council_address_line(main):
                codes = {re.sub(r'\s+', '', code.upper()) for code in re.findall(
                    r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', address, re.I)}
                entries.append({"name": heading_text, "address_text": address,
                                "postcode": next(iter(codes)) if len(codes) == 1 else "",
                                "source_type": "operator_page_section"})
        if re.search(r"\b(?:cemetery|crematorium|burial ground)\b", heading_text, re.I):
            labelled = re.findall(
                r"<h[2-4]\b[^>]*>\s*Address\s*</h[2-4]\s*>(.*?)(?=<h[1-4]\b|$)", main, re.I | re.S,
            )
            if len(labelled) == 1:
                address = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", labelled[0]))).strip()
                if 5 <= len(address) <= 180 and "," in address:
                    codes = re.findall(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", address, re.I)
                    entries.append({"name": heading_text, "address_text": address,
                                    "postcode": codes[0] if len(codes) == 1 else "",
                                    "source_type": "council_labelled_venue_address"})
        result["council_venue_entries"] = entries
    return result
