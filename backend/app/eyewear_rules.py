"""Deterministic eyewear domain rules: face-shape fit, skin-tone color harmony,
PD/size alignment, prescription validation, lens thickness physics, frame-lens
compatibility matrix, specialty tagging, and catalog capability guardrails."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from .contracts import (
    EyewearProduct,
    FaceFitProfile,
    LensPackage,
    LensThicknessEstimate,
    PrescriptionProfile,
    VerificationCheck,
)

LIGHTWEIGHT_MATERIALS: set[str] = {
    "Titanium",
    "TR90",
    "Ultem",
    "Wire",
    "Polycarbonate",
}

IMPACT_RESISTANT_MATERIALS: set[str] = {
    "TR90",
    "Polycarbonate",
    "Ultem",
    "Titanium",
}

THICK_RIM_MATERIALS: set[str] = {
    "Acetate",
    "Italian Acetate",
    "HD Acetate",
    "Japanese Acetate",
    "TR90",
    "Polycarbonate",
    "Ultem",
    "Non-Metal",
}

PROGRESSIVE_FRIENDLY_SHAPES: set[str] = {
    "Square",
    "Round",
    "Geometric",
    "Aviator",
    "Cat Eye",
    "Clubmaster",
    "Oval",
}

SPECIALTY_TAG_LABELS: dict[str, str] = {
    "clip_on_switch": "Magnetic Clip-On 2-in-1",
    "computer_blu": "Computer / Blue-Block",
    "sports_active": "Sports / Active TR90",
    "polarized_sun": "Polarized Sun",
    "petite_teen_fit": "Petite / Teen Fit",
    "high_rx_friendly": "High-Rx Friendly",
    "progressive_friendly": "Progressive Ready",
    "featherlight": "Featherlight",
    "kids_pediatric": "Kids Pediatric Fit",
    "kids_2_5": "Age 2–5 Yrs",
    "kids_5_8": "Age 5–8 Yrs",
    "kids_8_12": "Age 8–12 Yrs",
    "contact_daily": "Daily Disposable",
    "contact_monthly": "Monthly Disposable",
    "contact_toric": "Toric (Astigmatism)",
    "contact_multifocal": "Multifocal (ADD)",
    "contact_colored": "Colored Contacts",
    "contact_clear": "Clear Contacts",
    "contact_zero_power": "Zero Power",
    "swimming_goggles": "Swimming Goggles",
    "safety_goggles": "Safety Goggles",
    "reading_prefitted": "Pre-Fitted Readers",
    "power_sunglasses": "Power Sunglasses",
    "non_power_plano": "Non-Rx / Plano",
}

UNSUPPORTED_CATEGORIES: list[dict[str, Any]] = [
    {
        "category": "swimming_goggles",
        "label": "Prescription Swimming Goggles / Underwater Masks",
        "live_specialty_category": "swimming_goggles",
        "patterns": [
            r"\b(?:prescription|power(?:ed)?|rx|diopter|myopia)\b.*\bswim(?:ming|mer)?\b",
            r"\bswim(?:ming|mer)?\b.*\b(?:prescription|power(?:ed)?|rx|diopter)\b",
            r"\bunderwater\b",
            r"\bsnorkel(?:ing)?\b",
            r"\bdiving\s+mask\b",
        ],
        "reason": (
            "Prescription-powered swimming goggles and diving masks are not sold on Lenskart "
            "(live Lenskart Boost swimming goggles are non-power / plano only)."
        ),
        "optical_guidance": (
            "Lenskart's live Boost swimming goggles are zero-power (plano). For underwater vision correction, "
            "look for dedicated optical swim goggles with step-diopter lenses (-1.50 to -8.00D)."
        ),
        "safe_alternative_note": (
            "Live Lenskart DOES carry non-prescription Lenskart Boost Swimming Goggles (zero-power) "
            "and Polarized Sunglasses for poolside glare."
        ),
    },
    {
        "category": "ansi_safety",
        "label": "ANSI Z87.1 Industrial Safety / Lab Goggles",
        "live_specialty_category": "safety_goggles",
        "patterns": [
            r"\bansi\b",
            r"\bz87(?:\.1)?\b",
            r"\ben\s*166\b",
            r"\blab\s+goggles?\b",
            r"\bwelding\s+goggles?\b",
            r"\bchemical\s+splash\b",
            r"\bindustrial\s+safety\b",
        ],
        "reason": (
            "Certified ANSI Z87.1 / EN166 industrial safety eyewear with permanent side shields is not "
            "carried on Lenskart (live Lenskart Safety Goggles are general non-ANSI protective goggles)."
        ),
        "optical_guidance": (
            "Industrial or lab compliance requires Z87.1-stamped frames, permanent side shields, "
            "and certified high-velocity impact lenses."
        ),
        "safe_alternative_note": (
            "Live Lenskart DOES carry general protective Lenskart Safety Goggles (non-ANSI, zero-power) "
            "as well as TR90/Polycarbonate frames for casual active use."
        ),
    },
    {
        "category": "vr_inserts",
        "label": "VR / AR Headset Prescription Inserts",
        "live_specialty_category": None,
        "patterns": [
            r"\bvr\s+(?:lens|lenses|insert|inserts)\b",
            r"\bquest\s+\d?\s*(?:lens|insert)\b",
            r"\bvision\s+pro\s+insert\b",
            r"\bheadset\s+insert\b",
        ],
        "reason": (
            "Magnetic VR/AR headset prescription lens inserts are not sold on Lenskart."
        ),
        "optical_guidance": (
            "VR inserts require headset-specific mounting rings; however, slim low-profile TR90 or "
            "Narrow frames fit comfortably under many headsets."
        ),
        "safe_alternative_note": (
            "If you wear glasses inside a headset, ask for Narrow/Medium featherlight TR90 frames with Blu anti-glare lenses."
        ),
    },
]

# Face shape -> (recommended frame shapes, shapes to generally avoid)
FACE_SHAPE_RULES: dict[str, tuple[list[str], list[str]]] = {
    "Round": (
        ["Rectangle", "Square", "Geometric", "Cat Eye", "Clubmaster"],
        ["Round", "Oval"],
    ),
    "Square": (
        ["Round", "Oval", "Aviator", "Cat Eye", "Clubmaster"],
        ["Square", "Rectangle"],
    ),
    "Oval": (
        ["Rectangle", "Square", "Round", "Aviator", "Cat Eye", "Geometric", "Clubmaster"],
        [],
    ),
    "Heart": (
        ["Round", "Oval", "Aviator", "Rectangle", "Cat Eye"],
        ["Square"],
    ),
    "Oblong": (
        ["Square", "Round", "Aviator", "Geometric", "Clubmaster", "Cat Eye"],
        ["Rectangle"],
    ),
}

SKIN_TONE_COLORS: dict[str, list[str]] = {
    "Wheatish Fair": ["Black", "Blue", "Tortoise", "Rose Gold", "Silver", "Grey", "Transparent"],
    "Wheatish": ["Gold", "Brown", "Tortoise", "Black", "Green", "Gunmetal"],
    "Wheatish Brown": ["Gold", "Brown", "Tortoise", "Black", "Blue", "Copper"],
    "Brown": ["Gold", "Tortoise", "Brown", "Black", "Rose Gold", "Green", "Blue"],
    "Dark Brown": ["Gold", "Crystal", "Transparent", "Tortoise", "Blue", "Silver", "Red"],
    "Very Dark": ["Gold", "Silver", "Crystal", "Transparent", "Rose Gold", "Blue", "Red"],
}

PROPORTION_SIZES: dict[str, list[str]] = {
    "wide / short": ["Wide", "Extra Wide", "Medium"],
    "balanced": ["Medium", "Wide", "Narrow"],
    "long / narrow": ["Narrow", "Extra Narrow", "Medium"],
}

PD_BAND_SIZES: dict[str, list[str]] = {
    "Narrow (<60)": ["Extra Narrow", "Narrow", "Medium"],
    "Medium (60–64)": ["Medium", "Narrow", "Wide"],
    "Wide (>64)": ["Wide", "Extra Wide", "Medium"],
}

COLOR_NORMALIZATION: dict[str, str] = {
    "black": "Black",
    "matte black": "Black",
    "black gold": "Black",
    "gold": "Gold",
    "rose gold": "Rose Gold",
    "rose": "Pink",
    "pink": "Pink",
    "shiny transparent pink": "Pink",
    "blue": "Blue",
    "midnight blue": "Blue",
    "brown": "Brown",
    "brown demi": "Brown",
    "brown transparent": "Brown",
    "light brown": "Brown",
    "milky brown": "Brown",
    "tortoise": "Tortoise",
    "demi": "Tortoise",
    "grey": "Grey",
    "gray": "Grey",
    "dark grey": "Grey",
    "light grey": "Grey",
    "gunmetal": "Gunmetal",
    "dark gunmetal": "Gunmetal",
    "silver": "Silver",
    "transparent": "Transparent",
    "crystal": "Transparent",
    "crystal transparent": "Transparent",
    "green": "Green",
    "purple": "Purple",
    "violet": "Purple",
    "red": "Red",
    "orange": "Orange",
    "yellow": "Yellow",
    "white": "White",
    "copper": "Copper",
    "blaze": "Red",
}


def normalize_color(raw_color: str, product_name: str = "") -> str:
    cleaned = (raw_color or "").strip().lower()
    if cleaned in COLOR_NORMALIZATION:
        return COLOR_NORMALIZATION[cleaned]
    name_low = (product_name or "").lower()
    for token in (
        "rose gold",
        "tortoise",
        "gunmetal",
        "transparent",
        "crystal",
        "black",
        "gold",
        "silver",
        "blue",
        "brown",
        "grey",
        "gray",
        "green",
        "pink",
        "purple",
        "red",
        "copper",
        "white",
        "yellow",
        "orange",
    ):
        if token in name_low:
            return COLOR_NORMALIZATION.get(token, token.title())
    return raw_color.strip().title() if raw_color and raw_color.strip() else "Multi"


def normalize_brand_family(brand_name: str) -> str:
    b = (brand_name or "").strip()
    low = b.lower()
    if low.startswith("vincent chase"):
        return "Vincent Chase"
    if low.startswith("john jacobs"):
        return "John Jacobs"
    if low.startswith("lenskart air"):
        return "Lenskart Air"
    if low.startswith("lenskart boost"):
        return "Lenskart Boost"
    if low.startswith("lenskart studio"):
        return "Lenskart Studio"
    if low.startswith("lenskart hustlr"):
        return "Lenskart Hustlr"
    if low == "lenskart":
        return "Lenskart"
    return b


def build_face_fit_profile(
    *,
    face_shape: str,
    skin_tone: str = "Brown",
    face_proportion: str = "balanced",
    pd_mm: float | None = None,
    pd_band: str | None = None,
    vision: str | None = None,
    astigmatism: str | None = None,
    sph_right: float | None = None,
    sph_left: float | None = None,
    cyl_right: float | None = None,
    cyl_left: float | None = None,
    axis_right: int | None = None,
    axis_left: int | None = None,
    add_right: float | None = None,
    add_left: float | None = None,
    gender: str | None = None,
    source: str = "manual",
    confidence: float = 0.85,
    reasoning: str = "",
    geometry_metrics: dict[str, float] | None = None,
) -> FaceFitProfile:
    valid_shapes = {"Heart", "Oblong", "Oval", "Round", "Square"}
    fs = face_shape if face_shape in valid_shapes else "Oval"
    valid_props = {"balanced", "long / narrow", "wide / short"}
    fp = face_proportion if face_proportion in valid_props else "balanced"

    rec_shapes, avoid_shapes = FACE_SHAPE_RULES.get(fs, FACE_SHAPE_RULES["Oval"])
    rec_colors = SKIN_TONE_COLORS.get(skin_tone, SKIN_TONE_COLORS["Brown"])

    if pd_band and pd_band in PD_BAND_SIZES:
        rec_sizes = PD_BAND_SIZES[pd_band]
    elif pd_mm is not None:
        if pd_mm < 60:
            rec_sizes = PD_BAND_SIZES["Narrow (<60)"]
            pd_band = "Narrow (<60)"
        elif pd_mm > 64:
            rec_sizes = PD_BAND_SIZES["Wide (>64)"]
            pd_band = "Wide (>64)"
        else:
            rec_sizes = PD_BAND_SIZES["Medium (60–64)"]
            pd_band = "Medium (60–64)"
    else:
        rec_sizes = PROPORTION_SIZES.get(fp, ["Medium", "Wide"])

    if not reasoning:
        reasoning = (
            f"{fs} face ({fp}) pairs best with {', '.join(rec_shapes[:3])} frames "
            f"to balance facial angles; {skin_tone} skin tone complements "
            f"{', '.join(rec_colors[:3])} finishes."
        )

    return FaceFitProfile(
        face_shape=fs,  # type: ignore[arg-type]
        skin_tone=skin_tone,
        face_proportion=fp,  # type: ignore[arg-type]
        recommended_frame_shapes=rec_shapes,
        avoid_frame_shapes=avoid_shapes,
        recommended_sizes=rec_sizes,
        recommended_colors=rec_colors,
        pd_mm=pd_mm,
        pd_band=pd_band,
        vision=vision,
        astigmatism=astigmatism,
        sph_right=sph_right,
        sph_left=sph_left,
        cyl_right=cyl_right,
        cyl_left=cyl_left,
        axis_right=axis_right,
        axis_left=axis_left,
        add_right=add_right,
        add_left=add_left,
        gender=gender,
        source=source,  # type: ignore[arg-type]
        confidence=confidence,
        reasoning=reasoning,
        geometry_metrics=geometry_metrics or {},
    )


def get_unsupported_category_guardrail(category: str) -> dict[str, Any] | None:
    """Return the structured guardrail metadata for a known unsupported category."""
    for spec in UNSUPPORTED_CATEGORIES:
        if spec["category"] == category:
            return {
                "category": spec["category"],
                "label": spec["label"],
                "reason": spec["reason"],
                "optical_guidance": spec["optical_guidance"],
                "safe_alternative_note": spec["safe_alternative_note"],
                "live_specialty_category": spec.get("live_specialty_category"),
            }
    return None


def detect_unsupported_categories(text: str) -> list[dict[str, Any]]:
    """Deterministically detect all requested categories with optical/certification guardrails."""
    q = (text or "").lower()
    if not q.strip():
        return []
    matches: list[dict[str, Any]] = []
    for spec in UNSUPPORTED_CATEGORIES:
        for pat in spec["patterns"]:
            if re.search(pat, q, flags=re.IGNORECASE):
                g = get_unsupported_category_guardrail(spec["category"])
                if g is not None:
                    matches.append(g)
                break
    return matches


def detect_unsupported_category(text: str) -> dict[str, Any] | None:
    """Deterministically detect the first requested unsupported category (if any)."""
    matches = detect_unsupported_categories(text)
    return matches[0] if matches else None


def derive_specialty_tags(product: EyewearProduct) -> list[str]:
    """Derive deterministic specialty/compatibility tags strictly from real catalog metadata."""
    tags: list[str] = []
    blob = " ".join(
        [
            product.product_name or "",
            product.brand_name or "",
            product.collection_group or "",
        ]
    ).lower()

    if any(k in blob for k in ("clip-on", "clip on", "air switch", "magnetic")):
        tags.append("clip_on_switch")
    if any(k in blob for k in ("computer", "blue block", "screen glasses")):
        tags.append("computer_blu")
    if (
        any(k in blob for k in ("sport", "lenskart boost"))
        or (
            product.classification == "eyeframe"
            and product.frame_material in {"TR90", "Polycarbonate", "Ultem"}
            and product.frame_type in {"Full Rim", "Half Rim"}
        )
    ):
        tags.append("sports_active")
    if product.classification == "sunglasses" and (
        "polar" in blob or product.brand_family.lower() == "polaroid"
    ):
        tags.append("polarized_sun")
    if product.frame_size in {"Extra Narrow", "Narrow"}:
        tags.append("petite_teen_fit")
    if (
        product.classification == "eyeframe"
        and product.frame_type == "Full Rim"
        and product.frame_material in THICK_RIM_MATERIALS
        and (product.lens_width_mm is None or product.lens_width_mm <= 53.0)
    ):
        tags.append("high_rx_friendly")
    if (
        product.classification == "eyeframe"
        and product.frame_type == "Full Rim"
        and product.frame_shape in PROGRESSIVE_FRIENDLY_SHAPES
    ):
        tags.append("progressive_friendly")
    if product.frame_material in LIGHTWEIGHT_MATERIALS:
        tags.append("featherlight")

    return tags


_MATERIAL_BASE_WEIGHT_G: dict[str, float] = {
    "Titanium": 11.0,
    "Wire": 11.5,
    "Ultem": 12.0,
    "TR90": 14.0,
    "Polycarbonate": 16.0,
    "Stainless Steel": 18.0,
    "Metal": 20.0,
    "Non-Metal": 21.0,
    "Acetate": 24.0,
    "HD Acetate": 24.5,
    "Italian Acetate": 26.0,
    "Japanese Acetate": 26.0,
}

_RIM_WEIGHT_DELTA_G: dict[str, float] = {
    "Rimless": -5.0,
    "Half Rim": -3.0,
    "Full Rim": 0.0,
}

_SIZE_WEIGHT_DELTA_G: dict[str, float] = {
    "Extra Narrow": -2.0,
    "Narrow": -1.0,
    "Medium": 0.0,
    "Wide": 2.0,
    "Extra Wide": 3.5,
}


def estimate_frame_weight(product: EyewearProduct) -> tuple[float, str]:
    """Deterministic frame weight estimate (grams) & weight tier from material, rim, size & type."""
    base = _MATERIAL_BASE_WEIGHT_G.get(product.frame_material, 19.0)
    rim_delta = _RIM_WEIGHT_DELTA_G.get(product.frame_type, 0.0)
    size_delta = _SIZE_WEIGHT_DELTA_G.get(product.frame_size or "", 0.0)
    if size_delta == 0.0 and product.frame_width_mm is not None:
        if product.frame_width_mm < 130:
            size_delta = -1.5
        elif product.frame_width_mm > 142:
            size_delta = 2.5
    sun_delta = 5.0 if product.classification == "sunglasses" else 0.0

    weight_g = round(max(8.0, base + rim_delta + size_delta + sun_delta), 1)
    if weight_g <= 15.0:
        tier = "Featherlight"
    elif weight_g <= 20.0:
        tier = "Lightweight"
    elif weight_g <= 26.0:
        tier = "Balanced"
    else:
        tier = "Substantial"
    return weight_g, tier


def extract_rx_metrics(
    *,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    max_sphere_abs: float | None = None,
    vision: str | None = None,
    pd_mm: float | None = None,
) -> dict[str, Any]:
    """Unify PrescriptionProfile, FaceFitProfile, and explicit constraints into optical metrics."""
    sph_r = rx.sph_right if (rx and rx.sph_right is not None) else (face.sph_right if face else None)
    sph_l = rx.sph_left if (rx and rx.sph_left is not None) else (face.sph_left if face else None)
    cyl_r = rx.cyl_right if (rx and rx.cyl_right is not None) else (face.cyl_right if face else None)
    cyl_l = rx.cyl_left if (rx and rx.cyl_left is not None) else (face.cyl_left if face else None)
    axis_r = rx.axis_right if (rx and rx.axis_right is not None) else (face.axis_right if face else None)
    axis_l = rx.axis_left if (rx and rx.axis_left is not None) else (face.axis_left if face else None)
    add_r = rx.add_right if (rx and rx.add_right is not None) else (face.add_right if face else None)
    add_l = rx.add_left if (rx and rx.add_left is not None) else (face.add_left if face else None)

    sph_vals = [v for v in (sph_r, sph_l) if v is not None]
    cyl_vals = [v for v in (cyl_r, cyl_l) if v is not None]
    add_vals = [v for v in (add_r, add_l) if v is not None and v > 0]

    max_sph = max((abs(v) for v in sph_vals), default=0.0)
    if max_sphere_abs is not None and max_sphere_abs > max_sph:
        max_sph = float(max_sphere_abs)

    vision_low = (vision or (face.vision if face else "") or "").lower()
    if max_sph == 0.0 and not sph_vals:
        if "high myopia" in vision_low or "beyond" in vision_low:
            max_sph = 5.5
        elif "moderate myopia" in vision_low:
            max_sph = 3.5
        elif "mild myopia" in vision_low:
            max_sph = 1.5
        elif "hyperopia" in vision_low:
            max_sph = 2.0

    max_cyl = max((abs(v) for v in cyl_vals), default=0.0)

    # Total meridian power determines true worst-case edge/center thickness
    meridians: list[float] = []
    if sph_r is not None or cyl_r is not None:
        meridians.append(abs((sph_r or 0.0) + (cyl_r or 0.0)))
        meridians.append(abs(sph_r or 0.0))
    if sph_l is not None or cyl_l is not None:
        meridians.append(abs((sph_l or 0.0) + (cyl_l or 0.0)))
        meridians.append(abs(sph_l or 0.0))
    max_meridian = max(meridians, default=max_sph)
    if max_sph > max_meridian:
        max_meridian = max_sph

    # Signed dominant power for myopia vs hyperopia sagitta thickness
    signed_candidates: list[float] = []
    if sph_r is not None:
        signed_candidates.extend([sph_r, sph_r + (cyl_r or 0.0)])
    if sph_l is not None:
        signed_candidates.extend([sph_l, sph_l + (cyl_l or 0.0)])
    if signed_candidates:
        dominant_signed = max(signed_candidates, key=lambda x: abs(x))
    elif max_sph > 0:
        dominant_signed = max_sph if "hyperopia" in vision_low else -max_sph
    else:
        dominant_signed = 0.0

    max_plus = max((v for v in sph_vals if v > 0), default=0.0)
    max_add = max(add_vals, default=0.0)
    anisometropia = (
        round(abs(sph_r - sph_l), 2)
        if sph_r is not None and sph_l is not None
        else 0.0
    )

    eff_pd = pd_mm
    if eff_pd is None and rx is not None:
        if rx.pd_mm is not None:
            eff_pd = rx.pd_mm
        elif rx.pd_right is not None and rx.pd_left is not None:
            eff_pd = round(rx.pd_right + rx.pd_left, 1)
    if eff_pd is None and face is not None:
        eff_pd = face.pd_mm

    needs_progressive = bool(
        max_add > 0
        or (rx is not None and rx.rx_type in {"progressive", "bifocal"})
    )
    has_prism = bool(
        rx is not None and ((rx.prism_right or "").strip() or (rx.prism_left or "").strip())
    )
    has_rx = bool(max_meridian >= 0.25 or max_add > 0 or has_prism)

    return {
        "sph_right": sph_r,
        "sph_left": sph_l,
        "cyl_right": cyl_r,
        "cyl_left": cyl_l,
        "axis_right": axis_r,
        "axis_left": axis_l,
        "add_right": add_r,
        "add_left": add_l,
        "max_sph_abs": round(max_sph, 2),
        "max_cyl_abs": round(max_cyl, 2),
        "max_meridian": round(max_meridian, 2),
        "dominant_signed": round(dominant_signed, 2),
        "max_plus_sph": round(max_plus, 2),
        "max_add": round(max_add, 2),
        "anisometropia": anisometropia,
        "pd_mm": eff_pd,
        "needs_progressive": needs_progressive,
        "has_prism": has_prism,
        "has_rx": has_rx,
        "rx_type": rx.rx_type if rx else ("progressive" if max_add > 0 else "single_vision"),
        "lens_preference": rx.lens_preference if rx else "clear",
        "activity_use": rx.activity_use if rx else "everyday",
        "patient_age_group": rx.patient_age_group if rx else "adult",
        "rx_date": rx.rx_date if rx else None,
    }


def _is_quarter_step(val: float | None) -> bool:
    if val is None:
        return True
    return abs(val * 4.0 - round(val * 4.0)) < 1e-3


_DETERMINISTIC_RX_WARNING_PREFIXES: tuple[str, ...] = (
    "Non-standard 0.25D increments detected:",
    "Cylinder power present without Axis",
    "Noticeable power difference between eyes",
    "Very strong Rx (",
    "Prism value noted on Rx",
    "Prescription date (",
    "Child/pediatric profile selected",
)


def validate_prescription(
    rx: PrescriptionProfile,
) -> tuple[PrescriptionProfile, list[VerificationCheck]]:
    """Run deterministic optical validation on a structured PrescriptionProfile."""
    checks: list[VerificationCheck] = []
    warnings: list[str] = []

    updated = rx.model_copy(deep=True)
    # Strip previously generated deterministic warnings so stale advisories clear on re-validation
    preserved_notes = [
        w
        for w in updated.warnings
        if not any(w.startswith(prefix) for prefix in _DETERMINISTIC_RX_WARNING_PREFIXES)
    ]
    if updated.pd_mm is None and updated.pd_right is not None and updated.pd_left is not None:
        updated.pd_mm = round(updated.pd_right + updated.pd_left, 1)

    # 1. Quarter-diopter step checks
    non_quarter: list[str] = []
    for label, val in (
        ("OD SPH", updated.sph_right),
        ("OS SPH", updated.sph_left),
        ("OD CYL", updated.cyl_right),
        ("OS CYL", updated.cyl_left),
        ("OD ADD", updated.add_right),
        ("OS ADD", updated.add_left),
    ):
        if not _is_quarter_step(val):
            non_quarter.append(f"{label} ({val})")
    if non_quarter:
        msg = f"Non-standard 0.25D increments detected: {', '.join(non_quarter)}. Please confirm with your prescription."
        warnings.append(msg)
        checks.append(VerificationCheck(rule="rx_step", label="Power Step Check", status="warn", detail=msg))

    # 2. Cylinder requires Axis
    missing_axis: list[str] = []
    if updated.cyl_right is not None and abs(updated.cyl_right) >= 0.25:
        if updated.axis_right is None or updated.axis_right == 0:
            missing_axis.append("Right Eye (OD)")
    if updated.cyl_left is not None and abs(updated.cyl_left) >= 0.25:
        if updated.axis_left is None or updated.axis_left == 0:
            missing_axis.append("Left Eye (OS)")
    if missing_axis:
        msg = f"Cylinder power present without Axis (1–180°) for {', '.join(missing_axis)}."
        warnings.append(msg)
        checks.append(VerificationCheck(rule="rx_axis", label="Axis Required", status="fail", detail=msg))
    elif (updated.cyl_right and abs(updated.cyl_right) >= 0.25) or (
        updated.cyl_left and abs(updated.cyl_left) >= 0.25
    ):
        checks.append(
            VerificationCheck(
                rule="rx_axis",
                label="Astigmatism Axis Verified",
                status="pass",
                detail="Cylinder and Axis angles are properly paired.",
            )
        )

    # 3. ADD power -> Progressive / Bifocal detection
    max_add = max((v for v in (updated.add_right, updated.add_left) if v is not None), default=0.0)
    if max_add > 0:
        if updated.rx_type == "single_vision":
            updated.rx_type = "progressive"
        checks.append(
            VerificationCheck(
                rule="rx_add",
                label="Near Addition (ADD)",
                status="info",
                detail=f"ADD +{max_add:.2f}D detected — Progressive or Bifocal frames & lenses will be prioritized.",
            )
        )

    # 4. Anisometropia check
    if updated.sph_right is not None and updated.sph_left is not None:
        diff = abs(updated.sph_right - updated.sph_left)
        if diff >= 2.0:
            msg = (
                f"Noticeable power difference between eyes ({diff:.2f}D anisometropia) — "
                "lightweight Full Rim frames with high-index lenses help keep left/right weight balanced."
            )
            warnings.append(msg)
            checks.append(VerificationCheck(rule="rx_aniso", label="Anisometropia Advisory", status="warn", detail=msg))

    # 5. Extreme power / custom lab referral
    m = extract_rx_metrics(rx=updated)
    if m["max_meridian"] > 8.0 or m["max_cyl_abs"] > 4.0:
        msg = (
            f"Very strong Rx (meridian ±{m['max_meridian']:.2f}D, CYL {m['max_cyl_abs']:.2f}D) — "
            "requires custom lab surfacing and optician fitting verification."
        )
        warnings.append(msg)
        checks.append(VerificationCheck(rule="rx_extreme", label="Custom Lab Rx", status="warn", detail=msg))

    # 6. Prism clinical flag
    if m["has_prism"]:
        msg = "Prism value noted on Rx — requires direct optician verification before lens edging."
        warnings.append(msg)
        checks.append(VerificationCheck(rule="rx_prism", label="Prism Referral", status="warn", detail=msg))

    # 7. Rx expiry check (> 24 months)
    if updated.rx_date:
        try:
            parsed_date = dt.date.fromisoformat(updated.rx_date[:10])
            age_days = (dt.date.today() - parsed_date).days
            if age_days > 730:
                msg = f"Prescription date ({updated.rx_date[:10]}) is over 2 years old — consider an updated eye exam."
                warnings.append(msg)
                checks.append(VerificationCheck(rule="rx_expiry", label="Rx Age Check", status="warn", detail=msg))
            elif age_days >= 0:
                checks.append(
                    VerificationCheck(
                        rule="rx_expiry",
                        label="Rx Validity",
                        status="pass",
                        detail=f"Prescription dated {updated.rx_date[:10]} is within standard 2-year validity.",
                    )
                )
        except ValueError:
            pass

    # 8. Pediatric age check
    if updated.patient_age_group == "child":
        msg = (
            "Child/pediatric profile selected — note our catalog carries adult & teen (15+) frames; "
            "children under 12 need flexible pediatric frames + Polycarbonate lenses."
        )
        warnings.append(msg)
        checks.append(VerificationCheck(rule="rx_pediatric", label="Pediatric Safety", status="warn", detail=msg))

    if not checks:
        checks.append(
            VerificationCheck(
                rule="rx_valid",
                label="Prescription Validated",
                status="pass",
                detail="All optical fields pass deterministic validation.",
            )
        )

    # Preserve any prior OCR notes without duplicating or retaining stale deterministic warnings
    merged_warnings = list(dict.fromkeys([*preserved_notes, *warnings]))
    updated.warnings = merged_warnings
    return updated, checks


def estimate_lens_thickness(
    *,
    product: EyewearProduct | None,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    max_sphere_abs: float | None = None,
    selected_index: str = "1.56",
) -> list[LensThicknessEstimate]:
    """Deterministic optical sagitta estimate comparing edge/center thickness across refractive indices."""
    m = extract_rx_metrics(rx=rx, face=face, max_sphere_abs=max_sphere_abs)
    power = m["dominant_signed"]
    abs_power = max(abs(power), m["max_meridian"])
    if abs_power < 1.5:
        return []

    lens_w = (product.lens_width_mm if product and product.lens_width_mm else 52.0)
    bridge = (product.bridge_mm if product and product.bridge_mm else 18.0)
    pd_val = m["pd_mm"] or 62.0
    frame_pd = lens_w + bridge
    decentration = max(0.0, (frame_pd - pd_val) / 2.0)
    # Effective semi-diameter in mm (capped sensibly)
    semi_d = min(38.0, max(21.0, (lens_w / 2.0) + decentration))

    rim_depth_mm = (
        4.3
        if product and product.frame_type == "Full Rim" and product.frame_material in THICK_RIM_MATERIALS
        else 2.6
    )

    is_hyperopia = power > 0
    specs = [
        ("1.56", "Standard 1.56", 1.56, 0.0),
        ("1.59", "Polycarb 1.59", 1.59, 400.0),
        ("1.60", "Thin 1.60", 1.60, 500.0),
        ("1.67", "High-Index 1.67", 1.67, 1200.0),
        ("1.74", "Ultra-Thin 1.74", 1.74, 2000.0),
    ]

    # Pick recommended index tier
    if abs_power >= 6.0:
        rec_idx = "1.74"
    elif abs_power >= 4.0:
        rec_idx = "1.67"
    elif product and product.frame_type in {"Rimless", "Half Rim"}:
        rec_idx = "1.59"
    elif abs_power >= 2.5:
        rec_idx = "1.60"
    else:
        rec_idx = "1.56"

    out: list[LensThicknessEstimate] = []
    for idx_code, label, n, addon in specs:
        sag = (semi_d * semi_d * abs_power) / (2000.0 * (n - 1.0))
        if is_hyperopia:
            edge_mm = 1.4
            center_mm = round(edge_mm + sag, 1)
            protrudes = center_mm > rim_depth_mm + 1.2
        else:
            center_mm = 1.6 if n >= 1.67 else 1.8
            edge_mm = round(center_mm + sag, 1)
            protrudes = edge_mm > rim_depth_mm

        out.append(
            LensThicknessEstimate(
                index=idx_code,
                label=label,
                edge_mm=edge_mm,
                center_mm=center_mm,
                recommended=(idx_code == rec_idx),
                protrudes_rim=protrudes,
                addon_price=addon,
            )
        )
    return out


# Authoritative deterministic lens catalog
LENS_CATALOG: dict[str, dict[str, Any]] = {
    "AG_156": {
        "name": "Anti-Glare Single Vision / Zero Power (1.56)",
        "addon_price": 0.0,
        "lens_index": "1.56",
        "lens_category": "single_vision",
        "lens_material": "CR-39",
        "tint_type": "clear",
        "features": ["Anti-Glare", "Scratch Resistant", "UV400"],
        "reason": "Standard anti-glare lenses included at ₹0 add-on",
    },
    "POLY_159": {
        "name": "Impact-Resistant Polycarbonate (1.59)",
        "addon_price": 400.0,
        "lens_index": "1.59",
        "lens_category": "single_vision",
        "lens_material": "Polycarbonate",
        "tint_type": "clear",
        "features": ["Shatterproof Polycarbonate", "Drill/Groove Safe", "UV400", "Anti-Glare"],
        "reason": "Shatter-resistant Polycarbonate 1.59 recommended for rimless/half-rim safety or active sports",
    },
    "POLY_159_BLU": {
        "name": "Impact-Resistant Polycarbonate + Blu (1.59)",
        "addon_price": 700.0,
        "lens_index": "1.59",
        "lens_category": "single_vision",
        "lens_material": "Polycarbonate",
        "tint_type": "blue_cut",
        "features": ["Shatterproof Polycarbonate", "Blue-Cut Filter", "Drill/Groove Safe", "UV400"],
        "reason": "Impact-resistant Polycarbonate paired with digital blue-cut protection",
    },
    "BLU_160": {
        "name": "Blu Screen Anti-Glare Lenses (1.60)",
        "addon_price": 500.0,
        "lens_index": "1.60",
        "lens_category": "single_vision",
        "lens_material": "MR-8 High-Index",
        "tint_type": "blue_cut",
        "features": ["Blue-Cut Filter", "Thin 1.60", "Anti-Glare", "Hydrophobic"],
        "reason": "Blue-cut digital screen protection paired for long screen sessions",
    },
    "DRIVE_160": {
        "name": "Night-Drive Anti-Glare Lenses (1.60)",
        "addon_price": 800.0,
        "lens_index": "1.60",
        "lens_category": "single_vision",
        "lens_material": "MR-8 High-Index",
        "tint_type": "driving",
        "features": ["Headlight Glare Reduction", "High Contrast", "Thin 1.60", "UV400"],
        "reason": "Engineered anti-reflective coating cuts oncoming headlight halo during night driving",
    },
    "PHOTO_160": {
        "name": "Photochromic Light-Adaptive Lenses (1.60)",
        "addon_price": 1100.0,
        "lens_index": "1.60",
        "lens_category": "single_vision",
        "lens_material": "MR-8 High-Index",
        "tint_type": "photochromic",
        "features": ["Clear Indoors / Dark Outdoors", "UV400", "Anti-Glare", "Thin 1.60"],
        "reason": "Automatically tints outdoors in sunlight and clears indoors — 2-in-1 convenience",
    },
    "HI_167": {
        "name": "Thin & Light 1.67 High-Index",
        "addon_price": 1200.0,
        "lens_index": "1.67",
        "lens_category": "single_vision",
        "lens_material": "MR-7 High-Index",
        "tint_type": "clear",
        "features": ["Thin & Light 1.67 High-Index", "Aspheric", "Anti-Glare", "Scratch Resistant"],
        "reason": "Paired 1.67 high-index lenses to slim down edge thickness and keep frames light",
    },
    "HI_167_BLU": {
        "name": "Thin & Light 1.67 High-Index + Blu",
        "addon_price": 1400.0,
        "lens_index": "1.67",
        "lens_category": "single_vision",
        "lens_material": "MR-7 High-Index",
        "tint_type": "blue_cut",
        "features": ["Thin & Light 1.67 High-Index", "Blue-Cut Screen Filter", "Aspheric", "Anti-Glare"],
        "reason": "Paired 1.67 high-index + blue-cut lenses for strong prescription & long screen hours",
    },
    "PHOTO_167": {
        "name": "Photochromic 1.67 High-Index",
        "addon_price": 1900.0,
        "lens_index": "1.67",
        "lens_category": "single_vision",
        "lens_material": "MR-7 High-Index",
        "tint_type": "photochromic",
        "features": ["Clear Indoors / Dark Outdoors", "Thin 1.67 High-Index", "UV400", "Anti-Glare"],
        "reason": "High-index thin lenses with automatic outdoor sun tinting",
    },
    "HI_174": {
        "name": "Ultra-Thin 1.74 High-Index",
        "addon_price": 2000.0,
        "lens_index": "1.74",
        "lens_category": "single_vision",
        "lens_material": "Ultra High-Index",
        "tint_type": "clear",
        "features": ["Ultra-Thin 1.74 High-Index", "Aspheric", "Anti-Glare", "Scratch Resistant"],
        "reason": "Recommended 1.74 ultra-thin lenses for strong power to minimize edge thickness",
    },
    "HI_174_BLU": {
        "name": "Ultra-Thin 1.74 High-Index + Blu",
        "addon_price": 2200.0,
        "lens_index": "1.74",
        "lens_category": "single_vision",
        "lens_material": "Ultra High-Index",
        "tint_type": "blue_cut",
        "features": ["Ultra-Thin 1.74 High-Index", "Blue-Cut Screen Filter", "Aspheric", "Anti-Glare"],
        "reason": "Ultra-thin 1.74 + blue-cut screen protection for high power",
    },
    "BIFOCAL_156": {
        "name": "Kryptok / Flat-Top Bifocal (1.56)",
        "addon_price": 1200.0,
        "lens_index": "1.56",
        "lens_category": "bifocal",
        "lens_material": "CR-39",
        "tint_type": "clear",
        "features": ["Distance + Near Segment", "Anti-Glare", "UV400"],
        "reason": "Classic two-zone bifocal lens for distance and near reading ADD",
    },
    "PROG_160": {
        "name": "Digital Freeform Progressive (1.60)",
        "addon_price": 2200.0,
        "lens_index": "1.60",
        "lens_category": "progressive",
        "lens_material": "MR-8 High-Index",
        "tint_type": "clear",
        "features": ["No-Line Distance/Mid/Near", "Wide Corridor", "Anti-Glare", "Thin 1.60"],
        "reason": "Seamless multi-distance progressive lenses paired for your ADD power",
    },
    "PROG_160_PHOTO": {
        "name": "Digital Progressive + Photochromic (1.60)",
        "addon_price": 3000.0,
        "lens_index": "1.60",
        "lens_category": "progressive",
        "lens_material": "MR-8 High-Index",
        "tint_type": "photochromic",
        "features": ["No-Line Progressive", "Light-Adaptive Sun Tint", "UV400", "Anti-Glare"],
        "reason": "All-distance progressive lenses that also adapt to outdoor sunlight",
    },
    "PROG_167": {
        "name": "Thin High-Index Progressive (1.67)",
        "addon_price": 3200.0,
        "lens_index": "1.67",
        "lens_category": "progressive",
        "lens_material": "MR-7 High-Index",
        "tint_type": "clear",
        "features": ["No-Line Progressive", "Thin 1.67 High-Index", "Wide Corridor", "Anti-Glare"],
        "reason": "High-index progressive lenses for strong distance + near ADD prescriptions",
    },
    "SUN_UV400": {
        "name": "UV400 Tinted Sun Lenses (Included)",
        "addon_price": 0.0,
        "lens_index": "1.50",
        "lens_category": "sun_non_rx",
        "lens_material": "Polycarbonate",
        "tint_type": "tinted_sun",
        "features": ["UV400", "Scratch Resistant"],
        "reason": "Standard UV400 sun lenses included",
    },
    "SUN_POLARIZED": {
        "name": "UV400 Polarized Sun Lenses (Included)",
        "addon_price": 0.0,
        "lens_index": "1.50",
        "lens_category": "sun_non_rx",
        "lens_material": "Polycarbonate",
        "tint_type": "polarized_sun",
        "features": ["UV400", "Polarized Glare Reduction"],
        "reason": "Polarized UV400 sun protection included with sunglasses",
    },
    "SUN_RX_POLARIZED": {
        "name": "Prescription Polarized UV400 Tint (1.60)",
        "addon_price": 600.0,
        "lens_index": "1.60",
        "lens_category": "sun_rx",
        "lens_material": "MR-8 High-Index",
        "tint_type": "polarized_sun",
        "features": ["UV400", "Polarized", "Anti-Glare", "Prescription Ready"],
        "reason": "Paired with prescription UV400 polarized lenses for glare-free vision",
    },
    "SUN_RX_HI167": {
        "name": "Prescription High-Index Polarized (1.67)",
        "addon_price": 1600.0,
        "lens_index": "1.67",
        "lens_category": "sun_rx",
        "lens_material": "MR-7 High-Index",
        "tint_type": "polarized_sun",
        "features": ["UV400", "Polarized", "Thin 1.67 High-Index", "Anti-Glare"],
        "reason": "Thin 1.67 polarized prescription sun lenses for high power",
    },
    "CONTACT_LENS_BOX": {
        "name": "Contact Lens Box (Rx Power Included)",
        "addon_price": 0.0,
        "lens_index": "1.42",
        "lens_category": "contact_lens",
        "lens_material": "Hydrogel / Silicone Hydrogel",
        "tint_type": "clear",
        "features": ["Rx Power Included in Box", "UV Protection", "High Oxygen Permeability"],
        "reason": "Contact lenses are priced per box with your optical power — no separate eyeglass lens add-on",
    },
    "PREFITTED_NON_RX": {
        "name": "Pre-Fitted Factory Lenses (Included)",
        "addon_price": 0.0,
        "lens_index": "1.59",
        "lens_category": "reading",
        "lens_material": "Polycarbonate",
        "tint_type": "clear",
        "features": ["Pre-Fitted Factory Lenses", "UV Protection", "₹0 Add-On"],
        "reason": "Ready-to-wear specialty/pre-fitted eyewear includes factory lenses at ₹0 add-on",
    },
}


def _evaluate_single_lens_compat(
    *,
    code: str,
    spec: dict[str, Any],
    product: EyewearProduct | None,
    metrics: dict[str, Any],
) -> tuple[bool, str]:
    """Quick per-option compatibility verdict for the Cart Lens Configurator."""
    meridian = metrics["max_meridian"]
    idx_val = float(spec["lens_index"])
    cat = spec["lens_category"]

    if code == "PREFITTED_NON_RX":
        return True, "Factory pre-fitted lenses included at ₹0 add-on."

    if product is not None:
        if product.classification == "contact_lens":
            if cat == "contact_lens":
                return True, "Priced per contact lens box with your optical power."
            return False, "Contact lenses do not use eyeglass lens add-ons."
        if product.classification == "sunglasses" and cat not in {"sun_non_rx", "sun_rx"}:
            return False, "Sunglasses frame requires sun-tinted or polarized lenses."
        if product.classification == "eyeframe" and cat in {"sun_non_rx", "sun_rx", "contact_lens"}:
            return False, "Use Photochromic or a Clip-On frame for sun tinting on eyeframes."

        if product.frame_type in {"Rimless", "Half Rim"} and spec["lens_index"] == "1.56":
            return False, f"{product.frame_type} mounts chip standard 1.56 CR-39; choose Polycarbonate 1.59 or 1.60+."

        if product.frame_type == "Rimless" and meridian >= 4.0:
            return False, f"Rimless frame is unsafe for ±{meridian:.2f}D total power — switch to Full Rim."

        if cat in {"progressive", "bifocal"} and product.frame_type == "Rimless":
            return False, "Progressives/Bifocals work best in sturdy Full Rim frames for stable corridor alignment."

    if meridian >= 6.0 and idx_val < 1.67:
        return False, f"Index {spec['lens_index']} will be very thick at ±{meridian:.2f}D — upgrade to 1.67 or 1.74."
    if meridian >= 4.0 and idx_val < 1.60:
        return False, f"Index {spec['lens_index']} creates noticeable edge thickness at ±{meridian:.2f}D — choose 1.67+."
    if metrics["needs_progressive"] and cat == "single_vision":
        return True, "Single vision only (won't include your ADD near-reading zone)."
    return True, "Compatible with this frame & prescription."


def build_lens_package(
    code: str,
    *,
    product: EyewearProduct | None = None,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    max_sphere_abs: float | None = None,
    reason_override: str | None = None,
    include_thickness: bool = True,
) -> LensPackage:
    spec = LENS_CATALOG.get(code) or LENS_CATALOG["AG_156"]
    actual_code = code if code in LENS_CATALOG else "AG_156"
    metrics = extract_rx_metrics(rx=rx, face=face, max_sphere_abs=max_sphere_abs)
    compat, compat_note = _evaluate_single_lens_compat(
        code=actual_code, spec=spec, product=product, metrics=metrics
    )
    thickness = (
        estimate_lens_thickness(
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=max_sphere_abs,
            selected_index=spec["lens_index"],
        )
        if include_thickness and spec["lens_category"] not in {"sun_non_rx", "contact_lens"}
        else []
    )
    return LensPackage(
        code=actual_code,
        name=spec["name"],
        addon_price=spec["addon_price"],
        lens_index=spec["lens_index"],
        lens_category=spec["lens_category"],
        lens_material=spec["lens_material"],
        tint_type=spec["tint_type"],
        features=list(spec["features"]),
        reason=reason_override or spec["reason"],
        compatible=compat,
        compatibility_note=compat_note,
        thickness_comparison=thickness,
    )


def get_available_lens_packages(
    *,
    product: EyewearProduct,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    max_sphere_abs: float | None = None,
) -> list[LensPackage]:
    """Return selectable lens options for the interactive Cart Lens Configurator."""
    if product.classification == "contact_lens":
        return [
            build_lens_package(
                "CONTACT_LENS_BOX",
                product=product,
                rx=rx,
                face=None,
                include_thickness=False,
            )
        ]
    if any(
        t in product.specialty_tags
        for t in ("swimming_goggles", "safety_goggles", "reading_prefitted", "non_power_plano")
    ):
        return [
            build_lens_package(
                "PREFITTED_NON_RX",
                product=product,
                rx=rx,
                face=None,
                include_thickness=False,
            )
        ]
    metrics = extract_rx_metrics(rx=rx, face=face, max_sphere_abs=max_sphere_abs)
    if product.classification == "sunglasses":
        codes = ["SUN_UV400", "SUN_POLARIZED", "SUN_RX_POLARIZED", "SUN_RX_HI167"]
    else:
        codes = [
            "AG_156",
            "POLY_159",
            "BLU_160",
            "DRIVE_160",
            "PHOTO_160",
            "HI_167",
            "HI_167_BLU",
            "PHOTO_167",
            "HI_174",
            "HI_174_BLU",
        ]
        if metrics["needs_progressive"] or metrics["patient_age_group"] == "senior":
            codes = ["PROG_160", "PROG_160_PHOTO", "PROG_167", "BIFOCAL_156", *codes]
        else:
            codes.extend(["PROG_160", "BIFOCAL_156"])

    return [
        build_lens_package(
            c,
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=max_sphere_abs,
            include_thickness=False,
        )
        for c in codes
    ]


def select_lens_package(
    *,
    classification: str,
    requires_blue_cut: bool = False,
    requires_polarized: bool = False,
    requires_photochromic: bool = False,
    requires_progressive: bool = False,
    requires_bifocal: bool = False,
    requires_driving: bool = False,
    requires_impact_resistant: bool = False,
    max_sphere_abs: float | None = None,
    vision: str | None = None,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    product: EyewearProduct | None = None,
    lens_override_code: str | None = None,
) -> LensPackage:
    """Deterministically pairs the safest, cost-transparent lens package."""
    if classification == "contact_lens":
        pack_info = f" ({product.cl_pack_size})" if (product and product.cl_pack_size) else ""
        disp_info = f" · {product.cl_disposability}" if (product and product.cl_disposability) else ""
        power_info = f"{product.cl_power_type}" if (product and product.cl_power_type) else "Contact Lens"
        return build_lens_package(
            "CONTACT_LENS_BOX",
            product=product,
            rx=rx,
            face=None,
            include_thickness=False,
            reason_override=f"{power_info}{pack_info}{disp_info} — priced per box directly (₹0 add-on)",
        )

    if product is not None and any(
        t in product.specialty_tags
        for t in ("swimming_goggles", "safety_goggles", "reading_prefitted", "non_power_plano")
    ):
        if "swimming_goggles" in product.specialty_tags:
            note = "Pre-fitted non-prescription (plano) anti-fog swim lenses included (₹0 add-on)"
        elif "safety_goggles" in product.specialty_tags:
            note = "Pre-fitted clear protective polycarbonate shield (non-ANSI, zero-power; ₹0 add-on)"
        elif "reading_prefitted" in product.specialty_tags:
            note = "Pre-fitted BLU reading power lenses included (₹0 add-on)"
        else:
            note = "Pre-fitted zero-power BLU screen lenses included (₹0 add-on)"
        return build_lens_package(
            "PREFITTED_NON_RX",
            product=product,
            rx=rx,
            face=None,
            include_thickness=False,
            reason_override=note,
        )

    if product is not None and ("kids_pediatric" in product.specialty_tags or product.product_gender.startswith("Kids")):
        requires_impact_resistant = True

    if lens_override_code and lens_override_code in LENS_CATALOG:
        spec = LENS_CATALOG[lens_override_code]
        # Only honor override if classification matches (eyeframe vs sunglasses)
        is_sun_pkg = spec["lens_category"] in {"sun_non_rx", "sun_rx"}
        if (classification == "sunglasses") == is_sun_pkg:
            return build_lens_package(
                lens_override_code,
                product=product,
                rx=rx,
                face=face,
                max_sphere_abs=max_sphere_abs,
                reason_override=f"Custom lens selected: {spec['reason']}",
            )

    metrics = extract_rx_metrics(
        rx=rx, face=face, max_sphere_abs=max_sphere_abs, vision=vision
    )
    power = metrics["max_meridian"]

    if rx is not None:
        if rx.lens_preference == "blue_cut" or rx.activity_use == "screen_office":
            requires_blue_cut = True
        if rx.lens_preference == "photochromic":
            requires_photochromic = True
        if rx.lens_preference == "driving_ag" or rx.activity_use == "driving":
            requires_driving = True
        if rx.lens_preference == "polarized_sun":
            requires_polarized = True
        if rx.activity_use == "sports_active" or rx.patient_age_group in {"child", "teen"}:
            requires_impact_resistant = True
        if rx.rx_type == "progressive" or metrics["max_add"] > 0:
            requires_progressive = True
        if rx.rx_type == "bifocal":
            requires_bifocal = True

    if classification == "sunglasses":
        if power >= 4.0:
            return build_lens_package(
                "SUN_RX_HI167",
                product=product,
                rx=rx,
                face=face,
                max_sphere_abs=power,
                reason_override=f"Paired 1.67 high-index polarized Rx sun lenses for ±{power:.2f}D power",
            )
        if power >= 0.5:
            return build_lens_package(
                "SUN_RX_POLARIZED",
                product=product,
                rx=rx,
                face=face,
                max_sphere_abs=power,
                reason_override=f"Paired with prescription UV400 polarized lenses for power ±{power:.2f}D",
            )
        if requires_polarized:
            return build_lens_package("SUN_POLARIZED", product=product, rx=rx, face=face)
        return build_lens_package("SUN_UV400", product=product, rx=rx, face=face)

    # Eyeframes: Progressive / Bifocal first when ADD > 0 or explicitly requested
    if requires_bifocal:
        return build_lens_package(
            "BIFOCAL_156",
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=power,
        )
    if requires_progressive:
        if power >= 4.0:
            code = "PROG_167"
        elif requires_photochromic:
            code = "PROG_160_PHOTO"
        else:
            code = "PROG_160"
        return build_lens_package(
            code,
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=power,
        )

    # High power single vision
    if power >= 6.0:
        code = "HI_174_BLU" if requires_blue_cut else "HI_174"
        return build_lens_package(
            code,
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=power,
            reason_override=f"Recommended 1.74 ultra-thin lenses for strong power (±{power:.2f}D) to avoid thick edges",
        )

    if power >= 4.0:
        if requires_photochromic:
            code = "PHOTO_167"
        elif requires_blue_cut:
            code = "HI_167_BLU"
        else:
            code = "HI_167"
        return build_lens_package(
            code,
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=power,
            reason_override=f"Paired 1.67 high-index lenses for high prescription (±{power:.2f}D) to keep frames light",
        )

    if requires_photochromic:
        return build_lens_package("PHOTO_160", product=product, rx=rx, face=face, max_sphere_abs=power)

    if requires_impact_resistant or (
        product is not None and product.frame_type in {"Rimless", "Half Rim"} and power >= 0.5
    ):
        code = "POLY_159_BLU" if requires_blue_cut else "POLY_159"
        reason = (
            f"Shatterproof Polycarbonate 1.59 paired for {product.frame_type} mount durability"
            if (product is not None and product.frame_type in {"Rimless", "Half Rim"} and not requires_impact_resistant)
            else None
        )
        return build_lens_package(
            code,
            product=product,
            rx=rx,
            face=face,
            max_sphere_abs=power,
            reason_override=reason,
        )

    if requires_driving and not requires_blue_cut:
        return build_lens_package("DRIVE_160", product=product, rx=rx, face=face, max_sphere_abs=power)

    if requires_blue_cut:
        return build_lens_package("BLU_160", product=product, rx=rx, face=face, max_sphere_abs=power)

    return build_lens_package("AG_156", product=product, rx=rx, face=face, max_sphere_abs=power)


def evaluate_frame_lens_compatibility(
    *,
    product: EyewearProduct,
    lens_pkg: LensPackage,
    rx: PrescriptionProfile | None = None,
    face: FaceFitProfile | None = None,
    max_sphere_abs: float | None = None,
    pd_mm: float | None = None,
) -> list[VerificationCheck]:
    """Run deterministic optical compatibility checks between a specific frame and lens + Rx."""
    checks: list[VerificationCheck] = []
    m = extract_rx_metrics(rx=rx, face=face, max_sphere_abs=max_sphere_abs, pd_mm=pd_mm)
    meridian = m["max_meridian"]
    max_plus = m["max_plus_sph"]
    max_cyl = m["max_cyl_abs"]
    eff_pd = m["pd_mm"]

    # Contact Lens specific optical verification (Rx-driven, never face-photo driven)
    if product.classification == "contact_lens":
        is_toric = "contact_toric" in product.specialty_tags
        is_multifocal = "contact_multifocal" in product.specialty_tags
        is_zero = "contact_zero_power" in product.specialty_tags

        if max_cyl >= 0.75:
            if is_toric:
                checks.append(
                    VerificationCheck(
                        rule="cl_toric_match",
                        label="Toric Astigmatism Match",
                        status="pass",
                        detail=f"Toric cylindrical contact lens matches your {max_cyl:.2f}D astigmatism.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="cl_toric_match",
                        label="Astigmatism Advisory",
                        status="warn",
                        detail=f"Your Rx has {max_cyl:.2f}D cylinder — Toric contact lenses give sharper, rotation-stabilized clarity than spherical lenses.",
                    )
                )

        if m["needs_progressive"]:
            if is_multifocal:
                checks.append(
                    VerificationCheck(
                        rule="cl_multifocal_match",
                        label="Multifocal ADD Match",
                        status="pass",
                        detail=f"Multifocal contact lens covers your +{m['max_add']:.2f}D near ADD power.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="cl_multifocal_match",
                        label="Near ADD Advisory",
                        status="warn",
                        detail=f"Your Rx includes +{m['max_add']:.2f}D ADD — choose Multifocal contact lenses for clear distance + reading vision.",
                    )
                )

        if is_zero and m["has_rx"] and meridian >= 0.5:
            checks.append(
                VerificationCheck(
                    rule="cl_zero_power_mismatch",
                    label="Zero-Power Box Selected",
                    status="warn",
                    detail=f"This box is Zero Power (0.00D), while your active Rx is ±{meridian:.2f}D — switch to a With-Power box.",
                )
            )
        elif not checks:
            checks.append(
                VerificationCheck(
                    rule="cl_rx_fit",
                    label="Contact Lens Optical Match",
                    status="pass",
                    detail=(
                        f"{product.cl_power_type or 'Contact Lens'} · {product.cl_disposability or 'Disposable'}"
                        + (f" · {product.cl_pack_size}" if product.cl_pack_size else "")
                        + (f" · {product.cl_usage_hours} wear" if product.cl_usage_hours else "")
                    ),
                )
            )

        checks.append(
            VerificationCheck(
                rule="cl_bc_dia",
                label="Contact Lens Fit Note",
                status="info",
                detail="Confirm Base Curve (BC) & Diameter (DIA) from a contact-lens fitting before checkout; vertex conversion applies for powers ≥ ±4.00D.",
            )
        )
        return checks

    # 1. Rim Type × Power & Hyperopia Safety
    if meridian >= 4.0 or max_plus >= 3.0:
        if product.frame_type == "Rimless":
            checks.append(
                VerificationCheck(
                    rule="rx_rim_safety",
                    label="Rimless Incompatible",
                    status="fail",
                    detail=(
                        f"Rimless drill-mount is unsafe for ±{meridian:.2f}D "
                        f"(edge thickness/chipping risk). Switch to a Full Rim Acetate/TR90 frame."
                    ),
                )
            )
        elif product.frame_type == "Half Rim" and meridian >= 5.5:
            checks.append(
                VerificationCheck(
                    rule="rx_rim_safety",
                    label="Half-Rim Thickness Advisory",
                    status="warn",
                    detail=(
                        f"Half Rim exposes the lower lens edge at ±{meridian:.2f}D; "
                        "Full Rim Acetate/TR90 conceals edge thickness better."
                    ),
                )
            )
        else:
            rim_note = (
                "thick rim conceals lens edge cleanly"
                if product.frame_material in THICK_RIM_MATERIALS
                else "sturdy rim supports high-index lens"
            )
            checks.append(
                VerificationCheck(
                    rule="rx_rim_safety",
                    label="High-Rx Frame Fit",
                    status="pass",
                    detail=(
                        f"{product.frame_type} {product.frame_material} ({rim_note}) "
                        f"supports ±{meridian:.2f}D with {lens_pkg.lens_index} lenses."
                    ),
                )
            )

    # 2. Drill/Groove Material Check (Rimless / Half Rim shouldn't use brittle 1.56 CR-39)
    if (
        product.classification == "eyeframe"
        and product.frame_type in {"Rimless", "Half Rim"}
        and lens_pkg.lens_index == "1.56"
        and m["has_rx"]
    ):
        checks.append(
            VerificationCheck(
                rule="rim_lens_material",
                label="Rim Mount Material",
                status="warn",
                detail=(
                    f"{product.frame_type} frames need shatter-resistant Polycarbonate (1.59) or 1.60+ "
                    "to prevent edge chipping (1.56 CR-39 is brittle)."
                ),
            )
        )

    # 3. Lens Width & Optical Decentration Check (for moderate/high Rx)
    if meridian >= 3.5 and product.lens_width_mm is not None:
        bridge = product.bridge_mm or 18.0
        frame_pd = product.lens_width_mm + bridge
        decentration = abs(frame_pd - eff_pd) / 2.0 if eff_pd else 0.0
        if product.lens_width_mm >= 55.0 or (eff_pd and decentration > 5.0):
            checks.append(
                VerificationCheck(
                    rule="rx_decentration",
                    label="Lens Width / Thickness",
                    status="warn",
                    detail=(
                        f"Lens width {product.lens_width_mm:.0f}mm"
                        + (f" (decentration {decentration:.1f}mm/eye vs PD {eff_pd:.0f}mm)" if eff_pd else "")
                        + f" increases edge thickness at ±{meridian:.2f}D — smaller 48–52mm lenses look thinner."
                    ),
                )
            )
        else:
            checks.append(
                VerificationCheck(
                    rule="rx_decentration",
                    label="Optical Centering",
                    status="pass",
                    detail=(
                        f"Compact {product.lens_width_mm:.0f}mm lens width"
                        + (f" (decentration {decentration:.1f}mm/eye)" if eff_pd else "")
                        + " keeps high-power edges slim."
                    ),
                )
            )

    # 4. Progressive / Bifocal Corridor Compatibility
    if m["needs_progressive"] or lens_pkg.lens_category in {"progressive", "bifocal"}:
        if product.classification == "eyeframe":
            if product.frame_type == "Rimless":
                checks.append(
                    VerificationCheck(
                        rule="progressive_fit",
                        label="Progressive Mount",
                        status="warn",
                        detail="Rimless mounts flex easily and can shift progressive zones; Full Rim is recommended.",
                    )
                )
            elif product.frame_shape in PROGRESSIVE_FRIENDLY_SHAPES:
                checks.append(
                    VerificationCheck(
                        rule="progressive_fit",
                        label="Progressive Corridor",
                        status="pass",
                        detail=f"{product.frame_type} {product.frame_shape} provides generous vertical lens depth for Distance/Mid/Near zones.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="progressive_fit",
                        label="Progressive Corridor",
                        status="warn",
                        detail=f"Slim {product.frame_shape} shapes can have tight progressive corridors; taller Square/Round/Geometric shapes adapt faster.",
                    )
                )

    # 5. High Astigmatism (|CYL| >= 2.0D) Axis Stability
    if max_cyl >= 2.0:
        if product.frame_type == "Rimless":
            checks.append(
                VerificationCheck(
                    rule="astigmatism_fit",
                    label="High Astigmatism Axis",
                    status="warn",
                    detail=f"High cylinder ({max_cyl:.2f}D) is sensitive to lens rotation — Full Rim frames hold axis alignment more securely than Rimless.",
                )
            )
        else:
            checks.append(
                VerificationCheck(
                    rule="astigmatism_fit",
                    label="Astigmatism Stability",
                    status="pass",
                    detail=f"{product.frame_type} frame securely locks axis alignment for {max_cyl:.2f}D cylinder.",
                )
            )

    # 6. Pediatric Sizing Guardrail & Sports / Active / Teen Impact Safety
    is_kids_frame = "kids_pediatric" in product.specialty_tags or product.product_gender.startswith("Kids")
    if is_kids_frame:
        width_note = f", {product.frame_width_mm:.0f}mm width" if product.frame_width_mm else ""
        checks.append(
            VerificationCheck(
                rule="pediatric_fit",
                label="Kids Pediatric Sizing",
                status="pass",
                detail=(
                    f"Dedicated Lenskart Kids frame ({product.age_group or product.frame_size or 'Kids'}{width_note}) "
                    f"in flexible {product.frame_material} paired with impact-safe lenses."
                ),
            )
        )
    elif m["patient_age_group"] == "child":
        checks.append(
            VerificationCheck(
                rule="pediatric_fit",
                label="Pediatric Sizing Advisory",
                status="warn",
                detail=(
                    "Child (<12) profile active on an adult-sized frame — switch to the Kids section for "
                    "flexible Hooper pediatric frames (ages 2–12) paired with shatterproof Polycarbonate lenses."
                ),
            )
        )

    if m["activity_use"] == "sports_active" or m["patient_age_group"] in {"child", "teen"}:
        if lens_pkg.lens_material == "Polycarbonate" and product.frame_material in IMPACT_RESISTANT_MATERIALS:
            checks.append(
                VerificationCheck(
                    rule="impact_safety",
                    label="Impact Safety Verified",
                    status="pass",
                    detail=f"{product.frame_material} frame + shatterproof Polycarbonate lenses verified for active durability.",
                )
            )
        elif product.frame_type == "Rimless" or lens_pkg.lens_index == "1.56":
            checks.append(
                VerificationCheck(
                    rule="impact_safety",
                    label="Impact Safety Advisory",
                    status="warn",
                    detail="For active/teen wear, prefer flexible TR90/Polycarbonate frames with Polycarbonate 1.59 lenses.",
                )
            )

    # 7. High-Rx Sunglasses Wrap/Distortion Check
    if product.classification == "sunglasses" and meridian >= 4.0:
        checks.append(
            VerificationCheck(
                rule="sun_rx_wrap",
                label="High-Rx Sun Advisory",
                status="warn",
                detail=(
                    f"Strong power (±{meridian:.2f}D) in sunglasses can cause peripheral distortion; "
                    "also consider a Lenskart Air Switch Clip-On or Photochromic eyeframe."
                ),
            )
        )

    # 8. Clinical Advisories from Prescription (Anisometropia / Prism / Expiry)
    if m["anisometropia"] >= 2.0:
        checks.append(
            VerificationCheck(
                rule="rx_anisometropia",
                label="Eye Balance Note",
                status="info",
                detail=f"{m['anisometropia']:.2f}D difference between eyes — high-index lenses keep left/right frame weight balanced.",
            )
        )
    if m["has_prism"]:
        checks.append(
            VerificationCheck(
                rule="rx_prism",
                label="Optician Prism Check",
                status="warn",
                detail="Prism noted on prescription — confirm prism base direction with an optician before ordering.",
            )
        )

    return checks


def frame_width_matches_pd(frame_width_mm: float | None, pd_mm: float | None) -> tuple[str, str]:
    """Check whether frame width is proportionate to pupillary distance."""
    if frame_width_mm is None or pd_mm is None:
        return ("info", "Frame mm width or PD not specified; size verified via frame_size band.")
    # Heuristic optical rule: ideal total frame width is roughly 2.0x–2.35x PD
    low = pd_mm * 1.98
    high = pd_mm * 2.38
    if low <= frame_width_mm <= high:
        return (
            "pass",
            f"Frame width {frame_width_mm:.0f}mm aligns well with PD {pd_mm:.1f}mm (ideal {low:.0f}–{high:.0f}mm).",
        )
    if frame_width_mm < low:
        return (
            "warn",
            f"Frame width {frame_width_mm:.0f}mm may feel snug for PD {pd_mm:.1f}mm (ideal {low:.0f}–{high:.0f}mm).",
        )
    return (
        "warn",
        f"Frame width {frame_width_mm:.0f}mm may feel slightly wide for PD {pd_mm:.1f}mm (ideal {low:.0f}–{high:.0f}mm).",
    )
