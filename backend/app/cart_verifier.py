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
    SearchCatalogInput,
    VerificationCheck,
    VerifiedCart,
)
from .eyewear_rules import (
    LIGHTWEIGHT_MATERIALS,
    frame_width_matches_pd,
    normalize_color,
    select_lens_package,
)


@dataclass
class SessionCartState:
    session_id: str
    lines: list[CartLine] = field(default_factory=list)
    budget_limit: float | None = None
    face_profile: FaceFitProfile | None = None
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

        face = state.face_profile
        cohort_count, cohort_note = self.catalog.cohort_fit_for_product(
            product.product_id, face
        )
        enriched_product = product.model_copy(
            update={"cohort_matches": cohort_count, "cohort_note": cohort_note}
        )

        # Infer max sphere power from constraints or active face/customer profile
        max_sph = constraints.max_sphere_abs
        vision_str = face.vision if face else None
        if max_sph is None and face is not None:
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
            max_sphere_abs=max_sph,
            vision=vision_str,
        )

        unit_total = round(product.lenskart_price + lens_pkg.addon_price, 2)
        line_total = round(unit_total * quantity, 2)
        savings = round(max(0.0, product.market_price - product.lenskart_price) * quantity, 2)

        # Find runner-up alternatives if not provided
        alt_list = alternatives
        if not alt_list:
            alt_list = self._find_alternatives(product, constraints, face)

        # Ensure alternatives don't duplicate the chosen SKU
        alt_list = [a for a in alt_list if a.product_id != product.product_id][:4]

        checks = self._verify_line(
            product=enriched_product,
            lens_addon=lens_pkg.addon_price,
            lens_index=lens_pkg.lens_index,
            lens_name=lens_pkg.name,
            unit_total=unit_total,
            constraints=constraints,
            face=face,
            max_sph=max_sph,
        )
        line_verified = all(c.status != "fail" for c in checks)

        new_line = CartLine(
            cart_line_id=replace_line_id or f"line-{uuid.uuid4().hex[:8]}",
            slot_label=constraints.slot_label or ("Sunglasses" if product.classification == "sunglasses" else "Eyeglasses"),
            product=enriched_product,
            lens_package=lens_pkg,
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
        base_label = slot_label or (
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
                    lightweight_only=line.constraints.requires_lightweight,
                    max_price=target_frame_max,
                    exclude_ids=[l.product.product_id for l in state.lines],
                    top_k=5,
                    face_profile=state.face_profile,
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
    ) -> list[EyewearProduct]:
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
                lightweight_only=constraints.requires_lightweight,
                max_price=constraints.max_item_budget,
                exclude_ids=[product.product_id],
                top_k=4,
                face_profile=face,
            )
        )
        return res.products

    def _verify_line(
        self,
        *,
        product: EyewearProduct,
        lens_addon: float,
        lens_index: str,
        lens_name: str,
        unit_total: float,
        constraints: CartConstraints,
        face: FaceFitProfile | None,
        max_sph: float | None,
    ) -> list[VerificationCheck]:
        checks: list[VerificationCheck] = []

        # 1. Catalog SKU Grounding (always verified against DB)
        checks.append(
            VerificationCheck(
                rule="sku_grounded",
                label="Catalog Verified",
                status="pass",
                detail=f"SKU {product.product_id} · {product.brand_name} · ₹{product.lenskart_price:.0f} (MRP ₹{product.market_price:.0f})",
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

        # 3. Prescription & Optical Safety
        if max_sph is not None and max_sph >= 4.0:
            if product.frame_type == "Rimless":
                checks.append(
                    VerificationCheck(
                        rule="rx_rim_safety",
                        label="High-Rx Rim Warning",
                        status="warn",
                        detail=f"Rimless frame with ±{max_sph:.2f}D power may expose edge thickness; Full Rim is safer.",
                    )
                )
            else:
                checks.append(
                    VerificationCheck(
                        rule="rx_rim_safety",
                        label="High-Rx Frame Fit",
                        status="pass",
                        detail=f"{product.frame_type} frame safely supports ±{max_sph:.2f}D with {lens_index} high-index lenses.",
                    )
                )

        # 4. Lens Package Transparency
        checks.append(
            VerificationCheck(
                rule="lens_package",
                label="Lens Paired",
                status="pass",
                detail=f"{lens_name} (+₹{lens_addon:.0f}) -> ₹{unit_total:.0f} landed.",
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

        # 6. Face-Fit & Cohort Purchase Proof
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

            pd_val = constraints.pd_mm or face.pd_mm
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
        # Re-verify lines if face profile changed
        refreshed_lines: list[CartLine] = []
        for line in state.lines:
            p = line.product
            cohort_count, cohort_note = self.catalog.cohort_fit_for_product(
                p.product_id, state.face_profile
            )
            p_updated = p.model_copy(
                update={"cohort_matches": cohort_count, "cohort_note": cohort_note}
            )
            max_sph = line.constraints.max_sphere_abs
            if max_sph is None and state.face_profile:
                vals = [
                    abs(v)
                    for v in (state.face_profile.sph_right, state.face_profile.sph_left)
                    if v is not None
                ]
                if vals:
                    max_sph = max(vals)
            checks = self._verify_line(
                product=p_updated,
                lens_addon=line.lens_package.addon_price,
                lens_index=line.lens_package.lens_index,
                lens_name=line.lens_package.name,
                unit_total=line.unit_total,
                constraints=line.constraints,
                face=state.face_profile,
                max_sph=max_sph,
            )
            refreshed_lines.append(
                line.model_copy(
                    update={
                        "product": p_updated,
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
