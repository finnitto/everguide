"""Public service categories kept separate from funeral-director search."""

SERVICE_CATEGORIES = {
    "direct_cremation": "Direct cremation providers",
    "cemetery": "Cemeteries and burial grounds",
    "woodland_burial": "Woodland and natural burial grounds",
    "crematorium": "Crematoria",
    "memorial_provider": "Memorial masons and providers",
    "celebrant": "Celebrants",
    "florist": "Florists",
    "stationery": "Printers and stationers",
    "caterer": "Caterers",
    "musician": "Musicians",
    "audio_visual": "Audio, visual and livestreaming",
    "hospitality_venue": "Hospitality venues",
    "transport": "Transport providers",
    "repatriation": "Repatriation specialists",
    "online_memorial": "Online memorial platforms",
}

# A registered business uses the same public category as an imported one.
REGISTRATION_TO_DIRECTORY = {**{key: key for key in SERVICE_CATEGORIES}, "memorial_mason": "memorial_provider"}

# Exact primary taxonomy values observed in the read-only Overture pilot.
# General service categories do not imply funeral-specific experience.
OVERTURE_RELATED_TAXONOMIES = {
    "florist": "florist",
    "printing_service": "stationery",
    "commercial_printer": "stationery",
    "caterer": "caterer",
    "musician": "musician",
    "event_technology_service": "audio_visual",
    "b2b_audio_visual_production": "audio_visual",
}


def pilot_category_name_supported(category: str, name: str) -> bool:
    """Conservative corroboration for the first bounded directory pilot.

    This is a publication signal only; a negative result is a review hold,
    not a claim that the business does not provide the service.
    """
    import re
    text = str(name or "").lower()
    if category == "stationery" and re.search(r"\b(?:car|vehicle|van|lorry|truck)\b.*\b(?:wrap|graphics?)\b", text):
        return False
    patterns = {
        "florist": r"\b(?:florist(?:ry|s)?|flowers?|floral|petals?)\b",
        "stationery": r"\b(?:print(?:ers?|ing)?|stationer(?:y|s)?|press)\b",
        "caterer": r"\bcater(?:er|ers|ing)\b",
        "musician": r"\b(?:musician|singer|pianist|organist|band)\b",
        "audio_visual": r"\b(?:audio|visual|livestream(?:ing)?|sound|videograph(?:y|er))\b",
    }
    return bool(category in patterns and re.search(patterns[category], text))
