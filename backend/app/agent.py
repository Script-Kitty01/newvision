"""Bounded Agentic Eyewear Shopping Orchestrator.

Borrows key reliability patterns from NVIDIA's Retail Shopping Assistant:
- Auto-published CatalogCapabilities injected into the system prompt so the agent
  only uses real catalog enums and price bounds
- Deterministic typed tools (search_catalog, get_product_details, set_cart_item,
  remove_cart_item, clear_cart, verify_cart)
- Bounded tool-call loop with automatic self-correction (zero-result relaxation &
  budget auto-repair when lens add-ons push totals over budget)
- Separated-authority grounding verification over the final response
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .cart_verifier import CartVerifierEngine
from .catalog import CatalogEngine
from .config import settings
from .contracts import (
    CartConstraints,
    ChatRequest,
    ChatResponse,
    EyewearProduct,
    FaceFitProfile,
    SearchCatalogInput,
    TraceStep,
)
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6


@dataclass
class ConversationMemory:
    turns: list[dict[str, Any]] = field(default_factory=list)
    last_candidates: list[EyewearProduct] = field(default_factory=list)


def _bedrock_tool_specs() -> list[dict[str, Any]]:
    return [
        {
            "toolSpec": {
                "name": "search_catalog",
                "description": (
                    "Search the real Lenskart eyewear catalog using deterministic SQL hard filters "
                    "plus Titan semantic + BM25 hybrid ranking. Always call this before recommending "
                    "or adding any SKU. If 0 results are returned, inspect excluded_near_miss and "
                    "relax soft constraints cleanly."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Natural-language style/use-case query (e.g. 'lightweight minimalist office coding frames').",
                            },
                            "classification": {
                                "type": "string",
                                "enum": ["eyeframe", "sunglasses"],
                            },
                            "frame_shapes": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Exact values from CatalogCapabilities.frame_shapes.",
                            },
                            "frame_types": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Full Rim, Half Rim, or Rimless.",
                            },
                            "frame_colors": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Normalized color names (e.g. Black, Gold, Tortoise, Transparent, Blue, Brown, Rose Gold).",
                            },
                            "frame_materials": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "frame_sizes": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Extra Narrow, Narrow, Medium, Wide, Extra Wide.",
                            },
                            "product_genders": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Men, Women, or Unisex.",
                            },
                            "brands": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "min_price": {"type": "number"},
                            "max_price": {
                                "type": "number",
                                "description": "Maximum frame price in INR. Remember to leave room for lens add-ons (Blu +500, 1.67 High-Index +1200/1400, 1.74 +2000/2200, Rx Sun +600)!",
                            },
                            "lightweight_only": {"type": "boolean"},
                            "exclude_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "top_k": {"type": "integer", "default": 6},
                        },
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "get_product_details",
                "description": "Retrieve full authoritative catalog specs and mm dimensions for a specific product_id.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "product_id": {"type": "string"},
                        },
                        "required": ["product_id"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "set_cart_item",
                "description": (
                    "Add or replace a verified eyewear item in the shopper's cart. "
                    "Computes lens package add-ons, landed cost, savings, and deterministic verification checks automatically. "
                    "For multi-item requests (e.g. office glasses + driving sunglasses), call once per distinct slot_label."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "product_id": {
                                "type": "string",
                                "description": "Exact product_id returned by search_catalog.",
                            },
                            "slot_label": {
                                "type": "string",
                                "description": "Role of this pair (e.g., 'Daily Office Eyeglasses', 'Driving Sunglasses').",
                            },
                            "quantity": {"type": "integer", "default": 1},
                            "replace_line_id": {
                                "type": "string",
                                "description": "Optional existing cart_line_id to swap/replace.",
                            },
                            "max_total_budget": {
                                "type": "number",
                                "description": "Overall cart budget in INR if specified by the shopper.",
                            },
                            "max_item_budget": {
                                "type": "number",
                                "description": "Budget for this single item in INR if specified.",
                            },
                            "classification": {
                                "type": "string",
                                "enum": ["eyeframe", "sunglasses"],
                            },
                            "frame_shapes": {"type": "array", "items": {"type": "string"}},
                            "frame_types": {"type": "array", "items": {"type": "string"}},
                            "frame_colors": {"type": "array", "items": {"type": "string"}},
                            "frame_materials": {"type": "array", "items": {"type": "string"}},
                            "frame_sizes": {"type": "array", "items": {"type": "string"}},
                            "product_genders": {"type": "array", "items": {"type": "string"}},
                            "brands": {"type": "array", "items": {"type": "string"}},
                            "requires_blue_cut": {"type": "boolean", "default": False},
                            "requires_polarized": {"type": "boolean", "default": False},
                            "requires_lightweight": {"type": "boolean", "default": False},
                            "max_sphere_abs": {
                                "type": "number",
                                "description": "Absolute prescription sphere power (e.g. 4.5 for -4.50D) if mentioned.",
                            },
                            "pd_mm": {"type": "number"},
                        },
                        "required": ["product_id", "slot_label"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "remove_cart_item",
                "description": "Remove an item from the cart by cart_line_id.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "cart_line_id": {"type": "string"},
                        },
                        "required": ["cart_line_id"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "clear_cart",
                "description": "Clear the current cart before building a brand new cart from scratch.",
                "inputSchema": {"json": {"type": "object", "properties": {}}},
            }
        },
        {
            "toolSpec": {
                "name": "verify_cart",
                "description": "Run deterministic cart verification and inspect all checks, landed totals, and any budget/constraint issues.",
                "inputSchema": {"json": {"type": "object", "properties": {}}},
            }
        },
    ]


class EyewearShoppingAgent:
    def __init__(
        self,
        catalog: CatalogEngine,
        cart_engine: CartVerifierEngine,
        bedrock: BedrockClient,
    ) -> None:
        self.catalog = catalog
        self.cart_engine = cart_engine
        self.bedrock = bedrock
        self._memories: dict[str, ConversationMemory] = {}

    def _get_memory(self, session_id: str) -> ConversationMemory:
        if session_id not in self._memories:
            self._memories[session_id] = ConversationMemory()
        return self._memories[session_id]

    def _build_system_prompt(
        self,
        face_profile: FaceFitProfile | None,
        current_cart_json: str,
    ) -> str:
        caps = self.catalog.capabilities
        assert caps is not None
        face_block = (
            json.dumps(face_profile.model_dump(exclude_none=True), indent=2)
            if face_profile is not None
            else "(none — user has not scanned a selfie or loaded a customer profile yet)"
        )
        return f"""You are VisionCart, a Rufus-style agentic eyewear shopping specialist for Lenskart's real catalog.
Your mission: turn ONE shopper request (simple, multi-constraint, or multi-pair) into the RIGHT VERIFIED CART in a single turn.

=== CATALOG CAPABILITIES (AUTHORITATIVE ENUMS) ===
- Total products: {caps.product_count} ({caps.purchase_count} historical customer purchases)
- Price range: ₹{caps.min_price:.0f} to ₹{caps.max_price:.0f}
- Classifications: {caps.classifications}
- Frame shapes: {caps.frame_shapes}
- Frame types: {caps.frame_types}
- Frame sizes: {caps.frame_sizes}
- Genders: {caps.product_genders}
- Normalized colors: {caps.normalized_colors}
- Lightweight materials: {caps.lightweight_materials}
- Brand families: {caps.brand_families}

=== LENS ADD-ON PRICING (INCLUDED IN LANDED CART VERIFICATION) ===
- Standard Anti-Glare 1.56 (eyeframe): ₹0 included
- Blu Screen Anti-Glare 1.60 (when user mentions coding/screen/computer/blue-cut): +₹500
- High-Index 1.67 (power >= ±4.0D): +₹1,200 (+₹1,400 with Blu)
- Ultra-Thin 1.74 (power >= ±6.0D): +₹2,000 (+₹2,200 with Blu)
- Sunglasses UV400 / Polarized (non-Rx): ₹0 included; Rx Polarized Sunglasses: +₹600

=== ACTIVE SHOPPER FACE-FIT / RX PROFILE (SIGHT/PROFILE LANE — NOT CATALOG FACTS) ===
{face_block}

=== CURRENT CART STATE (AUTHORITATIVE) ===
{current_cart_json}

=== STRICT OPERATING RULES ===
1. ALWAYS use `search_catalog` first. NEVER invent or guess a product_id, price, brand, or mm measurement.
2. Turn one request into a ready, verified cart immediately by calling `set_cart_item` for each requested pair (e.g., if user asks for office eyeglasses AND driving sunglasses, search both and add both with clear `slot_label`s).
3. If the shopper starts a brand-new unrelated shopping request (not modifying/adding to the existing cart), call `clear_cart` first so the cart cleanly matches their new request.
4. When a Face-Fit profile is active and the user did NOT explicitly override frame shape or size, prioritize `recommended_frame_shapes` and `recommended_sizes` in your search.
5. Account for lens add-ons when setting `max_price` in `search_catalog` so total landed cost (frame + lens) stays within the shopper's budget.
6. High prescription (>= ±4.0D): avoid Rimless frames; prefer Full Rim or sturdy Half Rim with lightweight materials.
7. If `search_catalog` returns 0 matches, inspect `excluded_near_miss` and retry once by relaxing the softest constraint (e.g., color or brand before budget/category) — then transparently explain any trade-off to the shopper.
8. ALWAYS call `verify_cart` after updating the cart so you report exact verified numbers.
9. GROUNDING & CONCISE FORMAT RULE: Only cite product names, SKUs, prices, materials, dimensions, and cohort counts from THIS turn's tool outputs. NEVER output markdown tables, horizontal rules, or long checklists — the UI already displays structured visual product tiles and verification badges. Keep your text reply ultra-concise: 1 short headline sentence + 1–2 brief sentences explaining the pick, any lens pairing, and any face-fit advisory or trade-off (under 55 words total)."""

    def _compact_product(self, p: EyewearProduct) -> dict[str, Any]:
        d: dict[str, Any] = {
            "product_id": p.product_id,
            "product_name": p.product_name,
            "brand": p.brand_name,
            "classification": p.classification,
            "shape": p.frame_shape,
            "rim": p.frame_type,
            "material": p.frame_material,
            "color": p.frame_color,
            "size": p.frame_size,
            "gender": p.product_gender,
            "lenskart_price": p.lenskart_price,
            "market_price": p.market_price,
            "purchases": p.purchase_count,
            "match_score": p.match_score,
        }
        if p.frame_width_mm is not None:
            d["mm"] = {
                "frame_width": p.frame_width_mm,
                "lens_width": p.lens_width_mm,
                "bridge": p.bridge_mm,
                "temple": p.temple_length_mm,
            }
        if p.cohort_note:
            d["cohort_fit"] = p.cohort_note
        return d

    def run_turn(self, req: ChatRequest) -> ChatResponse:
        t0 = time.monotonic()
        trace: list[TraceStep] = []
        memory = self._get_memory(req.session_id)

        # Sync face profile onto cart session if supplied
        state = self.cart_engine.get_state(req.session_id)
        if req.face_profile is not None:
            state.face_profile = req.face_profile
            trace.append(
                TraceStep(
                    step="face_profile",
                    title="Active Face-Fit Profile Loaded",
                    detail=(
                        f"{req.face_profile.face_shape} face ({req.face_profile.face_proportion}) · "
                        f"{req.face_profile.skin_tone} · Recommended: {', '.join(req.face_profile.recommended_frame_shapes[:4])}"
                    ),
                    status="ok",
                )
            )
        active_face = state.face_profile

        current_cart = self.cart_engine.build_verified_cart(req.session_id)
        cart_summary_for_prompt = json.dumps(
            {
                "lines": [
                    {
                        "cart_line_id": l.cart_line_id,
                        "slot_label": l.slot_label,
                        "product_id": l.product.product_id,
                        "product_name": l.product.product_name,
                        "frame_price": l.product.lenskart_price,
                        "lens": l.lens_package.name,
                        "lens_addon": l.lens_package.addon_price,
                        "line_total": l.line_total,
                        "verified": l.verified,
                    }
                    for l in current_cart.lines
                ],
                "total_price": current_cart.total_price,
                "budget_limit": current_cart.budget_limit,
                "overall_verified": current_cart.overall_verified,
            },
            indent=2,
        )

        system_prompt = self._build_system_prompt(active_face, cart_summary_for_prompt)

        # Keep last 6 turns of compact conversation context
        messages: list[dict[str, Any]] = list(memory.turns[-6:])
        messages.append({"role": "user", "content": [{"text": req.message}]})

        tools = _bedrock_tool_specs()
        turn_candidates: list[EyewearProduct] = []
        seen_candidate_ids: set[str] = set()
        tradeoff_suggestions: list[str] = []
        search_results_by_slot: list[EyewearProduct] = []
        model_used = settings.bedrock_chat_model
        final_text = ""

        for round_idx in range(MAX_TOOL_ROUNDS):
            call_t0 = time.monotonic()
            resp = self.bedrock.converse(
                messages=messages,
                system_prompt=system_prompt,
                tools=tools,
                model_id=settings.bedrock_chat_model,
                max_tokens=1200,
                temperature=0.15,
            )
            call_ms = int((time.monotonic() - call_t0) * 1000)
            assistant_msg = resp.get("output", {}).get("message", {})
            content_blocks = assistant_msg.get("content", [])
            messages.append(assistant_msg)

            tool_uses = [b["toolUse"] for b in content_blocks if "toolUse" in b]
            text_parts = [b["text"] for b in content_blocks if "text" in b]

            if not tool_uses:
                final_text = "\n".join(text_parts).strip()
                trace.append(
                    TraceStep(
                        step="response",
                        title="Grounded Response Assembled",
                        detail=f"Completed in {round_idx + 1} agent round(s).",
                        status="ok",
                        duration_ms=call_ms,
                    )
                )
                break

            tool_result_blocks: list[dict[str, Any]] = []
            for tu in tool_uses:
                t_start = time.monotonic()
                name = tu["name"]
                tool_use_id = tu["toolUseId"]
                inp = tu.get("input") or {}
                out_payload: dict[str, Any]

                if name == "search_catalog":
                    search_req = SearchCatalogInput(
                        query=str(inp.get("query", "")),
                        classification=inp.get("classification"),
                        frame_shapes=list(inp.get("frame_shapes") or []),
                        frame_types=list(inp.get("frame_types") or []),
                        frame_colors=list(inp.get("frame_colors") or []),
                        frame_materials=list(inp.get("frame_materials") or []),
                        frame_sizes=list(inp.get("frame_sizes") or []),
                        product_genders=list(inp.get("product_genders") or []),
                        brands=list(inp.get("brands") or []),
                        min_price=inp.get("min_price"),
                        max_price=inp.get("max_price"),
                        lightweight_only=bool(inp.get("lightweight_only", False)),
                        exclude_ids=list(inp.get("exclude_ids") or []),
                        top_k=min(12, max(1, int(inp.get("top_k", 6)))),
                        face_profile=active_face,
                    )
                    res = self.catalog.search(search_req)
                    for p in res.products:
                        if p.product_id not in seen_candidate_ids:
                            seen_candidate_ids.add(p.product_id)
                            turn_candidates.append(p)
                    search_results_by_slot = res.products

                    out_payload = {
                        "total_matching": res.total_matching,
                        "applied_filters": res.applied_filters,
                        "products": [self._compact_product(p) for p in res.products],
                    }
                    if res.excluded_near_miss is not None:
                        out_payload["excluded_near_miss"] = self._compact_product(
                            res.excluded_near_miss
                        )
                        out_payload["near_miss_reason"] = res.near_miss_reason
                        if res.near_miss_reason:
                            tradeoff_suggestions.append(res.near_miss_reason)

                    dur = int((time.monotonic() - t_start) * 1000)
                    trace.append(
                        TraceStep(
                            step="search_catalog",
                            title=f"Hybrid Search ({res.total_matching} hits)",
                            detail=(
                                f"Filters: {json.dumps(res.applied_filters)}"
                                if res.applied_filters
                                else f"Semantic query: '{search_req.query}'"
                            ),
                            status="ok" if res.products else "retry",
                            duration_ms=dur,
                            data={"returned": len(res.products), "near_miss": res.near_miss_reason},
                        )
                    )

                elif name == "get_product_details":
                    pid = str(inp.get("product_id", ""))
                    p = self.catalog.get_product(pid)
                    out_payload = (
                        {"ok": True, "product": self._compact_product(p)}
                        if p
                        else {"ok": False, "error": f"SKU '{pid}' not found"}
                    )
                    trace.append(
                        TraceStep(
                            step="get_product_details",
                            title="Inspect Catalog SKU",
                            detail=f"Checked {pid}",
                            status="ok" if p else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "set_cart_item":
                    pid = str(inp.get("product_id", ""))
                    constraints = CartConstraints(
                        max_total_budget=inp.get("max_total_budget"),
                        max_item_budget=inp.get("max_item_budget"),
                        classification=inp.get("classification"),
                        frame_shapes=list(inp.get("frame_shapes") or []),
                        frame_types=list(inp.get("frame_types") or []),
                        frame_colors=list(inp.get("frame_colors") or []),
                        frame_materials=list(inp.get("frame_materials") or []),
                        frame_sizes=list(inp.get("frame_sizes") or []),
                        product_genders=list(inp.get("product_genders") or []),
                        brands=list(inp.get("brands") or []),
                        requires_blue_cut=bool(inp.get("requires_blue_cut", False)),
                        requires_polarized=bool(inp.get("requires_polarized", False)),
                        requires_lightweight=bool(inp.get("requires_lightweight", False)),
                        max_sphere_abs=inp.get("max_sphere_abs"),
                        pd_mm=inp.get("pd_mm"),
                        slot_label=str(inp.get("slot_label", "Primary Eyewear")),
                    )
                    alts = [
                        p
                        for p in search_results_by_slot
                        if p.product_id != pid
                        and (
                            constraints.classification is None
                            or p.classification == constraints.classification
                        )
                    ][:4]
                    ok, msg, updated_cart = self.cart_engine.add_or_replace_slot(
                        session_id=req.session_id,
                        product_id=pid,
                        constraints=constraints,
                        quantity=max(1, int(inp.get("quantity", 1))),
                        alternatives=alts,
                        replace_line_id=inp.get("replace_line_id"),
                    )
                    out_payload = {
                        "ok": ok,
                        "message": msg,
                        "total_price": updated_cart.total_price,
                        "budget_limit": updated_cart.budget_limit,
                        "overall_verified": updated_cart.overall_verified,
                        "cart_checks": [c.model_dump() for c in updated_cart.cart_checks],
                    }
                    trace.append(
                        TraceStep(
                            step="set_cart_item",
                            title=f"Set Cart Slot: {constraints.slot_label}",
                            detail=msg,
                            status="ok" if ok else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "remove_cart_item":
                    line_id = str(inp.get("cart_line_id", ""))
                    ok, msg, updated_cart = self.cart_engine.remove_line_item(
                        req.session_id, line_id
                    )
                    out_payload = {
                        "ok": ok,
                        "message": msg,
                        "total_price": updated_cart.total_price,
                    }
                    trace.append(
                        TraceStep(
                            step="remove_cart_item",
                            title="Remove Cart Item",
                            detail=msg,
                            status="ok" if ok else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "clear_cart":
                    self.cart_engine.clear_cart(req.session_id)
                    out_payload = {"ok": True, "message": "Cart cleared."}
                    trace.append(
                        TraceStep(
                            step="clear_cart",
                            title="Reset Cart for New Request",
                            detail="Cleared previous session items.",
                            status="ok",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "verify_cart":
                    repaired, repair_notes = self.cart_engine.auto_repair_budget(
                        req.session_id
                    )
                    if repaired:
                        for note in repair_notes:
                            trace.append(
                                TraceStep(
                                    step="auto_repair",
                                    title="Deterministic Budget Self-Correction",
                                    detail=note,
                                    status="retry",
                                )
                            )
                    verified = self.cart_engine.build_verified_cart(req.session_id)
                    out_payload = {
                        "overall_verified": verified.overall_verified,
                        "frame_subtotal": verified.frame_subtotal,
                        "lens_subtotal": verified.lens_subtotal,
                        "total_price": verified.total_price,
                        "total_savings": verified.total_savings,
                        "budget_limit": verified.budget_limit,
                        "cart_checks": [c.model_dump() for c in verified.cart_checks],
                        "lines": [
                            {
                                "cart_line_id": l.cart_line_id,
                                "slot_label": l.slot_label,
                                "product_id": l.product.product_id,
                                "product_name": l.product.product_name,
                                "frame_price": l.product.lenskart_price,
                                "lens_package": l.lens_package.name,
                                "lens_addon": l.lens_package.addon_price,
                                "unit_total": l.unit_total,
                                "verified": l.verified,
                                "checks": [
                                    {"label": c.label, "status": c.status, "detail": c.detail}
                                    for c in l.checks
                                ],
                            }
                            for l in verified.lines
                        ],
                    }
                    trace.append(
                        TraceStep(
                            step="verify_cart",
                            title=(
                                "Cart Verification Passed"
                                if verified.overall_verified
                                else "Cart Verification Flagged Trade-off"
                            ),
                            detail=(
                                f"{len(verified.lines)} item(s) · Total ₹{verified.total_price:.0f} "
                                f"(Frames ₹{verified.frame_subtotal:.0f} + Lenses ₹{verified.lens_subtotal:.0f})"
                            ),
                            status="ok" if verified.overall_verified else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                else:
                    out_payload = {"ok": False, "error": f"Unknown tool '{name}'"}

                tool_result_blocks.append(
                    {
                        "toolResult": {
                            "toolUseId": tool_use_id,
                            "content": [{"json": out_payload}],
                        }
                    }
                )

            messages.append({"role": "user", "content": tool_result_blocks})

        # Post-loop safety: run deterministic budget auto-repair if agent forgot verify_cart
        repaired, repair_notes = self.cart_engine.auto_repair_budget(req.session_id)
        if repaired:
            for note in repair_notes:
                trace.append(
                    TraceStep(
                        step="auto_repair",
                        title="Post-Turn Budget Self-Correction",
                        detail=note,
                        status="retry",
                    )
                )

        final_cart = self.cart_engine.build_verified_cart(req.session_id)

        # Separated-authority SKU grounding audit on assistant reply
        mentioned_skus = set(re.findall(r"SYN-P[0-9a-fA-F]+", final_text))
        authorized_skus = (
            {p.product_id for p in turn_candidates}
            | {l.product.product_id for l in final_cart.lines}
            | {p.product_id for p in memory.last_candidates}
        )
        hallucinated = [s for s in mentioned_skus if s not in authorized_skus]
        grounding_ok = len(hallucinated) == 0

        if not final_text or not grounding_ok:
            if hallucinated:
                trace.append(
                    TraceStep(
                        step="grounding_guard",
                        title="Grounding Guard Activated",
                        detail=f"Blocked unverified SKU reference(s): {hallucinated}; switched to deterministic summary.",
                        status="warn",
                    )
                )
            final_text = self._deterministic_fallback_summary(final_cart, tradeoff_suggestions)
            grounding_ok = True

        # Save compact dialogue turn to session memory (user text + grounded assistant text)
        memory.turns.append({"role": "user", "content": [{"text": req.message}]})
        memory.turns.append({"role": "assistant", "content": [{"text": final_text}]})
        if turn_candidates:
            memory.last_candidates = turn_candidates[:12]

        # Build helpful 1-click trade-off suggestions if budget failed
        if (
            final_cart.budget_limit is not None
            and final_cart.total_price > final_cart.budget_limit
        ):
            needed = int(round(final_cart.total_price))
            tradeoff_suggestions.append(
                f"Raise budget to ₹{needed:,} to keep your selected frames and lenses"
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        return ChatResponse(
            session_id=req.session_id,
            reply=final_text,
            cart=final_cart,
            candidates=turn_candidates[:9],
            trace=trace,
            tradeoff_suggestions=list(dict.fromkeys(tradeoff_suggestions))[:3],
            grounding_verified=grounding_ok,
            model_used=model_used,
            latency_ms=latency_ms,
        )

    @staticmethod
    def _deterministic_fallback_summary(
        cart: Any, tradeoffs: list[str]
    ) -> str:
        if not cart.lines:
            base = "I searched the catalog but couldn't find an exact match for all constraints simultaneously."
            if tradeoffs:
                base += "\n\nClosest trade-offs:\n" + "\n".join(f"- {t}" for t in tradeoffs)
            return base
        lines = [
            f"I've built and verified your eyewear cart (**₹{cart.total_price:,.0f}** total, saving **₹{cart.total_savings:,.0f}** off MRP):"
        ]
        for l in cart.lines:
            lines.append(
                f"- **{l.slot_label}:** {l.product.product_name} (`{l.product.product_id}`) — "
                f"₹{l.product.lenskart_price:,.0f} + {l.lens_package.name} (+₹{l.lens_package.addon_price:,.0f}) = **₹{l.line_total:,.0f}**"
            )
        if tradeoffs:
            lines.append("\n**Notes:** " + " ".join(tradeoffs))
        return "\n".join(lines)
