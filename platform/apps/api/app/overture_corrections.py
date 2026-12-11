"""Apply verified field values without changing the source record."""
import json


def verified_location(candidate):
    corrections = getattr(candidate, "approved_corrections", None) or {}
    location = corrections.get("automatic_location") or {}
    if location.get("source_observation_id") != getattr(candidate, "source_observation_id", None):
        return {}
    values = location.get("values", {})
    if any(field in values and entry["value"] != values[field] for field, entry in corrections.get("fields", {}).items()):
        return {}
    return location


def effective_overture_record(candidate):
    raw = dict(candidate.raw_data or {})
    corrections = getattr(candidate, "approved_corrections", None) or {}
    values = dict(verified_location(candidate).get("values", {}))
    values.update({field: decision["value"] for field, decision in corrections.get("fields", {}).items()})
    raw.update(values)

    # Nested Overture address fields normally take precedence over flat fields.
    if "address_line_1" in values or "town_city" in values:
        addresses = raw.get("addresses_json")
        if isinstance(addresses, str):
            try:
                addresses = json.loads(addresses)
            except ValueError:
                addresses = None
        addresses = list(addresses) if isinstance(addresses, list) else []
        address = dict(addresses[0]) if addresses and isinstance(addresses[0], dict) else {}
        if "address_line_1" in values:
            address["street"] = raw["address"] = values["address_line_1"]
        if "town_city" in values:
            address["locality"] = values["town_city"]
        raw["addresses_json"] = [address, *addresses[1:]]
    return raw
