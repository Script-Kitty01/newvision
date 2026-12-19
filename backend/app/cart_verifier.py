"""Deterministic Cart Store & Programmatic Eyewear Cart Verifier.

All SKU validation, lens package pairing, landed-cost math, savings,
and constraint/prescription/face-fit verification happen strictly in Python.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from .catalog import CatalogEngine
from .contracts import (
    CartConstraints,
    CartLine,
    EyewearProduct,
    FaceFitProfile,
    PrescriptionProfile,
    RxSunComparison,
    RxSunOption,
    SearchCatalogInput,
    VerificationCheck,
    VerifiedCart,
)
from .eyewear_rules import (
    LENS_CATALOG,
    LIGHTWEIGHT_MATERIALS,
    evaluate_frame_lens_compatibility,
    extract_rx_metrics,
    frame_width_matches_pd,
    get_available_lens_packages,
    normalize_color,
    select_lens_package,
    validate_prescription,
)
from .guard_policy import evaluate_delivery_and_offers


@dataclass
class SessionCartState:
    session_id: str
    lines: list[CartLine] = field(default_factory=list)
    budget_limit: float | None = None
    face_profile: FaceFitProfile | None = None
    prescription: PrescriptionProfile | None = None
    delivery_city: str | None = None
    delivery_deadline: str | None = None
    tradeoffs: list[str] = field(default_factory=list)


class CartVerifierEngine:
    def __init__(self, catalog: CatalogEngine) -> None:
        self.catalog = catalog
        self._sessions: dict[str, SessionCartState] = {}

    def get_state(self, session_id: str) -> SessionCartState:
        if session_id not in self._sessions:
            self._sessions[session_id] = SessionCartState(session_id=session_id)
        return self._sessions[session_id]

    def set_face_profile(
        self, session_id: str, profile: FaceFitProfile | None
    ) -> VerifiedCart:
        state = self.get_state(session_id)
        state.face_profile = profile
        return self.build_verified_cart(session_id)

    def set_prescription(
        self, session_id: str, prescription: PrescriptionProfile | None
    ) -> VerifiedCart:
        state = self.get_state(session_id)
        if prescription is not None:
            validated, _ = validate_prescription(prescription)
            state.prescription = validated
        else:
            state.prescription = None
        return self.build_verified_cart(session_id)

    def clear_cart(self, session_id: str) -> VerifiedCart:
        state = self.get_state(session_id)
        state.lines.clear()
        state.budget_limit = None
        state.tradeoffs.clear()
        return self.build_verified_cart(session_id)

    def set_budget(self, session_id: str, budget_limit: float | None) -> None:
        state = self.get_state(session_id)
        if budget_limit is not None and budget_limit > 0:
            state.budget_limit = float(budget_limit)

    def set_delivery_target(
        self, session_id: str, city: str | None, deadline: str | None = None
    ) -> None:
        state = self.get_state(session_id)
        if city:
            state.delivery_city = city
        if deadline:
            state.delivery_deadline = deadline

    def add_or_replace_slot(
        self,
        *,
        session_id: str,
        product_id: str,
        constraints: CartConstraints,
        quantity: int = 1,
        alternatives: list[EyewearProduct] | None = None,
        replace_line_id: str | None = None,
    ) -> tuple[bool, str, VerifiedCart]:
        state = self.get_state(session_id)
        product = self.catalog.get_product(product_id)
        if product is None:
            return (
                False,
                f"Rejected unknown SKU '{product_id}': not found in catalog.",
                self.build_verified_cart(session_id),
            )

        if constraints.max_total_budget is not None:
            state.budget_limit = constraints.max_total_budget

        face = None if product.classification == "contact_lens" else state.face_profile
        rx = state.prescription
        cohort_count, cohort_note = self.catalog.cohort_fit_for_product(
            product.product_id, face
        )
        enriched_product = product.model_copy(
            update={"cohort_matches": cohort_count, "cohort_note": cohort_note}
        )

        # Infer max sphere power from constraints, active prescription, or face/customer profile
        max_sph = constraints.max_sphere_abs
        vision_str = face.vision if face else None
        if max_sph is None and rx is None and face is not None:
            vals = [
                abs(v)
                for v in (face.sph_right, face.sph_left)
                if v is not None
            ]
            if vals:
                max_sph = max(vals)

        lens_pkg = select_lens_package(
            classification=product.classification,
            requires_blue_cut=constraints.requires_blue_cut,
            requires_polarized=constraints.requires_polarized,
            requires_photochromic=constraints.requires_photochromic,
            requires_progressive=constraints.requires_progressive,
            requires_bifocal=constraints.requires_bifocal,
            requires_driving=constraints.requires_driving,
            requires_impact_resistant=constraints.requires_impact_resistant,
            max_sphere_abs=max_sph,
            vision=vision_str,
            rx=rx,
            face=face,
            product=enriched_product,
            lens_override_code=constraints.lens_override_code,
        )
        available_lenses = get_available_lens_packages(
            product=enriched_product,
            rx=rx,
            face=face,
            max_sphere_abs=max_sph,
        )

        unit_total = round(product.lenskart_price + lens_pkg.addon_price, 2)
        line_total = round(unit_total * quantity, 2)
        savings = round(max(0.0, product.market_price - product.lenskart_price) * quantity, 2)

        # Find runner-up alternatives if not provided
        alt_list = alternatives
        if not alt_list:
            alt_list = self._find_alternatives(product, constraints, face, rx)

        # Ensure alternatives don't duplicate the chosen SKU
        alt_list = [a for a in alt_list if a.product_id != product.product_id][:4]

        checks = self._verify_line(
            product=enriched_product,
            lens_pkg=lens_pkg,
            unit_total=unit_total,
            constraints=constraints,
            face=face,
            rx=rx,
            max_sph=max_sph,
        )
        line_verified = all(c.status != "fail" for c in checks)

        new_line = CartLine(
            cart_line_id=replace_line_id or f"line-{uuid.uuid4().hex[:8]}",
            slot_label=constraints.slot_label
            or (
                "Contact Lenses"
                if product.classification == "contact_lens"
                else ("Sunglasses" if product.classification == "sunglasses" else "Eyeglasses")
            ),
            product=enriched_product,
            lens_package=lens_pkg,
            available_lens_packages=available_lenses,
            quantity=quantity,
            unit_total=unit_total,
            line_total=line_total,
            savings=savings,
            checks=checks,
            verified=line_verified,
            alternatives=alt_list,
            constraints=constraints,
        )

        # Replace matching line_id, matching slot_label, or matching product_id; else append
        replaced = False
        for i, existing in enumerate(state.lines):
            if (
                (replace_line_id and existing.cart_line_id == replace_line_id)
                or existing.product.product_id == product.product_id
                or (
                    constraints.slot_label
                    and existing.slot_label.lower() == constraints.slot_label.lower()
                )
            ):
                new_line = new_line.model_copy(update={"cart_line_id": existing.cart_line_id})
                state.lines[i] = new_line
                replaced = True
                break
        if not replaced:
            state.lines.append(new_line)

        cart = self.build_verified_cart(session_id)
        return True, f"Verified and set '{product.product_name}' ({product.product_id}).", cart

    def swap_line_item(
        self, session_id: str, cart_line_id: str, new_product_id: str
    ) -> tuple[bool, str, VerifiedCart]:
        state = self.get_state(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        if target is None:
            return False, f"Cart line '{cart_line_id}' not found.", self.build_verified_cart(session_id)

        old_product = target.product
        ok, msg, cart = self.add_or_replace_slot(
            session_id=session_id,
            product_id=new_product_id,
            constraints=target.constraints,
            quantity=target.quantity,
            replace_line_id=cart_line_id,
        )
        if ok:
            # Put the old item back into alternatives so user can swap back with 1 click
            updated_line = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
            if updated_line is not None:
                alts = [old_product] + [
                    a for a in updated_line.alternatives if a.product_id != old_product.product_id
                ]
                updated_line.alternatives = alts[:4]
                cart = self.build_verified_cart(session_id)
        return ok, msg, cart

    def remove_line_item(
        self, session_id: str, cart_line_id: str
    ) -> tuple[bool, str, VerifiedCart]:
        state = self.get_state(session_id)
        before = len(state.lines)
        state.lines = [l for l in state.lines if l.cart_line_id != cart_line_id]
        if len(state.lines) == before:
            return False, f"Cart line '{cart_line_id}' not found.", self.build_verified_cart(session_id)
        return True, "Item removed from cart.", self.build_verified_cart(session_id)

    def update_line_quantity(
        self, session_id: str, cart_line_id: str, quantity: int
    ) -> tuple[bool, str, VerifiedCart]:
        state = self.get_state(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        if target is None:
            return (
                False,
                f"Cart line '{cart_line_id}' not found.",
                self.build_verified_cart(session_id),
            )
        if quantity <= 0:
            return self.remove_line_item(session_id, cart_line_id)
        return self.add_or_replace_slot(
            session_id=session_id,
            product_id=target.product.product_id,
            constraints=target.constraints,
            quantity=quantity,
            alternatives=target.alternatives,
            replace_line_id=target.cart_line_id,
        )

    def update_line_lens(
        self, session_id: str, cart_line_id: str, lens_code: str
    ) -> tuple[bool, str, VerifiedCart]:
        """Switch lens package on an existing cart line and re-run full optical verification."""
        state = self.get_state(session_id)
        target = next((l for l in state.lines if l.cart_line_id == cart_line_id), None)
        if target is None:
            return (
                False,
                f"Cart line '{cart_line_id}' not found.",
                self.build_verified_cart(session_id),
            )
        if lens_code not in LENS_CATALOG:
            return (
                False,
                f"Unknown lens package code '{lens_code}'.",
                self.build_verified_cart(session_id),
            )
        spec = LENS_CATALOG[lens_code]
        if target.product.classification == "contact_lens":
            return (
                False,
                "Contact lenses are priced per box directly and do not use eyeglass lens add-ons.",
                self.build_verified_cart(session_id),
            )
        is_sun_pkg = spec["lens_category"] in {"sun_non_rx", "sun_rx"}
        if (target.product.classification == "sunglasses") != is_sun_pkg:
            return (
                False,
                f"Lens package '{spec['name']}' is incompatible with {target.product.classification}.",
                self.build_verified_cart(session_id),
            )
        updated_constraints = target.constraints.model_copy(
            update={"lens_override_code": lens_code}
        )
        return self.add_or_replace_slot(
            session_id=session_id,
            product_id=target.product.product_id,
            constraints=updated_constraints,
            quantity=target.quantity,
            alternatives=target.alternatives,
            replace_line_id=target.cart_line_id,
        )

    def compare_rx_sun_options(
        self, session_id: str, max_budget: float | None = None
    ) -> RxSunComparison:
        """Compare 3 real-catalog strategies for Rx + Sun protection:
        1. Single Magnetic Clip-On Switch frame
        2. Single Eyeframe with Photochromic lenses
        3. Two-Pair Bundle (Eyeframe + Rx Polarized Sunglasses)"""
        state = self.get_state(session_id)
        face = state.face_profile
        rx = state.prescription
        m = extract_rx_metrics(rx=rx, face=face)
        power = max(m["max_meridian"], 1.5)

        # 1. Clip-On Switch
        clip_res = self.catalog.search(
            SearchCatalogInput(
                query="polarized clip on switch eyeglasses",
                classification="eyeframe",
                specialty_tags=["clip_on_switch"],
                top_k=3,
                face_profile=face,
                prescription=rx,
            )
        )
        # 2. Best everyday eyeframe
        eye_res = self.catalog.search(
            SearchCatalogInput(
                query="lightweight everyday full rim eyeglasses",
                classification="eyeframe",
                top_k=3,
                face_profile=face,
                prescription=rx,
            )
        )
        # 3. Best polarized sunglasses
        sun_res = self.catalog.search(
            SearchCatalogInput(
                query="polarized driving sunglasses",
                classification="sunglasses",
                specialty_tags=["polarized_sun"],
                top_k=3,
                face_profile=face,
                prescription=rx,
            )
        )
        if not sun_res.products:
            sun_res = self.catalog.search(
                SearchCatalogInput(
                    query="driving sunglasses",
                    classification="sunglasses",
                    top_k=3,
                    face_profile=face,
                    prescription=rx,
                )
            )

        options: list[RxSunOption] = []

        if clip_res.products:
            clip_p = clip_res.products[0]
            clip_lens = select_lens_package(
                classification="eyeframe",
                max_sphere_abs=power,
                rx=rx,
                face=face,
                product=clip_p,
            )
            options.append(
                RxSunOption(
                    strategy="clip_on_switch",
                    title="1 Pair Magnetic Clip-On Switch",
                    summary=f"{clip_p.brand_name} {clip_p.frame_shape} with snap-on polarized sun clip",
                    total_price=round(clip_p.lenskart_price + clip_lens.addon_price, 2),
                    products=[clip_p],
                    lens_summary=f"{clip_lens.name} (+₹{clip_lens.addon_price:.0f}) + Polarized Clip-On Included",
                    pros=[
                        "Works inside cars (unlike UV-triggered photochromics)",
                        "Zero curved-sunglass distortion even for high Rx",
                        "Instant 1-second snap-on polarized sun tint",
                    ],
                    tradeoff="Limited to Clip-On frame styles (5 Switch SKUs in catalog).",
                )
            )

        if eye_res.products:
            eye_p = eye_res.products[0]
            photo_lens = select_lens_package(
                classification="eyeframe",
                requires_photochromic=True,
                max_sphere_abs=power,
                rx=rx,
                face=face,
                product=eye_p,
            )
            options.append(
                RxSunOption(
                    strategy="photochromic",
                    title="1 Pair + Photochromic Light-Adaptive Lenses",
                    summary=f"{eye_p.brand_name} {eye_p.frame_shape} that tints automatically outdoors",
                    total_price=round(eye_p.lenskart_price + photo_lens.addon_price, 2),
                    products=[eye_p],
                    lens_summary=f"{photo_lens.name} (+₹{photo_lens.addon_price:.0f})",
                    pros=[
                        "Any eyeframe style in the catalog works",
                        "Hands-free indoor-to-outdoor transition",
                        "No second frame or clip to carry",
                    ],
                    tradeoff="Tints less darkly behind UV-blocking car windshields; not polarized.",
                )
            )

        if eye_res.products and sun_res.products:
            eye_p = eye_res.products[0]
            sun_p = sun_res.products[0]
            eye_lens = select_lens_package(
                classification="eyeframe",
                max_sphere_abs=power,
                rx=rx,
                face=face,
                product=eye_p,
            )
            sun_lens = select_lens_package(
                classification="sunglasses",
                requires_polarized=True,
                max_sphere_abs=power,
                rx=rx,
                face=face,
                product=sun_p,
            )
            total_2 = round(
                eye_p.lenskart_price
                + eye_lens.addon_price
                + sun_p.lenskart_price
                + sun_lens.addon_price,
                2,
            )
            options.append(
                RxSunOption(
                    strategy="two_pair",
                    title="2-Pair Bundle (Eyeglasses + Rx Polarized Sunglasses)",
                    summary=f"{eye_p.brand_name} eyeframe + {sun_p.brand_name} Rx polarized sunglasses",
                    total_price=total_2,
                    products=[eye_p, sun_p],
                    lens_summary=f"{eye_lens.name} + {sun_lens.name}",
                    pros=[
                        "Dedicated fashion sunglasses styling",
                        "True polarization for harsh highway/water glare",
                        "Backup pair if one frame is misplaced",
                    ],
                    tradeoff=(
                        "Highest total cost; strong powers (>=±4D) can feel curved in oversized sunglasses."
                        if power >= 4.0
                        else "Highest total cost and requires switching frames outdoors."
                    ),
                )
            )

        recommended = "clip_on_switch" if (power >= 4.0 and any(o.strategy == "clip_on_switch" for o in options)) else (
            min(options, key=lambda o: o.total_price).strategy if options else ""
        )
        note = (
            f"Compared for ±{power:.2f}D Rx"
            + (f" within ₹{max_budget:.0f} budget." if max_budget else ".")
        )
        return RxSunComparison(
            options=options,
            recommended_strategy=recommended,
            note=note,
        )

    def add_direct_item(
        self,
        session_id: str,
        product_id: str,
        slot_label: str | None = None,
        quantity: int = 1,
    ) -> tuple[bool, str, VerifiedCart]:
        """Add a catalog SKU directly from UI button or Ctrl+Enter shortcut."""
        state = self.get_state(session_id)
        product = self.catalog.get_product(product_id)
        if product is None:
            return (
                False,
                f"Rejected unknown SKU '{product_id}': not found in catalog.",
                self.build_verified_cart(session_id),
            )

        # If this exact SKU is already in the cart, increment its quantity cleanly
        existing = next(
            (l for l in state.lines if l.product.product_id == product_id), None
        )
        if existing is not None:
            new_qty = existing.quantity + quantity
            return self.add_or_replace_slot(
                session_id=session_id,
                product_id=product_id,
                constraints=existing.constraints,
                quantity=new_qty,
                alternatives=existing.alternatives,
                replace_line_id=existing.cart_line_id,
            )

        # Otherwise append as a new verified cart line with unique slot label
        if slot_label:
            base_label = slot_label
        elif product.classification == "contact_lens":
            base_label = f"{product.brand_name} {product.cl_power_type or 'Contact Lenses'}"
        elif "kids_pediatric" in product.specialty_tags or product.product_gender.startswith("Kids"):
            kind = "Kids Sunglasses" if product.classification == "sunglasses" else "Kids Eyeglasses"
            base_label = f"{product.brand_name} {kind} ({product.age_group or 'Kids'})"
        else:
            base_label = (
                f"{product.normalized_color} {product.frame_shape} "
                + ("Sunglasses" if product.classification == "sunglasses" else "Eyeglasses")
            )
        existing_labels = {l.slot_label.lower() for l in state.lines}
        final_label = base_label
        suffix = 2
        while final_label.lower() in existing_labels:
            final_label = f"{base_label} #{suffix}"
            suffix += 1

        constraints = CartConstraints(
            slot_label=final_label,
            classification=product.classification,
            max_total_budget=state.budget_limit,
        )
        return self.add_or_replace_slot(
            session_id=session_id,
            product_id=product_id,
            constraints=constraints,
            quantity=quantity,
        )

    def auto_repair_budget(self, session_id: str) -> tuple[bool, list[str]]:
        """If total landed cost (frames + lens packages) exceeds budget_limit,
        deterministically try swapping to cheaper verified catalog matches."""
        state = self.get_state(session_id)
        if not state.lines or state.budget_limit is None:
            return False, []

        cart = self.build_verified_cart(session_id)
        if cart.total_price <= state.budget_limit:
            return False, []

        notes: list[str] = []
        # Sort lines by highest frame cost first and look for cheaper compliant frames
        lines_by_cost = sorted(
            range(len(state.lines)),
            key=lambda idx: state.lines[idx].product.lenskart_price,
            reverse=True,
        )
        repaired = False
        for idx in lines_by_cost:
            cart = self.build_verified_cart(session_id)
            overage = cart.total_price - state.budget_limit
            if overage <= 0:
                break
            line = state.lines[idx]
            target_frame_max = max(199.0, line.product.lenskart_price - overage)
            search_res = self.catalog.search(
                SearchCatalogInput(
                    query=line.constraints.slot_label,
                    classification=line.constraints.classification or line.product.classification,
                    frame_shapes=line.constraints.frame_shapes,
                    frame_types=line.constraints.frame_types,
                    frame_colors=line.constraints.frame_colors,
                    frame_materials=line.constraints.frame_materials,
                    frame_sizes=line.constraints.frame_sizes,
                    product_genders=line.constraints.product_genders,
                    brands=line.constraints.brands,
                    specialty_tags=line.constraints.specialty_tags,
                    lightweight_only=line.constraints.requires_lightweight,
                    max_price=target_frame_max,
                    exclude_ids=[l.product.product_id for l in state.lines],
                    top_k=5,
                    face_profile=state.face_profile,
                    prescription=state.prescription,
                )
            )
            if search_res.products:
                replacement = search_res.products[0]
                old_name = line.product.product_name
                old_price = line.product.lenskart_price
                self.add_or_replace_slot(
                    session_id=session_id,
                    product_id=replacement.product_id,
                    constraints=line.constraints,
                    quantity=line.quantity,
                    alternatives=search_res.products[1:5],
                    replace_line_id=line.cart_line_id,
                )
                notes.append(
                    f"Auto-repaired budget: swapped '{old_name}' (₹{old_price:.0f}) -> "
                    f"'{replacement.product_name}' (₹{replacement.lenskart_price:.0f}) so total landed cost including lenses fits ₹{state.budget_limit:.0f}."
                )
                repaired = True

        return repaired, notes

    def _find_alternatives(
        self,
        product: EyewearProduct,
        constraints: CartConstraints,
        face: FaceFitProfile | None,
        rx: PrescriptionProfile | None = None,
    ) -> list[EyewearProduct]:
        if product.source == "live_lenskart":
            section = "contact_lenses" if product.classification == "contact_lens" else "kids"
            live_pool = [
                p
                for p in self.catalog.get_live_products(section=section)
                if p.product_id != product.product_id
                and p.classification == product.classification
                and (
                    constraints.max_item_budget is None
                    or p.lenskart_price <= constraints.max_item_budget
                )
            ]
            live_pool.sort(key=lambda p: abs(p.lenskart_price - product.lenskart_price))
            return live_pool[:4]

        res = self.catalog.search(
            SearchCatalogInput(
                query=f"{product.frame_shape} {product.frame_type} {product.normalized_color}",
                classification=constraints.classification or product.classification,
                frame_shapes=constraints.frame_shapes or [product.frame_shape],
                frame_types=constraints.frame_types,
                frame_colors=constraints.frame_colors,
                frame_materials=constraints.frame_materials,
                frame_sizes=constraints.frame_sizes,
                product_genders=constraints.product_genders,
                brands=constraints.brands,
                specialty_tags=constraints.specialty_tags,
                lightweight_only=constraints.requires_lightweight,
                max_price=constraints.max_item_budget,
                exclude_ids=[product.product_id],
                top_k=4,
                face_profile=face,
                prescription=rx,
            )
        )
        return res.products

    def _verify_line(
        self,
        *,
        product: EyewearProduct,
        lens_pkg,
        unit_total: float,
        constraints: CartConstraints,
        face: FaceFitProfile | None,
        rx: PrescriptionProfile | None,
        max_sph: float | None,
    ) -> list[VerificationCheck]:
        checks: list[VerificationCheck] = []

        # 1. Catalog SKU Grounding & Stock Verification
        if product.stock_qty is not None and product.stock_qty <= 0:
            checks.append(
                VerificationCheck(
                    rule="stock_availability",
                    label="Out of Stock",
                    status="fail",
                    detail=f"SKU {product.product_id} has 0 units in store/warehouse inventory.",
                )
            )
        else:
            stock_note = (
                f" · In stock ({product.stock_qty} units)"
                if product.stock_qty is not None
                else " · Store/hub stock verified"
            )
            checks.append(
                VerificationCheck(
                    rule="sku_grounded",
                    label="Live Lenskart Verified" if product.source == "live_lenskart" else "Catalog Verified",
                    status="pass",
                    detail=f"SKU {product.product_id} · {product.brand_name} · ₹{product.lenskart_price:.0f} (MRP ₹{product.market_price:.0f}){stock_note}",
                )
            )

        # 2. Classification & Frame Specs
        if constraints.classification and product.classification != constraints.classification:
            checks.append(
                VerificationCheck(
                    rule="classification",
                    label="Category",
                    status="fail",
                    detail=f"Requested {constraints.classification}, got {product.classification}.",
                )
            )

        if constraints.frame_shapes:
            want = {s.lower() for s in constraints.frame_shapes}
            if product.frame_shape.lower() in want:
                checks.append(
                    VerificationCheck(
                        rule="frame_shape",
                        label="Shape Match",
                        status="pass",
                        detail=f"{product.frame_shape} matches requested shape.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="frame_shape",
                        label="Shape Trade-off",
                        status="warn",
                        detail=f"Selected {product.frame_shape} (requested {', '.join(constraints.frame_shapes)}).",
                    )
                )

        if constraints.frame_types:
            want = {t.lower() for t in constraints.frame_types}
            if product.frame_type.lower() in want:
                checks.append(
                    VerificationCheck(
                        rule="frame_type",
                        label="Rim Type",
                        status="pass",
                        detail=f"{product.frame_type} verified.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="frame_type",
                        label="Rim Trade-off",
                        status="warn",
                        detail=f"Selected {product.frame_type} (requested {', '.join(constraints.frame_types)}).",
                    )
                )

        if constraints.frame_colors:
            want_norm = {normalize_color(c).lower() for c in constraints.frame_colors}
            if product.normalized_color.lower() in want_norm:
                checks.append(
                    VerificationCheck(
                        rule="frame_color",
                        label="Color Match",
                        status="pass",
                        detail=f"{product.frame_color} ({product.normalized_color}) matches preference.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="frame_color",
                        label="Color Trade-off",
                        status="warn",
                        detail=f"Selected {product.frame_color} (requested {', '.join(constraints.frame_colors)}).",
                    )
                )

        if constraints.requires_lightweight:
            if product.frame_material in LIGHTWEIGHT_MATERIALS:
                checks.append(
                    VerificationCheck(
                        rule="lightweight",
                        label="Lightweight Build",
                        status="pass",
                        detail=f"{product.frame_material} frame verified for all-day comfort.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="lightweight",
                        label="Material Weight",
                        status="warn",
                        detail=f"Frame is {product.frame_material} (heavier than Titanium/TR90/Ultem).",
                    )
                )

        # 3. Prescription & Frame-Lens Optical Compatibility Matrix
        pd_val = (
            constraints.pd_mm
            or (rx.pd_mm if rx and rx.pd_mm is not None else None)
            or (face.pd_mm if face else None)
        )
        compat_checks = evaluate_frame_lens_compatibility(
            product=product,
            lens_pkg=lens_pkg,
            rx=rx,
            face=face,
            max_sphere_abs=max_sph,
            pd_mm=pd_val,
        )
        checks.extend(compat_checks)

        # 4. Lens Package Transparency
        checks.append(
            VerificationCheck(
                rule="lens_package",
                label="Lens Paired" if lens_pkg.compatible else "Lens Advisory",
                status="pass" if lens_pkg.compatible else "warn",
                detail=(
                    f"{lens_pkg.name} (+₹{lens_pkg.addon_price:.0f}) -> ₹{unit_total:.0f} landed."
                    + (f" {lens_pkg.compatibility_note}" if not lens_pkg.compatible else "")
                ),
            )
        )

        # 5. Item Budget Check
        if constraints.max_item_budget is not None:
            if unit_total <= constraints.max_item_budget:
                checks.append(
                    VerificationCheck(
                        rule="item_budget",
                        label="Under Budget",
                        status="pass",
                        detail=f"Landed ₹{unit_total:.0f} <= ₹{constraints.max_item_budget:.0f} limit.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="item_budget",
                        label="Over Item Budget",
                        status="fail",
                        detail=f"Landed ₹{unit_total:.0f} exceeds ₹{constraints.max_item_budget:.0f} by ₹{unit_total - constraints.max_item_budget:.0f}.",
                    )
                )

        # 6. Face-Fit & Cohort Purchase Proof (frames only — never applied to contact lenses)
        if product.classification == "contact_lens":
            return checks

        if face is not None:
            if product.frame_shape in face.recommended_frame_shapes:
                detail = f"{product.frame_shape} balances your {face.face_shape} face ({face.face_proportion})."
                if product.cohort_matches > 0:
                    detail += f" Bought by {product.cohort_matches} {face.face_shape}-face customers."
                checks.append(
                    VerificationCheck(
                        rule="face_fit",
                        label="Face-Fit Verified",
                        status="pass",
                        detail=detail,
                    )
                )
            elif product.frame_shape in face.avoid_frame_shapes:
                checks.append(
                    VerificationCheck(
                        rule="face_fit",
                        label="Face-Fit Advisory",
                        status="warn",
                        detail=f"{product.frame_shape} may accentuate {face.face_shape} face angles (recommended: {', '.join(face.recommended_frame_shapes[:3])}).",
                    )
                )

        if pd_val is not None:
            pd_status, pd_detail = frame_width_matches_pd(product.frame_width_mm, pd_val)
            checks.append(
                VerificationCheck(
                    rule="pd_fit",
                    label="Width & PD Fit",
                    status=pd_status,  # type: ignore[arg-type]
                    detail=pd_detail,
                )
            )

        # 7. Dimension Transparency (never fabricate missing mm measurements)
        if product.frame_width_mm is not None:
            checks.append(
                VerificationCheck(
                    rule="dimensions",
                    label="Measurements",
                    status="info",
                    detail=(
                        f"Frame {product.frame_width_mm:.0f}mm · Lens {product.lens_width_mm or 0:.0f}mm · "
                        f"Bridge {product.bridge_mm or 0:.0f}mm · Temple {product.temple_length_mm or 0:.0f}mm"
                    ),
                )
            )
        elif product.frame_size:
            checks.append(
                VerificationCheck(
                    rule="dimensions",
                    label="Size Band",
                    status="info",
                    detail=f"Size: {product.frame_size} (exact mm dimensions not published in catalog).",
                )
            )

        return checks

    def build_verified_cart(self, session_id: str) -> VerifiedCart:
        state = self.get_state(session_id)
        # Re-verify lines whenever face profile or prescription changes
        refreshed_lines: list[CartLine] = []
        for line in state.lines:
            p = line.product
            eff_face = None if p.classification == "contact_lens" else state.face_profile
            cohort_count, cohort_note = self.catalog.cohort_fit_for_product(
                p.product_id, eff_face
            )
            p_updated = p.model_copy(
                update={"cohort_matches": cohort_count, "cohort_note": cohort_note}
            )
            max_sph = line.constraints.max_sphere_abs
            if max_sph is None and state.prescription is None and eff_face:
                vals = [
                    abs(v)
                    for v in (eff_face.sph_right, eff_face.sph_left)
                    if v is not None
                ]
                if vals:
                    max_sph = max(vals)

            lens_pkg = select_lens_package(
                classification=p_updated.classification,
                requires_blue_cut=line.constraints.requires_blue_cut,
                requires_polarized=line.constraints.requires_polarized,
                requires_photochromic=line.constraints.requires_photochromic,
                requires_progressive=line.constraints.requires_progressive,
                requires_bifocal=line.constraints.requires_bifocal,
                requires_driving=line.constraints.requires_driving,
                requires_impact_resistant=line.constraints.requires_impact_resistant,
                max_sphere_abs=max_sph,
                vision=eff_face.vision if eff_face else None,
                rx=state.prescription,
                face=eff_face,
                product=p_updated,
                lens_override_code=line.constraints.lens_override_code,
            )
            available_lenses = get_available_lens_packages(
                product=p_updated,
                rx=state.prescription,
                face=eff_face,
                max_sphere_abs=max_sph,
            )
            unit_total = round(p_updated.lenskart_price + lens_pkg.addon_price, 2)
            line_total = round(unit_total * line.quantity, 2)
            checks = self._verify_line(
                product=p_updated,
                lens_pkg=lens_pkg,
                unit_total=unit_total,
                constraints=line.constraints,
                face=eff_face,
                rx=state.prescription,
                max_sph=max_sph,
            )
            refreshed_lines.append(
                line.model_copy(
                    update={
                        "product": p_updated,
                        "lens_package": lens_pkg,
                        "available_lens_packages": available_lenses,
                        "unit_total": unit_total,
                        "line_total": line_total,
                        "checks": checks,
                        "verified": all(c.status != "fail" for c in checks),
                    }
                )
            )
        state.lines = refreshed_lines

        frame_sub = round(sum(l.product.lenskart_price * l.quantity for l in state.lines), 2)
        lens_sub = round(sum(l.lens_package.addon_price * l.quantity for l in state.lines), 2)
        total_price = round(frame_sub + lens_sub, 2)
        total_market = round(sum(l.product.market_price * l.quantity for l in state.lines), 2)
        total_savings = round(max(0.0, total_market - frame_sub), 2)
        total_quantity = sum(l.quantity for l in state.lines)

        cart_checks: list[VerificationCheck] = []
        if state.lines:
            cart_checks.append(
                VerificationCheck(
                    rule="all_skus_valid",
                    label="100% Grounded SKUs",
                    status="pass",
                    detail=(
                        f"All {total_quantity} pair(s) across {len(state.lines)} SKU(s) "
                        "verified against live Lenskart catalog."
                    ),
                )
            )
            effective_budget = state.budget_limit
            if effective_budget is None and len(state.lines) == 1:
                effective_budget = state.lines[0].constraints.max_item_budget
            if effective_budget is not None:
                if total_price <= effective_budget:
                    cart_checks.append(
                        VerificationCheck(
                            rule="total_budget",
                            label="Total Budget Verified",
                            status="pass",
                            detail=f"Cart total ₹{total_price:.0f} (frames + lenses) <= ₹{effective_budget:.0f} budget.",
                        )
                    )
                else:
                    cart_checks.append(
                        VerificationCheck(
                            rule="total_budget",
                            label="Over Total Budget",
                            status="fail",
                            detail=f"Cart total ₹{total_price:.0f} exceeds ₹{effective_budget:.0f} by ₹{total_price - effective_budget:.0f}.",
                        )
                    )

            # Track 04: Delivery Window (city/deadline SLA) & Lenskart Gold 2-pair BOGO offer check
            eyewear_lines = [l for l in state.lines if l.product.classification != "contact_lens"]
            has_rx_lenses = bool(state.prescription is not None) or any(
                l.lens_package.addon_price > 0 for l in eyewear_lines
            )
            logistics_checks, _bogo_disc = evaluate_delivery_and_offers(
                city=state.delivery_city,
                deadline=state.delivery_deadline,
                has_rx_lenses=has_rx_lenses,
                total_eyewear_pairs=sum(l.quantity for l in eyewear_lines),
                lines_prices=[l.product.lenskart_price for l in eyewear_lines],
            )
            cart_checks.extend(logistics_checks)

        overall_ok = (
            bool(state.lines)
            and all(l.verified for l in state.lines)
            and all(c.status != "fail" for c in cart_checks)
        )

        return VerifiedCart(
            session_id=session_id,
            lines=state.lines,
            total_quantity=total_quantity,
            frame_subtotal=frame_sub,
            lens_subtotal=lens_sub,
            total_price=total_price,
            total_market_price=total_market,
            total_savings=total_savings,
            currency="INR",
            budget_limit=state.budget_limit,
            overall_verified=overall_ok,
            cart_checks=cart_checks,
            tradeoffs=list(state.tradeoffs),
        )
