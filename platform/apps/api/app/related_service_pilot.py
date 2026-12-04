"""Read-only Overture place-lead coverage pilot; no candidates are imported.

Example: python -m app.related_service_pilot --release 2026-11-18.0 \
    --bbox 0.20 51.42 0.57 51.59
Bounding boxes are not administrative boundaries. Counts are leads, not
verified services, businesses approved for publication or completeness rates.
"""
import argparse
import json
import re
from collections import Counter, defaultdict

from app.candidate_quality import is_valid_uk_postcode
from app.overture_approval import _source_licences
from app.overture_feed import PLACES_S3_TEMPLATE, _first_value, _json_value

SIGNALS = {
    "florist": r"florist|floral|flowers?",
    "printing_stationery": r"print(?:ing|er|ers)?|stationer",
    "memorial_masonry": r"memorial|headstone|stonemason|stone_mason|monumental_mason",
    "cemetery_burial": r"cemeter|graveyard|burial_ground|woodland_burial",
    "crematorium": r"cremator",
    "catering_venues": r"cater(?:er|ing)|banquet|function_room",
    "musician_av": r"musician|live_?stream|audio_visual|event_technology",
    "repatriation": r"repatriation|international_funeral",
}


def assess_rows(rows):
    counts = defaultdict(Counter)
    samples = defaultdict(list)
    for name, category, addresses_json, websites_json, sources_json in rows:
        addresses = _json_value(addresses_json, [])
        websites = _json_value(websites_json, [])
        source_ok, _ = _source_licences(_json_value(sources_json, []))
        address_list = addresses if isinstance(addresses, list) else [addresses]
        postcode = next((str(a.get("postcode") or a.get("postal_code") or "") for a in address_list if isinstance(a, dict) and (a.get("postcode") or a.get("postal_code"))), "")
        text = f"{name or ''} {category or ''}".lower().replace(" ", "_")
        for group, pattern in SIGNALS.items():
            if not re.search(pattern, text):
                continue
            count = counts[group]; count["leads"] += 1
            count["named"] += bool(str(name or "").strip())
            count["valid_uk_postcode"] += is_valid_uk_postcode(postcode)
            count["website_present"] += bool(_first_value(websites, ("value", "url")))
            count["recognised_source_licences"] += source_ok
            if len(samples[group]) < 5:
                samples[group].append({"name": name, "taxonomy_primary": category, "postcode": postcode})
    metrics = ("leads", "named", "valid_uk_postcode", "website_present", "recognised_source_licences")
    return {group: {**{key: counts[group][key] for key in metrics}, "samples": samples[group]} for group in SIGNALS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, help="Overture release, e.g. 2026-11-18.0")
    parser.add_argument("--thurrock", action="store_true", help="Filter point locations against the official ONS Thurrock boundary")
    parser.add_argument("--bbox", required=True, nargs=4, type=float, metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"))
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", args.release):
        parser.error("Invalid release identifier")
    min_lon, min_lat, max_lon, max_lat = args.bbox
    if not (-9 <= min_lon < max_lon <= 2 and 49 <= min_lat < max_lat <= 61 and max_lon-min_lon <= 1 and max_lat-min_lat <= 1):
        parser.error("Choose a bounded UK pilot area, no wider or taller than one degree")
    import duckdb
    connection = duckdb.connect(database=":memory:")
    try:
        connection.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2'; SET enable_progress_bar=false")
        if args.thurrock:
            connection.execute("INSTALL spatial; LOAD spatial")
            from app.overture_tasks import _fetch_ons_geometry, _inside_boundary
            boundary = _fetch_ons_geometry()
        pattern = "|".join(f"(?:{p})" for p in SIGNALS.values())
        query = """SELECT names.primary, taxonomy.primary, to_json(addresses), to_json(websites), to_json(sources)""" + (", ST_X(geometry), ST_Y(geometry)" if args.thurrock else "") + """
                   FROM read_parquet(?, hive_partitioning=true)
                   WHERE bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?
                   AND regexp_matches(lower(replace(coalesce(names.primary,'') || ' ' || coalesce(taxonomy.primary,''),' ','_')), ?)"""
        cursor = connection.execute(query, [PLACES_S3_TEMPLATE.format(release=args.release), max_lon, min_lon, max_lat, min_lat, pattern])
        rows = cursor.fetchall()
        if args.thurrock:
            rows = [row[:5] for row in rows if _inside_boundary(boundary, row[5], row[6]) is True]
        distributions = {group: dict(Counter(str(row[1] or "unknown") for row in rows if re.search(pattern, f"{row[0] or ''} {row[1] or ''}".lower().replace(" ", "_"))).most_common()) for group, pattern in SIGNALS.items()}
        report = {"release": args.release, "bbox": args.bbox, "scope": "Bounding-box leads within the ONS Thurrock boundary; not verified" if args.thurrock else "Bounding-box leads; not an administrative-boundary or quality assessment", "primary_taxonomies": distributions, "categories": assess_rows(rows)}
        print(json.dumps(report, indent=2, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
