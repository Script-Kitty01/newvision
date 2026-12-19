"""Deterministic eyewear domain rules: face-shape fit, skin-tone color harmony,
PD/size alignment, prescription lens pairing, and frame-rim safety checks."""

from __future__ import annotations

from .contracts import FaceFitProfile, LensPackage

LIGHTWEIGHT_MATERIALS: set[str] = {
    "Titanium",
    "TR90",
    "Ultem",
    "Wire",
    "Polycarbonate",
}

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
        gender=gender,
        source=source,  # type: ignore[arg-type]
        confidence=confidence,
        reasoning=reasoning,
        geometry_metrics=geometry_metrics or {},
    )


def select_lens_package(
    *,
    classification: str,
    requires_blue_cut: bool = False,
    requires_polarized: bool = False,
    max_sphere_abs: float | None = None,
    vision: str | None = None,
) -> LensPackage:
    """Deterministically pairs the safest, cost-transparent lens package."""
    power = max_sphere_abs or 0.0
    vision_low = (vision or "").lower()
    if power == 0.0:
        if "high myopia" in vision_low or "beyond" in vision_low:
            power = 5.5
        elif "moderate myopia" in vision_low:
            power = 3.5
        elif "mild myopia" in vision_low:
            power = 1.5

    if classification == "sunglasses":
        if power >= 0.5:
            return LensPackage(
                code="SUN_RX_POLARIZED",
                name="Prescription Polarized UV400 Tint (1.60)",
                addon_price=600.0,
                lens_index="1.60",
                features=["UV400", "Polarized", "Anti-Glare", "Prescription Ready"],
                reason=f"Paired with prescription UV400 polarized lenses for power ±{power:.2f}D",
            )
        if requires_polarized:
            return LensPackage(
                code="SUN_POLARIZED",
                name="UV400 Polarized Sun Lenses (Included)",
                addon_price=0.0,
                lens_index="1.50",
                features=["UV400", "Polarized Glare Reduction"],
                reason="Polarized UV400 sun protection included with sunglasses",
            )
        return LensPackage(
            code="SUN_UV400",
            name="UV400 Tinted Sun Lenses (Included)",
            addon_price=0.0,
            lens_index="1.50",
            features=["UV400", "Scratch Resistant"],
            reason="Standard UV400 sun lenses included",
        )

    # Eyeframes
    if power >= 6.0:
        features = ["Ultra-Thin 1.74 High-Index", "Anti-Glare", "Scratch Resistant"]
        if requires_blue_cut:
            features.append("Blue-Cut Screen Filter")
        return LensPackage(
            code="HI_174_BLU" if requires_blue_cut else "HI_174",
            name="Ultra-Thin 1.74 High-Index" + (" + Blu" if requires_blue_cut else ""),
            addon_price=2200.0 if requires_blue_cut else 2000.0,
            lens_index="1.74",
            features=features,
            reason=f"Recommended 1.74 ultra-thin lenses for strong power (±{power:.2f}D) to avoid thick edges",
        )

    if power >= 4.0:
        features = ["Thin & Light 1.67 High-Index", "Anti-Glare", "Scratch Resistant"]
        if requires_blue_cut:
            features.append("Blue-Cut Screen Filter")
        return LensPackage(
            code="HI_167_BLU" if requires_blue_cut else "HI_167",
            name="Thin & Light 1.67 High-Index" + (" + Blu" if requires_blue_cut else ""),
            addon_price=1400.0 if requires_blue_cut else 1200.0,
            lens_index="1.67",
            features=features,
            reason=f"Paired 1.67 high-index lenses for high prescription (±{power:.2f}D) to keep frames light",
        )

    if requires_blue_cut:
        return LensPackage(
            code="BLU_160",
            name="Blu Screen Anti-Glare Lenses (1.60)",
            addon_price=500.0,
            lens_index="1.60",
            features=["Blue-Cut Filter", "Anti-Glare", "UV400", "Hydrophobic"],
            reason="Blue-cut digital screen protection paired for long screen sessions",
        )

    return LensPackage(
        code="AG_156",
        name="Anti-Glare Single Vision / Zero Power (1.56)",
        addon_price=0.0,
        lens_index="1.56",
        features=["Anti-Glare", "Scratch Resistant", "UV400"],
        reason="Standard anti-glare lenses included at ₹0 add-on",
    )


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
