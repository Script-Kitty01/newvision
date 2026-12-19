"""Live Lenskart website/Juno API scraper for Kids, Contact Lenses, and Specialty Eyewear.

Uses curl_cffi (Chrome TLS impersonation) to fetch real-time product listings from
Lenskart's public Juno category endpoints (plus dynamic search-page category resolution),
normalizes them into EyewearProduct objects, caches responses briefly in memory (TTL),
and applies deterministic optical/Rx filtering.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Literal
from urllib.parse import quote_plus

import httpx

from .contracts import (
    EyewearProduct,
    PrescriptionProfile,
    SearchCatalogResult,
)
from .eyewear_rules import (
    estimate_frame_weight,
    extract_rx_metrics,
    normalize_brand_family,
    normalize_color,
)

try:
    from curl_cffi import requests as cffi_requests  # type: ignore[import-not-found]
except ImportError:
    cffi_requests = None

logger = logging.getLogger(__name__)

JUNO_CATEGORY_URL = "https://api-gateway.juno.lenskart.com/v2/products/category/{category_id}"
LENSKART_SEARCH_URL = "https://www.lenskart.com/search"
CACHE_TTL_SECONDS = 900  # 15 minutes

# Verified live Lenskart Juno category IDs
KIDS_CATEGORIES: dict[str, int] = {
    "2-5 yrs": 8708,
    "5-8 yrs": 8709,
    "8-12 yrs": 8710,
    "best_sellers": 11261,
    "sunglasses": 4025,
    "computer": 8422,
}

CONTACT_LENS_CATEGORIES: dict[str, int] = {
    "clear": 16531,
    "toric": 16522,
    "multifocal": 16523,
    "daily": 16607,
    "monthly": 16609,
    "colored_power": 16584,
    "colored_zero": 16612,
}

SPECIALTY_CATEGORIES: dict[str, int] = {
    "swimming_goggles": 7477,
    "safety_goggles": 8413,
    "reading_glasses": 2596,
    "computer_glasses": 8427,
    "sports": 13441,
    "power_sunglasses": 3426,
    "clip_on": 32221,
    "polarized_sunglasses": 3221,
}

_SPECIALTY_QUERY_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (
        "swimming_goggles",
        (r"\bswim(?:ming|mer)?\b", r"\bpool\s+goggles?\b", r"\baqua\s+goggles?\b"),
    ),
    (
        "safety_goggles",
        (
            r"\bsafety\s+(?:glasses|goggles|eyewear)\b",
            r"\bprotective\s+(?:glasses|goggles|eyewear)\b",
            r"\bansi\b",
            r"\bz87(?:\.1)?\b",
            r"\blab\s+goggles?\b",
            r"\bindustrial\s+safety\b",
            r"\bchemical\s+splash\b",
        ),
    ),
    (
        "reading_glasses",
        (r"\breading\s+(?:glasses|eyeglasses|specs)\b", r"\breaders\b", r"\bprefitted\b"),
    ),
    (
        "computer_glasses",
        (
            r"\bzero[\s-]*power\s+(?:computer|screen|blu|blue)\b",
            r"\bcomputer\s+glasses\b",
            r"\bscreen\s+glasses\b",
            r"\bblu\s+screen\b",
        ),
    ),
    (
        "sports",
        (r"\bsports?\s+(?:glasses|goggles|sunglasses|eyewear)\b", r"\bboost\b", r"\bcycling\b", r"\bcricket\b", r"\brunning\b"),
    ),
    (
        "clip_on",
        (r"\bclip[\s-]*on\b", r"\bair\s+switch\b", r"\bmagnetic\s+clip\b"),
    ),
    (
        "power_sunglasses",
        (r"\bpower\s+sunglasses\b", r"\bprescription\s+sunglasses\b", r"\brx\s+sunglasses\b"),
    ),
    (
        "polarized_sunglasses",
        (r"\bpolarized\s+sunglasses\b",),
    ),
]

_REQUEST_HEADERS = {
    "Accept": "application/json",
    "Accept-Language": "en-IN,en;q=0.9",
    "Referer": "https://www.lenskart.com/",
    "x-api-client": "desktop",
    "x-b3-traceid": "991589389250988",
    "x-session-token": "dummy",
}

_KNOWN_SHAPES = (
    "Rectangle",
    "Round",
    "Square",
    "Wayfarer",
    "Cat Eye",
    "Aviator",
    "Geometric",
    "Oval",
    "Clubmaster",
    "Hexagonal",
)

_KNOWN_CL_COLORS = (
    "Blue",
    "Brown",
    "Green",
    "Grey",
    "Gray",
    "Hazel",
    "Turquoise",
    "Aqua",
    "Violet",
    "Honey",
    "Black",
    "Amber",
)


def _extract_prices(raw: dict[str, Any]) -> tuple[float, float, float]:
    """Return (market_price, lenskart_price, discount_pct)."""
    market = 0.0
    lk = 0.0
    sales = 0.0
    for p in raw.get("prices") or []:
        name = str(p.get("name", "")).lower()
        val = float(p.get("price") or 0.0)
        if "market" in name:
            market = val
        elif "sales" in name:
            sales = val
        elif "lenskart" in name:
            lk = val
    if not sales and isinstance(raw.get("salesPrice"), dict):
        sales = float(raw["salesPrice"].get("price") or 0.0)

    effective_price = sales or lk or market
    market_price = max(market, lk, effective_price)
    discount_pct = (
        round(max(0.0, (market_price - effective_price) / market_price * 100.0), 1)
        if market_price > 0
        else 0.0
    )
    return market_price, effective_price, discount_pct


def _parse_width_mm(width_str: Any) -> float | None:
    if not width_str:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(width_str))
    return float(m.group(1)) if m else None


def _hashtags_by_prop(raw: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for h in raw.get("hashtagList") or []:
        prop = str(h.get("property") or "").strip()
        name = str(h.get("name") or "").strip()
        if prop and name:
            out.setdefault(prop, []).append(name)
    return out


def _specs_map(raw: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for group in raw.get("specifications") or []:
        for item in group.get("items") or []:
            k = str(item.get("name") or "").strip().lower()
            v = str(item.get("value") or "").strip()
            if k and v:
                out[k] = v
    return out


def _infer_kids_material(blob: str) -> str:
    low = blob.lower()
    if any(k in low for k in ("tr-flex", "tr flex", "tr90", "flexi", "flex")):
        return "TR90"
    if "silicone" in low or "rubber" in low:
        return "TR90"
    if "acetate" in low:
        return "Acetate"
    if "titanium" in low:
        return "Titanium"
    if "stainless" in low or "metal" in low:
        return "Stainless Steel"
    if "polycarbonate" in low:
        return "Polycarbonate"
    return "TR90"


def _infer_shape(hashtags: dict[str, list[str]], blob: str) -> str:
    if hashtags.get("frame_shape_id"):
        return hashtags["frame_shape_id"][0]
    low = blob.lower()
    for s in _KNOWN_SHAPES:
        if s.lower() in low:
            return s
    return "Rectangle"


def _infer_rim_type(hashtags: dict[str, list[str]], blob: str) -> str:
    if hashtags.get("frametype_id"):
        return hashtags["frametype_id"][0]
    low = blob.lower()
    if "rimless" in low:
        return "Rimless"
    if "half rim" in low or "half-rim" in low:
        return "Half Rim"
    return "Full Rim"


def _normalize_kids_age_group(raw: dict[str, Any], default_age: str | None) -> str:
    for candidate in (
        raw.get("size"),
        raw.get("tFrameSize"),
        raw.get("suited_for"),
        default_age,
    ):
        s = str(candidate or "").strip()
        if not s:
            continue
        low = s.lower()
        if "2-5" in low or "2 to 5" in low:
            return "2-5 yrs"
        if "5-8" in low or "5 to 8" in low:
            return "5-8 yrs"
        if "8-12" in low or "8 to 12" in low:
            return "8-12 yrs"
    return default_age or "5-8 yrs"


def normalize_live_kids_product(
    raw: dict[str, Any],
    *,
    category_hint: str | None = None,
    is_sunglasses: bool = False,
) -> EyewearProduct | None:
    """Convert one live Lenskart Juno Kids item into an EyewearProduct."""
    pid = str(raw.get("id") or "").strip()
    if not pid:
        return None
    market_price, lenskart_price, discount_pct = _extract_prices(raw)
    if lenskart_price <= 0:
        return None

    brand_name = str(raw.get("brand_name") or raw.get("brand_name_en") or "Hooper").strip()
    model_name = str(raw.get("model_name") or "").strip() or None
    product_name = str(
        raw.get("searchProductName")
        or f"{brand_name} {model_name or ''} Kids {'Sunglasses' if is_sunglasses else 'Eyeglasses'}"
    ).strip()

    hashtags = _hashtags_by_prop(raw)
    blob = f"{product_name} {raw.get('sku', '')} {raw.get('subCollection', '')}"
    raw_cls = str(raw.get("classification") or raw.get("trueClassification") or "").lower()
    classification: Literal["eyeframe", "sunglasses"] = (
        "sunglasses"
        if (is_sunglasses or "sun" in raw_cls or "sunglass" in product_name.lower())
        else "eyeframe"
    )

    frame_shape = _infer_shape(hashtags, blob)
    frame_type = _infer_rim_type(hashtags, blob)
    frame_material = _infer_kids_material(blob)
    raw_color = str(raw.get("frameColor") or "").strip()
    norm_color = normalize_color(raw_color, product_name)
    age_group = _normalize_kids_age_group(
        raw,
        category_hint if category_hint in {"2-5 yrs", "5-8 yrs", "8-12 yrs"} else None,
    )
    width_mm = _parse_width_mm(raw.get("width"))

    gender_raw = str(raw.get("gender") or "").strip()
    gender = f"Kids ({gender_raw})" if gender_raw and gender_raw.lower() in {"boys", "girls"} else "Kids"

    tags = ["kids_pediatric", "featherlight"]
    if age_group == "2-5 yrs":
        tags.append("kids_2_5")
    elif age_group == "5-8 yrs":
        tags.append("kids_5_8")
    elif age_group == "8-12 yrs":
        tags.append("kids_8_12")
    if frame_material in {"TR90", "Polycarbonate"}:
        tags.append("sports_active")
    if re.search(r"\bblu\b|\bscreen\s+glasses\b|\bblue\s+block\b", (str(raw.get("salesLabel") or "") + " " + product_name), re.I):
        tags.append("computer_blu")
    if classification == "sunglasses" and "polar" in blob.lower():
        tags.append("polarized_sun")

    product = EyewearProduct(
        product_id=pid,
        product_name=product_name,
        brand_name=brand_name,
        brand_family=normalize_brand_family(brand_name),
        collection_group=str(raw.get("subCollection") or "Lenskart Kids").strip(),
        classification=classification,
        product_gender=gender,
        frame_shape=frame_shape,
        frame_type=frame_type,
        frame_material=frame_material,
        frame_color=raw_color or norm_color,
        normalized_color=norm_color,
        frame_size=age_group,
        market_price=market_price,
        lenskart_price=lenskart_price,
        discount_pct=discount_pct,
        image_url=str(raw.get("image_url") or "").strip(),
        side_image_url=str(raw.get("hover_image_url") or "").strip() or None,
        product_url=str(raw.get("product_url") or "").strip() or None,
        model_name=model_name,
        frame_width_mm=width_mm,
        purchase_count=int(raw.get("purchaseCount") or 0),
        specialty_tags=list(dict.fromkeys(tags)),
        source="live_lenskart",
        age_group=age_group,
        avg_rating=float(raw["avgRating"]) if raw.get("avgRating") else None,
        stock_qty=int(raw["qty"]) if raw.get("qty") is not None else None,
    )
    est_w, w_tier = estimate_frame_weight(product)
    # Kids TR-Flex frames are lighter than adult equivalents
    est_w = round(max(8.0, est_w - 2.0), 1)
    return product.model_copy(
        update={"estimated_weight_g": est_w, "weight_tier": w_tier}
    )


def normalize_live_contact_lens(
    raw: dict[str, Any],
    *,
    category_key: str = "clear",
) -> EyewearProduct | None:
    """Convert one live Lenskart Juno Contact Lens item into an EyewearProduct."""
    pid = str(raw.get("id") or "").strip()
    if not pid:
        return None
    market_price, lenskart_price, discount_pct = _extract_prices(raw)
    if lenskart_price <= 0:
        return None

    brand_name = str(raw.get("brand_name") or raw.get("brand_name_en") or "Aqualens").strip()
    model_name = str(raw.get("model_name") or "").strip()
    search_name = str(raw.get("searchProductName") or "").strip()
    product_name = search_name or model_name or f"{brand_name} Contact Lenses"

    hashtags = _hashtags_by_prop(raw)
    specs = _specs_map(raw)
    blob = f"{product_name} {model_name} {raw.get('sku', '')} {specs.get('category type', '')}".lower()

    pack_size = (
        specs.get("packaging")
        or (hashtags.get("contact_packaging") or [""])[0]
        or "Box"
    )
    disposability = (hashtags.get("contact_disposable_type") or [""])[0]
    if not disposability:
        if "daily" in blob or category_key == "daily":
            disposability = "Daily Disposable"
        elif "monthly" in blob or category_key == "monthly":
            disposability = "Monthly Disposable"
        elif "2 week" in blob or "bi-weekly" in blob or "fortnight" in blob:
            disposability = "Bi-Weekly Disposable"
        elif "yearly" in blob:
            disposability = "Yearly Disposable"
        else:
            disposability = "Monthly Disposable"

    usage_hours = specs.get("usage duration") or ""
    cl_usage = str(raw.get("clUsage") or "").strip()
    if not usage_hours and cl_usage:
        m = re.search(r"(\d+\s*hrs?)", cl_usage, re.I)
        if m:
            usage_hours = m.group(1)

    is_toric = category_key == "toric" or "toric" in blob or "cylindrical" in blob
    is_multifocal = category_key == "multifocal" or "multifocal" in blob
    is_colored = (
        category_key in {"colored_power", "colored_zero"}
        or "color" in blob
        or "colour" in blob
        or "aquacolor" in blob
    )
    is_zero_power = category_key == "colored_zero" or "zero power" in blob or "0.00" in blob

    if is_toric:
        power_type = "Toric (Astigmatism)"
    elif is_multifocal:
        power_type = "Multifocal (ADD)"
    elif is_colored and is_zero_power:
        power_type = "Colored Zero Power"
    elif is_colored:
        power_type = "Colored With Power"
    else:
        power_type = "Spherical Clear"

    color_name = "Clear"
    if is_colored:
        for c in _KNOWN_CL_COLORS:
            if re.search(rf"\b{c}\b", product_name, re.I):
                color_name = "Grey" if c.lower() == "gray" else c
                break
        if color_name == "Clear":
            color_name = "Colored"

    material = "Silicone Hydrogel" if ("24h" in blob or "silicone" in blob or "oasys" in blob or "air optix" in blob or "biofinity" in blob) else "Hydrogel"

    tags: list[str] = ["contact_lens"]
    if "daily" in disposability.lower():
        tags.append("contact_daily")
    elif "monthly" in disposability.lower():
        tags.append("contact_monthly")
    if is_toric:
        tags.append("contact_toric")
    if is_multifocal:
        tags.append("contact_multifocal")
    if is_colored:
        tags.append("contact_colored")
    else:
        tags.append("contact_clear")
    if is_zero_power:
        tags.append("contact_zero_power")

    return EyewearProduct(
        product_id=pid,
        product_name=product_name,
        brand_name=brand_name,
        brand_family=normalize_brand_family(brand_name),
        collection_group=disposability,
        classification="contact_lens",
        product_gender="Unisex",
        frame_shape=power_type,
        frame_type=disposability,
        frame_material=material,
        frame_color=color_name,
        normalized_color=color_name,
        frame_size=pack_size,
        market_price=market_price,
        lenskart_price=lenskart_price,
        discount_pct=discount_pct,
        image_url=str(raw.get("image_url") or "").strip(),
        side_image_url=str(raw.get("hover_image_url") or "").strip() or None,
        product_url=str(raw.get("product_url") or "").strip() or None,
        model_name=model_name or None,
        purchase_count=int(raw.get("purchaseCount") or 0),
        specialty_tags=list(dict.fromkeys(tags)),
        source="live_lenskart",
        cl_disposability=disposability,
        cl_pack_size=pack_size,
        cl_usage_hours=usage_hours or cl_usage or None,
        cl_power_type=power_type,
        avg_rating=float(raw["avgRating"]) if raw.get("avgRating") else None,
        stock_qty=int(raw["qty"]) if raw.get("qty") is not None else None,
    )


def normalize_live_specialty_product(
    raw: dict[str, Any],
    *,
    category_key: str = "specialty",
) -> EyewearProduct | None:
    """Convert one live Lenskart Juno specialty/general item into an EyewearProduct."""
    pid = str(raw.get("id") or "").strip()
    if not pid:
        return None
    market_price, lenskart_price, discount_pct = _extract_prices(raw)
    if lenskart_price <= 0:
        return None

    brand_name = str(raw.get("brand_name") or raw.get("brand_name_en") or "Lenskart").strip()
    model_name = str(raw.get("model_name") or "").strip() or None
    product_name = str(
        raw.get("searchProductName")
        or f"{brand_name} {model_name or ''} Eyewear"
    ).strip()

    hashtags = _hashtags_by_prop(raw)
    blob = f"{product_name} {brand_name} {raw.get('sku', '')} {raw.get('subCollection', '')}"
    low = blob.lower()
    raw_cls = str(raw.get("classification") or raw.get("trueClassification") or "").lower()

    is_sun = (
        category_key in {"sports", "power_sunglasses", "polarized_sunglasses"}
        and "eyeglasses" not in low
        and "goggles" not in low
    ) or ("sun" in raw_cls or "sunglass" in low)
    classification: Literal["eyeframe", "sunglasses"] = (
        "sunglasses" if is_sun else "eyeframe"
    )

    frame_shape = _infer_shape(hashtags, blob)
    frame_type = _infer_rim_type(hashtags, blob)
    frame_material = _infer_kids_material(blob) if ("swim" in low or "safety" in low or "boost" in low) else (
        "Polycarbonate" if "polycarbonate" in low else _infer_kids_material(blob)
    )
    raw_color = str(raw.get("frameColor") or "").strip()
    norm_color = normalize_color(raw_color, product_name)
    frame_size = str(raw.get("size") or raw.get("tFrameSize") or "Medium").strip() or "Medium"
    width_mm = _parse_width_mm(raw.get("width"))
    gender_raw = str(raw.get("gender") or "Unisex").strip() or "Unisex"

    tags: list[str] = []
    if category_key == "swimming_goggles" or "swimming goggles" in low or "swim" in low:
        tags.extend(["swimming_goggles", "sports_active"])
        if raw_cls == "non_power_reading" or "plano" in str(raw.get("image_url") or "").lower():
            tags.append("non_power_plano")
    if category_key == "safety_goggles" or "safety goggles" in low:
        tags.extend(["safety_goggles", "non_power_plano"])
    if category_key == "reading_glasses" or "readers" in low or "prefitted" in low:
        tags.append("reading_prefitted")
    if category_key == "computer_glasses" or re.search(
        r"\bblu\b|\bscreen\s+glasses\b|\bblue\s+block\b", low
    ):
        tags.append("computer_blu")
        if raw_cls == "non_power_reading" or "zero power" in low:
            tags.append("non_power_plano")
    if category_key == "sports" or "boost" in low or "athleisure" in low:
        tags.append("sports_active")
    if category_key == "clip_on" or "switch" in low or "clip-on" in low or "clip on" in low:
        tags.append("clip_on_switch")
    if category_key == "power_sunglasses":
        tags.append("power_sunglasses")
    if category_key == "polarized_sunglasses" or "polar" in low:
        tags.append("polarized_sun")

    collection_map = {
        "swimming_goggles": "Lenskart Boost Swimming Goggles (Non-Rx Plano)",
        "safety_goggles": "Lenskart Safety Goggles (General Protective, Non-ANSI)",
        "reading_glasses": "Lenskart BLU Pre-Fitted Reading Glasses",
        "computer_glasses": "Lenskart BLU Zero-Power Screen Glasses",
        "sports": "Lenskart Boost Sports Eyewear",
        "power_sunglasses": "Lenskart Power Sunglasses",
        "clip_on": "Lenskart Air Switch Clip-On",
        "polarized_sunglasses": "Lenskart Polarized Sunglasses",
    }

    product = EyewearProduct(
        product_id=pid,
        product_name=product_name,
        brand_name=brand_name,
        brand_family=normalize_brand_family(brand_name),
        collection_group=str(
            raw.get("subCollection") or collection_map.get(category_key) or "Lenskart Live"
        ).strip(),
        classification=classification,
        product_gender=gender_raw,
        frame_shape=frame_shape,
        frame_type=frame_type,
        frame_material=frame_material,
        frame_color=raw_color or norm_color,
        normalized_color=norm_color,
        frame_size=frame_size,
        market_price=market_price,
        lenskart_price=lenskart_price,
        discount_pct=discount_pct,
        image_url=str(raw.get("image_url") or "").strip(),
        side_image_url=str(raw.get("hover_image_url") or "").strip() or None,
        product_url=str(raw.get("product_url") or "").strip() or None,
        model_name=model_name,
        frame_width_mm=width_mm,
        purchase_count=int(raw.get("purchaseCount") or 0),
        specialty_tags=list(dict.fromkeys(tags)),
        source="live_lenskart",
        avg_rating=float(raw["avgRating"]) if raw.get("avgRating") else None,
        stock_qty=int(raw["qty"]) if raw.get("qty") is not None else None,
    )
    est_w, w_tier = estimate_frame_weight(product)
    return product.model_copy(
        update={"estimated_weight_g": est_w, "weight_tier": w_tier}
    )


class LiveLenskartScraper:
    """Live Lenskart catalog fetcher with per-category TTL caching."""

    def __init__(self, ttl_seconds: int = CACHE_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._cache: dict[tuple[int, int], tuple[float, list[dict[str, Any]]]] = {}
        self._search_cid_cache: dict[str, tuple[float, int | None]] = {}

    def _resolve_live_search_category_id(self, query: str) -> int | None:
        """Resolve an arbitrary search query to a live Lenskart Juno category ID via lenskart.com/search."""
        norm_q = re.sub(r"\s+", " ", (query or "").strip().lower())
        if not norm_q:
            return None
        now = time.monotonic()
        cached = self._search_cid_cache.get(norm_q)
        if cached and (now - cached[0]) < self.ttl_seconds:
            return cached[1]

        url = f"{LENSKART_SEARCH_URL}?q={quote_plus(norm_q)}"
        html = ""
        try:
            if cffi_requests is not None:
                resp = cffi_requests.get(
                    url,
                    impersonate="chrome",
                    headers={"Accept": "text/html", "Accept-Language": "en-IN,en;q=0.9"},
                    timeout=15,
                    allow_redirects=True,
                )
                if resp.status_code == 200:
                    html = resp.text
            else:
                with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                    resp = client.get(
                        url,
                        headers={"Accept": "text/html", "Accept-Language": "en-IN,en;q=0.9"},
                    )
                    if resp.status_code == 200:
                        html = resp.text
        except Exception as exc:
            logger.warning("Live Lenskart search resolution failed for %r: %s", norm_q, exc)
            return cached[1] if cached else None

        cid: int | None = None
        m = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            html,
            re.S,
        )
        if m:
            try:
                nd = json.loads(m.group(1))
                data = nd.get("props", {}).get("pageProps", {}).get("data")
                if isinstance(data, dict):
                    raw_cid = data.get("resolvedPlpCategoryId") or data.get("id")
                    if raw_cid is not None and str(raw_cid).isdigit():
                        cid = int(raw_cid)
            except Exception as exc:
                logger.warning("Failed parsing __NEXT_DATA__ for %r: %s", norm_q, exc)

        self._search_cid_cache[norm_q] = (now, cid)
        return cid

    def _fetch_category_raw(
        self, category_id: int, page_size: int = 24, page: int = 0
    ) -> list[dict[str, Any]]:
        cache_key = (category_id, page_size)
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and (now - cached[0]) < self.ttl_seconds:
            return cached[1]

        url = f"{JUNO_CATEGORY_URL.format(category_id=category_id)}?page-size={page_size}&page={page}"
        try:
            if cffi_requests is not None:
                resp = cffi_requests.get(
                    url,
                    impersonate="chrome",
                    headers=_REQUEST_HEADERS,
                    timeout=15,
                    allow_redirects=True,
                )
                status_code = resp.status_code
                data = resp.json() if status_code == 200 else {}
            else:
                with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                    resp = client.get(url, headers=_REQUEST_HEADERS)
                    status_code = resp.status_code
                    data = resp.json() if status_code == 200 else {}
        except Exception as exc:
            logger.warning("Live Lenskart fetch failed for category %s: %s", category_id, exc)
            return cached[1] if cached else []

        if status_code != 200:
            logger.warning(
                "Live Lenskart category %s returned HTTP %s", category_id, status_code
            )
            return cached[1] if cached else []

        items = (data.get("result") or {}).get("product_list") or []
        if items:
            self._cache[cache_key] = (now, items)
        return items

    def search_kids(
        self,
        *,
        query: str = "",
        age_group: str | None = None,
        classification: Literal["eyeframe", "sunglasses"] | None = None,
        frame_shapes: list[str] | None = None,
        frame_colors: list[str] | None = None,
        max_price: float | None = None,
        min_price: float | None = None,
        exclude_ids: list[str] | None = None,
        top_k: int = 8,
    ) -> SearchCatalogResult:
        q_low = (query or "").lower()
        target_cats: list[tuple[str, int, bool]] = []

        # Infer age group from query if not explicitly passed
        inferred_age = age_group
        if not inferred_age:
            if re.search(r"\b(?:2|3|4|toddler)\b", q_low) and "12" not in q_low:
                inferred_age = "2-5 yrs"
            elif re.search(r"\b(?:5|6|7)\b", q_low):
                inferred_age = "5-8 yrs"
            elif re.search(r"\b(?:8|9|10|11|12|tween)\b", q_low):
                inferred_age = "8-12 yrs"

        want_sun = classification == "sunglasses" or (
            classification is None and ("sunglass" in q_low or "sun glass" in q_low)
        )
        want_computer = any(k in q_low for k in ("computer", "screen", "blu", "tablet", "blue-cut", "blue cut"))

        if want_sun:
            target_cats.append(("sunglasses", KIDS_CATEGORIES["sunglasses"], True))
        elif want_computer:
            target_cats.append(("computer", KIDS_CATEGORIES["computer"], False))
            if inferred_age and inferred_age in KIDS_CATEGORIES:
                target_cats.append((inferred_age, KIDS_CATEGORIES[inferred_age], False))
        elif inferred_age and inferred_age in KIDS_CATEGORIES:
            target_cats.append((inferred_age, KIDS_CATEGORIES[inferred_age], False))
            target_cats.append(("best_sellers", KIDS_CATEGORIES["best_sellers"], False))
        else:
            target_cats.extend(
                [
                    ("5-8 yrs", KIDS_CATEGORIES["5-8 yrs"], False),
                    ("8-12 yrs", KIDS_CATEGORIES["8-12 yrs"], False),
                    ("2-5 yrs", KIDS_CATEGORIES["2-5 yrs"], False),
                    ("best_sellers", KIDS_CATEGORIES["best_sellers"], False),
                ]
            )

        dedup: dict[str, EyewearProduct] = {}
        for label, cid, is_sun in target_cats:
            for raw in self._fetch_category_raw(cid, page_size=24):
                prod = normalize_live_kids_product(
                    raw, category_hint=label, is_sunglasses=is_sun
                )
                if prod and prod.product_id not in dedup:
                    dedup[prod.product_id] = prod

        pool = list(dedup.values())
        return self._filter_and_rank(
            pool=pool,
            query=query,
            classification=classification,
            age_group=inferred_age,
            frame_shapes=frame_shapes or [],
            frame_colors=frame_colors or [],
            max_price=max_price,
            min_price=min_price,
            exclude_ids=set(exclude_ids or []),
            top_k=top_k,
            applied_filters={
                "source": "live_lenskart",
                "section": "kids",
                **({"age_group": inferred_age} if inferred_age else {}),
                **({"classification": classification} if classification else {}),
                **({"max_price": max_price} if max_price else {}),
            },
        )

    def search_contact_lenses(
        self,
        *,
        query: str = "",
        disposability: str | None = None,
        lens_type: str | None = None,
        color: str | None = None,
        brands: list[str] | None = None,
        max_price: float | None = None,
        min_price: float | None = None,
        exclude_ids: list[str] | None = None,
        prescription: PrescriptionProfile | None = None,
        top_k: int = 8,
    ) -> SearchCatalogResult:
        q_low = (query or "").lower()
        rx_metrics = extract_rx_metrics(rx=prescription) if prescription else None

        # Auto-infer optical lens type from Rx or query
        inferred_type = (lens_type or "").lower().strip()
        if not inferred_type:
            if "toric" in q_low or "astigmat" in q_low or "cyl" in q_low:
                inferred_type = "toric"
            elif "multifocal" in q_low or "progressive" in q_low or "presbyopia" in q_low:
                inferred_type = "multifocal"
            elif any(k in q_low for k in ("zero power", "0 power", "cosmetic", "non-power")):
                inferred_type = "colored_zero"
            elif any(k in q_low for k in ("color", "colour", "hazel", "blue", "green", "grey", "gray", "brown", "turquoise")):
                inferred_type = "colored_power"
            elif rx_metrics:
                if rx_metrics["max_add"] > 0 or (prescription and prescription.rx_type == "progressive"):
                    inferred_type = "multifocal"
                elif rx_metrics["max_cyl_abs"] >= 0.75:
                    inferred_type = "toric"
                elif prescription and prescription.rx_type == "zero_power":
                    inferred_type = "colored_zero"

        inferred_disp = (disposability or "").lower().strip()
        if not inferred_disp:
            if "daily" in q_low or "1 day" in q_low or "one day" in q_low:
                inferred_disp = "daily"
            elif "monthly" in q_low or "month" in q_low:
                inferred_disp = "monthly"

        cat_keys: list[str] = []
        if inferred_type in CONTACT_LENS_CATEGORIES:
            cat_keys.append(inferred_type)
        if inferred_disp in CONTACT_LENS_CATEGORIES and inferred_disp not in cat_keys:
            cat_keys.append(inferred_disp)
        if not cat_keys:
            cat_keys = ["clear", "daily", "monthly"]
        elif inferred_type not in {"toric", "multifocal", "colored_zero", "colored_power"} and "clear" not in cat_keys:
            cat_keys.append("clear")

        dedup: dict[str, EyewearProduct] = {}
        for ck in cat_keys:
            cid = CONTACT_LENS_CATEGORIES[ck]
            for raw in self._fetch_category_raw(cid, page_size=24):
                prod = normalize_live_contact_lens(raw, category_key=ck)
                if prod and prod.product_id not in dedup:
                    dedup[prod.product_id] = prod

        pool = list(dedup.values())

        # Hard optical filtering for contact lenses (e.g., toric if toric requested, multifocal if multifocal)
        filtered = [p for p in pool if p.product_id not in set(exclude_ids or [])]
        if inferred_type == "toric":
            toric_only = [p for p in filtered if "contact_toric" in p.specialty_tags]
            if toric_only:
                filtered = toric_only
        elif inferred_type == "multifocal":
            mf_only = [p for p in filtered if "contact_multifocal" in p.specialty_tags]
            if mf_only:
                filtered = mf_only
        elif inferred_type == "colored_zero":
            cz_only = [p for p in filtered if "contact_zero_power" in p.specialty_tags or "contact_colored" in p.specialty_tags]
            if cz_only:
                filtered = cz_only
        elif inferred_type == "colored_power":
            cp_only = [p for p in filtered if "contact_colored" in p.specialty_tags]
            if cp_only:
                filtered = cp_only
        elif inferred_type in {"", "clear"}:
            # Prefer clear spherical lenses when neither toric, multifocal, nor colored was requested
            sph_only = [
                p
                for p in filtered
                if "contact_toric" not in p.specialty_tags
                and "contact_multifocal" not in p.specialty_tags
                and "contact_colored" not in p.specialty_tags
            ]
            if sph_only:
                filtered = sph_only

        if inferred_disp == "daily":
            disp_only = [p for p in filtered if "daily" in (p.cl_disposability or "").lower()]
            if disp_only:
                filtered = disp_only
        elif inferred_disp == "monthly":
            disp_only = [p for p in filtered if "monthly" in (p.cl_disposability or "").lower()]
            if disp_only:
                filtered = disp_only

        if color:
            c_low = color.lower().strip()
            color_only = [
                p
                for p in filtered
                if c_low in p.normalized_color.lower() or c_low in p.product_name.lower()
            ]
            if color_only:
                filtered = color_only

        if brands:
            b_set = {b.lower().strip() for b in brands if b.strip()}
            b_only = [
                p
                for p in filtered
                if any(b in p.brand_name.lower() or b in p.brand_family.lower() for b in b_set)
            ]
            if b_only:
                filtered = b_only

        return self._filter_and_rank(
            pool=filtered,
            query=query,
            classification="contact_lens",
            age_group=None,
            frame_shapes=[],
            frame_colors=[],
            max_price=max_price,
            min_price=min_price,
            exclude_ids=set(exclude_ids or []),
            top_k=top_k,
            applied_filters={
                "source": "live_lenskart",
                "section": "contact_lenses",
                **({"lens_type": inferred_type} if inferred_type else {}),
                **({"disposability": inferred_disp} if inferred_disp else {}),
                **({"color": color} if color else {}),
                **({"max_price": max_price} if max_price else {}),
            },
        )

    def _detect_specialty_categories(
        self, query: str, specialty_category: str | None = None
    ) -> list[str]:
        matched: list[str] = []
        if specialty_category and specialty_category in SPECIALTY_CATEGORIES:
            matched.append(specialty_category)
        q = (query or "").lower()
        for cat_key, patterns in _SPECIALTY_QUERY_PATTERNS:
            if cat_key in matched:
                continue
            if any(re.search(pat, q, flags=re.IGNORECASE) for pat in patterns):
                matched.append(cat_key)
        return matched

    def search_specialty(
        self,
        *,
        query: str = "",
        specialty_category: str | None = None,
        frame_shapes: list[str] | None = None,
        frame_colors: list[str] | None = None,
        brands: list[str] | None = None,
        max_price: float | None = None,
        min_price: float | None = None,
        exclude_ids: list[str] | None = None,
        top_k: int = 8,
    ) -> SearchCatalogResult:
        """Scrape live Lenskart specialty categories (swimming goggles, safety goggles,
        reading glasses, zero-power BLU computer glasses, sports/Boost, clip-ons,
        power/polarized sunglasses) or dynamically resolve a live Lenskart search query."""
        cat_keys = self._detect_specialty_categories(query, specialty_category)
        per_cat_products: list[list[EyewearProduct]] = []
        dedup_ids: set[str] = set()
        resolved_labels: list[str] = []

        if cat_keys:
            for ck in cat_keys:
                cid = SPECIALTY_CATEGORIES[ck]
                bucket: list[EyewearProduct] = []
                for raw in self._fetch_category_raw(cid, page_size=24):
                    prod = normalize_live_specialty_product(raw, category_key=ck)
                    if prod and prod.product_id not in dedup_ids:
                        dedup_ids.add(prod.product_id)
                        bucket.append(prod)
                if bucket:
                    per_cat_products.append(bucket)
                    resolved_labels.append(ck)
        elif query.strip():
            # Dynamic fallback: resolve live Lenskart search page -> Juno category ID
            dyn_cid = self._resolve_live_search_category_id(query)
            if dyn_cid is not None:
                bucket = []
                for raw in self._fetch_category_raw(dyn_cid, page_size=24):
                    prod = normalize_live_specialty_product(raw, category_key="live_search")
                    if prod and prod.product_id not in dedup_ids:
                        dedup_ids.add(prod.product_id)
                        bucket.append(prod)
                if bucket:
                    per_cat_products.append(bucket)
                    resolved_labels.append(f"live_search:{dyn_cid}")

        if brands:
            b_set = {b.lower().strip() for b in brands if b.strip()}
            filtered_per_cat: list[list[EyewearProduct]] = []
            for b in per_cat_products:
                b_only = [
                    p
                    for p in b
                    if any(
                        bn in p.brand_name.lower() or bn in p.brand_family.lower()
                        for bn in b_set
                    )
                ]
                if b_only:
                    filtered_per_cat.append(b_only)
            if filtered_per_cat:
                per_cat_products = filtered_per_cat

        # If multiple categories matched, preserve balanced representation across them
        if len(per_cat_products) > 1:
            ex_set = set(exclude_ids or [])
            filtered_buckets: list[list[EyewearProduct]] = []
            total_all = 0
            near_miss: EyewearProduct | None = None
            near_miss_reason: str | None = None
            for b in per_cat_products:
                res_b = self._filter_and_rank(
                    pool=b,
                    query=query,
                    classification=None,
                    age_group=None,
                    frame_shapes=frame_shapes or [],
                    frame_colors=frame_colors or [],
                    max_price=max_price,
                    min_price=min_price,
                    exclude_ids=ex_set,
                    top_k=top_k,
                    applied_filters={},
                )
                if res_b.products:
                    filtered_buckets.append(res_b.products)
                    total_all += res_b.total_matching
                elif near_miss is None and res_b.excluded_near_miss is not None:
                    near_miss = res_b.excluded_near_miss
                    near_miss_reason = res_b.near_miss_reason

            merged: list[EyewearProduct] = []
            if filtered_buckets:
                max_b = max(len(b) for b in filtered_buckets)
                for idx in range(max_b):
                    for b in filtered_buckets:
                        if idx < len(b) and len(merged) < top_k:
                            merged.append(b[idx])
            return SearchCatalogResult(
                ok=True,
                total_matching=total_all,
                products=merged,
                similar_products=[],
                excluded_near_miss=near_miss,
                near_miss_reason=near_miss_reason,
                applied_filters={
                    "source": "live_lenskart",
                    "section": "specialty",
                    "specialty_categories": resolved_labels or cat_keys,
                    **({"max_price": max_price} if max_price else {}),
                },
            )

        pool = list(per_cat_products[0]) if per_cat_products else []

        return self._filter_and_rank(
            pool=pool,
            query=query,
            classification=None,
            age_group=None,
            frame_shapes=frame_shapes or [],
            frame_colors=frame_colors or [],
            max_price=max_price,
            min_price=min_price,
            exclude_ids=set(exclude_ids or []),
            top_k=top_k,
            applied_filters={
                "source": "live_lenskart",
                "section": "specialty",
                **(
                    {"specialty_categories": resolved_labels or cat_keys}
                    if (resolved_labels or cat_keys)
                    else {}
                ),
                **({"max_price": max_price} if max_price else {}),
            },
        )

    def _filter_and_rank(
        self,
        *,
        pool: list[EyewearProduct],
        query: str,
        classification: str | None,
        age_group: str | None,
        frame_shapes: list[str],
        frame_colors: list[str],
        max_price: float | None,
        min_price: float | None,
        exclude_ids: set[str],
        top_k: int,
        applied_filters: dict[str, Any],
    ) -> SearchCatalogResult:
        items = [p for p in pool if p.product_id not in exclude_ids]
        if classification:
            items = [p for p in items if p.classification == classification]
        if age_group:
            age_hits = [p for p in items if p.age_group == age_group]
            if age_hits:
                items = age_hits
        if frame_shapes:
            want_shapes = {s.lower() for s in frame_shapes}
            shape_hits = [p for p in items if p.frame_shape.lower() in want_shapes]
            if shape_hits:
                items = shape_hits
        if frame_colors:
            want_colors = {c.lower() for c in frame_colors}
            color_hits = [
                p
                for p in items
                if p.normalized_color.lower() in want_colors
                or any(c in p.frame_color.lower() or c in p.product_name.lower() for c in want_colors)
            ]
            if color_hits:
                items = color_hits

        near_miss: EyewearProduct | None = None
        near_miss_reason: str | None = None
        price_filtered = items
        if min_price is not None:
            price_filtered = [p for p in price_filtered if p.lenskart_price >= min_price]
        if max_price is not None:
            under = [p for p in price_filtered if p.lenskart_price <= max_price]
            if not under and price_filtered:
                cheapest = min(price_filtered, key=lambda p: p.lenskart_price)
                near_miss = cheapest
                diff = cheapest.lenskart_price - max_price
                near_miss_reason = (
                    f"Closest live Lenskart match is '{cheapest.product_name}' at ₹{cheapest.lenskart_price:.0f} "
                    f"(₹{diff:.0f} above your ₹{max_price:.0f} cap)."
                )
            price_filtered = under

        q_tokens = [t for t in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(t) >= 2]

        def score(p: EyewearProduct) -> float:
            blob = " ".join(
                [
                    p.product_name,
                    p.brand_name,
                    p.frame_shape,
                    p.frame_type,
                    p.frame_color,
                    p.frame_size or "",
                    p.cl_power_type or "",
                    p.cl_disposability or "",
                    p.cl_pack_size or "",
                    " ".join(p.specialty_tags),
                ]
            ).lower()
            kw = sum(1.0 for tok in q_tokens if tok in blob)
            pop = min(2.0, (p.purchase_count / 50000.0)) if p.purchase_count else 0.0
            rating = (p.avg_rating or 4.5) * 0.4
            in_stock = 0.5 if (p.stock_qty is None or p.stock_qty > 0) else -1.0
            return round(kw * 1.5 + pop + rating + in_stock, 3)

        ranked = sorted(price_filtered, key=score, reverse=True)
        out = [p.model_copy(update={"match_score": score(p)}) for p in ranked[:top_k]]

        return SearchCatalogResult(
            ok=True,
            total_matching=len(ranked),
            products=out,
            similar_products=[],
            excluded_near_miss=near_miss,
            near_miss_reason=near_miss_reason,
            applied_filters=applied_filters,
        )
