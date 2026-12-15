"""Discover named venue points from published local authority GIS resources."""

import hashlib
import json
import math
import re
from collections import defaultdict
from functools import lru_cache
from http.client import HTTPException as HTTPTransportError
from urllib.parse import urlencode, urlsplit, urlunsplit

from pyproj import Transformer
from shapely.errors import GEOSException
from shapely.geometry import shape
from shapely.ops import transform

from app.candidate_quality import normalise_text
from app.council_venues import council_host, venue_name_key
from app.website_checks import _get_with_safe_redirects

CATALOGUE = "https://ckan.publishing.service.gov.uk/api/3/action/package_search"
VENUE_DATASET = re.compile(r"cemeter|crematori|burial.ground", re.I)
LAYER_PATH = re.compile(r"/(?:FeatureServer|MapServer)/\d+/?$", re.I)
ITEM_PATH = re.compile(r"/sharing/rest/content/items/([a-f0-9]{32})$")
SERVICE_PATH = re.compile(r"/(?:FeatureServer|MapServer)/?$", re.I)
MAX_RESOURCES = 8


def _read_json(url):
    status, _, body, final, _, issue = _get_with_safe_redirects(url, 5_000_000, 2)
    if status != 200 or issue:
        raise ValueError("The public GIS resource did not return data.")
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError("Expected a GIS or catalogue object.")
    return value, final, hashlib.sha256(body).hexdigest()


def _publisher_key(name):
    return re.sub(r"\b(?:metropolitan|borough|city|district|county|council|of|the|london)\b", "",
                  normalise_text(name)).replace(" ", "")


def _resource(url, council, fmt=""):
    parts = urlsplit(url)
    domain = parts.hostname or ""
    if parts.scheme not in ("http", "https") or parts.username or parts.password or parts.port not in (None, 443):
        return None
    same_authority = domain == council or domain.endswith("." + council)
    arcgis = domain.endswith(".arcgis.com")
    hub_layer = re.search(r"/datasets/([a-f0-9]{32})_(\d+)(?:/explore)?/?$", parts.path)
    if arcgis and hub_layer:
        item, layer = hub_layer.groups()
        return f"https://www.arcgis.com/sharing/rest/content/items/{item}?f=json&layer={layer}"
    if not (same_authority or arcgis):
        return None
    if SERVICE_PATH.search(parts.path):
        return urlunsplit(("https", domain, parts.path.rstrip("/"), "f=json", ""))
    if LAYER_PATH.search(parts.path):
        params = urlencode(dict(where="1=1", outFields="*", outSR=4326, f="geojson", resultRecordCount=300))
        return urlunsplit(("https", domain, parts.path.rstrip("/") + "/query", params, ""))
    if fmt.casefold() in {"json", "geojson"} or parts.path.lower().endswith((".geojson", ".json")):
        return urlunsplit(("https", domain, parts.path, parts.query, ""))
    return None


def council_gis_catalogue(*, read_json=_read_json):
    """Find venue datasets in the government catalogue, indexed by publisher."""
    index = defaultdict(list)
    for term in ("cemeteries", "crematorium", "burial grounds"):
        payload, _, _ = read_json(CATALOGUE + "?" + urlencode({"q": f'title:"{term}"', "rows": 100}))
        for item in payload.get("result", {}).get("results", []):
            title = item.get("title", "")
            if not VENUE_DATASET.search(title) or re.search(r"furniture|structures|buildings|records|hectares", title, re.I):
                continue
            publisher = _publisher_key((item.get("organization") or {}).get("title") or "")
            if publisher:
                index[publisher].extend(item.get("resources") or [])
    return index


@lru_cache(maxsize=1)
def _british_grid():
    return Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)


def _boundary_position(geometry, grid):
    """Choose an interior site position and keep the exact feature fingerprint."""
    try:
        footprint = shape(geometry)
        if footprint.is_empty or not footprint.is_valid or footprint.area <= 0:
            return {}
        if grid:
            footprint = transform(_british_grid().transform, footprint)
        if not footprint.is_valid or not all(math.isfinite(value) for value in footprint.bounds):
            return {}
        west, south, east, north = footprint.bounds
        if not (-7 < west <= east < 3 and 49 < south <= north < 56):
            return {}
        position = footprint.representative_point()
        if not footprint.contains(position):
            return {}
    except (GEOSException, ValueError, TypeError, IndexError, OverflowError):
        return {}
    return {
        "longitude": position.x, "latitude": position.y, "geometry_type": footprint.geom_type,
        "boundary_sha256": hashlib.sha256(footprint.normalize().wkb).hexdigest(),
    }


def _features(data, source, digest):
    if data.get("type") != "FeatureCollection" or data.get("exceededTransferLimit") is True:
        raise ValueError("The resource did not return a complete GeoJSON feature collection.")
    crs = ((data.get("crs") or {}).get("properties") or {}).get("name") or "EPSG:4326"
    grid = crs.upper() in {"EPSG:27700", "URN:OGC:DEF:CRS:EPSG::27700"}
    if not grid and crs.upper() not in {"EPSG:4326", "URN:OGC:DEF:CRS:EPSG::4326", "URN:OGC:DEF:CRS:OGC:1.3:CRS84", "OGC:CRS84"}:
        raise ValueError("The GIS coordinate reference system is unsupported.")
    features = data.get("features")
    if not isinstance(features, list) or len(features) >= 300:
        raise ValueError("The GIS feed is missing features or may be truncated.")
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
            continue
        properties = {normalise_text(key): value for key, value in (feature.get("properties") or {}).items()}
        name = next((properties.get(field) for field in ("name", "cemetery name", "cemetery", "site name", "site_name")
                     if isinstance(properties.get(field), str) and properties[field].strip()), "")
        address = next((properties.get(field) for field in ("address", "site address", "location")
                        if isinstance(properties.get(field), str) and properties[field].strip()), "")
        geometry = feature.get("geometry") or {}
        if not isinstance(geometry, dict):
            continue
        coordinates = geometry.get("coordinates") or []
        detail_url = next((properties.get(field) for field in ("information", "website", "url", "link")
                           if isinstance(properties.get(field), str)), "")
        if not name or not venue_name_key(name):
            continue
        record = {"name": name, "address": address, "url": source, "sha256": digest, "detail_url": detail_url}
        if geometry.get("type") in {"Polygon", "MultiPolygon"}:
            record.update(_boundary_position(geometry, grid))
            yield record
            continue
        if (not address or geometry.get("type") != "Point" or len(coordinates) < 2
                or not all(type(number) in (float, int) and math.isfinite(number) for number in coordinates[:2])):
            yield record
            continue
        lon, lat = _british_grid().transform(*coordinates[:2]) if grid else coordinates[:2]
        if -7 < lon < 3 and 49 < lat < 56:
            record.update(longitude=lon, latitude=lat)
        yield record


def load_council_gis(authority, pages, catalogue, diagnostics, *, read_json=_read_json, checked=None):
    domain = ".".join(council_host(authority["root"]).split(".")[-3:])
    resources = []
    for page in pages:
        for link in page.get("council_gis_links", []):
            if url := _resource(link, domain):
                resources.append(url)
    for item in catalogue.get(_publisher_key(authority.get("name", "")), []):
        if url := _resource(item.get("url") or "", domain, item.get("format") or ""):
            resources.append(url)
    points = defaultdict(list)
    if checked is None:
        checked = set()
    queue = list(dict.fromkeys(resources))
    while queue and len(checked) < MAX_RESOURCES:
        url = queue.pop(0)
        if url in checked:
            continue
        checked.add(url)
        diagnostics["gis_resources_checked"] += 1
        try:
            data, final, digest = read_json(url)
            if ITEM_PATH.fullmatch(urlsplit(url).path):
                if data.get("access") != "public" or not VENUE_DATASET.search(data.get("title") or ""):
                    raise ValueError("The ArcGIS item is not a public venue inventory.")
                endpoint = data.get("url") or ""
                if SERVICE_PATH.search(urlsplit(endpoint).path):
                    layer = urlsplit(url).query.rsplit("layer=", 1)[-1]
                    endpoint = endpoint.split("?", 1)[0].rstrip("/") + "/" + layer
                if resource := _resource(endpoint, domain):
                    if resource not in checked:
                        queue.insert(0, resource)
                continue
            if SERVICE_PATH.search(urlsplit(final).path):
                for layer in data.get("layers", []):
                    if (isinstance(layer, dict) and type(layer.get("id")) is int and VENUE_DATASET.search(layer.get("name") or "")
                            and not re.search(r"grave|plot|memorial|furniture|structure|building", layer["name"], re.I)):
                        target = final.split("?", 1)[0].rstrip("/") + f'/{layer["id"]}'
                        if endpoint := _resource(target, domain):
                            queue.insert(0, endpoint)
                continue
            records = list(_features(data, final, digest))
        except (ValueError, OSError, HTTPTransportError):
            diagnostics["gis_resource_unavailable_or_unsupported"] += 1
            continue
        if not records:
            diagnostics["gis_resource_without_named_venues"] += 1
        for point in records:
            points[venue_name_key(point["name"])].append(point)
    return points


def matching_council_gis(points, name, street, town, *, named_official_address=False):
    candidates = []
    for point in points.get(venue_name_key(name), []):
        address = f" {normalise_text(point['address'])} "
        gis_street = normalise_text(point["address"].split(",")[0])
        corroborates_address = gis_street == normalise_text(street) and f" {normalise_text(town)} " in address
        corroborates_named_site = (
            named_official_address and point.get("boundary_sha256") and not point["address"].strip()
            and normalise_text(point["name"]) == normalise_text(name)
        )
        if "latitude" in point and (corroborates_address or corroborates_named_site):
            candidates.append(point)
    identities = {(point["latitude"], point["longitude"], point.get("boundary_sha256")) for point in candidates}
    return (candidates[0] if len(identities) == 1 else None), len(identities)
