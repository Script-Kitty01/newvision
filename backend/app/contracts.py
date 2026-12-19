"""Typed eyewear commerce, face-fit, and cart-verification contracts.

Adapted from NVIDIA Retail Shopping Assistant's `commerce_contracts.py`
(Apache-2.0) and extended with eyewear measurements, lens pairing,
cohort-backed fit signals, and deterministic Verification Receipts.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CommerceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Money(CommerceModel):
    amount: float = Field(..., ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)


class LensPackage(CommerceModel):
    code: str
    name: str
    addon_price: float = Field(default=0.0, ge=0)
    lens_index: str = "1.56"
    features: list[str] = Field(default_factory=list)
    reason: str = ""


class EyewearProduct(CommerceModel):
    product_id: str
    product_name: str
    brand_name: str
    brand_family: str
    collection_group: str | None = None
    classification: Literal["eyeframe", "sunglasses"]
    product_gender: str
    frame_shape: str
    frame_type: str
    frame_material: str
    temple_material: str | None = None
    frame_color: str
    normalized_color: str
    frame_size: str | None = None
    market_price: float = Field(..., ge=0)
    lenskart_price: float = Field(..., ge=0)
    discount_pct: float = Field(default=0.0, ge=0)
    image_url: str
    side_image_url: str | None = None
    model_name: str | None = None
    bridge_mm: float | None = None
    frame_width_mm: float | None = None
    lens_width_mm: float | None = None
    temple_length_mm: float | None = None
    purchase_count: int = Field(default=0, ge=0)
    match_score: float = Field(default=0.0)
    cohort_matches: int = Field(default=0, ge=0)
    cohort_note: str | None = None


class FaceFitProfile(CommerceModel):
    face_shape: Literal["Heart", "Oblong", "Oval", "Round", "Square"]
    skin_tone: str = "Brown"
    face_proportion: Literal["balanced", "long / narrow", "wide / short"] = "balanced"
    recommended_frame_shapes: list[str] = Field(default_factory=list)
    avoid_frame_shapes: list[str] = Field(default_factory=list)
    recommended_sizes: list[str] = Field(default_factory=list)
    recommended_colors: list[str] = Field(default_factory=list)
    pd_mm: float | None = None
    pd_band: str | None = None
    vision: str | None = None
    astigmatism: str | None = None
    sph_right: float | None = None
    sph_left: float | None = None
    cyl_right: float | None = None
    cyl_left: float | None = None
    gender: str | None = None
    source: Literal["selfie", "customer_profile", "manual"] = "manual"
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    reasoning: str = ""
    geometry_metrics: dict[str, float] = Field(default_factory=dict)


class VerificationCheck(CommerceModel):
    rule: str
    label: str
    status: Literal["pass", "warn", "fail", "info"]
    detail: str


class CartConstraints(CommerceModel):
    """Shopper constraints verified deterministically against the cart."""

    max_total_budget: float | None = None
    max_item_budget: float | None = None
    classification: Literal["eyeframe", "sunglasses"] | None = None
    frame_shapes: list[str] = Field(default_factory=list)
    frame_types: list[str] = Field(default_factory=list)
    frame_colors: list[str] = Field(default_factory=list)
    frame_materials: list[str] = Field(default_factory=list)
    frame_sizes: list[str] = Field(default_factory=list)
    product_genders: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    requires_blue_cut: bool = False
    requires_polarized: bool = False
    requires_lightweight: bool = False
    max_sphere_abs: float | None = None
    pd_mm: float | None = None
    slot_label: str = "Primary Eyewear"


class CartLine(CommerceModel):
    cart_line_id: str
    slot_label: str = "Primary Eyewear"
    product: EyewearProduct
    lens_package: LensPackage
    quantity: int = Field(default=1, ge=1)
    unit_total: float = Field(..., ge=0)
    line_total: float = Field(..., ge=0)
    savings: float = Field(default=0.0, ge=0)
    checks: list[VerificationCheck] = Field(default_factory=list)
    verified: bool = True
    alternatives: list[EyewearProduct] = Field(default_factory=list)
    constraints: CartConstraints = Field(default_factory=CartConstraints)


class VerifiedCart(CommerceModel):
    session_id: str
    lines: list[CartLine] = Field(default_factory=list)
    total_quantity: int = Field(default=0, ge=0)
    frame_subtotal: float = 0.0
    lens_subtotal: float = 0.0
    total_price: float = 0.0
    total_market_price: float = 0.0
    total_savings: float = 0.0
    currency: str = "INR"
    budget_limit: float | None = None
    overall_verified: bool = True
    cart_checks: list[VerificationCheck] = Field(default_factory=list)
    tradeoffs: list[str] = Field(default_factory=list)


class SearchCatalogInput(CommerceModel):
    query: str = ""
    classification: Literal["eyeframe", "sunglasses"] | None = None
    frame_shapes: list[str] = Field(default_factory=list)
    frame_types: list[str] = Field(default_factory=list)
    frame_colors: list[str] = Field(default_factory=list)
    frame_materials: list[str] = Field(default_factory=list)
    frame_sizes: list[str] = Field(default_factory=list)
    product_genders: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    min_price: float | None = None
    max_price: float | None = None
    lightweight_only: bool = False
    exclude_ids: list[str] = Field(default_factory=list)
    top_k: int = Field(default=8, ge=1, le=30)
    face_profile: FaceFitProfile | None = None


class SearchCatalogResult(CommerceModel):
    ok: bool = True
    total_matching: int = 0
    products: list[EyewearProduct] = Field(default_factory=list)
    excluded_near_miss: EyewearProduct | None = None
    near_miss_reason: str | None = None
    applied_filters: dict[str, Any] = Field(default_factory=dict)


class TraceStep(CommerceModel):
    step: str
    title: str
    detail: str
    status: Literal["ok", "retry", "warn"] = "ok"
    duration_ms: int = 0
    data: dict[str, Any] = Field(default_factory=dict)


class CatalogCapabilities(CommerceModel):
    product_count: int
    purchase_count: int
    customer_count: int
    classifications: list[str]
    frame_shapes: list[str]
    frame_types: list[str]
    frame_materials: list[str]
    frame_sizes: list[str]
    product_genders: list[str]
    normalized_colors: list[str]
    brand_families: list[str]
    min_price: float
    max_price: float
    lightweight_materials: list[str]
    products_with_mm_dimensions: int


class CustomerSample(CommerceModel):
    customer_id: str
    customer_name: str
    customer_gender: str
    age_years: int
    zone: str
    face_shape: Literal["Heart", "Oblong", "Oval", "Round", "Square"]
    skin_tone: str
    face_proportion: Literal["balanced", "long / narrow", "wide / short"]
    vision: str
    astigmatism: str
    sph_right: float
    cyl_right: float
    sph_left: float
    cyl_left: float
    pd_mm: float
    pd_band: str
    past_purchases: int = 1


class ChatRequest(CommerceModel):
    session_id: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    face_profile: FaceFitProfile | None = None


class ChatResponse(CommerceModel):
    session_id: str
    reply: str
    cart: VerifiedCart
    candidates: list[EyewearProduct] = Field(default_factory=list)
    trace: list[TraceStep] = Field(default_factory=list)
    tradeoff_suggestions: list[str] = Field(default_factory=list)
    grounding_verified: bool = True
    model_used: str = ""
    latency_ms: int = 0


class SwapCartItemRequest(CommerceModel):
    session_id: str
    cart_line_id: str
    new_product_id: str


class AddCartItemRequest(CommerceModel):
    session_id: str
    product_id: str
    slot_label: str | None = None
    quantity: int = Field(default=1, ge=1)


class UpdateCartQuantityRequest(CommerceModel):
    session_id: str
    cart_line_id: str
    quantity: int = Field(..., ge=0, le=50)


class RemoveCartItemRequest(CommerceModel):
    session_id: str
    cart_line_id: str


class FaceAnalyzeRequest(CommerceModel):
    image_base64: str | None = None
    geometry_metrics: dict[str, float] = Field(default_factory=dict)
    gender_hint: str | None = None
    vision_hint: str | None = None
