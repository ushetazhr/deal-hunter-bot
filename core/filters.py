"""Indonesian price parsing and the 4-stage listing quality filter."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Union

# ---------------------------------------------------------------------------
# Price parsing
# ---------------------------------------------------------------------------

# Informal suffixes commonly used on Indonesian social media listings.
_MULTIPLIER_SUFFIXES: dict[str, int] = {
    "jt": 1_000_000,
    "juta": 1_000_000,
    "miliar": 1_000_000_000,
    "k": 1_000,
    "rb": 1_000,
    "ribu": 1_000,
}

# ``Rp 1.850.000`` (dot = thousand separator, Indonesian style) and the
# US style ``Rp1,850,000``. A naive ``\b`` before the digits fails right
# after ``Rp`` (letter -> digit is not always a word boundary in the
# middle of a number), so these patterns use a negative lookbehind for a
# preceding digit/separator plus an optional explicit ``Rp`` prefix.
_RP_DOTTED_RE = re.compile(r"(?<![\d.,])(?:Rp\s*)?\d{1,3}(?:\.\d{3})+(?:,\d+)?\b")
_RP_US_RE = re.compile(r"(?<![\d.,])(?:Rp\s*)?\d{1,3}(?:,\d{3})+\b")
# ``1.85jt`` / ``1,9 juta`` / ``1850k``.
_SUFFIXED_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(jt|juta|miliar|ribu|rb|k)\b",
    re.IGNORECASE,
)
# ``Rp1,850,000`` or bare ``1850000`` plain integers.
_PLAIN_INT_RE = re.compile(r"\b\d{4,}\b")


def _parse_separator_number(raw: str) -> float | None:
    """Parse numbers in Indonesian or US separator style."""
    raw = raw.strip()
    if not raw:
        return None

    has_dot = "." in raw
    has_comma = "," in raw

    if has_dot and has_comma:
        # The last separator is the decimal separator.
        if raw.rfind(",") > raw.rfind("."):
            cleaned = raw.replace(".", "").replace(",", ".")
        else:
            cleaned = raw.replace(",", "")
    elif has_dot:
        parts = raw.split(".")
        if all(len(part) == 3 for part in parts[1:]):
            cleaned = raw.replace(".", "")  # 1.850.000 -> 1850000
        else:
            cleaned = raw  # 1.85 -> 1.85
    elif has_comma:
        parts = raw.split(",")
        if all(len(part) == 3 for part in parts[1:]):
            cleaned = raw.replace(",", "")  # 1,850,000 -> 1850000
        else:
            cleaned = raw.replace(",", ".")  # 1,9 -> 1.9
    else:
        cleaned = raw

    try:
        return float(cleaned)
    except ValueError:
        return None


def extract_indonesian_price(text: str) -> int:
    """Extract a price in Rupiah from free-form marketplace text.

    Handles formatted prices (``Rp 1.850.000``, ``Rp1,850,000``, ``1850000``)
    and informal ones (``1.85jt``, ``1,9 juta``, ``1850k``, ``1.750rb``).

    A suffixed candidate is preferred over a bare formatted one because a
    suffix disambiguates intent (and avoids unit sizes stored in the title).
    Returns ``0`` when no valid price is found.
    """
    if not text:
        return 0

    candidates: list[tuple[int, int]] = []  # (value, priority)

    for match in _SUFFIXED_RE.finditer(text):
        number = _parse_separator_number(match.group(1))
        if number is None:
            continue
        multiplier = _MULTIPLIER_SUFFIXES[match.group(2).lower()]
        value = int(round(number * multiplier))
        if value >= 1000:
            candidates.append((value, 3))

    for match in _RP_DOTTED_RE.finditer(text):
        # group(0) may include a leading "Rp"; strip it before parsing.
        raw = match.group(0)
        if raw[:2].lower() == "rp":
            raw = raw[2:].lstrip()
        number = _parse_separator_number(raw)
        if number is None:
            continue
        value = int(number)
        if value >= 10000:
            candidates.append((value, 2))

    for match in _RP_US_RE.finditer(text):
        if match.start() > 0 and text[match.start() - 1] == ".":
            continue  # tail of a dotted candidate already handled above
        raw = match.group(0)
        if raw[:2].lower() == "rp":
            raw = raw[2:].lstrip()
        number = _parse_separator_number(raw)
        if number is None:
            continue
        value = int(number)
        if value >= 10000:
            candidates.append((value, 2))

    for match in _PLAIN_INT_RE.finditer(text):
        value = int(match.group(0))
        if value >= 10000:
            candidates.append((value, 1))

    if not candidates:
        return 0

    candidates.sort(key=lambda item: item[1], reverse=True)
    return candidates[0][0]


# ---------------------------------------------------------------------------
# 4-stage listing evaluation
# ---------------------------------------------------------------------------


def _coerce_str_list(value: Union[str, Sequence[str], Iterable[str], None]) -> list[str]:
    """Normalise rule fields stored as JSON text or real sequences."""
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return [stripped]
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
        return [str(parsed)]
    return [str(item) for item in value]


def _seller_blocked_keys(
    seller_key: Union[str, Sequence[str], Iterable[str], None],
) -> set[str]:
    if seller_key is None:
        return set()
    if isinstance(seller_key, str):
        return {seller_key.strip().lower()} if seller_key.strip() else set()
    return {str(item).strip().lower() for item in seller_key}


def evaluate_listing(
    listing: Any,
    rule: Mapping[str, Any] | Any,
    blocked_sellers: Union[str, Sequence[str], Iterable[str], None],
) -> bool:
    """Return True when ``listing`` passes all four filter stages.

    1. Seller gate: seller (``{platform}:{name_lower}`` or bare name) must
       not be in ``blocked_sellers``.
    2. Keyword gate: a rule keyword appears (case-insensitive substring) in
       the title or description.
    3. Price guardrails: ``min_price <= price <= max_price``; a price of 0
       is rejected unless the rule explicitly sets ``allow_zero_price``.
    4. Blacklist gate: none of the blacklist words appear in the title or
       description.
    """
    def field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    # Stage 1 - blocked seller.
    blocked_keys = _seller_blocked_keys(blocked_sellers)
    seller_name = str(field(listing, "seller_name", "") or "")
    platform = str(field(listing, "platform", "") or "").strip().lower()
    seller_lower = seller_name.strip().lower()
    if seller_lower:
        if seller_lower in blocked_keys:
            return False
        if platform and f"{platform}:{seller_lower}" in blocked_keys:
            return False

    title = str(field(listing, "title", "") or "")
    description = str(field(listing, "raw_description", "") or "")
    # Scrapers may also expose the text under shorter attribute names.
    if not description:
        description = str(field(listing, "description", "") or "")

    haystack = f"{title}\n{description}".lower()

    # Stage 2 - positive keyword match.
    keywords = [kw.lower() for kw in _coerce_str_list(field(rule, "keywords", []))]
    if keywords and not any(kw in haystack for kw in keywords if kw):
        return False

    # Stage 3 - price guardrails.
    try:
        price = int(field(listing, "price", 0) or 0)
    except (TypeError, ValueError):
        price = 0
    try:
        min_price = int(field(rule, "min_price", 0) or 0)
    except (TypeError, ValueError):
        min_price = 0
    try:
        max_price = int(field(rule, "max_price", 0) or 0)
    except (TypeError, ValueError):
        max_price = 0

    if price == 0:
        allow_zero = field(rule, "allow_zero_price", False)
        if not allow_zero:
            return False
    elif price < min_price:
        return False
    if max_price > 0 and price > max_price:
        return False

    # Stage 4 - blacklist terms.
    blacklist = [word.lower() for word in _coerce_str_list(field(rule, "blacklist", []))]
    for word in blacklist:
        if word and word in haystack:
            return False

    return True
