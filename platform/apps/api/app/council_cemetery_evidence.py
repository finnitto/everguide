"""Extract bounded municipal cemetery evidence without conflating nearby entries."""
import html
import re
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError


def _plain(markup):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def active_cemetery_entries(markup, extract_entries):
    """Use council operation statements and named entries from the same section."""
    clean = re.sub(r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>", " ", markup, flags=re.I | re.S)
    sections = re.split(r"(<h[12]\b[^>]*>.*?</h[12]\s*>)", clean, flags=re.I | re.S)
    active = []
    for index in range(1, len(sections) - 1, 2):
        if not re.fullmatch(r"cemeteries", _plain(sections[index]), re.I):
            continue
        content = sections[index + 1]
        intro = _plain(re.split(r"<h[3-6]\b|<table\b|<ul\b", content, maxsplit=1, flags=re.I)[0]).lower()
        council_operates = re.search(r"\b(?:we maintain|we manage|we operate|the council (?:maintains|manages|operates))\b.{0,50}\bcemeteries\b", intro)
        current_burials = "currently in use for burials" in intro and re.search(r"bereavement services of .+ council", intro)
        if not (council_operates or current_burials):
            continue
        for entry in extract_entries(content):
            name = entry["name"].lower()
            detail = entry.get("address_text", "").lower()
            if not re.search(r"\b(?:closed|historic|archaeological)\s+(?:cemetery|burial ground|site)\b|"
                             r"closed to (?:burials|new graves)|no longer possible to purchase a new grave", name + " " + detail):
                active.append(entry)
    return active


def _address_entry(name, address, postcode=""):
    return {"name": name[:240], "postcode": postcode, "address_text": address[:300],
            "source_type": "council_cemetery_document"}


def cemetery_document_entries(body):
    """Read address rows and the addressed cemetery on a regulations cover page."""
    if not body.startswith(b"%PDF-") or len(body) > 1_000_000:
        return []
    entries = []
    try:
        reader = PdfReader(BytesIO(body), strict=True)
        if reader.is_encrypted or len(reader.pages) > 30:
            return []
        for index, page in enumerate(reader.pages[:4]):
            # Bound decompressed content before PDF text extraction.
            content = page.get_contents()
            if content is None or len(content.get_data()) > 2_000_000:
                continue
            lines = [line.strip() for line in page.extract_text(extraction_mode="layout")[:40_000].splitlines() if line.strip()]
            for position, line in enumerate(lines):
                if not re.fullmatch(r"cemeteries|cemetery locations", line, re.I):
                    continue
                for row in lines[position + 1:position + 21]:
                    cells = re.split(r"\s{3,}", row, maxsplit=1)
                    if len(cells) != 2 or not re.search(r"\b(?:street|road|lane|avenue|way|drive)\b", cells[1], re.I):
                        break
                    postcode = re.search(r"\b([A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})\b", cells[1], re.I)
                    entries.append(_address_entry(cells[0], cells[1], postcode[0] if postcode else ""))
            if index == 0 and any(re.search(r"\bregulations\b", line, re.I) for line in lines[:12]):
                for name, street, town, postcode in zip(lines, lines[1:], lines[2:], lines[3:]):
                    if (re.search(r"\b(?:cemetery|burial ground)$", name, re.I)
                            and re.search(r"\b(?:street|road|lane|avenue|way|drive)$", street, re.I)
                            and re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}", postcode, re.I)):
                        entries.append(_address_entry(name, f"{street}, {town}", postcode))
    except (OSError, ValueError, PdfReadError, TypeError):
        return []
    return entries[:30]
