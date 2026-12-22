"""Convert provider quote units before storing or comparing per-share amounts."""


def _in_pence(code: str | None) -> bool:
    # Case matters: GBp is pence; GBP is pounds. Some feeds use GBX instead.
    raw = code.strip() if isinstance(code, str) else ""
    return raw == "GBp" or raw.upper() == "GBX"


def normalize_currency(code: str | None) -> str | None:
    if _in_pence(code):
        return "GBP"
    raw = code.strip() if isinstance(code, str) else ""
    return raw.upper() if len(raw) == 3 and raw.isascii() and raw.isalpha() else None


def major_units(price: float, raw_currency: str | None) -> float:
    """Use the original quote unit, not the already-normalized currency."""
    return price / 100 if _in_pence(raw_currency) else price


def same_quote_unit(first: str, second: str | None) -> bool:
    """GBX and GBp are interchangeable, but GBP is not."""
    return normalize_currency(first) == normalize_currency(second) and _in_pence(first) == _in_pence(second)
