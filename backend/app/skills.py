"""Composable domain skills over structured eyewear commerce records.

Splits eyewear commerce logic into 5 small, deterministic, independently testable
skills instead of one monolithic prompt or inline dispatcher:
  1. CustomerSkill  — Customer record lookup, Face-Fit profile, cohort intelligence
  2. SkuSkill       — Catalog + live Lenskart SKU search, detail lookup, capabilities
  3. RxSkill        — Prescription validation, guarded Rx writes, lens pairing & Rx+Sun compare
  4. OrderSkill     — Guarded cart mutations, deterministic verification, budget auto-repair
  5. StoreSkill     — City hub stock/ETA delivery window & Lenskart Gold BOGO offer math
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .cart_verifier import CartVerifierEngine
from .catalog import CatalogEngine
from .contracts import (
    CartConstraints,
    CustomerSample,
    EyewearProduct,
    FaceFitProfile,
    PrescriptionProfile,
    RxSunComparison,
    SearchCatalogInput,
    SearchCatalogResult,
    VerificationCheck,
    VerifiedCart,
)
from .eyewear_rules import build_face_fit_profile, estimate_lens_thickness, validate_prescription
from .guard_policy import (
    GuardDecision,
    evaluate_delivery_and_offers,
    evaluate_lens_write_policy,
    evaluate_precommit_write_policy,
    evaluate_rx_write_policy,
    extract_delivery_intent,
)
from .live_lenskart import LiveLenskartScraper


@dataclass(frozen=True)
class SkillResult:
    skill: str
    action: str
    ok: bool
    payload: dict[str, Any]
    guard: GuardDecision | None = None


class CustomerSkill:
    """Structured operations over Customer & Face-Fit records."""

    name = "customer_skill"

    def __init__(self, catalog: CatalogEngine, cart_engine: CartVerifierEngine) -> None:
        self.catalog = catalog
        self.cart_engine = cart_engine

    def get_customer(self, customer_id: str) -> CustomerSample | None:
        return self.catalog.get_customer(customer_id)

    def apply_customer_profile(
        self, session_id: str, customer_id: str
    ) -> SkillResult:
        cust = self.catalog.get_customer(customer_id)
        if cust is None:
            return SkillResult(
                skill=self.name,
                action="apply_customer_profile",
                ok=False,
                payload={"error": f"Customer '{customer_id}' not found."},
            )
        profile = build_face_fit_profile(
            face_shape=cust.face_shape,
            skin_tone=cust.skin_tone,
            face_proportion=cust.face_proportion,
            pd_mm=cust.pd_mm,
            pd_band=cust.pd_band,
            vision=cust.vision,
            astigmatism=cust.astigmatism,
            sph_right=cust.sph_right,
            sph_left=cust.sph_left,
            cyl_right=cust.cyl_right,
            cyl_left=cust.cyl_left,
            axis_right=cust.axis_right,
            axis_left=cust.axis_left,
            gender="Men" if cust.customer_gender == "male" else "Women",
            source="customer_profile",
            confidence=1.0,
        )
        age_grp = (
            "teen"
            if cust.age_years < 18
            else ("senior" if cust.age_years >= 45 else "adult")
        )
        has_power = (
            abs(cust.sph_right) >= 0.25
            or abs(cust.sph_left) >= 0.25
            or abs(cust.cyl_right) >= 0.25
            or abs(cust.cyl_left) >= 0.25
        )
        rx_raw = PrescriptionProfile(
            sph_right=cust.sph_right,
            cyl_right=cust.cyl_right,
            axis_right=cust.axis_right if abs(cust.cyl_right) >= 0.25 else None,
            sph_left=cust.sph_left,
            cyl_left=cust.cyl_left,
            axis_left=cust.axis_left if abs(cust.cyl_left) >= 0.25 else None,
            pd_mm=cust.pd_mm,
            rx_type="single_vision" if has_power else "zero_power",
            patient_age_group=age_grp,  # type: ignore[arg-type]
            source="customer_profile",
            confidence=1.0,
        )
        rx_validated, _ = validate_prescription(rx_raw)
        self.cart_engine.set_face_profile(session_id, profile)
        cart = self.cart_engine.set_prescription(session_id, rx_validated)
        return SkillResult(
            skill=self.name,
            action="apply_customer_profile",
            ok=True,
            payload={
                "customer": cust.model_dump(),
                "face_profile": profile.model_dump(),
                "prescription": rx_validated.model_dump(),
                "cart": cart.model_dump(),
            },
        )


class SkuSkill:
    """Structured operations over Catalog & Live Lenskart SKU records."""

    name = "sku_skill"

    def __init__(
        self, catalog: CatalogEngine, live_scraper: LiveLenskartScraper
    ) -> None:
        self.catalog = catalog
        self.live_scraper = live_scraper

    def search_catalog(self, req: SearchCatalogInput) -> SearchCatalogResult:
        return self.catalog.search(req)

    def search_live(
        self,
        *,
        section: str,
        inp: dict[str, Any],
        active_rx: PrescriptionProfile | None,
    ) -> SearchCatalogResult:
        if section == "contact_lenses":
            res = self.live_scraper.search_contact_lenses(
                query=str(inp.get("query", "")),
                disposability=inp.get("disposability"),
                lens_type=inp.get("lens_type"),
                color=inp.get("color"),
                brands=list(inp.get("brands") or []),
                max_price=inp.get("max_price"),
                min_price=inp.get("min_price"),
                exclude_ids=list(inp.get("exclude_ids") or []),
                prescription=active_rx,
                top_k=min(12, max(1, int(inp.get("top_k", 6)))),
            )
        elif section == "specialty":
            spec_cat = inp.get("specialty_category")
            res = self.live_scraper.search_specialty(
                query=str(inp.get("query", "")),
                specialty_category=(
                    None if not spec_cat or spec_cat == "auto" else str(spec_cat)
                ),
                frame_shapes=list(inp.get("frame_shapes") or []),
                frame_colors=list(inp.get("frame_colors") or []),
                brands=list(inp.get("brands") or []),
                max_price=inp.get("max_price"),
                min_price=inp.get("min_price"),
                exclude_ids=list(inp.get("exclude_ids") or []),
                top_k=min(12, max(1, int(inp.get("top_k", 8)))),
            )
        else:
            cls_in = inp.get("classification")
            res = self.live_scraper.search_kids(
                query=str(inp.get("query", "")),
                age_group=inp.get("age_group"),
                classification=cls_in if cls_in in {"eyeframe", "sunglasses"} else None,
                frame_shapes=list(inp.get("frame_shapes") or []),
                frame_colors=list(inp.get("frame_colors") or []),
                max_price=inp.get("max_price"),
                min_price=inp.get("min_price"),
                exclude_ids=list(inp.get("exclude_ids") or []),
                top_k=min(12, max(1, int(inp.get("top_k", 6)))),
            )
        self.catalog.register_live_products(res.products)
        return res

    def get_sku(self, product_id: str) -> EyewearProduct | None:
        return self.catalog.get_product(product_id)


class RxSkill:
    """Structured operations over Prescription (Rx) records with independent write guard."""

    name = "rx_skill"

    def __init__(self, cart_engine: CartVerifierEngine) -> None:
        self.cart_engine = cart_engine

    def validate(
        self, rx: PrescriptionProfile
    ) -> tuple[PrescriptionProfile, list[VerificationCheck]]:
        return validate_prescription(rx)

    def write_session_rx(
        self, session_id: str, rx: PrescriptionProfile | None
    ) -> tuple[GuardDecision, VerifiedCart | None]:
        guard = evaluate_rx_write_policy(rx)
        if guard.verdict == "BLOCK":
            return guard, None
        cart = self.cart_engine.set_prescription(session_id, rx)
        return guard, cart

    def compare_sun_strategies(
        self, session_id: str, max_budget: float | None = None
    ) -> RxSunComparison:
        return self.cart_engine.compare_rx_sun_options(session_id, max_budget=max_budget)

    def thickness_profile(
        self, product: EyewearProduct, rx: PrescriptionProfile
    ) -> list[dict[str, Any]]:
        return [t.model_dump() for t in estimate_lens_thickness(product=product, rx=rx)]


class OrderSkill:
    """Structured operations over Order/Cart records — every write is pre-commit guarded."""

    name = "order_skill"

    def __init__(
        self, catalog: CatalogEngine, cart_engine: CartVerifierEngine
    ) -> None:
        self.catalog = catalog
        self.cart_engine = cart_engine

    def guarded_set_item(
        self,
        *,
        session_id: str,
        tool_input: dict[str, Any],
        constraints: CartConstraints,
        alternatives: list[EyewearProduct] | None = None,
    ) -> tuple[GuardDecision, bool, str, VerifiedCart]:
        state = self.cart_engine.get_state(session_id)
        pid = str(tool_input.get("product_id", ""))
        product = self.catalog.get_product(pid)
        pre_cart = self.cart_engine.build_verified_cart(session_id)
        guard = evaluate_precommit_write_policy(
            tool_name="set_cart_item",
            tool_input=tool_input,
            product=product,
            prescription=state.prescription,
            current_cart_total=pre_cart.total_price,
        )
        if guard.verdict == "BLOCK":
            return guard, False, guard.reason, pre_cart

        ok, msg, cart = self.cart_engine.add_or_replace_slot(
            session_id=session_id,
            product_id=pid,
            constraints=constraints,
            quantity=max(1, int(tool_input.get("quantity", 1))),
            alternatives=alternatives,
            replace_line_id=tool_input.get("replace_line_id"),
        )
        return guard, ok, msg, cart

    def guarded_direct_add(
        self,
        *,
        session_id: str,
        product_id: str,
        slot_label: str | None = None,
        quantity: int = 1,
    ) -> tuple[GuardDecision, bool, str, VerifiedCart]:
        state = self.cart_engine.get_state(session_id)
        product = self.catalog.get_product(product_id)
        pre_cart = self.cart_engine.build_verified_cart(session_id)
        existing = next(
            (l for l in state.lines if l.product.product_id == product_id), None
        )
        effective_qty = (existing.quantity + quantity) if existing is not None else quantity
        guard = evaluate_precommit_write_policy(
            tool_name="set_cart_item",
            tool_input={"product_id": product_id, "quantity": effective_qty},
            product=product,
            prescription=state.prescription,
            current_cart_total=pre_cart.total_price,
        )
        if guard.verdict == "BLOCK":
            return guard, False, guard.reason, pre_cart
        ok, msg, cart = self.cart_engine.add_direct_item(
            session_id, product_id, slot_label, quantity
        )
        return guard, ok, msg, cart

    def guarded_update_quantity(
        self, *, session_id: str, cart_line_id: str, quantity: int
    ) -> tuple[GuardDecision, bool, str, VerifiedCart]:
        state = self.cart_engine.get_state(session_id)
        pre_cart = self.cart_engine.build_verified_cart(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        if target is None:
            ok, msg, cart = self.cart_engine.update_line_quantity(
                session_id, cart_line_id, quantity
            )
            return GuardDecision(verdict="ALLOW"), ok, msg, cart
        if quantity > 0:
            other_total = sum(
                l.line_total for l in state.lines if l.cart_line_id != cart_line_id
            )
            guard = evaluate_precommit_write_policy(
                tool_name="set_cart_item",
                tool_input={"product_id": target.product.product_id, "quantity": quantity},
                product=target.product,
                prescription=state.prescription,
                current_cart_total=other_total,
            )
            if guard.verdict == "BLOCK":
                return guard, False, guard.reason, pre_cart
        else:
            guard = GuardDecision(verdict="ALLOW", category="remove_zero_qty")
        ok, msg, cart = self.cart_engine.update_line_quantity(
            session_id, cart_line_id, quantity
        )
        return guard, ok, msg, cart

    def guarded_swap(
        self, *, session_id: str, cart_line_id: str, new_product_id: str
    ) -> tuple[GuardDecision, bool, str, VerifiedCart]:
        state = self.cart_engine.get_state(session_id)
        pre_cart = self.cart_engine.build_verified_cart(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        new_product = self.catalog.get_product(new_product_id)
        other_total = sum(
            l.line_total for l in state.lines if l.cart_line_id != cart_line_id
        )
        guard = evaluate_precommit_write_policy(
            tool_name="set_cart_item",
            tool_input={
                "product_id": new_product_id,
                "quantity": target.quantity if target else 1,
            },
            product=new_product,
            prescription=state.prescription,
            current_cart_total=other_total,
        )
        if guard.verdict == "BLOCK":
            return guard, False, guard.reason, pre_cart
        ok, msg, cart = self.cart_engine.swap_line_item(
            session_id, cart_line_id, new_product_id
        )
        return guard, ok, msg, cart

    def guarded_update_lens(
        self, *, session_id: str, cart_line_id: str, lens_code: str
    ) -> tuple[GuardDecision, bool, str, VerifiedCart]:
        state = self.cart_engine.get_state(session_id)
        pre_cart = self.cart_engine.build_verified_cart(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        if target is None:
            ok, msg, cart = self.cart_engine.update_line_lens(
                session_id, cart_line_id, lens_code
            )
            return GuardDecision(verdict="ALLOW"), ok, msg, cart
        guard = evaluate_lens_write_policy(
            product=target.product,
            lens_code=lens_code,
            prescription=state.prescription,
        )
        if guard.verdict == "BLOCK":
            return guard, False, guard.reason, pre_cart
        ok, msg, cart = self.cart_engine.update_line_lens(
            session_id, cart_line_id, lens_code
        )
        return guard, ok, msg, cart

    def verify_and_repair(
        self, session_id: str
    ) -> tuple[bool, list[str], VerifiedCart]:
        repaired, notes = self.cart_engine.auto_repair_budget(session_id)
        verified = self.cart_engine.build_verified_cart(session_id)
        return repaired, notes, verified


class StoreSkill:
    """Structured operations over Store fulfillment SLA, stock, and Gold BOGO offers."""

    name = "store_skill"

    def parse_delivery_intent(self, message: str) -> tuple[str | None, str | None]:
        return extract_delivery_intent(message)

    def evaluate_fulfillment(
        self,
        *,
        city: str | None,
        deadline: str | None,
        has_rx_lenses: bool,
        total_eyewear_pairs: int,
        lines_prices: list[float],
        today: date | None = None,
    ) -> tuple[list[VerificationCheck], float]:
        return evaluate_delivery_and_offers(
            city=city,
            deadline=deadline,
            has_rx_lenses=has_rx_lenses,
            total_eyewear_pairs=total_eyewear_pairs,
            lines_prices=lines_prices,
            today=today,
        )


class SkillRegistry:
    """Bundles all 5 structured eyewear skills for agent & API orchestration."""

    def __init__(
        self,
        catalog: CatalogEngine,
        cart_engine: CartVerifierEngine,
        live_scraper: LiveLenskartScraper,
    ) -> None:
        self.customer = CustomerSkill(catalog, cart_engine)
        self.sku = SkuSkill(catalog, live_scraper)
        self.rx = RxSkill(cart_engine)
        self.order = OrderSkill(catalog, cart_engine)
        self.store = StoreSkill()
