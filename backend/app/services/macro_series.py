"""Named external benchmarks shared by price, news and signal matching."""
import re

SERIES = {
    "DCOILWTICO": ("WTI crude oil", "USD/barrel"),
    "DCOILBRENTEU": ("Brent crude oil", "USD/barrel"),
    "DFII10": ("US 10-year real yield", "%"),
    "PCEPILFE": ("US core PCE inflation, year over year", "%"),
}


def is_macro_signal(signal: dict) -> bool:
    return signal.get("signal_type") == "macro_series_change" or (
        signal.get("signal_type") == "price_move" and signal.get("entity_type") in {"commodity", "macro_series", "benchmark"}
    )


def series_for_signal(signal: dict) -> str | None:
    """Resolve only a specific benchmark, never infer WTI from 'oil' or the user's prose."""
    if not is_macro_signal(signal):
        return None
    metric = str(signal.get("metric") or "").upper()
    text = " ".join(str(signal.get(key) or "") for key in ("metric", "entity_name", "label"))
    text = re.sub("[^a-z0-9]+", " ", text.lower())
    if re.search(
        r"\b(spreads?|ratio|versus|vs|minus|futures?|inventories|inventory|production|volatility|"
        r"mom|m m|qoq|q q|monthly change|month over month|quarter over quarter|index level)\b", text,
    ):
        return None
    matches = {metric} if metric in SERIES else set()
    if re.search(r"\b(wti|west texas intermediate)\b", text):
        matches.add("DCOILWTICO")
    if re.search(r"\bbrent\b", text):
        matches.add("DCOILBRENTEU")
    if re.search(r"\b(10|ten) ?(year|yr|y)\b", text) and re.search(r"\b(tips|real yield)\b", text):
        matches.add("DFII10")
    if re.search(r"\bcore (pce|personal consumption expenditures)\b", text):
        matches.add("PCEPILFE")
    return matches.pop() if len(matches) == 1 else None


# A search hit or a related-ticker tag alone is not evidence. For example, WTI
# is also a stock ticker. Require the named benchmark in the headline itself.
DRIVER_NEWS = {
    "DCOILWTICO": ("WTI", r"(?=.*\b(?:crude|oil|barrel|futures)\b).*\b(?:WTI|West Texas Intermediate)\b"),
    "DCOILBRENTEU": ("Brent crude", r"(?=.*\b(?:crude|oil|barrel|futures)\b).*\bBrent\b"),
    "DFII10": ("real yields", r"(?=.*\b10[- ]?(?:year|yr|y)\b).*\b(?:real yields?|TIPS yields?)\b"),
    "PCEPILFE": ("core PCE", r".*\bcore (?:PCE|personal consumption expenditures)\b"),
}


def mentions_series(series: str, text: str) -> bool:
    return bool(re.match(DRIVER_NEWS[series][1], text, re.I | re.S))


def signal_fields(signal, entity) -> dict[str, str]:
    # Older fallback price watches could be attached to a commodity. They
    # always refer to the holding's own quote, regardless of the parent entity.
    floor = (getattr(signal, "raw_extraction_json", None) or {}).get("source") == "floor"
    config = getattr(signal, "signal_config_json", None) or {}
    return {
        "signal_type": getattr(signal, "signal_type", ""),
        "label": (getattr(signal, "signal_label", None) or "").strip() or getattr(entity, "entity_name", "") or "",
        "entity_type": "held_company" if floor else getattr(entity, "entity_type", "") or "",
        **({"source": "floor"} if floor else {}),
        "entity_name": getattr(entity, "entity_name", "") or "",
        **{key: str(config[key]) for key in ("metric", "operator", "threshold", "threshold_pct")
           if config.get(key) is not None},
    }


def watched_series(claims: list) -> dict[str, str]:
    """Resolve from the loaded entity tree, never the detached signal.entity."""
    result = {}
    for claim in claims:
        for entity in getattr(claim, "entities", []) or []:
            for signal in getattr(entity, "signals", []) or []:
                if not getattr(signal, "active", False) or getattr(signal, "signal_type", None) not in {"price_move", "macro_series_change"}:
                    continue
                series = series_for_signal(signal_fields(signal, entity))
                if series:
                    result[str(signal.id)] = series
    return result
