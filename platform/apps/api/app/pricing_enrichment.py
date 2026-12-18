"""Deterministic price extraction for verified Overture provider candidates.

Queueing, extraction and review are separate states. Rule extraction captures
explicit GBP amounts from verified provider sources. A narrow class of explicit
standard price-list rows is automatically checked; it is never described as
human verified. This pipeline does not estimate prices or publish providers.
"""
from __future__ import annotations

import hashlib
import html
import math
import re
import time
from difflib import SequenceMatcher
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from io import BytesIO
from urllib.robotparser import RobotFileParser

from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.config import settings
from app.overture_corrections import effective_overture_record
from app.database import SessionLocal
from app.models import (
    AuditEvent,
    Branch,
    OvertureCandidate,
    OvertureImportRun,
    PricingEvidence,
    Provider,
    SourcePermission,
)
from app.candidate_quality import OVERTURE_IMPORT_SERVICE_TYPES
from app.website_checks import (
    DEFAULT_MAX_REDIRECTS,
    USER_AGENT,
    _get,
    _get_with_safe_redirects,
    _provider_host_key,
    _validate_public_https,
    verify_candidate,
)
from app.candidate_quality import normalise_identity_name, normalise_postcode


PRICING_ENRICHMENT_KEY = "pricing_enrichment"
PRICING_ENRICHMENT_VERSION = "pricing-enrichment-v4"
PRICE_PARSER_VERSION = "deterministic-price-parser-v6"
SAFE_PDF_PARSER_VERSIONS = {"deterministic-price-parser-v5", PRICE_PARSER_VERSION}
# Keep each response bounded while allowing ordinary media-rich funeral sites
# (many return >1 MB of HTML). PDF parsing remains bounded by both this cap and
# MAX_PDF_PAGES/MAX_TEXT_PER_PAGE below.
MAX_PAGE_BYTES = 4_000_000
MAX_PDF_PAGES = 50
MAX_TEXT_PER_PAGE = 8_000
MAX_TOTAL_TEXT = 24_000
MAX_PAGES_HARD_LIMIT = 10
PRICE_PAGE_HINT = re.compile(
    r"(price|pricing|cost|standardis[se]d[-_ ]price|funeral[-_ ]prices|price[-_ ]list)",
    re.I,
)
STANDARD_PRICE_LINK = re.compile(r"standardi[sz]ed[-_ /]+price[-_ /]+list", re.I)
PRICE_NAVIGATION_HINT = re.compile(
    r"\b(?:arranging(?: a)? funeral|planning(?: a)? funeral|funeral services|funeral options|"
    r"funeral information|downloads|useful documents)\b", re.I,
)
MAX_PRICE_LINK_DEPTH = 2
ACCESS_CHALLENGE_HINT = re.compile(
    r"(pardon our interruption|verify you are human|checking your browser|"
    r"captcha|unusual traffic|access denied|automated requests)",
    re.I,
)
GBP_AMOUNT = re.compile(
    r"(?:£\s*|\bGBP\s*)(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)",
    re.I,
)

# These states must not be reset by repeated approval events and backfills.
NON_REQUEUEABLE_STATES = {
    "queued",
    "in_progress",
    "completed",
    "no_prices_found",
    "blocked",
    "review_required",
}


class PricePageBlocked(RuntimeError):
    """A website did not pass the conservative price-page access checks."""


class _VisiblePageParser(HTMLParser):
    _BLOCK_TAGS = {
        "address", "article", "blockquote", "br", "dd", "div", "dl", "dt", "h1", "h2",
        "h3", "h4", "h5", "h6", "header", "li", "main", "p", "section", "ul", "ol",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.lines: list[str] = []
        self.list_items: list[str] = []
        self._list_item = False
        self._line_parts: list[str] = []
        self._table_row = False
        self._table_cells: list[str] = []
        self._cell_parts: list[str] | None = None
        self.links: list[dict[str, str]] = []
        self.title_parts: list[str] = []
        self._in_title = False
        self._current_link: int | None = None
        self._skip_depth = 0
        self._skip_tags = {"script", "style", "noscript", "svg", "iframe", "template"}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        values = dict(attrs)
        if tag in self._skip_tags:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag == "a" and values.get("href"):
            self.links.append({"href": str(values["href"]), "text": ""})
            self._current_link = len(self.links) - 1
        if tag == "tr":
            self._flush_line()
            self._table_row = True
            self._table_cells = []
        elif tag in {"td", "th"} and self._table_row:
            self._cell_parts = []
        elif tag in self._BLOCK_TAGS and not self._table_row:
            self._flush_line()
            if tag == "li":
                self._list_item = True

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        if tag == "a":
            self._current_link = None
        if tag in {"td", "th"} and self._table_row:
            cell = _normalise_space(" ".join(self._cell_parts or []))
            if cell:
                self._table_cells.append(cell)
            self._cell_parts = None
        elif tag == "tr" and self._table_row:
            if self._cell_parts:
                cell = _normalise_space(" ".join(self._cell_parts))
                if cell:
                    self._table_cells.append(cell)
            row = _normalise_space(" | ".join(self._table_cells))
            if row:
                self.lines.append(row)
                self.text_parts.append(row)
            self._table_row = False
            self._cell_parts = None
            self._table_cells = []
        elif tag in self._BLOCK_TAGS and not self._table_row:
            self._flush_line()
            if tag == "li":
                self._list_item = False
        if tag in self._skip_tags and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        value = re.sub(r"\s+", " ", data or "").strip()
        if not value:
            return
        if self._in_title:
            self.title_parts.append(value)
        if self._current_link is not None:
            link = self.links[self._current_link]
            link["text"] = _normalise_space(link["text"] + " " + value)
        if not self._skip_depth:
            self.text_parts.append(value)
            if self._table_row:
                if self._cell_parts is not None:
                    self._cell_parts.append(value)
            else:
                self._line_parts.append(value)

    def close(self):
        super().close()
        if self._table_row:
            row = _normalise_space(" | ".join(self._table_cells + [" ".join(self._cell_parts or [])]))
            if row:
                self.lines.append(row)
                self.text_parts.append(row)
            self._table_row = False
        self._flush_line()

    def _flush_line(self):
        line = _normalise_space(" ".join(self._line_parts))
        if line:
            self.lines.append(line)
            if self._list_item:
                self.list_items.append(self.lines[-1])
        self._line_parts = []

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _normalise_space(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _candidate_matches_verified_site(candidate: OvertureCandidate, extracted: dict | None) -> bool:
    if not extracted:
        return False
    raw = effective_overture_record(candidate)
    source_name = normalise_identity_name(raw.get("name") or candidate.candidate_name)
    page_name = normalise_identity_name(extracted.get("name"))
    if not source_name or not page_name:
        return False
    name_match = source_name == page_name or (
        min(len(source_name), len(page_name)) >= 6
        and (
            source_name in page_name
            or page_name in source_name
            or SequenceMatcher(None, source_name, page_name).ratio() >= 0.88
        )
    )
    if not name_match:
        source_tokens = set(source_name.split())
        page_tokens = set(page_name.split())
        if source_tokens and page_tokens:
            name_match = len(source_tokens & page_tokens) / min(len(source_tokens), len(page_tokens)) >= 0.8
    postcode_match = normalise_postcode(raw.get("postcode") or candidate.postcode) == normalise_postcode(
        extracted.get("postcode")
    )
    return bool(name_match and postcode_match)


def _verified_site_has_explicit_branch_conflict(
    candidate: OvertureCandidate, extracted: dict | None,
) -> bool:
    """Only block price retrieval for positive contradictions at this branch.

    Overture-supplied URLs are permitted for enrichment by default. Missing
    page identity fields are therefore unknown, not a reason to block. A
    closed-branch signal, a different postcode, or a different operator is
    material only when the page identifies the same street and locality.
    """
    if not isinstance(extracted, dict) or extracted.get("has_complete_branch_address") is not True:
        return False
    raw = effective_overture_record(candidate)
    source_street = normalise_identity_name(raw.get("address_line_1") or raw.get("address"))
    page_street = normalise_identity_name(extracted.get("street"))
    source_town = normalise_identity_name(raw.get("town_city") or raw.get("town") or raw.get("locality"))
    page_town = normalise_identity_name(extracted.get("town"))
    same_location = bool(source_street and page_street and source_street == page_street
        and source_town and page_town and source_town == page_town)
    if not same_location:
        return False

    branch_status = str(extracted.get("branch_status") or extracted.get("business_status") or "").strip().lower()
    if branch_status in {"closed", "permanently_closed", "permanently closed", "temporarily_closed", "temporarily closed"}:
        return True

    source_postcode = normalise_postcode(raw.get("postcode") or candidate.postcode)
    page_postcode = normalise_postcode(extracted.get("postcode"))
    if source_postcode and page_postcode and source_postcode != page_postcode:
        return True

    source_name = normalise_identity_name(raw.get("name") or candidate.candidate_name)
    page_name = normalise_identity_name(extracted.get("name"))
    if source_name and page_name:
        name_match = source_name == page_name or (
            min(len(source_name), len(page_name)) >= 6
            and (source_name in page_name or page_name in source_name
                 or SequenceMatcher(None, source_name, page_name).ratio() >= 0.88)
        )
        if not name_match:
            source_tokens = set(source_name.split())
            page_tokens = set(page_name.split())
            name_match = bool(source_tokens and page_tokens
                and len(source_tokens & page_tokens) / min(len(source_tokens), len(page_tokens)) >= 0.8)
        if not name_match:
            return True
    return False


def queue_overture_candidate_for_pricing(
    db: Session,
    candidate: OvertureCandidate,
    *,
    trigger: str,
    requested_by: str,
    run_id: int | None = None,
    force_retry: bool = False,
) -> bool:
    """Queue a linked Overture candidate with a verified first-party site for enrichment.

    This is independent of provider publication status; exceptions still require
    identity review before a provider can be linked to the candidate.
    """
    # The current parser is specific to funeral-price evidence. New general
    # service categories still receive website assessment but must not be
    # assigned funeral package prices until a category-specific parser exists.
    from app.service_categories import OVERTURE_RELATED_TAXONOMIES
    provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
    if provider and provider.provider_type in set(OVERTURE_RELATED_TAXONOMIES.values()):
        return False
    evidence = dict(candidate.first_party_evidence or {})
    if not (
        evidence.get("website_url")
        and evidence.get("verification_status") == "reachable"
        and evidence.get("robots_allowed") is True
    ):
        return False
    current = evidence.get(PRICING_ENRICHMENT_KEY)
    current = dict(current) if isinstance(current, dict) else {}
    reprocessable_terminal_states = {"completed", "no_prices_found", "blocked", "failed", "review_required"}
    if current.get("status") in NON_REQUEUEABLE_STATES and not (
            force_retry and current.get("status") in reprocessable_terminal_states):
        return False

    now = _now()
    current.update({
        "status": "queued",
        "version": PRICING_ENRICHMENT_VERSION,
        "trigger": trigger,
        "requested_by": requested_by or "system",
        "requested_at": now.isoformat(),
        "attempt_count": max(0, int(current.get("attempt_count") or 0)),
        "last_error": None,
    })
    if run_id is not None:
        current["overture_run_id"] = int(run_id)
        current.pop("run_terminal_status", None)
    evidence[PRICING_ENRICHMENT_KEY] = current
    candidate.first_party_evidence = evidence

    db.add(AuditEvent(
        entity_type="overture_candidate",
        entity_id=candidate.id,
        action="pricing_enrichment_queued",
        detail={
            "gers_id": candidate.gers_id,
            "provider_id": candidate.provider_id,
            "branch_id": candidate.branch_id,
            "status": "queued",
            "trigger": trigger,
            "queue_version": PRICING_ENRICHMENT_VERSION,
        },
        actor=requested_by or "system",
    ))
    return True


def queue_approved_overture_candidates_for_pricing(
    db: Session,
    *,
    requested_by: str,
) -> dict:
    """Backfill verified Overture websites linked to any funeral-director provider.

    Enrichment eligibility does not require provider publication. Only candidates
    with a reachable, robots-permitted first-party URL are queued.
    """
    candidates = (
        db.query(OvertureCandidate)
        .join(Provider, Provider.id == OvertureCandidate.provider_id)
        .filter(
            Provider.provider_type.in_(set(OVERTURE_IMPORT_SERVICE_TYPES.values())),
            OvertureCandidate.provider_id.is_not(None),
        )
        .order_by(OvertureCandidate.id.asc())
        .all()
    )

    queued = 0
    already_marked = 0
    queued_ids = []
    for candidate in candidates:
        if queue_overture_candidate_for_pricing(
            db,
            candidate,
            trigger="approved_candidate_backfill",
            requested_by=requested_by,
        ):
            queued += 1
            queued_ids.append(candidate.id)
        else:
            already_marked += 1

    return {
        "matched_candidates": len(candidates),
        "queued": queued,
        "already_marked": already_marked,
        "queued_candidate_ids": queued_ids,
    }


def dispatch_queued_price_enrichment(candidate_ids: list[int], *, max_tasks: int = 20) -> int:
    """Dispatch a bounded batch only after the caller has committed queue markers."""
    if not settings.price_enrichment_enabled:
        return 0
    limit = min(max(int(max_tasks), 0), 100)
    dispatched = 0
    for candidate_id in sorted({int(value) for value in candidate_ids if value})[:limit]:
        enrich_overture_candidate_prices.delay(candidate_id)
        dispatched += 1
    return dispatched


def _read_robots(origin: str) -> RobotFileParser:
    status, _, body, _, _, redirect_issue = _get_with_safe_redirects(
        origin + "/robots.txt", 65_536,
        max(0, min(int(getattr(settings, "website_max_redirects", DEFAULT_MAX_REDIRECTS)), 5)),
    )
    if redirect_issue:
        raise PricePageBlocked(f"robots.txt redirect could not be safely checked ({redirect_issue}).")
    if status >= 400 and status not in (404, 410):
        raise PricePageBlocked(f"robots.txt could not be checked (HTTP {status}).")
    parser = RobotFileParser()
    parser.set_url(origin + "/robots.txt")
    parser.parse([] if status in (404, 410) else body.decode("utf-8", errors="replace").splitlines())
    return parser


def _fetch_price_pages(
    website_url: str,
    max_pages: int = 6,
    *,
    diagnostics: dict | None = None,
) -> list[dict]:
    """Fetch bounded first-party price pages and explicitly linked price-list PDFs."""
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics.update({"pages_attempted": 0, "pages_fetched": 0, "pages_skipped": {},
                        "access_challenge_pages": 0, "redirects_followed": 0,
                        "linked_external_pdfs": 0})
    parsed, host = _validate_public_https(website_url)
    if parsed.port not in (None, 443):
        raise PricePageBlocked("Only standard HTTPS provider website pages are eligible.")
    origin = f"https://{host}"
    try:
        robots = _read_robots(origin)
    except PricePageBlocked as exc:
        diagnostics["pages_skipped"]["robots_check_failed"] = 1
        diagnostics["robots_check_error"] = str(exc)[:240]
        return []

    limit = min(max(int(max_pages), 1), MAX_PAGES_HARD_LIMIT)
    start_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
    candidates = {start_url: (0, 0, False)}
    pages: list[dict] = []
    seen: set[str] = set()
    total_chars = 0
    robots_by_origin = {origin: robots}
    source_host_key = _provider_host_key(host)

    while candidates and diagnostics["pages_attempted"] < limit and total_chars < MAX_TOTAL_TEXT:
        url = min(candidates, key=lambda candidate: candidates[candidate][:2])
        _, depth, linked_document = candidates.pop(url)
        if url in seen:
            continue
        seen.add(url)
        page_parsed, page_host = _validate_public_https(url)
        if page_parsed.port not in (None, 443):
            continue
        page_host_key = _provider_host_key(page_host)
        if page_host_key != source_host_key and not linked_document:
            diagnostics["pages_skipped"]["cross_domain_page"] = diagnostics["pages_skipped"].get("cross_domain_page", 0) + 1
            continue
        diagnostics["pages_attempted"] += 1
        fetch_result = _fetch_price_document(
            url, allowed_host_key=page_host_key, robots_by_origin=robots_by_origin,
            max_redirects=int(getattr(settings, "website_max_redirects", DEFAULT_MAX_REDIRECTS)),
        )
        status, headers, body, final_url, fetch_error, redirects_followed = fetch_result
        diagnostics["redirects_followed"] += redirects_followed
        if fetch_error:
            diagnostics["pages_skipped"][fetch_error] = diagnostics["pages_skipped"].get(fetch_error, 0) + 1
            continue
        if status < 200 or status >= 300:
            reason = f"http_{status}"
            diagnostics["pages_skipped"][reason] = diagnostics["pages_skipped"].get(reason, 0) + 1
            continue
        diagnostics["pages_fetched"] += 1
        content_type = str(headers.get("Content-Type", "")).lower()
        is_pdf = "application/pdf" in content_type or urllib.parse.urlsplit(final_url).path.lower().endswith(".pdf")
        if linked_document and not is_pdf:
            diagnostics["pages_skipped"]["linked_document_not_pdf"] = diagnostics["pages_skipped"].get("linked_document_not_pdf", 0) + 1
            continue
        if linked_document:
            diagnostics["linked_external_pdfs"] += 1
        page_texts = []
        page_links = []
        if is_pdf:
            if not body.startswith(b"%PDF-"):
                diagnostics["pages_skipped"]["invalid_pdf"] = diagnostics["pages_skipped"].get("invalid_pdf", 0) + 1
                continue
            try:
                pdf = PdfReader(BytesIO(body), strict=True)
                if pdf.is_encrypted:
                    diagnostics["pages_skipped"]["encrypted_pdf"] = diagnostics["pages_skipped"].get("encrypted_pdf", 0) + 1
                    continue
                if not pdf.pages:
                    diagnostics["pages_skipped"]["empty_pdf"] = diagnostics["pages_skipped"].get("empty_pdf", 0) + 1
                    continue
                if len(pdf.pages) > MAX_PDF_PAGES:
                    diagnostics["pages_skipped"]["pdf_page_limit_reached"] = diagnostics["pages_skipped"].get("pdf_page_limit_reached", 0) + 1
                for page_number, pdf_page in enumerate(pdf.pages[:MAX_PDF_PAGES], start=1):
                    extracted = pdf_page.extract_text() or ""
                    if not extracted.strip():
                        diagnostics["pages_skipped"]["pdf_text_unavailable"] = diagnostics["pages_skipped"].get("pdf_text_unavailable", 0) + 1
                        continue
                    positioned_fragments = []
                    def _capture_positioned_text(text, cm, tm, font_dict, font_size):
                        value = _normalise_space(text)
                        if not value or len(tm) < 6:
                            return
                        try:
                            x, y = float(tm[4]), float(tm[5])
                        except (TypeError, ValueError):
                            return
                        if math.isfinite(x) and math.isfinite(y):
                            positioned_fragments.append({"x": x, "y": y, "text": value})
                    try:
                        pdf_page.extract_text(visitor_text=_capture_positioned_text)
                    except (TypeError, ValueError):
                        positioned_fragments = []
                    lines = _bounded_price_lines(extracted.splitlines())
                    if lines:
                        page_texts.append((page_number, lines, positioned_fragments))
            except Exception:
                diagnostics["pages_skipped"]["pdf_parse_error"] = diagnostics["pages_skipped"].get("pdf_parse_error", 0) + 1
                continue
            title = "PDF price list"
        elif "text/html" in content_type:
            decoded = body.decode(headers.get_content_charset() or "utf-8", errors="replace")
            parser = _VisiblePageParser()
            parser.feed(decoded)
            parser.close()
            page_links = parser.links
            positioned_fragments = []
            lines = _bounded_price_lines(parser.lines or parser.text_parts)
            if lines:
                page_texts.append((None, lines, positioned_fragments))
            title = _normalise_space(" ".join(parser.title_parts))[:300]
            visible_text = _normalise_space(" ".join(parser.text_parts))
            if ACCESS_CHALLENGE_HINT.search(title + " " + visible_text[:2_000]):
                diagnostics["access_challenge_pages"] += 1
                diagnostics["pages_skipped"]["access_challenge"] = diagnostics["pages_skipped"].get("access_challenge", 0) + 1
                continue
        else:
            diagnostics["pages_skipped"]["unsupported_content_type"] = diagnostics["pages_skipped"].get("unsupported_content_type", 0) + 1
            continue

        source_sha256 = hashlib.sha256(body).hexdigest()
        standard_price_list_document = bool(is_pdf and any(
            number == 1 and any(re.fullmatch(r"standardi[sz]ed\s+price\s+list", line, re.I) for line in lines[:12])
            for number, lines, _ in page_texts
        ))
        for page_number, lines, positioned_fragments in page_texts:
            text = _normalise_space(" ".join(lines))
            if not _explicit_gbp_amounts(text):
                diagnostics["pages_skipped"]["page_without_explicit_prices"] = diagnostics["pages_skipped"].get("page_without_explicit_prices", 0) + 1
                continue
            pages.append({
                    "html_list_items": parser.list_items if not is_pdf else [],
                    "url": final_url,
                    "title": title,
                    "text": text,
                    "lines": lines,
                    "sha256": source_sha256,
                    "source_format": "pdf" if is_pdf else "html",
                    "standard_price_list_document": standard_price_list_document,
                    "source_page_number": page_number,
                    "positioned_fragments": positioned_fragments,
            })
            total_chars += len(text)
            if len(pages) >= limit or total_chars >= MAX_TOTAL_TEXT:
                break

        # Keep the same fetch budget, but give an explicitly linked standard
        # price list priority over brochures and one intermediate navigation page.
        if depth < MAX_PRICE_LINK_DEPTH:
            for link in page_links:
                href = link["href"]
                try:
                    linked = urllib.parse.urlsplit(urllib.parse.urljoin(final_url, href))
                    if (linked.scheme != "https" or not linked.hostname or linked.username or linked.password
                            or linked.port not in (None, 443)):
                        continue
                except ValueError:
                    continue
                label = f"{urllib.parse.unquote(linked.path)} {link['text']}"
                same_host = _provider_host_key(linked.hostname) == source_host_key
                is_pdf_link = linked.path.lower().endswith(".pdf")
                is_price_link = bool(PRICE_PAGE_HINT.search(label))
                navigation = depth == 0 and same_host and bool(PRICE_NAVIGATION_HINT.search(label.replace("-", " ")))
                if not (is_price_link or is_pdf_link or navigation):
                    continue
                if not same_host and not (is_price_link or is_pdf_link):
                    continue
                priority = 0 if STANDARD_PRICE_LINK.search(label) else 1 if is_price_link else 2 if navigation else 3
                clean_path = urllib.parse.quote(linked.path, safe="/%:@!$&'()*+,;=-._~%")
                clean_query = urllib.parse.quote(linked.query, safe="/?@!$&'()*+,;=:%-._~")
                clean = urllib.parse.urlunsplit((linked.scheme, linked.netloc, clean_path, clean_query, ""))
                entry = (priority, depth + 1, not same_host)
                if clean not in seen and (clean not in candidates or entry[:2] < candidates[clean][:2]):
                    candidates[clean] = entry
        if candidates and diagnostics["pages_attempted"] < limit:
            time.sleep(0.2)

    if candidates and diagnostics["pages_attempted"] >= limit:
        diagnostics["pages_skipped"]["page_limit_reached"] = len(candidates)
    if candidates and total_chars >= MAX_TOTAL_TEXT:
        diagnostics["pages_skipped"]["total_text_limit_reached"] = len(candidates)
    return pages


def _fetch_price_document(
    url: str,
    *,
    allowed_host_key: str,
    robots_by_origin: dict,
    max_redirects: int,
) -> tuple[int, object, bytes, str, str | None, int]:
    """Fetch a page following only bounded HTTPS redirects within its host.

    A linked external price PDF is allowed because the first-party page linked it;
    its redirect chain is still confined to that PDF host and every hop is checked
    for public HTTPS and robots permission.
    """
    current_url = url
    visited = {urllib.parse.urldefrag(current_url)[0]}
    redirects_followed = 0
    redirect_limit = max(0, min(int(max_redirects), 5))
    while True:
        parsed, host = _validate_public_https(current_url)
        if parsed.port not in (None, 443) or _provider_host_key(host) != allowed_host_key:
            return 0, {}, b"", current_url, "unsafe_redirect_destination", redirects_followed
        origin = f"https://{host}"
        robots = robots_by_origin.get(origin)
        if robots is None:
            try:
                robots = _read_robots(origin)
            except PricePageBlocked:
                return 0, {}, b"", current_url, "robots_check_failed", redirects_followed
            robots_by_origin[origin] = robots
        if not robots.can_fetch(USER_AGENT, current_url):
            return 0, {}, b"", current_url, "robots_disallowed", redirects_followed
        try:
            status, headers, body, redirect = _get(current_url, MAX_PAGE_BYTES)
        except ValueError as exc:
            if "Response exceeded the configured safety size limit" in str(exc):
                return 0, {}, b"", current_url, "response_size_limit", redirects_followed
            raise
        if not redirect:
            if 300 <= status < 400:
                return status, headers, body, current_url, "redirect_missing_location", redirects_followed
            return status, headers, body, current_url, None, redirects_followed
        if redirects_followed >= redirect_limit:
            return status, headers, b"", current_url, "redirect_limit_exceeded", redirects_followed
        destination = urllib.parse.urljoin(current_url, redirect)
        try:
            destination_parsed, destination_host = _validate_public_https(destination)
        except (TypeError, ValueError):
            return status, headers, b"", current_url, "unsafe_redirect_destination", redirects_followed
        if _provider_host_key(destination_host) != allowed_host_key:
            return status, headers, b"", current_url, "cross_domain_redirect", redirects_followed
        clean_destination = urllib.parse.urlunsplit((
            destination_parsed.scheme, destination_parsed.netloc,
            destination_parsed.path or "/", destination_parsed.query, "",
        ))
        normalized_destination = urllib.parse.urldefrag(clean_destination)[0]
        if normalized_destination in visited:
            return status, headers, b"", current_url, "redirect_loop", redirects_followed
        visited.add(normalized_destination)
        current_url = clean_destination
        redirects_followed += 1


def _bounded_price_lines(lines: list[str]) -> list[str]:
    """Keep source row boundaries while respecting the per-page text limit."""
    bounded = []
    remaining = MAX_TEXT_PER_PAGE
    for raw in lines:
        line = _normalise_space(raw)
        if not line or remaining <= 0:
            continue
        line = line[:remaining]
        bounded.append(line)
        remaining -= len(line) + 1
    return bounded


def _option_heading(line: str) -> str | None:
    """Return a short, explicit funeral-option heading from visible source text."""
    cleaned = _normalise_space(line)
    if len(cleaned) > 140:
        return None
    if re.search(r"\b(?:fees you must pay|additional funeral director products|crematoria fees|cemeteries fees)\b", cleaned, re.I):
        return None
    if re.search(r"\b(?:package|option)\b", cleaned, re.I):
        label = re.split(r"[|:;(£]", cleaned, maxsplit=1)[0].strip(" -–—")
        return label[:120] if len(label) >= 4 else None
    known = re.match(
        r"((?:(?:attended|unattended|traditional|classic|bespoke|premium|simple|intimate|direct)\s+)"
        r"(?:funeral|cremation|burial)(?:\s+(?:service|funeral))?)\b",
        cleaned,
        re.I,
    )
    if known:
        return known.group(1)[:120]
    meet = re.match(r"(meet at (?:the )?crematorium)\b", cleaned, re.I)
    return meet.group(1)[:120] if meet else None


def _standard_price_list_section(line: str) -> str | None:
    """Identify the fixed CMA Standardised Price List sections."""
    cleaned = _normalise_space(line).casefold()
    if re.match(r"^attended\s+funeral\b", cleaned):
        return "attended_funeral"
    if re.match(r"^unattended\s+funeral\b", cleaned):
        return "unattended_funeral"
    if re.match(r"^fees\s+you\s+must\s+pay\b", cleaned):
        return "fees_you_must_pay"
    if re.match(r"^additional\s+funeral\s+director\s+products\s+and\s+services\b", cleaned):
        return "additional_products"
    return None


def _standard_price_classification(
    line: str,
    section: str | None,
) -> tuple[str, str, str, str] | None:
    """Return canonical category, display name, option group and fee type."""
    if not section:
        return None
    label = _normalise_space(GBP_AMOUNT.sub(" ", line)).strip(" |\t:;–—-")
    folded = label.casefold()
    if section == "attended_funeral":
        if re.match(r"^attended\s+funeral\b", folded):
            return ("attended_funeral", "Attended funeral", "Attended funeral", "package")
        if re.match(r"^total\s+estimated\s+cost\b", folded):
            return ("attended_funeral", "Attended funeral", "Attended funeral", "package")
        if re.match(r"^estimated\s+third[- ]party\s+costs\b", folded):
            return ("attended_funeral_component", "Estimated third-party costs", "Attended funeral", "disbursement")
        return ("attended_funeral_component", label[:240], "Attended funeral", "included_component")
    if section == "unattended_funeral":
        if re.match(r"^unattended\s+funeral\b", folded):
            return ("unattended_funeral", "Unattended funeral", "Unattended funeral", "package")
        if re.match(r"^total\s+estimated\s+cost\b", folded):
            return ("unattended_funeral", "Unattended funeral", "Unattended funeral", "package")
        if re.match(r"^burial\b", folded):
            return ("unattended_burial", "Unattended burial", "Unattended funeral", "package")
        if re.match(r"^cremation\b", folded):
            return ("unattended_cremation", "Unattended cremation", "Unattended funeral", "package")
        return ("unattended_funeral_component", label[:240], "Unattended funeral", "included_component")
    if section == "fees_you_must_pay":
        if re.search(r"\bburial\s+fee\b", folded):
            return ("burial_fee", label[:240], "Fees you must pay", "disbursement")
        if re.search(r"\bcremation\s+fee\b", folded):
            return ("cremation_fee", label[:240], "Fees you must pay", "disbursement")
        return ("required_third_party_fee", label[:240], "Fees you must pay", "disbursement")
    if section == "additional_products":
        fee_type = _line_fee_type(line, None)
        if fee_type == "other":
            fee_type = "item"
        return ("additional_product_service", label[:240], "Additional funeral director products and services", fee_type)
    return None


def _merge_split_price_rows(lines: list[str]) -> list[str]:
    """Join a labelled row to a following price-only line in extracted PDFs."""
    merged = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if (index + 1 < len(lines)
                and not GBP_AMOUNT.search(line)
                and re.search(r"[A-Za-z]{2,}", line)
                and len(line) + len(lines[index + 1]) + 1 <= 400):
            next_line = lines[index + 1]
            amounts = list(GBP_AMOUNT.finditer(next_line))
            remainder = GBP_AMOUNT.sub("", next_line)
            if amounts and len(amounts) <= 2 and not re.search(r"[A-Za-z]", remainder):
                merged.append(f"{line} {next_line}")
                index += 2
                continue
        merged.append(line)
        index += 1
    return merged


_COLUMN_PRICE_HEADINGS = {
    "traditional", "natural", "personalised", "personalized", "caskets",
    "scatter tubes", "ashes containers",
}


def _recover_ouf_column_rows(lines: list[str], page: dict) -> tuple[list[dict], set[int]]:
    """Recover a known PDF two-column layout where the price heading reads `ouf`.

    In this source's extracted text, item labels are emitted first, followed by
    the values column. Recovery is allowed only for a known section heading,
    an exact `ouf` separator, and equal non-empty label/value counts. The full
    original text block is retained as the evidence quote so the table context
    and GBP marker remain inspectable.
    """
    rows: list[dict] = []
    consumed: set[int] = set()
    for marker_idx, marker in enumerate(lines):
        if _normalise_space(marker).casefold() != "ouf":
            continue
        heading_idx = marker_idx - 1
        while heading_idx >= 0 and _normalise_space(lines[heading_idx]).casefold() not in _COLUMN_PRICE_HEADINGS:
            heading_idx -= 1
        if heading_idx < 0:
            continue
        labels = [_normalise_space(x) for x in lines[heading_idx + 1:marker_idx] if _normalise_space(x)]
        value_lines = []
        for value_line in lines[marker_idx + 1:]:
            value_line = _normalise_space(value_line)
            if not value_line:
                continue
            if re.search(r"[A-Za-z]{2,}", value_line):
                break
            # The first value carries the column currency symbol; following
            # rows in this published PDF inherit GBP from that column header.
            match = re.fullmatch(r"(?:£\s*)((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)|((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)", value_line)
            if not match:
                break
            raw_amount = match.group(1) or match.group(2)
            value_lines.append((value_line, Decimal(raw_amount.replace(",", "")).quantize(Decimal("0.01"))))
        # Consume this suspected table even if its columns do not align, so
        # the ordinary line parser cannot mislabel the separator as a product.
        consumed.update(range(heading_idx, marker_idx + 1 + len(value_lines)))
        if not labels or len(labels) != len(value_lines) or not value_lines or not value_lines[0][0].lstrip().startswith("£"):
            continue
        block_lines = [_normalise_space(x) for x in lines[heading_idx:marker_idx + 1]] + [x[0] for x in value_lines]
        quote = _normalise_space(" ".join(block_lines))
        if len(quote) > 400 or quote.casefold() not in _normalise_space(page.get("text", "")).casefold():
            continue
        heading = _normalise_space(lines[heading_idx])
        for label, (_, amount) in zip(labels, value_lines):
            price_basis = "from" if re.search(r"\bfrom\s*$", label, re.I) else "fixed"
            service_name = re.sub(r"\s+from\s*$", "", label, flags=re.I)
            rows.append({
                "service_name": service_name[:240],
                "option_group_name": heading,
                "standard_price_list_section": None,
                "service_category": "coffin" if re.search(r"coffin|casket", label, re.I) else "other",
                "fee_type": "item",
                "amount": amount,
                "amount_upper": None,
                "currency": "GBP",
                "price_basis": price_basis,
                "includes": [],
                "excludes": [],
                "source_page_url": page["url"],
                "source_page_number": page.get("source_page_number"),
                "source_quote": quote,
                "confidence": 0.72,
                "column_table_binding": True,
            })
    return rows, consumed


def _is_non_option_price_section(line: str) -> bool:
    return bool(re.search(
        r"\b(?:fees you must pay|additional funeral director products and services|"
        r"crematoria fees|cemeteries fees|local authority fees)\b",
        line,
        re.I,
    ))


def _line_fee_type(line: str, option_group_name: str | None) -> str:
    folded = line.casefold()
    if option_group_name and "package" in option_group_name.casefold():
        return "package"
    if re.search(r"\b(?:total cost|package price|funeral package|cremation package|burial package)\b", folded):
        return "package"
    if re.search(r"\b(?:disbursement|third[- ]party|crematorium fee|burial fee|interment fee|minister fee|celebrant fee)\b", folded):
        return "disbursement"
    if re.search(r"\b(?:professional service|professional fee|arrangement fee|funeral director costs)\b", folded):
        return "professional_fee"
    if re.search(r"\b(?:standardised price list|standardized price list|charges only)\b", folded):
        return "standardised_price_list"
    if re.search(r"\b(?:coffin|casket|urn|flowers|limousine|hearse|bearers)\b", folded):
        return "item"
    return "other"


def _line_service_category(line: str) -> str:
    folded = line.casefold()
    if "cremat" in folded:
        return "cremation"
    if "burial" in folded or "interment" in folded:
        return "burial"
    if "coffin" in folded:
        return "coffin"
    if "professional" in folded or "arrangement" in folded:
        return "professional_fee"
    if "funeral" in folded or "hearse" in folded:
        return "funeral"
    return "other"


def _explicit_unattended_package(line: str) -> tuple[str, str] | None:
    """Recognise a clearly labelled package, never a crematorium fee."""
    text = _normalise_space(line).casefold().replace("’", "'")
    match = re.match(r"^(?:\d{1,2}[.)]?\s+)?unattended\s+(cremation|burial)\b", text)
    if not match or not re.search(r"\b(?:package|what(?:'s| is) included)\b", text):
        return None
    if re.search(r"\b(?:crematorium|third[- ]party|disbursement|additional|fee|fees)\b", text):
        return None
    kind = match.group(1)
    return f"unattended_{kind}", f"Unattended {kind}"


def _extract_positioned_pdf_prices(page: dict) -> list[dict]:
    """Extract PDF prices by visual row/column position, not flattened text order.

    PDF readers often emit a page's full left column followed by its right
    column. Pypdf's text visitor gives each text run a page coordinate; this
    helper binds a price only to a descriptor on the same visual row. For a
    crematorium fee matrix, the explicit column headings supply the fee type.
    """
    fragments = [
        {"x": float(item["x"]), "y": float(item["y"]), "text": _normalise_space(item.get("text", ""))}
        for item in page.get("positioned_fragments") or []
        if isinstance(item, dict) and item.get("text") and math.isfinite(float(item.get("x", 0)))
        and math.isfinite(float(item.get("y", 0)))
    ]
    if not fragments:
        return []
    fragments.sort(key=lambda item: (-item["y"], item["x"]))

    baselines: list[dict] = []
    for fragment in fragments:
        baseline = next((row for row in baselines if abs(row["y"] - fragment["y"]) <= 1.6), None)
        if baseline is None:
            baseline = {"y": fragment["y"], "fragments": []}
            baselines.append(baseline)
        baseline["fragments"].append(fragment)
    baselines.sort(key=lambda row: -row["y"])

    fee_header_terms = ("standard fee", "unattended fee", "reduced fee")
    fee_headers = []
    name_column_x = None
    for fragment in fragments:
        folded = fragment["text"].casefold().strip(" :")
        if folded == "crematorium name":
            name_column_x = fragment["x"]
        for term in fee_header_terms:
            if folded == term:
                fee_headers.append({"x": fragment["x"], "name": term})
    is_crematorium_matrix = name_column_x is not None and len(fee_headers) >= 2

    # Pair split range values such as “£1,100 -” and “£1,200” in the same
    # narrow column when their baselines are close, while keeping the original
    # visual text for the evidence excerpt.
    consumed_fragment_ids: set[int] = set()
    value_tokens = []
    for fragment in fragments:
        if id(fragment) in consumed_fragment_ids:
            continue
        match_list = list(GBP_AMOUNT.finditer(fragment["text"]))
        if not match_list:
            continue
        # PDF glyph runs can split a single number into e.g. "£4", "9", "9".
        # Never treat the first fragment as a complete amount when adjacent
        # numeric glyphs on the same baseline may continue it.
        if any(other is not fragment and abs(other["y"] - fragment["y"]) <= 1.6
               and 0 < other["x"] - fragment["x"] <= 25
               and re.fullmatch(r"[\d,.]+", other["text"]) for other in fragments):
            continue
        amount = Decimal(match_list[0].group(1).replace(",", "")).quantize(Decimal("0.01"))
        upper = None
        quote_value = fragment["text"]
        if len(match_list) == 2:
            connector = fragment["text"][match_list[0].end():match_list[1].start()].strip()
            upper_value = Decimal(match_list[1].group(1).replace(",", "")).quantize(Decimal("0.01"))
            if connector not in {"-", "–", "—", "to"} or upper_value < amount:
                continue
            upper = upper_value
        elif len(match_list) > 2:
            continue
        elif re.search(r"[-–—]\s*$", fragment["text"][match_list[0].end():]):
            continuation = next((other for other in fragments
                if other is not fragment and abs(other["x"] - fragment["x"]) <= 3
                and 2 <= fragment["y"] - other["y"] <= 11
                and id(other) not in consumed_fragment_ids
                and re.fullmatch(r"(?:£\s*)?\d[\d,]*(?:\.\d{1,2})?", other["text"])), None)
            if continuation:
                upper = Decimal(re.sub(r"[^\d.]", "", continuation["text"])).quantize(Decimal("0.01"))
                if upper < amount:
                    continue
                quote_value = f"{fragment['text'].rstrip()} {continuation['text']}"
                consumed_fragment_ids.add(id(continuation))
        value_tokens.append({**fragment, "source_fragment_id": id(fragment), "amount": amount, "amount_upper": upper,
                             "price_basis": "range" if upper is not None else
                                 ("from" if re.search(r"\bfrom\b", fragment["text"][:match_list[0].start()], re.I) else "fixed"),
                             "quote_value": quote_value})

    extracted = []
    active_standard_section = None
    current_fee_context = None
    for baseline in baselines:
        row_fragments = baseline["fragments"]
        row_text = _normalise_space(" ".join(fragment["text"] for fragment in row_fragments))
        detected_section = _standard_price_list_section(row_text)
        if detected_section:
            active_standard_section = detected_section
            current_fee_context = None
        if active_standard_section == "fees_you_must_pay":
            if re.search(r"\bburial\s+fee\b", row_text, re.I):
                current_fee_context = "burial fee"
            elif re.search(r"\bcremation\s+fee\b", row_text, re.I):
                current_fee_context = "cremation fee"

        row_values = [value for value in value_tokens
                      if abs(value["y"] - baseline["y"]) <= 1.6]
        # Generic side-by-side columns cannot safely share the same label
        # search. Only a separately recognised header-labelled fee matrix has
        # enough structure to bind multiple columns automatically.
        if not is_crematorium_matrix and sum(fragment["text"].count("£") for fragment in row_fragments) > 1:
            continue
        for value in row_values:
            if value.get("source_fragment_id") in consumed_fragment_ids:
                continue
            if is_crematorium_matrix:
                header = min(fee_headers, key=lambda item: abs(item["x"] - value["x"]))
                name_fragments = [fragment for fragment in fragments
                    if abs(fragment["x"] - name_column_x) <= 12
                    and abs(fragment["y"] - value["y"]) <= 11
                    and re.search(r"[A-Za-z]{2,}", fragment["text"])
                    and not any(re.search(r"crematorium name|fee", fragment["text"], re.I) for _ in [0])]
                site_name = _normalise_space(" ".join(f["text"] for f in sorted(name_fragments, key=lambda x: -x["y"])))
                if not site_name:
                    continue
                service_name = f"{site_name} — {header['name'].title()}"
                option_group_name = "Crematorium fees"
                standard_section = None
                category = "cremation_fee"
                fee_type = "disbursement"
                quote = _normalise_space(f"{site_name} | {header['name'].title()} | {value['quote_value']}")
            else:
                label_fragments = [fragment for fragment in row_fragments
                    if fragment["x"] < value["x"]
                    and not GBP_AMOUNT.search(fragment["text"])
                    and re.search(r"[A-Za-z]{2,}", fragment["text"])
                    and fragment["text"].strip(" •·-*—")]
                label = _normalise_space(" ".join(fragment["text"].strip(" •·") for fragment in label_fragments))
                if not label or re.search(r"\bprices?\s+on\s+request\b", label, re.I):
                    continue
                if active_standard_section == "fees_you_must_pay" and re.search(r"\bin this local area\b", label, re.I) and current_fee_context:
                    label = f"{current_fee_context.title()} — {label}"
                if re.search(r"\b(?:dignity funerals ltd|registered office|company number|telephone|t\.)\b", label, re.I):
                    continue
                named_tiers = re.findall(r"\b(?:the chapel service|service at an alternative venue|silver funeral|gold funeral|platinum funeral)\b", label, re.I)
                if len(named_tiers) > 1:
                    continue
                standard = _standard_price_classification(label, active_standard_section)
                if standard:
                    category, service_name, option_group_name, fee_type = standard
                    standard_section = active_standard_section
                else:
                    category = _line_service_category(label)
                    fee_type = _line_fee_type(label, None)
                    service_name = label
                    option_group_name = None
                    standard_section = None
                quote = _normalise_space(f"{label} | {value['quote_value']}")
            if len(quote) > 400:
                continue
            extracted.append({
                "service_name": service_name[:240],
                "option_group_name": option_group_name,
                "standard_price_list_section": standard_section,
                "service_category": category,
                "fee_type": fee_type,
                "amount": value["amount"],
                "amount_upper": value["amount_upper"],
                "currency": "GBP",
                "price_basis": value["price_basis"],
                "includes": [], "excludes": [],
                "source_page_url": page["url"],
                "source_page_number": page.get("source_page_number"),
                "source_quote": quote,
                "confidence": 0.91 if standard_section else 0.85,
                "positioned_pdf_binding": True,
            })
    return extracted


def _extract_rule_based_prices(pages: list[dict]) -> dict:
    """Extract only explicit GBP price rows from preserved HTML/PDF line text.

    Rows with ambiguous multiple amounts or no descriptive text are skipped.
    Option grouping is conservative: the exact heading and price row must fit in
    the retained source quote, which is checked again by _validate_extracted_prices.
    """
    extracted = []
    for page in pages:
        lines = page.get("lines") or str(page.get("text") or "").splitlines()
        lines = [_normalise_space(line) for line in lines if _normalise_space(line)]
        if page.get("source_format") == "pdf":
            recovered, consumed = _recover_ouf_column_rows(lines, page)
            if recovered:
                extracted.extend(recovered)
                continue
            positioned = _extract_positioned_pdf_prices(page)
            if positioned:
                extracted.extend(positioned)
                continue
            fragments = page.get("positioned_fragments") or []
            x_positions = {round(float(fragment["x"]), 1) for fragment in fragments if isinstance(fragment, dict) and "x" in fragment}
            standard_headers = {section for line in lines if (section := _standard_price_list_section(line))}
            # If the PDF exposes multiple horizontal positions but no safe
            # bindings survive, flattened text could cross columns. A clearly
            # standardised single-column list may still use line extraction.
            if fragments and (len(x_positions) > 1 or not {"attended_funeral", "unattended_funeral"} <= standard_headers):
                continue
            lines = [line for idx, line in enumerate(lines) if idx not in consumed]
        lines = _merge_split_price_rows(lines)
        active_group = None
        active_group_line = None
        active_group_index = None
        standard_section = None
        standard_section_line = None
        for index, line in enumerate(lines):
            # Comparison tables can flatten several package labels into one
            # sentence; their first amount is not safely tied to a row.
            if re.match(r"^at\s+a\s+glance\b", line, re.I) and len(re.findall(r"\b(?:funeral|cremation|burial)\b", line, re.I)) >= 2:
                continue
            if re.search(r"\bprices?\s+on\s+request\b", line, re.I):
                continue
            if re.search(r"\b(?:dignity funerals ltd|registered office|company number)\b", line, re.I):
                continue
            detected_section = _standard_price_list_section(line)
            if detected_section:
                standard_section = detected_section
                standard_section_line = line
                active_group = None
                active_group_line = None
                active_group_index = None
            if _is_non_option_price_section(line) and not detected_section:
                active_group = None
                active_group_line = None
                active_group_index = None
            if active_group is not None and active_group_index is not None and index - active_group_index > 2:
                active_group = None
                active_group_line = None
                active_group_index = None
            heading = None if detected_section else _option_heading(line)
            matches = list(GBP_AMOUNT.finditer(line))
            if not matches:
                if heading:
                    active_group = heading
                    active_group_line = line
                    active_group_index = index
                continue
            if heading and active_group is None:
                active_group = heading
                active_group_line = line
                active_group_index = index
            if len(matches) > 2:
                continue

            values = []
            try:
                values = [Decimal(match.group(1).replace(",", "")).quantize(Decimal("0.01")) for match in matches]
            except (InvalidOperation, TypeError, ValueError):
                continue
            amount = values[0]
            amount_upper = None
            price_basis = "fixed"
            if len(values) == 2:
                prefix = line[:matches[0].start()].casefold()
                connector = line[matches[0].end():matches[1].start()].strip().casefold()
                suffix = line[matches[1].end():].casefold()
                explicit_range = (
                    ("from" in prefix and re.search(r"\bto\b", connector + " " + suffix))
                    or ("between" in prefix and re.search(r"\band\b", connector + " " + suffix))
                    or connector == "to"
                    or connector in {"-", "–", "—"}
                )
                if not explicit_range or values[1] < values[0]:
                    continue
                amount_upper = values[1]
                price_basis = "range"
            elif re.search(r"\bfrom\s*$", line[:matches[0].start()], re.I):
                # "procession from home" is ordinary prose, not a starting price.
                price_basis = "from"

            service_name = GBP_AMOUNT.sub(" ", line)
            service_name = re.sub(r"\b(?:from|to|between)\b\s*$", " ", service_name, flags=re.I)
            service_name = _normalise_space(re.sub(r"[|:–—-]+", " ", service_name)).strip()
            poa_starting_price = re.match(
                r"^(.{2,100}?)\s+[–—-]\s*POA\b.*?\bprices\s+starting\s+from\b",
                line, re.I,
            )
            if poa_starting_price:
                service_name = _normalise_space(poa_starting_price.group(1))
                price_basis = "from"
            bare_from = not service_name and bool(re.fullmatch(r"\s*from\s*", GBP_AMOUNT.sub(" ", line), re.I))
            group_is_direct_service = bool(
                bare_from and active_group and active_group_index is not None
                and index - active_group_index <= 1
                and re.search(r"funeral|cremat|burial|service|package|coffin|casket|urn", active_group, re.I)
            )
            if group_is_direct_service:
                service_name = active_group
                price_basis = "from"
            html_package_heading = None
            if (page.get("source_format", "html") == "html" and index > 0 and len(matches) == 1
                    and re.fullmatch(r"\s*(?:at|from|price)\s*[:–-]?\s*", line[:matches[0].start()], re.I)):
                previous = lines[index - 1]
                if (len(previous) <= 120 and not GBP_AMOUNT.search(previous)
                        and re.search(r"\b(?:direct cremation|unattended cremation|cremation service|funeral package)\b",
                                      previous, re.I)):
                    html_package_heading = previous
                    service_name = previous
                else:
                    continue
            if not service_name or not re.search(r"[A-Za-z]{2,}", service_name):
                continue
            if re.fullmatch(r"total\s+price", service_name, re.I):
                continue
            if re.fullmatch(r"(?:per\s+day|crematorium)", service_name, re.I):
                continue
            if re.fullmatch(r"(?:from|poa|price|prices|on|request|\W)+", service_name, re.I):
                continue
            if re.search(r"\btrusted\s+(?:and\s+)?affordable\b", service_name, re.I):
                continue
            if re.search(r"\b(?:silver|gold|platinum)\s+funeral\b", line, re.I) and len(matches) > 1:
                continue
            if active_group and "package" in active_group.casefold() and not group_is_direct_service:
                if not re.search(r"funeral|cremat|burial|service|package|coffin|casket|urn", service_name, re.I):
                    continue

            standard = _standard_price_classification(line, standard_section)
            if standard:
                service_category, service_name, option_group_name, fee_type = standard
                quote_lines = [line]
            else:
                option_group_name = active_group
                if (option_group_name and "package" in option_group_name.casefold()
                        and not re.search(r"\b(?:funeral|cremation|burial|service|package)\b", service_name, re.I)):
                    service_name = option_group_name
                service_category = _line_service_category(line)
                fee_type = _line_fee_type(line, option_group_name)
                explicit_package = _explicit_unattended_package(line)
                if explicit_package:
                    service_category, option_group_name = explicit_package
                    fee_type = "package"
                quote_lines = ([active_group_line, line]
                               if active_group_line and active_group_line != line else [line])
            includes = []
            if html_package_heading:
                option_group_name = html_package_heading
                service_category = _line_service_category(html_package_heading)
                fee_type = "package"
                standard = None
                quote_lines = [html_package_heading, line]
                if re.search(r"\b(?:which includes|includes the following)\b", line, re.I):
                    list_items = set(page.get("html_list_items") or [])
                    for following in lines[index + 1:index + 7]:
                        if following not in list_items or GBP_AMOUNT.search(following) or len(following) > 160:
                            break
                        if len(" ".join([*quote_lines, following])) > 400:
                            break
                        includes.append(following)
                        quote_lines.append(following)
            quote = _normalise_space(" ".join(quote_lines))
            if len(quote) > 400 or (
                option_group_name
                and not standard
                and option_group_name.casefold() not in quote.casefold()
            ):
                quote = line
                option_group_name = None
            if len(quote) > 400:
                continue

            extracted.append({
                "service_name": service_name[:240],
                "option_group_name": option_group_name,
                "standard_price_list_section": standard_section if standard else None,
                "service_category": service_category,
                "fee_type": fee_type,
                "amount": amount,
                "amount_upper": amount_upper,
                "currency": "GBP",
                "price_basis": price_basis,
                "includes": includes,
                "excludes": [],
                "source_page_url": page["url"],
                "source_page_number": page.get("source_page_number"),
                "source_quote": quote,
                "confidence": 0.92 if standard else 0.85,
            })
    return {"has_explicit_prices": bool(extracted), "prices": extracted, "notes": PRICE_PARSER_VERSION}


def _explicit_gbp_amounts(text: str) -> set[Decimal]:
    amounts = set()
    for raw in GBP_AMOUNT.findall(str(text or "")):
        try:
            amounts.add(Decimal(raw.replace(",", "")).quantize(Decimal("0.01")))
        except InvalidOperation:
            continue
    return amounts


def _validate_extracted_prices(payload: dict, pages: list[dict]) -> list[dict]:
    """Reject any amount that cannot be proven in its own short source quotation."""
    pages_by_source = {(page["url"], page.get("source_page_number")): page for page in pages}
    validated = []
    seen = set()
    for item in payload.get("prices") or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("source_page_url") or "")
        raw_page_number = item.get("source_page_number")
        try:
            page_number = int(raw_page_number) if raw_page_number is not None else None
        except (TypeError, ValueError):
            continue
        page = pages_by_source.get((url, page_number))
        quote = _normalise_space(item.get("source_quote") or "")
        if not page or not quote or len(quote) > 400:
            continue
        quote_is_raw = quote.casefold() in _normalise_space(page["text"]).casefold()
        if not quote_is_raw and not item.get("positioned_pdf_binding"):
            continue
        quote_amounts = _explicit_gbp_amounts(quote)
        try:
            amount = Decimal(str(item.get("amount"))).quantize(Decimal("0.01"))
            upper_raw = item.get("amount_upper")
            amount_upper = Decimal(str(upper_raw)).quantize(Decimal("0.01")) if upper_raw is not None else None
        except (InvalidOperation, TypeError, ValueError):
            continue
        column_binding_valid = False
        if item.get("column_table_binding") and page.get("source_format") == "pdf":
            table_rows, _ = _recover_ouf_column_rows(page.get("lines") or [], page)
            column_binding_valid = any(
                row["service_name"].casefold() == str(item.get("service_name", "")).casefold()
                and row["amount"] == amount
                and row["source_quote"] == quote
                for row in table_rows
            )
        positioned_binding_valid = False
        if item.get("positioned_pdf_binding") and page.get("source_format") == "pdf":
            positioned_rows = _extract_positioned_pdf_prices(page)
            positioned_binding_valid = any(
                row["service_name"].casefold() == str(item.get("service_name", "")).casefold()
                and row["amount"] == amount
                and row.get("amount_upper") == amount_upper
                and row["source_quote"] == quote
                for row in positioned_rows
            )
        if amount < 0 or (amount not in quote_amounts and not column_binding_valid and not positioned_binding_valid):
            continue
        if amount_upper is not None and (amount_upper < amount or amount_upper not in quote_amounts):
            continue
        if item.get("currency") != "GBP":
            continue
        price_basis = str(item.get("price_basis") or "fixed")
        if price_basis not in {"fixed", "from", "range"}:
            continue
        if amount_upper is not None:
            price_basis = "range"
        if price_basis == "range" and amount_upper is None:
            continue
        service_name = _normalise_space(item.get("service_name") or "")[:240]
        if not service_name:
            continue
        option_group_name = _normalise_space(item.get("option_group_name") or "")[:240] or None
        page_text = _normalise_space(page["text"]).casefold()
        standard_section = str(item.get("standard_price_list_section") or "")
        standard_section_headers = {
            "attended_funeral": "attended funeral",
            "unattended_funeral": "unattended funeral",
            "fees_you_must_pay": "fees you must pay",
            "additional_products": "additional funeral director products and services",
        }
        section_header = standard_section_headers.get(standard_section)
        section_is_supported = bool(section_header and section_header in page_text)
        service_category = str(item.get("service_category") or "other")
        fee_type = str(item.get("fee_type") or "other")
        if standard_section and not section_is_supported:
            # A standard-list category must be backed by its actual section heading.
            option_group_name = None
            service_category = _line_service_category(quote)
            fee_type = _line_fee_type(quote, None)
        elif option_group_name and (
            option_group_name.casefold() not in page_text
            or (option_group_name.casefold() not in quote.casefold() and not section_is_supported)
        ):
            # A page-wide mention is insufficient: the cited passage must tie the price to this option.
            option_group_name = None
        key = (url, service_name.casefold(), str(amount), str(amount_upper))
        if key in seen:
            continue
        seen.add(key)
        confidence = item.get("confidence", 0)
        try:
            confidence = min(1.0, max(0.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = 0.0
        validated.append({
            "service_name": service_name,
            "option_group_name": option_group_name,
            "standard_price_list_section": standard_section if section_is_supported else None,
            "service_category": service_category,
            "fee_type": fee_type,
            "amount": amount,
            "amount_upper": amount_upper,
            "currency": "GBP",
            "price_basis": price_basis,
            "includes": [str(v)[:160] for v in item.get("includes", [])[:20] if str(v).strip()],
            "excludes": [str(v)[:160] for v in item.get("excludes", [])[:20] if str(v).strip()],
            "source_page_url": url,
            "source_page_number": page_number,
            "source_format": page.get("source_format", "html"),
            "source_quote": quote,
            "confidence": confidence,
            "source_page_sha256": page["sha256"],
        })
    return validated


def _option_group_id(provider_id: int, branch_id: int | None, group_name: str | None) -> str | None:
    """Return a deterministic group key scoped to one provider branch."""
    if not group_name:
        return None
    scope = f"{provider_id}:{branch_id or 0}:{_normalise_space(group_name).casefold()}"
    return hashlib.sha256(scope.encode("utf-8")).hexdigest()


OVERTURE_VERIFIED_PERMISSION_BASIS = (
    "Overture-supplied website URL independently verified as first-party for this funeral-director candidate. "
    "Automatically permitted by Everguide policy for factual price retrieval and evidence capture. "
    "HTTPS, robots.txt and explicit same-branch conflicts or source blocks remain enforced; missing page identity fields are not a conflict."
)

def _overture_source_permission(
    db: Session, provider: Provider, candidate: OvertureCandidate, website_url: str,
) -> tuple[SourcePermission | None, bool]:
    """Automatically permit a verified Overture first-party URL unless explicitly blocked."""
    host = (urllib.parse.urlsplit(website_url).hostname or "").lower().removeprefix("www.")
    permissions = (
        db.query(SourcePermission)
        .filter(SourcePermission.provider_id == provider.id)
        .order_by(SourcePermission.id.desc())
        .all()
    )
    matching = [
        row for row in permissions
        if host == (row.source_domain or "").lower().removeprefix("www.")
        or host.endswith("." + (row.source_domain or "").lower().removeprefix("www."))
    ]
    blocked = next((row for row in matching if row.permission_status in {"blocked", "rejected"}), None)
    if blocked:
        return blocked, True
    permission = next((row for row in matching if row.permission_status == "approved"), None)
    if permission:
        return permission, False

    permission = next(iter(matching), None)
    basis = OVERTURE_VERIFIED_PERMISSION_BASIS
    if permission is None:
        permission = SourcePermission(
            provider_id=provider.id,
            source_url=website_url,
            source_domain=host,
            permission_status="approved",
            permission_basis=basis,
            approved_by="system:overture_verified_website",
            approved_at=_now(),
        )
        db.add(permission)
        db.flush()
    else:
        permission.source_url = website_url
        permission.permission_status = "approved"
        permission.permission_basis = basis
        permission.approved_by = "system:overture_verified_website"
        permission.approved_at = _now()
    db.add(AuditEvent(
        entity_type="source_permission",
        entity_id=permission.id,
        action="auto_approved_overture_website_for_price_enrichment",
        detail={"provider_id": provider.id, "candidate_id": candidate.id, "source_domain": host},
        actor="system:overture_verified_website",
    ))
    return permission, False


def _set_candidate_pricing_status(
    db: Session,
    candidate: OvertureCandidate,
    status: str,
    *,
    extra: dict | None = None,
) -> None:
    evidence = dict(candidate.first_party_evidence or {})
    marker = dict(evidence.get(PRICING_ENRICHMENT_KEY) or {})
    marker.update({"status": status, "updated_at": _now().isoformat()})
    if extra:
        marker.update(extra)
    terminal_statuses = {"completed", "no_prices_found", "blocked", "needs_source", "awaiting_permission", "awaiting_provider", "failed", "review_required"}
    run_id = marker.get("overture_run_id")
    if status in terminal_statuses and run_id and marker.get("run_terminal_status") != status:
        # Serialize terminal-counter updates for tasks belonging to the same
        # tracked run. Each worker commits its candidate and run counters in
        # one transaction, so concurrent completions cannot overwrite a newer
        # JSON aggregate with a stale snapshot.
        run = (db.query(OvertureImportRun)
            .filter(OvertureImportRun.id == int(run_id))
            .with_for_update()
            .populate_existing()
            .one_or_none())
        if run:
            metadata = dict(((run.outcomes or {}).get("_meta") or {}))
            if metadata.get("run_type") in {"enrichment_retry", "price_retry", "new_listing_scan", "new_listing_pilot"}:
                outcomes = dict(metadata.get("pricing_enrichment_outcomes") or {})
                prior_status = marker.get("run_terminal_status")
                if prior_status:
                    outcomes[prior_status] = max(0, int(outcomes.get(prior_status) or 0) - 1)
                outcomes[status] = int(outcomes.get(status) or 0) + 1
                metadata["pricing_enrichment_outcomes"] = outcomes
                metadata["pricing_enrichment_terminal"] = sum(outcomes.values())
                run.outcomes = {**(run.outcomes or {}), "_meta": metadata}
                if metadata.get("run_type") == "price_retry":
                    run.records_processed = int(metadata.get("pricing_enrichment_terminal") or 0)
                    if int(metadata.get("pricing_enrichment_terminal") or 0) >= int(metadata.get("pricing_enrichment_queued") or 0):
                        run.status = "completed"
                        run.completed_at = _now()
                    else:
                        run.status = "price_enrichment"
                        run.completed_at = None
                elif int(run.records_processed or 0) >= int(run.records_received or 0):
                    if int(metadata.get("pricing_enrichment_terminal") or 0) >= int(metadata.get("pricing_enrichment_queued") or 0):
                        run.status = "completed"
                        if metadata.get("run_type") in {"new_listing_scan", "new_listing_pilot"}:
                            metadata["phase"] = "complete"
                            run.outcomes = {**(run.outcomes or {}), "_meta": metadata}
                        run.completed_at = _now()
                    else:
                        run.status = "price_enrichment"
                        run.completed_at = None
                marker["run_terminal_status"] = status
    evidence[PRICING_ENRICHMENT_KEY] = marker
    candidate.first_party_evidence = evidence


def _branch_context(candidate: OvertureCandidate, branch) -> str:
    raw = effective_overture_record(candidate)
    return ", ".join(
        str(value).strip()
        for value in (
            raw.get("address_line_1") or raw.get("address"),
            raw.get("town_city") or raw.get("locality"),
            raw.get("postcode") or candidate.postcode,
            getattr(branch, "branch_name", None),
        )
        if value
    )


def _place_price_is_relevant(candidate: OvertureCandidate, price: dict, pages: list[dict]) -> bool:
    """Require the same source page to identify the place and a burial-related fee."""
    page = next((p for p in pages if p.get('url') == price.get('source_page_url')
                 and p.get('source_page_number') == price.get('source_page_number')), None)
    if not page:
        return False
    name = normalise_identity_name(candidate.candidate_name)
    postcode = normalise_postcode(candidate.postcode)
    text = str(page.get('title') or '') + ' ' + str(page.get('text') or '')
    page_name = normalise_identity_name(str(page.get('title') or '') + ' ' + str(page.get('text') or '')[:1500])
    postcodes = {normalise_postcode(p) for p in re.findall(r'\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b', text, re.I)}
    quote = str(price.get('source_quote') or '') + ' ' + str(price.get('service_name') or '')
    return bool(name and len(name) >= 8 and name in page_name and postcode and postcode in postcodes
                and re.search(r'\b(?:burial|interment|grave|graves|plot|cremation|crematorium|cemetery|memorial|funeral|ashes|urn|headstone)\b', quote, re.I))


PRICE_AUTO_APPROVAL_VERSION = "source-row-auto-approval-v2"


def _pdf_quote_has_single_positioned_row(page: dict, quote: str) -> bool:
    """Corroborate a reconstructed PDF quote against one unambiguous visual row."""
    fragments = [item for item in page.get('positioned_fragments') or []
                 if isinstance(item, dict) and isinstance(item.get('x'), (int, float))
                 and isinstance(item.get('y'), (int, float)) and item.get('text')]
    for value in fragments:
        text = _normalise_space(value['text'])
        if not re.fullmatch(r'£\s*\d[\d,]*(?:\.\d{2})?', text):
            continue
        row = [item for item in fragments if abs(item['y'] - value['y']) <= 1.6]
        amounts = [item for item in row if GBP_AMOUNT.search(str(item['text']))]
        if (len(amounts) != 1 or any(re.search(r'[*†‡]', str(item['text'])) for item in row)
                or any(item is not value and 0 < item['x'] - value['x'] <= 25
                                    and re.fullmatch(r'[\d,.]+', _normalise_space(item['text'])) for item in row)):
            continue
        labels = sorted((item for item in row if item['x'] < value['x'] and not GBP_AMOUNT.search(str(item['text']))
                         and re.search(r'[A-Za-z]{2,}', str(item['text']))), key=lambda item: item['x'])
        reconstructed = _normalise_space(' '.join(str(item['text']).strip(' •·') for item in labels) + ' | ' + text)
        if reconstructed.casefold() == quote.casefold():
            return True
    return False


def _price_auto_approval_reason(price: dict, pages: list[dict], permission: SourcePermission, provider: Provider, *, all_prices: list[dict] | None = None) -> str | None:
    """Check clearly identified packages and unconditional additional services."""
    source_url = str(price.get("source_page_url") or "")
    parsed = urllib.parse.urlsplit(source_url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    domain = (permission.source_domain or "").lower().removeprefix("www.")
    if (permission.provider_id != provider.id or permission.permission_status != "approved"
            or parsed.scheme != "https" or not domain
            or not (host == domain or host.endswith("." + domain))):
        return "source_permission_or_domain"
    additional = price.get('service_category') == 'additional_product_service' and price.get('fee_type') == 'item'
    if price.get("currency") != "GBP" or (price.get("fee_type") != "package" and not additional):
        return "not_a_gbp_package"
    if price.get("price_basis") != "fixed" or price.get("amount_upper") is not None or price["amount"] <= 0:
        return "variable_or_zero_price"
    patterns = {
        ("attended_funeral", "attended_funeral"): r"attended\s+funeral(?:\s*\(funeral\s+director(?:['’]?s)?\s+charges?\s+only\))?",
        ("unattended_funeral", "unattended_funeral"): r"unattended\s+funeral",
        ("unattended_funeral", "unattended_cremation"): r"cremation(?:\s*\(funeral\s+director(?:['’]?s)?\s+charges?\s+plus\s+the\s+cremation\s+fee\))?",
        ("unattended_funeral", "unattended_burial"): r"burial(?:\s*\(funeral\s+director(?:['’]?s)?\s+charges?\s+only\))?",
    }
    label = patterns.get((price.get("standard_price_list_section"), price.get("service_category")))
    quote = _normalise_space(price.get("source_quote") or "")
    if additional:
        name = _normalise_space(price.get('service_name') or '')
        group = _normalise_space(price.get('option_group_name') or '')
        if (len(name) < 3 or not re.search(r'[A-Za-z]{3}', name)
                or re.search(r'[*†‡]|\b(?:from|starting|per|each|minimum|maximum|subject to|if|when|depending|additional fees?|excluding|excludes?|plus|on request|after|before|weekends?|outside|out of|prior to|on funeral day)\b|\bfor\b.{0,40}\b(?:clients|customers|residents)\b', name, re.I)):
            return 'additional_service_conditions_or_unclear'
        if not (price.get('standard_price_list_section') == 'additional_products'
                or re.search(r'\badditional\b', group, re.I)):
            return 'additional_service_context_not_confirmed'
        label = re.escape(name)
        if all_prices is not None:
            for other in all_prices:
                if (other is not price and other.get('service_category') == 'additional_product_service'
                        and _normalise_space(other.get('service_name') or '').casefold() == name.casefold()
                        and (other.get('amount') != price.get('amount') or other.get('amount_upper') != price.get('amount_upper')
                             or other.get('price_basis') != price.get('price_basis'))):
                    return 'conflicting_service_amounts'
    gbp = r"£\s*[\d,]+(?:\.\d{2})?"
    amount_text = gbp if additional else rf"(?:{gbp}|\[\s*{gbp}\s*\])\.?"
    if not label or not re.fullmatch(label + rf"\s*[:|–—-]?\s*{amount_text}\s*", quote, re.I):
        return "ambiguous_service_or_price"
    if _explicit_gbp_amounts(quote) != {price["amount"]}:
        return "amount_not_uniquely_supported"
    page = next((p for p in pages if p.get("url") == source_url
                 and p.get("source_page_number") == price.get("source_page_number")), None)
    page_text = str(page.get('title') or '') + ' ' + str(page.get('text') or '') if page else ''
    if not page or not (re.search(r"standardi[sz]ed\s+price\s+list", page_text, re.I)
                        or (page.get("source_format") == "pdf" and page.get("standard_price_list_document") is True)
                        or (additional and re.search(r'\bfuneral\b', page_text, re.I)
                            and re.search(r'\badditional\b', page_text, re.I))):
        return "standard_list_not_identified"
    if not (any(_normalise_space(line).casefold() == quote.casefold()
                for line in (page.get("lines") or str(page.get("text") or "").splitlines()))
            or (page.get('source_format') == 'pdf' and _pdf_quote_has_single_positioned_row(page, quote))):
        return "source_row_not_independently_preserved"
    return None


def _automatically_approve_price(db: Session, row: PricingEvidence, candidate: OvertureCandidate) -> None:
    now = _now()
    row.review_status = "auto_approved"
    row.reviewed_by = f"system:{PRICE_AUTO_APPROVAL_VERSION}"
    row.reviewed_at = now
    row.review_notes = "Automatically checked against an explicit source price row; not reviewed by a person."
    row.expires_at = now + timedelta(days=90)
    payload = dict(row.evidence_payload or {})
    provenance = dict(payload.get("provenance") or {})
    provenance["verification_status"] = "automatically_checked"
    payload["provenance"] = provenance
    payload["automatic_decision"] = {"version": PRICE_AUTO_APPROVAL_VERSION, "reason": "explicit_additional_service_row" if row.service_category == 'additional_product_service' else "explicit_standard_package_row"}
    row.evidence_payload = payload
    db.flush()
    db.add(AuditEvent(entity_type="pricing_evidence", entity_id=row.id,
                      action="price_automatically_approved", actor=row.reviewed_by,
                      detail={"candidate_id": candidate.id, "rules_version": PRICE_AUTO_APPROVAL_VERSION}))


def _persist_extracted_prices(
    db: Session,
    candidate: OvertureCandidate,
    provider: Provider,
    pages: list[dict],
    prices: list[dict],
    *,
    source_permission: SourcePermission,
) -> tuple[int, int]:
    created = 0
    already_present = 0
    for price in prices:
        auto_reason = _price_auto_approval_reason(price, pages, source_permission, provider, all_prices=prices)
        group_name = price.get("option_group_name")
        option_group_id = _option_group_id(provider.id, candidate.branch_id, group_name)
        existing = (
            db.query(PricingEvidence)
            .filter(
                PricingEvidence.provider_id == provider.id,
                PricingEvidence.branch_id == candidate.branch_id,
                PricingEvidence.source_url == price["source_page_url"],
                PricingEvidence.service_name == price["service_name"],
                PricingEvidence.amount == price["amount"],
            )
            .all()
        )
        matching = next((row for row in existing if row.option_group_id == option_group_id), None)
        if matching and matching.review_status == "rejected":
            already_present += 1
            continue
        pending = matching if matching and matching.review_status in ("pending", "auto_approved") else None
        if pending is None:
            pending = next((row for row in existing
                            if row.review_status == "pending" and row.option_group_id is None), None)
        if pending:
            # Reprocessing with a newer deterministic parser should refresh
            # unreviewed evidence in place, rather than leave old generic labels
            # beside newly classified rows. Reviewed evidence remains immutable.
            previously_auto_approved = pending.review_status == 'auto_approved'
            pending.service_category = price["service_category"]
            pending.service_name = price["service_name"]
            pending.option_group_id = option_group_id
            pending.option_group_name = group_name
            pending.fee_type = price["fee_type"]
            pending.amount_upper = price["amount_upper"]
            pending.price_basis = price["price_basis"]
            pending.includes = price["includes"]
            pending.excludes = price["excludes"]
            pending.source_name = provider.display_name or provider.trading_name
            pending.source_rights_basis = (
                f"{source_permission.permission_basis} "
                "A short source quotation and source link are retained for reviewer verification."
            )
            pending.source_permission_id = source_permission.id
            pending.source_retrieved_at = _now()
            pending.evidence_sha256 = price["source_page_sha256"]
            pending.evidence_excerpt = price["source_quote"]
            pending.evidence_payload = {
                "provenance": {
                    "extraction_method": "deterministic_rules",
                    "verification_status": "unverified",
                    "label": "Rule-extracted · Not verified",
                    "parser_version": PRICE_PARSER_VERSION,
                    "overture_candidate_id": candidate.id,
                    "gers_id": candidate.gers_id,
                    "source_permission_id": source_permission.id,
                    "source_page_title": next(
                        (page["title"] for page in pages
                         if page["url"] == price["source_page_url"]
                         and page.get("source_page_number") == price["source_page_number"]), ""
                    ),
                    "source_format": price["source_format"],
                    "source_page_number": price["source_page_number"],
                    "standard_price_list_section": price.get("standard_price_list_section"),
                    "extraction_confidence": price["confidence"],
                    "source_page_sha256": price["source_page_sha256"],
                },
            }
            if auto_reason is None:
                _automatically_approve_price(db, pending, candidate)
            else:
                pending.review_status = "pending"
                pending.reviewed_by = None
                pending.reviewed_at = None
                pending.review_notes = None
                pending.expires_at = None
                payload = dict(pending.evidence_payload)
                payload["automatic_decision"] = {"version": PRICE_AUTO_APPROVAL_VERSION, "reason": auto_reason}
                pending.evidence_payload = payload
                if previously_auto_approved:
                    db.add(AuditEvent(entity_type='pricing_evidence', entity_id=pending.id,
                        action='automatic_price_recheck_held', actor=f'system:{PRICE_AUTO_APPROVAL_VERSION}',
                        detail={'candidate_id': candidate.id, 'reason': auto_reason}))
            already_present += 1
            continue
        if matching or any(row.review_status != "pending" for row in existing):
            already_present += 1
            continue
        row = PricingEvidence(
            provider_id=provider.id,
            branch_id=candidate.branch_id,
            service_category=price["service_category"],
            service_name=price["service_name"],
            option_group_id=option_group_id,
            option_group_name=group_name,
            fee_type=price["fee_type"],
            amount=price["amount"],
            amount_upper=price["amount_upper"],
            currency="GBP",
            price_basis=price["price_basis"],
            includes=price["includes"],
            excludes=price["excludes"],
            applicability={
                "overture_candidate_id": candidate.id,
                "gers_id": candidate.gers_id,
            },
            source_name=provider.display_name or provider.trading_name,
            source_url=price["source_page_url"],
            source_rights_basis=(
                f"{source_permission.permission_basis} "
                "A short source quotation and source link are retained for reviewer verification."
            ),
            source_permission_id=source_permission.id,
            source_retrieved_at=_now(),
            evidence_sha256=price["source_page_sha256"],
            evidence_excerpt=price["source_quote"],
            evidence_payload={
                "provenance": {
                    "extraction_method": "deterministic_rules",
                    "verification_status": "unverified",
                    "label": "Rule-extracted \u00b7 Not verified",
                    "parser_version": PRICE_PARSER_VERSION,
                    "overture_candidate_id": candidate.id,
                    "gers_id": candidate.gers_id,
                    "source_permission_id": source_permission.id,
                    "source_page_title": next(
                        (page["title"] for page in pages
                         if page["url"] == price["source_page_url"]
                         and page.get("source_page_number") == price["source_page_number"]), ""
                    ),
                    "source_format": price["source_format"],
                    "source_page_number": price["source_page_number"],
                    "standard_price_list_section": price.get("standard_price_list_section"),
                    "extraction_confidence": price["confidence"],
                    "source_page_sha256": price["source_page_sha256"],
                },
            },
            review_status="pending",
        )
        db.add(row)
        if auto_reason is None:
            _automatically_approve_price(db, row, candidate)
        else:
            payload = dict(row.evidence_payload)
            payload["automatic_decision"] = {"version": PRICE_AUTO_APPROVAL_VERSION, "reason": auto_reason}
            row.evidence_payload = payload
        created += 1
    # Only retire automatic evidence when its exact source page was inspected.
    inspected = {(p.get("url"), p.get("source_page_number")) for p in pages}
    found = {(p["source_page_url"], p.get("source_page_number"), p["service_name"].casefold(),
              p["amount"], _option_group_id(provider.id, candidate.branch_id, p.get("option_group_name")))
             for p in prices}
    db.flush()
    automatic_rows = db.query(PricingEvidence).filter(
        PricingEvidence.provider_id == provider.id,
        PricingEvidence.branch_id == candidate.branch_id,
        PricingEvidence.review_status == "auto_approved",
        PricingEvidence.evidence_payload["provenance"]["overture_candidate_id"].as_integer() == candidate.id,
    ).all()
    for row in automatic_rows:
        provenance = (row.evidence_payload or {}).get("provenance") or {}
        page_key = (row.source_url, provenance.get("source_page_number"))
        row_key = (*page_key, row.service_name.casefold(), row.amount, row.option_group_id)
        if page_key in inspected and row_key not in found:
            row.review_status = "requires_update"
            row.reviewed_by = "system:standard-price-auto-approval-v1"
            row.reviewed_at = _now()
            row.review_notes = "The previously approved price was not found when its source page was rechecked."
            row.expires_at = None
            db.add(AuditEvent(entity_type="pricing_evidence", entity_id=row.id,
                              action="automatic_price_requires_update", actor=row.reviewed_by,
                              detail={"candidate_id": candidate.id, "rules_version": PRICE_AUTO_APPROVAL_VERSION}))
    return created, already_present


def _reconcile_legacy_price_artifacts(
    db: Session, candidate: OvertureCandidate, provider: Provider,
) -> dict[str, int]:
    """Move known misbound legacy parser rows out of the pending price set.

    This applies only to unreviewed evidence explicitly attributed to this
    Overture candidate and created by an older parser. Valid or manually
    reviewed evidence is left intact.
    """
    rows = db.query(PricingEvidence).filter(
        PricingEvidence.provider_id == provider.id,
        PricingEvidence.branch_id == candidate.branch_id,
        PricingEvidence.review_status == "pending",
        PricingEvidence.evidence_payload["provenance"]["overture_candidate_id"].as_integer() == candidate.id,
    ).all()
    counts = {"rejected": 0, "requires_update": 0}
    now = _now()
    for row in rows:
        payload = dict(row.evidence_payload or {})
        provenance = dict(payload.get("provenance") or {})
        if provenance.get("parser_version") == PRICE_PARSER_VERSION:
            continue
        name = _normalise_space(row.service_name).casefold()
        excerpt = _normalise_space(row.evidence_excerpt).casefold()
        decision = None
        reason = None
        if (name in {"ouf", "prices on request"}
                or "dignity funerals ltd" in name
                or name == "from from poa from poa"):
            decision = "rejected"
            reason = "Legacy parser misbound the displayed amount to a PDF price label, company footer or POA placeholder. The corrected position-aware parser has replaced or intentionally skipped this row."
        elif (re.fullmatch(r"trusted\s+(?:and\s+)?affordable(?:\s+£)?", name)
              or name == "total price"
              or name == "per day"
              or name == "crematorium"
              or name.startswith("* options available for an unattended cremation")
              or ("poa" in name and "prices starting from" in excerpt)):
            decision = "requires_update"
            reason = "Legacy parser did not establish a reliable service-to-price mapping. The corrected parser requires a labelled row/column match or an explicit adjacent service price; review the source before approval."
        if not decision:
            continue
        row.review_status = decision
        row.reviewed_by = "system:pricing-parser-v6-reconciliation"
        row.reviewed_at = now
        row.review_notes = reason
        provenance["verification_status"] = "rejected" if decision == "rejected" else "unverified"
        provenance["reconciliation_version"] = PRICE_PARSER_VERSION
        provenance["reconciliation_reason"] = reason
        payload["provenance"] = provenance
        row.evidence_payload = payload
        db.add(AuditEvent(
            entity_type="pricing_evidence",
            entity_id=row.id,
            action="legacy_price_evidence_reconciled",
            actor="system:pricing-parser-v6-reconciliation",
            detail={"review_status": decision, "candidate_id": candidate.id,
                    "parser_version": PRICE_PARSER_VERSION, "review_notes": reason},
        ))
        counts[decision] += 1
    return counts


@celery_app.task(
    bind=True,
    name="everguide.enrichment.extract_overture_candidate_prices",
    max_retries=2,
)
def enrich_overture_candidate_prices(self, candidate_id: int):
    """Extract explicit website prices into pending, visibly-unverified evidence."""
    if not settings.price_enrichment_enabled:
        return {"status": "disabled", "candidate_id": candidate_id}
    db = SessionLocal()
    try:
        candidate = db.get(OvertureCandidate, candidate_id)
        if not candidate:
            return {"status": "missing", "candidate_id": candidate_id}
        provider = db.get(Provider, candidate.provider_id) if candidate.provider_id else None
        from app.service_categories import OVERTURE_RELATED_TAXONOMIES
        if not provider or provider.provider_type not in (set(OVERTURE_IMPORT_SERVICE_TYPES.values()) - set(OVERTURE_RELATED_TAXONOMIES.values())):
            _set_candidate_pricing_status(
                db, candidate, "awaiting_provider",
                extra={"last_error": "The Overture candidate needs a linked funeral-director record before price evidence can be stored."},
            )
            db.commit()
            return {"status": "awaiting_provider", "candidate_id": candidate_id}
        evidence = dict(candidate.first_party_evidence or {})
        marker = dict(evidence.get(PRICING_ENRICHMENT_KEY) or {})
        if marker.get("status") not in {"queued", "failed"}:
            return {"status": "not_queued", "candidate_id": candidate_id, "queue_status": marker.get("status")}
        reconciled = _reconcile_legacy_price_artifacts(db, candidate, provider)
        attempt_count = int(marker.get("attempt_count") or 0) + 1
        _set_candidate_pricing_status(
            db, candidate, "in_progress",
            extra={"attempt_count": attempt_count, "started_at": _now().isoformat(),
                   "last_error": None, "legacy_evidence_reconciled": reconciled},
        )
        db.commit()

        raw = effective_overture_record(candidate)
        first_party_url = evidence.get("website_url")
        if not first_party_url:
            _set_candidate_pricing_status(
                db, candidate, "needs_source",
                extra={"last_error": "No verified provider-owned website URL is available; no price source was fetched."},
            )
            db.commit()
            return {"status": "needs_source", "candidate_id": candidate_id}

        # Re-check the Overture-supplied source and robots/HTTPS restrictions
        # immediately before price-page collection; a prior check is not permanent.
        verification = verify_candidate(str(first_party_url))
        extracted = (verification or {}).get("extracted_data")
        if (verification or {}).get("status") != "reachable" or not (verification or {}).get("robots_allowed"):
            _set_candidate_pricing_status(
                db, candidate, "blocked",
                extra={"last_error": "The provider website failed its current HTTPS, robots or reachability check."},
            )
            db.commit()
            return {"status": "blocked", "candidate_id": candidate_id}
        manual_approval = dict(evidence.get("enrichment_approval") or {})
        manually_approved = manual_approval.get("status") == "approved_by_reviewer"
        if _verified_site_has_explicit_branch_conflict(candidate, extracted) and not manually_approved:
            _set_candidate_pricing_status(
                db, candidate, "blocked",
                extra={"last_error": "The current website shows an explicit identity or location conflict at the Overture branch."},
            )
            db.commit()
            return {"status": "blocked", "candidate_id": candidate_id}

        source_permission, source_blocked = _overture_source_permission(
            db, provider, candidate, str(first_party_url)
        )
        if source_blocked:
            _set_candidate_pricing_status(
                db, candidate, "blocked",
                extra={"last_error": "A reviewer has blocked this source; Overture's default permission does not override an explicit block."},
            )
            db.commit()
            return {"status": "blocked", "candidate_id": candidate_id}

        source_url = str((verification or {}).get("final_url") or first_party_url)
        fetch_diagnostics = {}
        pages = _fetch_price_pages(
            source_url, settings.price_enrichment_max_pages, diagnostics=fetch_diagnostics,
        )
        if not pages:
            skipped = fetch_diagnostics.get("pages_skipped") or {}
            if (fetch_diagnostics.get("access_challenge_pages")
                    or skipped.get("robots_check_failed")
                    or skipped.get("robots_disallowed")
                    or skipped.get("http_401") or skipped.get("http_403")):
                _set_candidate_pricing_status(
                    db, candidate, "blocked",
                    extra={"pages_checked": fetch_diagnostics.get("pages_fetched", 0),
                           "fetch_diagnostics": fetch_diagnostics,
                           "last_error": "The source blocked automated access or robots.txt disallowed the requested pages; no access controls were bypassed."},
                )
                db.commit()
                return {"status": "blocked", "candidate_id": candidate_id,
                        "pages_checked": fetch_diagnostics.get("pages_fetched", 0)}
            if (skipped.get("response_size_limit")
                    or any(key.startswith("redirect") or key == "cross_domain_redirect" for key in skipped)
                    or any(key.startswith("http_") for key in skipped)):
                _set_candidate_pricing_status(
                    db, candidate, "failed",
                    extra={"pages_checked": fetch_diagnostics.get("pages_fetched", 0),
                           "fetch_diagnostics": fetch_diagnostics,
                           "last_error": "Some candidate pages could not be inspected within the bounded fetch policy; see fetch diagnostics."},
                )
                db.commit()
                return {"status": "failed", "candidate_id": candidate_id,
                        "pages_checked": fetch_diagnostics.get("pages_fetched", 0)}
            _set_candidate_pricing_status(
                db, candidate, "no_prices_found",
                extra={"pages_checked": fetch_diagnostics.get("pages_fetched", 0),
                       "fetch_diagnostics": fetch_diagnostics,
                       "last_error": "No explicit GBP prices were found on the fetched same-site HTML or text-based PDF pages."},
            )
            db.commit()
            return {"status": "no_prices_found", "candidate_id": candidate_id,
                    "pages_checked": fetch_diagnostics.get("pages_fetched", 0)}

        payload = _extract_rule_based_prices(pages)
        prices = _validate_extracted_prices(payload, pages)
        rejected_unrelated = 0
        persist_pages = pages
        if provider.provider_type in {'cemetery', 'crematorium', 'woodland_burial'}:
            relevant = [price for price in prices if _place_price_is_relevant(candidate, price, pages)]
            rejected_unrelated = len(prices) - len(relevant)
            prices = relevant
            accepted_pages = {(p.get('source_page_url'), p.get('source_page_number')) for p in prices}
            persist_pages = [page for page in pages if (page.get('url'), page.get('source_page_number')) in accepted_pages]
        created, already_present = _persist_extracted_prices(
            db, candidate, provider, persist_pages, prices,
            source_permission=source_permission,
        )
        pricing_status = 'review_required' if rejected_unrelated else ('completed' if prices else 'no_prices_found')
        _set_candidate_pricing_status(
            db, candidate, pricing_status,
            extra={
                "completed_at": _now().isoformat(),
                "pages_checked": fetch_diagnostics.get("pages_fetched", 0),
                "pages_with_explicit_prices": len(pages),
                "fetch_diagnostics": fetch_diagnostics,
                "prices_extracted": len(prices),
                "unmatched_prices_skipped": rejected_unrelated,
                "price_records_created": created,
                "price_records_already_present": already_present,
                "extraction_method": "deterministic_rules",
                "parser_version": PRICE_PARSER_VERSION,
                "last_error": ('Potential prices were skipped because the source page did not establish a place-specific burial or cremation fee.'
                               if rejected_unrelated else None if prices else 'No explicit GBP prices could be verified in the fetched page quotations.'),
            },
        )
        db.add(AuditEvent(
            entity_type="overture_candidate",
            entity_id=candidate.id,
            action="pricing_enrichment_completed",
            detail={
                "provider_id": provider.id,
                "branch_id": candidate.branch_id,
                "pages_checked": len(pages),
                "prices_extracted": len(prices),
                "price_records_created": created,
                "price_records_already_present": already_present,
                "verification_status": "automatic_or_pending_review",
                "extraction_method": "deterministic_rules",
            },
        ))
        db.commit()
        return {
            "status": pricing_status,
            "candidate_id": candidate_id,
            "pages_checked": fetch_diagnostics.get("pages_fetched", 0),
            "prices_extracted": len(prices),
            "price_records_created": created,
        }
    except Exception as exc:
        db.rollback()
        candidate = db.get(OvertureCandidate, candidate_id)
        if candidate:
            next_status = "failed" if self.request.retries >= self.max_retries else "queued"
            _set_candidate_pricing_status(
                db, candidate, next_status,
                extra={"last_error": f"{type(exc).__name__}: {str(exc)[:500]}"},
            )
            db.commit()
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))
        raise
    finally:
        db.close()
