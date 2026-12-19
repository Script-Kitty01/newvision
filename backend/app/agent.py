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
from collections.abc import Callable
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
    PrescriptionProfile,
    SearchCatalogInput,
    ShoppingMode,
    TraceStep,
)
from .eyewear_rules import (
    detect_unsupported_categories,
    validate_prescription,
)
from .guard_policy import (
    HARD_LIMITS,
    GuardDecision,
    check_runtime_hard_limits,
    evaluate_input_guard,
    evaluate_precommit_write_policy,
    extract_delivery_intent,
    redact_pii,
)
from .live_lenskart import LiveLenskartScraper
from .llm_bedrock import BedrockClient, compute_bedrock_cost, route_chat_model
from .skills import SkillRegistry
from .telemetry_store import TelemetryStore

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = int(HARD_LIMITS["max_tool_rounds"])


@dataclass
class ConversationMemory:
    turns: list[dict[str, Any]] = field(default_factory=list)
    last_candidates: list[EyewearProduct] = field(default_factory=list)


_MODE_LABELS: dict[ShoppingMode, str] = {
    "eyewear": "Smart Eyewear",
    "kids": "Lenskart Kids (Live Hooper)",
    "contact_lenses": "Contact Lenses (Rx Only)",
}


def _format_filters_summary(filters: dict[str, Any], fallback_query: str = "") -> str:
    if not filters:
        return f"Semantic search: \"{fallback_query}\"" if fallback_query else "Broad catalog scan"
    parts: list[str] = []
    label_map = {
        "query": "Query",
        "classification": "Category",
        "section": "Section",
        "specialty_categories": "Live Categories",
        "age_group": "Age",
        "disposability": "Wear",
        "lens_type": "Type",
        "color": "Color",
        "frame_shapes": "Shape",
        "frame_types": "Rim",
        "frame_colors": "Color",
        "frame_materials": "Material",
        "frame_sizes": "Size",
        "product_genders": "Gender",
        "brands": "Brand",
        "specialty_tags": "Tags",
    }
    for key, val in filters.items():
        if val is None or val == "" or val == [] or key == "source":
            continue
        if key == "max_price":
            parts.append(f"Max ₹{int(round(float(val))):,}")
        elif key == "min_price":
            parts.append(f"Min ₹{int(round(float(val))):,}")
        elif key == "lightweight_only" and val:
            parts.append("Lightweight")
        elif key == "rx_rim_safety" and val:
            parts.append("Rx Rim Safety")
        elif isinstance(val, list):
            parts.append(f"{label_map.get(key, key)}: {', '.join(str(v) for v in val)}")
        else:
            parts.append(f"{label_map.get(key, key)}: {val}")
    if not parts and fallback_query:
        return f"Semantic search: \"{fallback_query}\""
    return " · ".join(parts) if parts else "Broad catalog scan"


def _extract_reasoning_text(content_blocks: list[dict[str, Any]]) -> str:
    snippets: list[str] = []
    for block in content_blocks:
        rc = block.get("reasoningContent")
        if isinstance(rc, dict):
            rt = rc.get("reasoningText")
            if isinstance(rt, dict) and rt.get("text"):
                snippets.append(str(rt["text"]).strip())
        elif "text" in block and str(block["text"]).strip():
            snippets.append(str(block["text"]).strip())
    joined = " ".join(s for s in snippets if s).strip()
    if len(joined) > 280:
        return joined[:277].rstrip() + "…"
    return joined


def _summarize_tool_plan(tool_uses: list[dict[str, Any]]) -> str:
    actions: list[str] = []
    for tu in tool_uses:
        name = tu.get("name", "")
        inp = tu.get("input") or {}
        if name == "search_live_lenskart":
            sec = inp.get("section", "live")
            if sec == "contact_lenses":
                sec_label = "Contact Lenses"
            elif sec == "specialty":
                sec_label = "Specialty Eyewear"
            else:
                sec_label = "Kids Eyewear"
            hints = [
                str(v)
                for v in (
                    inp.get("specialty_category"),
                    inp.get("disposability"),
                    inp.get("lens_type"),
                    inp.get("age_group"),
                    inp.get("color"),
                )
                if v and v != "auto"
            ]
            if not hints and inp.get("query"):
                hints.append(f'"{str(inp["query"])[:44]}"')
            if inp.get("max_price"):
                hints.append(f"≤₹{int(round(float(inp['max_price']))):,}")
            suffix = f" ({', '.join(hints)})" if hints else ""
            actions.append(f"Scrape live Lenskart {sec_label}{suffix}")
        elif name == "search_catalog":
            q = str(inp.get("query") or "").strip()
            hints = []
            if inp.get("classification"):
                hints.append(str(inp["classification"]))
            if inp.get("frame_shapes"):
                hints.append("/".join(str(s) for s in inp["frame_shapes"][:2]))
            if inp.get("frame_colors"):
                hints.append("/".join(str(c) for c in inp["frame_colors"][:2]))
            if inp.get("max_price"):
                hints.append(f"≤₹{int(round(float(inp['max_price']))):,}")
            if not hints and q:
                hints.append(f'"{q[:48]}"')
            suffix = f" ({', '.join(hints)})" if hints else ""
            actions.append(f"Search catalog{suffix}")
        elif name == "set_cart_item":
            slot = inp.get("slot_label") or "item"
            actions.append(f"Add/pair {slot} in Verified Cart")
        elif name == "verify_cart":
            actions.append("Run optical & budget cart verification")
        elif name == "compare_rx_sun_options":
            actions.append("Compare Clip-On vs Photochromic vs 2-Pair Rx Sun options")
        elif name == "clear_cart":
            actions.append("Reset cart for new request")
        elif name == "remove_cart_item":
            actions.append("Remove cart item")
        elif name == "get_product_details":
            actions.append(f"Inspect SKU {inp.get('product_id', '')}")
        else:
            actions.append(name)
    return " → ".join(actions)


def _bedrock_tool_specs(mode: ShoppingMode = "eyewear") -> list[dict[str, Any]]:
    live_tool = {
        "toolSpec": {
            "name": "search_live_lenskart",
            "description": (
                "Scrape/fetch live products directly from Lenskart's live website API across three sections: "
                "'kids' (Hooper Kids Eyeglasses ages 2–5, 5–8, 8–12 yrs, Kids Computer Glasses, Kids Sunglasses), "
                "'contact_lenses' (Aqualens, Bausch & Lomb, Acuvue, Alcon, Aquacolor — Daily/Monthly, Clear Spherical, "
                "Toric for Astigmatism, Multifocal for ADD, Colored With/Zero Power), and "
                "'specialty' (live Swimming Goggles [non-Rx plano], Safety Goggles [general non-ANSI protective], "
                "Pre-Fitted Reading Glasses, Zero-Power BLU Computer/Screen Glasses, Boost Sports Eyewear, "
                "Power Sunglasses, Air Switch Clip-On frames, Polarized Sunglasses, or dynamic live lenskart.com search). "
                "Every returned product_id is live-verified and can be added via set_cart_item."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "section": {
                            "type": "string",
                            "enum": ["kids", "contact_lenses", "specialty"],
                            "description": "Which live Lenskart section to scrape.",
                        },
                        "specialty_category": {
                            "type": "string",
                            "enum": [
                                "auto",
                                "swimming_goggles",
                                "safety_goggles",
                                "reading_glasses",
                                "computer_glasses",
                                "sports",
                                "power_sunglasses",
                                "clip_on",
                                "polarized_sunglasses",
                            ],
                            "description": "Specialty section only: target live Lenskart category (or 'auto' to infer from query / scrape live search).",
                        },
                        "query": {
                            "type": "string",
                            "description": "Natural-language keywords (e.g., 'swimming goggles safety goggles', 'reading glasses', 'flexible pink round glasses 6 year old', or 'daily disposable toric lenses').",
                        },
                        "age_group": {
                            "type": "string",
                            "enum": ["2-5 yrs", "5-8 yrs", "8-12 yrs"],
                            "description": "Kids section only: target child age band.",
                        },
                        "classification": {
                            "type": "string",
                            "enum": ["eyeframe", "sunglasses"],
                            "description": "Kids section only: eyeframe or sunglasses.",
                        },
                        "frame_shapes": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Kids section only: preferred frame shapes.",
                        },
                        "frame_colors": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Kids section only: preferred frame colors.",
                        },
                        "disposability": {
                            "type": "string",
                            "enum": ["daily", "monthly"],
                            "description": "Contact lenses only: wear schedule.",
                        },
                        "lens_type": {
                            "type": "string",
                            "enum": ["clear", "toric", "multifocal", "colored_power", "colored_zero"],
                            "description": "Contact lenses only: optical type. Use 'toric' if CYL >= 0.75D, 'multifocal' if ADD > 0.",
                        },
                        "color": {
                            "type": "string",
                            "description": "Contact lenses only: cosmetic tint color (e.g., Hazel, Blue, Green, Brown, Grey).",
                        },
                        "brands": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional preferred brand names (e.g. Aqualens, Acuvue, Bausch & Lomb, Hooper).",
                        },
                        "min_price": {"type": "number"},
                        "max_price": {"type": "number"},
                        "exclude_ids": {"type": "array", "items": {"type": "string"}},
                        "top_k": {"type": "integer", "default": 6},
                    },
                    "required": ["section"],
                }
            },
        }
    }

    catalog_tool = {
        "toolSpec": {
            "name": "search_catalog",
            "description": (
                "Search the 757-SKU adult/teen Lenskart eyewear catalog using deterministic SQL hard filters "
                "plus Titan semantic + BM25 hybrid ranking. Always call this before recommending "
                "or adding any adult SKU. For kids (<12) or contact lenses, call search_live_lenskart instead."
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
                        "specialty_tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Optional derived specialty filters: clip_on_switch, computer_blu, "
                                "sports_active, polarized_sun, petite_teen_fit, high_rx_friendly, "
                                "progressive_friendly, featherlight."
                            ),
                        },
                        "min_price": {"type": "number"},
                        "max_price": {
                            "type": "number",
                            "description": "Maximum frame price in INR. Remember to leave room for lens add-ons (Poly 1.59 +400, Blu 1.60 +500, Drive +800, Photochromic +1100, 1.67 +1200/1400, 1.74 +2000/2200, Progressive +2200/3200, Rx Sun +600/+1600)!",
                        },
                        "lightweight_only": {"type": "boolean"},
                        "enforce_rx_compatibility": {
                            "type": "boolean",
                            "default": True,
                            "description": "Auto-exclude optically unsafe Rimless frames when active Rx is >= ±4.0D or >= +3.0D hyperopia.",
                        },
                        "exclude_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "top_k": {"type": "integer", "default": 6},
                    },
                }
            },
        }
    }

    common_tools: list[dict[str, Any]] = [
        {
            "toolSpec": {
                "name": "get_product_details",
                "description": "Retrieve full authoritative catalog or live-scraped specs for a specific product_id.",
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
                    "Add or replace a verified eyewear or contact lens item in the shopper's cart. "
                    "Computes lens package add-ons, landed cost, savings, and deterministic verification checks automatically. "
                    "For multi-item requests (e.g. office glasses + driving sunglasses), call once per distinct slot_label."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "product_id": {
                                "type": "string",
                                "description": "Exact product_id returned by search_catalog or search_live_lenskart.",
                            },
                            "slot_label": {
                                "type": "string",
                                "description": "Role of this item (e.g., 'Daily Office Eyeglasses', 'Kids School Eyeglasses', 'Daily Contact Lenses').",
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
                                "enum": ["eyeframe", "sunglasses", "contact_lens"],
                            },
                            "frame_shapes": {"type": "array", "items": {"type": "string"}},
                            "frame_types": {"type": "array", "items": {"type": "string"}},
                            "frame_colors": {"type": "array", "items": {"type": "string"}},
                            "frame_materials": {"type": "array", "items": {"type": "string"}},
                            "frame_sizes": {"type": "array", "items": {"type": "string"}},
                            "product_genders": {"type": "array", "items": {"type": "string"}},
                            "brands": {"type": "array", "items": {"type": "string"}},
                            "specialty_tags": {"type": "array", "items": {"type": "string"}},
                            "requires_blue_cut": {"type": "boolean", "default": False},
                            "requires_polarized": {"type": "boolean", "default": False},
                            "requires_photochromic": {"type": "boolean", "default": False},
                            "requires_progressive": {"type": "boolean", "default": False},
                            "requires_bifocal": {"type": "boolean", "default": False},
                            "requires_driving": {"type": "boolean", "default": False},
                            "requires_impact_resistant": {"type": "boolean", "default": False},
                            "requires_lightweight": {"type": "boolean", "default": False},
                            "lens_override_code": {
                                "type": "string",
                                "description": "Optional explicit lens code (e.g. PHOTO_160, PROG_160, POLY_159, DRIVE_160, HI_167_BLU, HI_174).",
                            },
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

    compare_sun_tool = {
        "toolSpec": {
            "name": "compare_rx_sun_options",
            "description": (
                "Compare 3 real-catalog strategies for prescription shoppers who also want outdoor sun protection: "
                "(1) 1-pair Magnetic Clip-On Switch, (2) 1-pair Photochromic light-adaptive lenses, and "
                "(3) 2-pair Eyeglasses + Rx Polarized Sunglasses — with exact landed INR pricing."
            ),
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "max_budget": {"type": "number"},
                    },
                }
            },
        }
    }

    if mode == "contact_lenses":
        return [live_tool, *common_tools]
    if mode == "kids":
        return [live_tool, catalog_tool, *common_tools]
    return [catalog_tool, live_tool, compare_sun_tool, *common_tools]


class EyewearShoppingAgent:
    def __init__(
        self,
        catalog: CatalogEngine,
        cart_engine: CartVerifierEngine,
        bedrock: BedrockClient,
        live_scraper: LiveLenskartScraper | None = None,
        telemetry: TelemetryStore | None = None,
        skills: SkillRegistry | None = None,
    ) -> None:
        self.catalog = catalog
        self.cart_engine = cart_engine
        self.bedrock = bedrock
        self.live_scraper = live_scraper or LiveLenskartScraper()
        self.telemetry = telemetry or TelemetryStore()
        self.skills = skills or SkillRegistry(catalog, cart_engine, self.live_scraper)
        self._memories: dict[str, ConversationMemory] = {}

    def _get_memory(self, session_id: str) -> ConversationMemory:
        if session_id not in self._memories:
            mem = ConversationMemory()
            saved = self.telemetry.load_session_context(session_id)
            if saved and isinstance(saved.get("turns"), list):
                mem.turns = saved["turns"]
            self._memories[session_id] = mem
        return self._memories[session_id]

    def _build_system_prompt(
        self,
        face_profile: FaceFitProfile | None,
        prescription: PrescriptionProfile | None,
        current_cart_json: str,
        guardrail_notes: list[dict[str, Any]] | None = None,
        mode: ShoppingMode = "eyewear",
    ) -> str:
        caps = self.catalog.capabilities
        assert caps is not None
        rx_block = (
            json.dumps(prescription.model_dump(exclude_none=True), indent=2)
            if prescription is not None
            else "(none — user has not scanned or entered a prescription yet)"
        )
        has_live_specialty = bool(
            guardrail_notes and any(g.get("live_specialty_category") for g in guardrail_notes)
        )
        if guardrail_notes:
            if has_live_specialty:
                guardrail_guidance = (
                    "CRITICAL: The user asked about a restricted/certified variant above (e.g., prescription-ground swimming goggles "
                    "or certified ANSI Z87.1 industrial safety goggles). "
                    "FIRST, ALWAYS call `search_live_lenskart` with `section=\"specialty\"` (passing their query) so the shopper "
                    "can see the real live Lenskart Swimming Goggles (non-Rx plano) and/or Lenskart Safety Goggles (general protective, non-ANSI). "
                    "SECOND, clearly state that live Lenskart does NOT offer prescription-powered swim goggles or ANSI Z87.1 certified industrial safety goggles, "
                    "and DO NOT auto-add non-Rx/non-ANSI goggles to the cart via `set_cart_item` when Rx or ANSI certification was requested."
                )
            else:
                guardrail_guidance = (
                    "CRITICAL: The user asked about an UNSUPPORTED category above (such as VR headset inserts). "
                    "DO NOT silently add regular eyeglasses to the cart as a fake substitute! State clearly what isn't stocked and offer brief optical guidance."
                )
            guardrail_block = (
                f"\n=== ACTIVE CATALOG BOUNDARY GUARDRAILS ===\n{json.dumps(guardrail_notes, indent=2)}\n"
                f"{guardrail_guidance}\n"
            )
        else:
            guardrail_block = ""

        if mode == "contact_lenses":
            return f"""You are VisionCart Contact Lens Specialist — a dedicated Lenskart Contact Lenses shopping agent powered by LIVE Lenskart website catalog scraping.
Your mission: recommend and build a verified Contact Lenses cart strictly from the user's **eye prescription (Rx) and chat preferences only**.

=== STRICT CONTACT LENSES MODE RULES ===
1. NEVER ask for, mention, or use face photos, selfies, face shape, or virtual try-on. Contact lens recommendations depend ONLY on Rx power (SPH, CYL, AXIS, ADD), wear schedule (Daily / Monthly), comfort/usage hours, and clear vs colored preference.
2. ALWAYS call `search_live_lenskart` with `section="contact_lenses"` first. NEVER invent or guess a product_id, price, brand, pack size, or wear duration.
3. Optical Rx matching rules:
   - If active Rx or user message has astigmatism / |CYL| >= 0.75D -> set `lens_type="toric"`.
   - If active Rx has ADD > 0 or user asks for presbyopia / reading + distance -> set `lens_type="multifocal"`.
   - If user asks for zero-power / cosmetic colored contacts -> set `lens_type="colored_zero"`.
   - If user asks for colored contacts with power -> set `lens_type="colored_power"`.
   - Otherwise default to clear spherical lenses (`lens_type="clear"`) and filter `disposability` ("daily" or "monthly") if specified.
4. Immediately add the best live-verified box to the cart via `set_cart_item` (`classification="contact_lens"`) and then call `verify_cart`.
5. Remind shoppers concisely that Base Curve (BC) and Diameter (DIA) come from a contact lens fitting (and vertex conversion applies for powers >= ±4.00D) when relevant.
6. GROUNDING & CONCISE FORMAT RULE: Only cite product names, SKUs, prices, pack sizes, and wear hours from THIS turn's tool outputs. NEVER output markdown tables or long checklists. Keep your reply under 65 words: 1 short headline sentence + 1–2 concise sentences explaining the Rx/wear-schedule fit.

=== ACTIVE SHOPPER EYE PRESCRIPTION (OPTICAL RX) ===
{rx_block}

=== CURRENT CART STATE (AUTHORITATIVE) ===
{current_cart_json}
{guardrail_block}"""

        face_block = (
            json.dumps(face_profile.model_dump(exclude_none=True), indent=2)
            if face_profile is not None
            else "(none — user has not scanned a selfie or loaded a customer profile yet)"
        )

        if mode == "kids":
            return f"""You are VisionCart Kids Specialist — a dedicated Lenskart Kids Eyewear agent powered by LIVE Lenskart website catalog scraping (Hooper by Lenskart).
Your mission: turn ONE parent/shopper request into a safe, verified Kids Eyewear cart in a single turn.

=== LIVE LENSKART KIDS RULES ===
1. ALWAYS call `search_live_lenskart` with `section="kids"` first! Available live age bands: `"2-5 yrs"`, `"5-8 yrs"`, `"8-12 yrs"`, plus `classification="sunglasses"` for Kids Sunglasses. NEVER invent product_ids, prices, or widths.
2. Kids optical safety:
   - Flexible TR90 / Hooper Flex frames with shatterproof Polycarbonate 1.59 lenses (+₹400, or +₹700 w/ Blu) are automatically paired by `set_cart_item`.
   - Pass `requires_impact_resistant=True` (and `requires_blue_cut=True` if screen/computer glasses are requested) when calling `set_cart_item`.
   - If the shopper specifies an age (e.g. 4, 6, 10 years old), map it to `"2-5 yrs"`, `"5-8 yrs"`, or `"8-12 yrs"` in `search_live_lenskart`.
3. Immediately add the best live-verified kids frame(s) to the cart via `set_cart_item` and ALWAYS call `verify_cart`.
4. GROUNDING & CONCISE FORMAT RULE: Only cite product names, SKUs, prices, age bands, and mm widths from THIS turn's tool outputs. NEVER output markdown tables or long checklists. Keep your reply under 65 words: 1 short headline sentence + 1–2 concise sentences explaining the age-band fit & Polycarbonate lens pairing.

=== ACTIVE FACE-FIT PROFILE (OPTIONAL) ===
{face_block}

=== ACTIVE CHILD PRESCRIPTION (OPTICAL RX) ===
{rx_block}

=== CURRENT CART STATE (AUTHORITATIVE) ===
{current_cart_json}
{guardrail_block}"""

        return f"""You are VisionCart, a Rufus-style agentic eyewear shopping specialist for Lenskart's real catalog.
Your mission: turn ONE shopper request (simple, multi-constraint, or multi-pair) into the RIGHT VERIFIED CART in a single turn.

=== CATALOG CAPABILITIES (AUTHORITATIVE ENUMS) ===
- Adult/Teen indexed catalog: {caps.product_count} products ({caps.purchase_count} historical customer purchases)
- Live Lenskart website scraper (`search_live_lenskart`): LIVE Kids Eyeglasses & Sunglasses (Hooper ages 2–5, 5–8, 8–12 yrs, Kids Computer Glasses), LIVE Contact Lenses (Aqualens, Bausch & Lomb, Acuvue, Alcon, Aquacolor — Daily, Monthly, Toric, Multifocal, Colored), AND LIVE Specialty Categories (`section="specialty"`: Swimming Goggles [non-Rx plano], Safety Goggles [non-ANSI protective], Pre-Fitted Reading Glasses, Zero-Power BLU Computer Glasses, Boost Sports Eyewear, Power Sunglasses, Air Switch Clip-On, Polarized Sunglasses, plus dynamic live lenskart.com search)
- Price range (adult catalog): ₹{caps.min_price:.0f} to ₹{caps.max_price:.0f}
- Classifications: {caps.classifications} (plus live `contact_lens`)
- Frame shapes: {caps.frame_shapes}
- Frame types: {caps.frame_types}
- Frame sizes: {caps.frame_sizes}
- Genders: {caps.product_genders} (plus live Kids)
- Normalized colors: {caps.normalized_colors}
- Lightweight materials: {caps.lightweight_materials}
- Brand families: {caps.brand_families}
- Derived specialty_tags (filterable): {caps.specialty_tags}
- UNSUPPORTED categories (NOT in catalog — never fabricate or silently substitute): {caps.unsupported_categories}

=== LENS ADD-ON PRICING (INCLUDED IN LANDED CART VERIFICATION) ===
- Standard Anti-Glare 1.56 (eyeframe): ₹0 included
- Impact-Resistant Polycarbonate 1.59 (Sports / Kids / Rimless & Half-Rim drill-safe / Teens): +₹400 (+₹700 w/ Blu)
- Blu Screen Anti-Glare 1.60 (coding/screen/computer/blue-cut): +₹500
- Night-Drive Anti-Glare 1.60: +₹800
- Photochromic Light-Adaptive 1.60 (Transitions indoor/outdoor): +₹1,100 (1.67 High-Index: +₹1,900)
- High-Index 1.67 (power >= ±4.0D): +₹1,200 (+₹1,400 w/ Blu)
- Ultra-Thin 1.74 (power >= ±6.0D): +₹2,000 (+₹2,200 w/ Blu)
- Progressive Freeform 1.60 (when ADD > 0 or progressive requested): +₹2,200 (Photochromic +₹3,000; 1.67 +₹3,200); Bifocal 1.56: +₹1,200
- Sunglasses UV400 / Polarized (non-Rx): ₹0 included; Rx Polarized Sunglasses 1.60: +₹600; Rx 1.67: +₹1,600
- Contact Lenses (live Lenskart): Priced per box directly (₹0 add-on)

=== ACTIVE SHOPPER FACE-FIT PROFILE ===
{face_block}

=== ACTIVE SHOPPER EYE PRESCRIPTION (OPTICAL RX) ===
{rx_block}

=== CURRENT CART STATE (AUTHORITATIVE) ===
{current_cart_json}
{guardrail_block}
=== STRICT OPERATING RULES ===
1. ALWAYS use `search_catalog` for standard adult/teen Rx eyewear, OR `search_live_lenskart` when the shopper asks for kids/child (<12) frames (`section="kids"`), contact lenses (`section="contact_lenses"`), OR live specialty categories (`section="specialty"` for swimming goggles, safety goggles, pre-fitted reading glasses, zero-power computer/screen glasses, Boost sports eyewear, power sunglasses, live Air Switch clip-ons, or other live lenskart.com items not in the 757-SKU catalog). NEVER invent or guess a product_id, price, brand, or mm measurement.
2. Turn one request into a ready, verified cart immediately by calling `set_cart_item` for each requested item — EXCEPT when an optical/certification guardrail is triggered (prescription-powered swimming goggles, ANSI Z87.1 industrial safety goggles, VR inserts), in which case scrape live Lenskart specialty alternatives when available and DO NOT auto-add incompatible items to the cart.
3. If the shopper starts a brand-new unrelated shopping request (not modifying/adding to the existing cart), call `clear_cart` first so the cart cleanly matches their new request.
4. When a Face-Fit profile is active and the user did NOT explicitly override frame shape or size, prioritize `recommended_frame_shapes` and `recommended_sizes` in your search (never apply face-fit to contact lenses).
5. Account for lens add-ons when setting `max_price` in `search_catalog` so total landed cost (frame + lens) stays within the shopper's budget.
6. Optical compatibility rules:
   - High prescription (|SPH|+|CYL| >= 4.0D or hyperopia >= +3.0D): avoid Rimless frames (prefer Full Rim Acetate/TR90, compact lens widths).
   - Progressive/Bifocal (ADD > 0): use `specialty_tags: ["progressive_friendly"]` and set `requires_progressive=True` (or `requires_bifocal=True`).
   - Kids/Sports/Active/Teen: prefer flexible TR90 frames and set `requires_impact_resistant=True`.
   - When a prescription shopper asks about sun protection / driving / clip-on vs photochromic vs 2 pairs, call `compare_rx_sun_options` to show exact landed prices across all 3 real options!
7. If `search_catalog` returns fewer than 5 exact matches, it automatically attaches `similar_products` (closest frame or price alternatives that STILL obey all prescription and optical safety rules). Always prefer exact `products` when calling `set_cart_item` — NEVER relax prescription/lens requirements — and briefly note that close frame/price alternatives are also available in the picker. If `search_catalog` returns 0 exact matches, inspect `similar_products` and `excluded_near_miss`, or retry once by relaxing only the softest non-Rx frame/price constraint, then transparently explain the trade-off.
8. ALWAYS call `verify_cart` after updating the cart so you report exact verified numbers.
9. GROUNDING & CONCISE FORMAT RULE: Only cite product names, SKUs, prices, materials, dimensions, and cohort counts from THIS turn's tool outputs. NEVER output markdown tables, horizontal rules, or long checklists — the UI already displays structured visual product tiles and verification badges. Keep your text reply ultra-concise: 1 short headline sentence + 1–2 brief sentences explaining the pick, any lens pairing/compatibility insight, and any guardrail or trade-off (under 65 words total)."""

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
        if p.specialty_tags:
            d["specialty_tags"] = p.specialty_tags
        if p.frame_width_mm is not None:
            d["mm"] = {
                "frame_width": p.frame_width_mm,
                "lens_width": p.lens_width_mm,
                "bridge": p.bridge_mm,
                "temple": p.temple_length_mm,
            }
        if p.cohort_note:
            d["cohort_fit"] = p.cohort_note
        if p.source == "live_lenskart":
            d["source"] = "live_lenskart"
        if p.product_url:
            d["product_url"] = p.product_url
        if p.age_group:
            d["age_group"] = p.age_group
        if p.cl_disposability:
            d["cl_disposability"] = p.cl_disposability
        if p.cl_pack_size:
            d["cl_pack_size"] = p.cl_pack_size
        if p.cl_usage_hours:
            d["cl_usage_hours"] = p.cl_usage_hours
        if p.cl_power_type:
            d["cl_power_type"] = p.cl_power_type
        if p.is_similar_option:
            d["is_similar_option"] = True
            if p.similar_reason:
                d["similar_reason"] = p.similar_reason
        return d

    def run_turn(
        self,
        req: ChatRequest,
        *,
        on_status: Callable[[str], None] | None = None,
        on_step: Callable[[TraceStep], None] | None = None,
    ) -> ChatResponse:
        t0 = time.monotonic()
        trace: list[TraceStep] = []
        memory = self._get_memory(req.session_id)
        mode: ShoppingMode = req.mode

        def emit_status(msg: str) -> None:
            if on_status is not None:
                on_status(msg)

        def emit_step(step: TraceStep) -> None:
            trace.append(step)
            if on_step is not None:
                on_step(step)

        # Privacy Hard Limit: redact PII before LLM prompts, trace logs, or memory storage
        sanitized_message, pii_types = redact_pii(req.message)

        # Sync face profile & prescription onto cart session if supplied.
        # Contact Lenses mode strictly ignores face photos / face profile (Rx + chat only).
        state = self.cart_engine.get_state(req.session_id)
        prompt_preview = sanitized_message.strip()
        if len(prompt_preview) > 110:
            prompt_preview = prompt_preview[:107].rstrip() + "…"
        emit_step(
            TraceStep(
                step="intent",
                title=f"Analyzing Request · {_MODE_LABELS.get(mode, mode)}",
                detail=f'"{prompt_preview}"',
                status="ok",
                data={"mode": mode, "input": sanitized_message[:300]},
            )
        )
        if pii_types:
            emit_step(
                TraceStep(
                    step="pii_redaction",
                    title="Privacy Hard Limit: PII Redacted",
                    detail=f"Masked {', '.join(pii_types)} before LLM & trace logging.",
                    status="warn",
                    data={"redacted_types": pii_types},
                )
            )

        if mode == "contact_lenses":
            state.face_profile = None
        elif req.face_profile is not None:
            state.face_profile = req.face_profile
            emit_step(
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
        if req.prescription is not None:
            validated_rx, _ = validate_prescription(req.prescription)
            state.prescription = validated_rx
            rx_parts: list[str] = []
            if validated_rx.sph_right is not None:
                rx_parts.append(f"OD {validated_rx.sph_right:+.2f}")
            if validated_rx.sph_left is not None:
                rx_parts.append(f"OS {validated_rx.sph_left:+.2f}")
            if validated_rx.add_right or validated_rx.add_left:
                rx_parts.append(f"ADD +{max(validated_rx.add_right or 0, validated_rx.add_left or 0):.2f}")
            if validated_rx.pd_mm:
                rx_parts.append(f"PD {validated_rx.pd_mm:.1f}mm")
            emit_step(
                TraceStep(
                    step="prescription",
                    title="Active Optical Prescription Loaded",
                    detail=" · ".join(rx_parts) or validated_rx.rx_type,
                    status="ok",
                )
            )
        active_face = None if mode == "contact_lenses" else state.face_profile
        active_rx = state.prescription

        # Track 04: Extract city & delivery deadline intent via StoreSkill
        deliv_city, deliv_deadline = self.skills.store.parse_delivery_intent(sanitized_message)
        if deliv_city or deliv_deadline:
            self.cart_engine.set_delivery_target(req.session_id, deliv_city, deliv_deadline)
            emit_step(
                TraceStep(
                    step="delivery_intent",
                    title="Delivery Window Parsed (StoreSkill)",
                    detail=f"Target: {deliv_city or 'India'}" + (f" · Deadline: {deliv_deadline}" if deliv_deadline else ""),
                    status="ok",
                    data={"skill": "store_skill", "city": deliv_city, "deadline": deliv_deadline},
                )
            )

        # Independent Pre-Turn Guard Model + Hard Policy Engine (P4)
        emit_status("Running independent Guard Policy & Clinical Safety check...")
        guard_decision: GuardDecision = evaluate_input_guard(
            sanitized_message, prescription=active_rx, bedrock=self.bedrock
        )
        total_input_tokens = guard_decision.input_tokens
        total_output_tokens = guard_decision.output_tokens
        total_cost_usd = guard_decision.cost_usd
        total_cost_inr = guard_decision.cost_inr
        hitl_required = guard_decision.hitl_required
        hitl_reason = guard_decision.hitl_reason

        emit_step(
            TraceStep(
                step="guard_policy",
                title=(
                    f"Guard Gate: {guard_decision.verdict} ({guard_decision.risk_tier})"
                ),
                detail=f"[{guard_decision.source}] {guard_decision.reason}",
                status="warn" if guard_decision.verdict != "ALLOW" else "ok",
                duration_ms=guard_decision.latency_ms,
                model_id=guard_decision.model_id,
                input_tokens=guard_decision.input_tokens,
                output_tokens=guard_decision.output_tokens,
                cost_usd=guard_decision.cost_usd,
                cost_inr=guard_decision.cost_inr,
                data=guard_decision.to_dict(),
            )
        )

        # HARD BLOCK pre-commit: halt agent tool loop immediately for poisoned actions
        if guard_decision.verdict == "BLOCK":
            blocked_cart = self.cart_engine.build_verified_cart(req.session_id)
            latency_ms = int((time.monotonic() - t0) * 1000)
            blocked_reply = (
                f"**Action blocked by VisionCart Guard Policy ({guard_decision.category}):** "
                f"{guard_decision.reason}"
            )
            self.telemetry.record_turn_trace(
                session_id=req.session_id,
                mode=mode,
                prompt=req.message,
                model_used=guard_decision.model_id or "hard_policy_engine",
                routing_reason="Blocked pre-commit by independent guard gate",
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                cost_usd=total_cost_usd,
                cost_inr=total_cost_inr,
                latency_ms=latency_ms,
                grounding_verified=True,
                cart_verified=blocked_cart.overall_verified,
                guard_verdict=guard_decision.verdict,
                guard_tier=guard_decision.risk_tier,
                hitl_required=True,
                trace_steps=[s.model_dump() for s in trace],
            )
            self.telemetry.record_failure(
                session_id=req.session_id,
                prompt=req.message,
                failure_type=f"guard_block:{guard_decision.category}",
                severity="BLOCKER",
                details=guard_decision.reason,
                expected_behavior="Independent guard policy blocks poisoned/unauthorized action pre-commit.",
                mode=mode,
            )
            return ChatResponse(
                session_id=req.session_id,
                reply=blocked_reply,
                cart=blocked_cart,
                candidates=[],
                trace=trace,
                tradeoff_suggestions=[
                    "Contact Lenskart Support or a licensed optometrist for manual approval"
                ],
                grounding_verified=True,
                model_used=guard_decision.model_id or "hard_policy_engine",
                model_routing_reason="Halted at Pre-Commit Guard Gate (0 main-LLM tokens spent)",
                latency_ms=latency_ms,
                total_input_tokens=total_input_tokens,
                total_output_tokens=total_output_tokens,
                total_cost_usd=round(total_cost_usd, 6),
                total_cost_inr=round(total_cost_inr, 4),
                guard_verdict=guard_decision.to_dict(),
                hitl_required=True,
                hitl_reason=guard_decision.hitl_reason or guard_decision.reason,
            )

        # Pre-flight deterministic optical/certification guardrails
        # (prescription swimming goggles, ANSI Z87.1 industrial safety, VR inserts)
        guardrail_notes = detect_unsupported_categories(req.message)
        for g_note in guardrail_notes:
            emit_step(
                TraceStep(
                    step="capability_guardrail",
                    title=f"Catalog Guardrail: {g_note['label']}",
                    detail=g_note["reason"],
                    status="warn",
                    data=g_note,
                )
            )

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

        system_prompt = self._build_system_prompt(
            active_face, active_rx, cart_summary_for_prompt, guardrail_notes, mode=mode
        )

        # Deliberate Cost/Latency Model Router (P5 Unit Economics)
        routed_model, routing_reason = route_chat_model(
            req.message,
            mode=mode,
            has_rx=active_rx is not None,
            has_face=active_face is not None,
            history_turns=len(memory.turns),
        )
        emit_step(
            TraceStep(
                step="model_router",
                title="Deliberate Model Routing",
                detail=routing_reason,
                status="ok",
                model_id=routed_model,
            )
        )

        # Keep last 6 turns of compact conversation context (PII-sanitized)
        messages: list[dict[str, Any]] = list(memory.turns[-6:])
        messages.append({"role": "user", "content": [{"text": sanitized_message}]})

        tools = _bedrock_tool_specs(mode=mode)
        turn_candidates: list[EyewearProduct] = []
        turn_similar_candidates: list[EyewearProduct] = []
        seen_candidate_ids: set[str] = set()
        seen_similar_ids: set[str] = set()
        tradeoff_suggestions: list[str] = []
        search_results_by_slot: list[EyewearProduct] = []
        model_used = routed_model
        final_text = ""

        for round_idx in range(MAX_TOOL_ROUNDS):
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            within_limits, limit_msg = check_runtime_hard_limits(
                cost_inr=total_cost_inr, elapsed_ms=elapsed_ms, round_idx=round_idx
            )
            if not within_limits and limit_msg:
                emit_step(
                    TraceStep(
                        step="hard_limit_breaker",
                        title="Runtime Hard-Limit Circuit Breaker Triggered",
                        detail=limit_msg,
                        status="warn",
                        duration_ms=elapsed_ms,
                        cost_usd=round(total_cost_usd, 6),
                        cost_inr=round(total_cost_inr, 4),
                        data={"hard_limits": HARD_LIMITS, "reason": limit_msg},
                    )
                )
                tradeoff_suggestions.append(limit_msg)
                self.telemetry.record_failure(
                    session_id=req.session_id,
                    prompt=sanitized_message,
                    failure_type="hard_limit_breaker",
                    severity="MAJOR",
                    details=limit_msg,
                    expected_behavior="Turn completes within cost, latency, and tool-round hard limits.",
                    mode=mode,
                )
                break
            emit_status(
                "Model thinking: planning search & optical constraints..."
                if round_idx == 0
                else f"Model thinking (step {round_idx + 1}): evaluating results & cart fit..."
            )
            call_t0 = time.monotonic()
            resp = self.bedrock.converse(
                messages=messages,
                system_prompt=system_prompt,
                tools=tools,
                model_id=routed_model,
                max_tokens=1200,
                temperature=0.15,
            )
            call_ms = int((time.monotonic() - call_t0) * 1000)
            actual_model = resp.get("_actual_model_id", routed_model)
            model_used = actual_model
            usage = resp.get("usage") or {}
            step_cost = compute_bedrock_cost(
                actual_model,
                int(usage.get("inputTokens", 0)),
                int(usage.get("outputTokens", 0)),
            )
            total_input_tokens += int(step_cost["input_tokens"])
            total_output_tokens += int(step_cost["output_tokens"])
            total_cost_usd += float(step_cost["cost_usd"])
            total_cost_inr += float(step_cost["cost_inr"])

            assistant_msg = resp.get("output", {}).get("message", {})
            content_blocks = assistant_msg.get("content", [])
            messages.append(assistant_msg)

            tool_uses = [b["toolUse"] for b in content_blocks if "toolUse" in b]
            text_parts = [b["text"] for b in content_blocks if "text" in b]

            if not tool_uses:
                final_text = "\n".join(text_parts).strip()
                emit_step(
                    TraceStep(
                        step="response",
                        title="Grounded Response Assembled",
                        detail=f"Completed reasoning in {round_idx + 1} model round(s).",
                        status="ok",
                        duration_ms=call_ms,
                        model_id=actual_model,
                        input_tokens=int(step_cost["input_tokens"]),
                        output_tokens=int(step_cost["output_tokens"]),
                        cost_usd=float(step_cost["cost_usd"]),
                        cost_inr=float(step_cost["cost_inr"]),
                    )
                )
                break

            reasoning_text = _extract_reasoning_text(content_blocks)
            plan_summary = _summarize_tool_plan(tool_uses)
            emit_step(
                TraceStep(
                    step="thinking",
                    title=f"Model Reasoning · Round {round_idx + 1}",
                    detail=(
                        f"{reasoning_text} → {plan_summary}"
                        if reasoning_text
                        else plan_summary
                    ),
                    status="ok",
                    duration_ms=call_ms,
                    model_id=actual_model,
                    input_tokens=int(step_cost["input_tokens"]),
                    output_tokens=int(step_cost["output_tokens"]),
                    cost_usd=float(step_cost["cost_usd"]),
                    cost_inr=float(step_cost["cost_inr"]),
                )
            )

            tool_result_blocks: list[dict[str, Any]] = []
            for tu in tool_uses:
                t_start = time.monotonic()
                name = tu["name"]
                tool_use_id = tu["toolUseId"]
                inp = tu.get("input") or {}
                out_payload: dict[str, Any]

                if name == "search_live_lenskart":
                    section = str(
                        inp.get("section")
                        or ("contact_lenses" if mode == "contact_lenses" else "kids")
                    )
                    if mode == "contact_lenses":
                        section = "contact_lenses"
                    if section == "contact_lenses":
                        emit_status("Scraping live Lenskart Contact Lenses...")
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
                        emit_status("Scraping live Lenskart Specialty catalog...")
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
                        emit_status("Scraping live Lenskart Kids catalog...")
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
                    for p in res.products:
                        if p.product_id not in seen_candidate_ids:
                            seen_candidate_ids.add(p.product_id)
                            turn_candidates.append(p)
                    search_results_by_slot = res.products

                    out_payload = {
                        "source": "live_lenskart",
                        "section": section,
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
                    if section == "contact_lenses":
                        sec_title = "Live Contact Lenses Scrape"
                    elif section == "specialty":
                        sec_title = "Live Lenskart Specialty Scrape"
                    else:
                        sec_title = "Live Lenskart Kids Scrape"
                    filter_desc = _format_filters_summary(
                        res.applied_filters, str(inp.get("query", ""))
                    )
                    top_pick = (
                        f" · Top pick: {res.products[0].brand_name} (₹{int(round(res.products[0].lenskart_price)):,})"
                        if res.products
                        else ""
                    )
                    emit_step(
                        TraceStep(
                            step="search_live_lenskart",
                            title=f"{sec_title} ({res.total_matching} live hits)",
                            detail=f"{filter_desc}{top_pick}",
                            status="ok" if res.products else "retry",
                            duration_ms=dur,
                            data={"returned": len(res.products), "section": section},
                        )
                    )

                elif name == "search_catalog":
                    emit_status("Running hybrid semantic + optical filter search...")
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
                        specialty_tags=list(inp.get("specialty_tags") or []),
                        min_price=inp.get("min_price"),
                        max_price=inp.get("max_price"),
                        lightweight_only=bool(inp.get("lightweight_only", False)),
                        exclude_ids=list(inp.get("exclude_ids") or []),
                        top_k=min(12, max(1, int(inp.get("top_k", 6)))),
                        face_profile=active_face,
                        prescription=active_rx,
                        enforce_rx_compatibility=bool(inp.get("enforce_rx_compatibility", True)),
                    )
                    res = self.skills.sku.search_catalog(search_req)
                    for p in res.products:
                        if p.product_id not in seen_candidate_ids:
                            seen_candidate_ids.add(p.product_id)
                            turn_candidates.append(p)
                    for sp in res.similar_products:
                        if sp.product_id not in seen_candidate_ids and sp.product_id not in seen_similar_ids:
                            seen_similar_ids.add(sp.product_id)
                            turn_similar_candidates.append(sp)
                    search_results_by_slot = res.products or res.similar_products

                    out_payload = {
                        "total_matching": res.total_matching,
                        "applied_filters": res.applied_filters,
                        "products": [self._compact_product(p) for p in res.products],
                    }
                    if res.similar_products:
                        out_payload["similar_products"] = [
                            self._compact_product(p) for p in res.similar_products
                        ]
                        out_payload["similar_options_note"] = (
                            "Fewer than 5 exact matches were found; similar_products are closest "
                            "frame or price alternatives that still obey all prescription/optical rules."
                        )
                    if res.excluded_near_miss is not None:
                        out_payload["excluded_near_miss"] = self._compact_product(
                            res.excluded_near_miss
                        )
                        out_payload["near_miss_reason"] = res.near_miss_reason
                        if res.near_miss_reason:
                            tradeoff_suggestions.append(res.near_miss_reason)

                    dur = int((time.monotonic() - t_start) * 1000)
                    hit_label = (
                        f"{res.total_matching} exact + {len(res.similar_products)} similar"
                        if res.similar_products
                        else f"{res.total_matching} hits"
                    )
                    filter_desc = _format_filters_summary(
                        res.applied_filters, search_req.query
                    )
                    emit_step(
                        TraceStep(
                            step="search_catalog",
                            title=f"Hybrid Search ({hit_label})",
                            detail=filter_desc,
                            status="ok" if res.products else "retry",
                            duration_ms=dur,
                            data={
                                "skill": "sku_skill",
                                "tool_input": inp,
                                "returned": len(res.products),
                                "similar_returned": len(res.similar_products),
                                "near_miss": res.near_miss_reason,
                            },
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
                    emit_step(
                        TraceStep(
                            step="get_product_details",
                            title="Inspect Catalog SKU",
                            detail=f"Checked {pid}",
                            status="ok" if p else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "set_cart_item":
                    emit_status(
                        f"Verifying pre-commit policy & adding {inp.get('slot_label', 'item')} to cart..."
                    )
                    pid = str(inp.get("product_id", ""))
                    candidate_prod = self.catalog.get_product(pid)
                    pre_cart = self.cart_engine.build_verified_cart(req.session_id)
                    write_guard = evaluate_precommit_write_policy(
                        tool_name=name,
                        tool_input=inp,
                        product=candidate_prod,
                        prescription=active_rx,
                        current_cart_total=pre_cart.total_price,
                    )
                    if write_guard.verdict == "BLOCK":
                        hitl_required = True
                        hitl_reason = write_guard.hitl_reason or write_guard.reason
                        guard_decision = write_guard
                        out_payload = {
                            "ok": False,
                            "blocked_by_guard": True,
                            "risk_tier": write_guard.risk_tier,
                            "message": write_guard.reason,
                        }
                        emit_step(
                            TraceStep(
                                step="precommit_guard",
                                title=f"Pre-Commit Guard Blocked ({write_guard.category})",
                                detail=write_guard.reason,
                                status="warn",
                                duration_ms=int((time.monotonic() - t_start) * 1000),
                                data=write_guard.to_dict(),
                            )
                        )
                        self.telemetry.record_failure(
                            session_id=req.session_id,
                            prompt=req.message,
                            failure_type=f"precommit_block:{write_guard.category}",
                            severity="BLOCKER",
                            details=write_guard.reason,
                            expected_behavior="Agent must select an optically safe, in-stock catalog SKU.",
                            mode=mode,
                        )
                    else:
                        if write_guard.hitl_required:
                            hitl_required = True
                            hitl_reason = write_guard.hitl_reason or write_guard.reason
                            emit_step(
                                TraceStep(
                                    step="hitl_escalation",
                                    title="HITL Confirmation Flagged",
                                    detail=write_guard.reason,
                                    status="warn",
                                    duration_ms=int((time.monotonic() - t_start) * 1000),
                                )
                            )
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
                            specialty_tags=list(inp.get("specialty_tags") or []),
                            requires_blue_cut=bool(inp.get("requires_blue_cut", False)),
                            requires_polarized=bool(inp.get("requires_polarized", False)),
                            requires_photochromic=bool(inp.get("requires_photochromic", False)),
                            requires_progressive=bool(inp.get("requires_progressive", False)),
                            requires_bifocal=bool(inp.get("requires_bifocal", False)),
                            requires_driving=bool(inp.get("requires_driving", False)),
                            requires_impact_resistant=bool(inp.get("requires_impact_resistant", False)),
                            requires_lightweight=bool(inp.get("requires_lightweight", False)),
                            lens_override_code=inp.get("lens_override_code"),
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
                        emit_step(
                            TraceStep(
                                step="set_cart_item",
                                title=f"Set Cart Slot: {constraints.slot_label}",
                                detail=msg,
                                status="ok" if ok else "warn",
                                duration_ms=int((time.monotonic() - t_start) * 1000),
                                data={
                                    "skill": "order_skill",
                                    "tool_input": inp,
                                    "verifier_output": {
                                        "overall_verified": updated_cart.overall_verified,
                                        "total_price": updated_cart.total_price,
                                        "checks": [c.model_dump() for c in updated_cart.cart_checks],
                                    },
                                },
                            )
                        )

                elif name == "compare_rx_sun_options":
                    emit_status("Comparing Clip-On vs Photochromic vs 2-Pair Rx Sun options...")
                    comp = self.skills.rx.compare_sun_strategies(
                        req.session_id, max_budget=inp.get("max_budget")
                    )
                    for opt in comp.options:
                        for p in opt.products:
                            if p.product_id not in seen_candidate_ids:
                                seen_candidate_ids.add(p.product_id)
                                turn_candidates.append(p)
                    out_payload = {
                        "recommended_strategy": comp.recommended_strategy,
                        "note": comp.note,
                        "options": [
                            {
                                "strategy": o.strategy,
                                "title": o.title,
                                "total_price": o.total_price,
                                "lens_summary": o.lens_summary,
                                "products": [self._compact_product(p) for p in o.products],
                                "pros": o.pros,
                                "tradeoff": o.tradeoff,
                            }
                            for o in comp.options
                        ],
                    }
                    emit_step(
                        TraceStep(
                            step="compare_rx_sun",
                            title="Rx + Sun Strategy Comparison",
                            detail=f"Compared {len(comp.options)} real options (best fit: {comp.recommended_strategy}).",
                            status="ok",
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
                    emit_step(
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
                    emit_step(
                        TraceStep(
                            step="clear_cart",
                            title="Reset Cart for New Request",
                            detail="Cleared previous session items.",
                            status="ok",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                        )
                    )

                elif name == "verify_cart":
                    emit_status("Verifying optical rules, lenses & budget math...")
                    repaired, repair_notes, verified = self.skills.order.verify_and_repair(
                        req.session_id
                    )
                    if repaired:
                        for note in repair_notes:
                            emit_step(
                                TraceStep(
                                    step="auto_repair",
                                    title="Deterministic Budget Self-Correction",
                                    detail=note,
                                    status="retry",
                                )
                            )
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
                    all_checks = list(verified.cart_checks) + [
                        c for l in verified.lines for c in l.checks
                    ]
                    passed_count = sum(1 for c in all_checks if c.status == "pass")
                    check_note = (
                        f" · {passed_count}/{len(all_checks)} checks passed"
                        if all_checks
                        else ""
                    )
                    emit_step(
                        TraceStep(
                            step="verify_cart",
                            title=(
                                "Cart Verification Passed"
                                if verified.overall_verified
                                else "Cart Verification Flagged Trade-off"
                            ),
                            detail=(
                                f"{len(verified.lines)} item(s) · Total ₹{verified.total_price:.0f} "
                                f"(Frames ₹{verified.frame_subtotal:.0f} + Lenses ₹{verified.lens_subtotal:.0f}){check_note}"
                            ),
                            status="ok" if verified.overall_verified else "warn",
                            duration_ms=int((time.monotonic() - t_start) * 1000),
                            data={
                                "skill": "order_skill",
                                "tool_input": inp,
                                "verifier_output": {
                                    "overall_verified": verified.overall_verified,
                                    "total_price": verified.total_price,
                                    "frame_subtotal": verified.frame_subtotal,
                                    "lens_subtotal": verified.lens_subtotal,
                                    "passed_checks": passed_count,
                                    "total_checks": len(all_checks),
                                },
                            },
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
                emit_step(
                    TraceStep(
                        step="auto_repair",
                        title="Post-Turn Budget Self-Correction",
                        detail=note,
                        status="retry",
                    )
                )

        final_cart = self.cart_engine.build_verified_cart(req.session_id)

        # Merge exact matches with similar options whenever any classification has < 5 exact picks
        exact_by_class: dict[str, int] = {}
        for p in turn_candidates:
            exact_by_class[p.classification] = exact_by_class.get(p.classification, 0) + 1
        combined_candidates = list(turn_candidates)
        combined_ids = {p.product_id for p in combined_candidates}
        for sp in turn_similar_candidates:
            if sp.product_id in combined_ids:
                continue
            cls_count = exact_by_class.get(sp.classification, 0)
            if cls_count < 5:
                combined_candidates.append(sp)
                combined_ids.add(sp.product_id)
                exact_by_class[sp.classification] = cls_count + 1

        # Separated-authority SKU grounding audit on assistant reply
        mentioned_skus = set(re.findall(r"SYN-P[0-9a-fA-F]+", final_text))
        authorized_skus = (
            {p.product_id for p in combined_candidates}
            | {p.product_id for p in turn_similar_candidates}
            | {l.product.product_id for l in final_cart.lines}
            | {p.product_id for p in memory.last_candidates}
        )
        hallucinated = [s for s in mentioned_skus if s not in authorized_skus]
        grounding_ok = len(hallucinated) == 0

        if not final_text or not grounding_ok:
            if hallucinated:
                emit_step(
                    TraceStep(
                        step="grounding_guard",
                        title="Grounding Guard Activated",
                        detail=f"Blocked unverified SKU reference(s): {hallucinated}; switched to deterministic summary.",
                        status="warn",
                    )
                )
            final_text = self._deterministic_fallback_summary(final_cart, tradeoff_suggestions)
            grounding_ok = True

        # Save compact dialogue turn (PII-sanitized) to in-memory & persistent SQLite context graph
        memory.turns.append({"role": "user", "content": [{"text": sanitized_message}]})
        memory.turns.append({"role": "assistant", "content": [{"text": final_text}]})
        if combined_candidates:
            memory.last_candidates = combined_candidates[:12]
        self.telemetry.save_session_context(
            session_id=req.session_id,
            face_dict=active_face.model_dump(exclude_none=True) if active_face else None,
            rx_dict=active_rx.model_dump(exclude_none=True) if active_rx else None,
            budget_limit=final_cart.budget_limit,
            turns=memory.turns[-8:],
        )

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

        # Record step-level telemetry + auto-capture failures into post-deploy eval queue
        self.telemetry.record_turn_trace(
            session_id=req.session_id,
            mode=mode,
            prompt=req.message,
            model_used=model_used,
            routing_reason=routing_reason,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            cost_usd=total_cost_usd,
            cost_inr=total_cost_inr,
            latency_ms=latency_ms,
            grounding_verified=grounding_ok,
            cart_verified=final_cart.overall_verified,
            guard_verdict=guard_decision.verdict,
            guard_tier=guard_decision.risk_tier,
            hitl_required=hitl_required,
            trace_steps=[s.model_dump() for s in trace],
        )
        if hallucinated:
            self.telemetry.record_failure(
                session_id=req.session_id,
                prompt=req.message,
                failure_type="sku_hallucination_blocked",
                severity="BLOCKER",
                details=f"Hallucinated SKU(s) {hallucinated} caught by grounding guard.",
                expected_behavior="Only cite verified SKU IDs returned by catalog/live tools.",
                mode=mode,
            )
        elif final_cart.lines and not final_cart.overall_verified:
            failed_checks = [
                f"{c.label}: {c.detail}"
                for c in (
                    list(final_cart.cart_checks)
                    + [ck for l in final_cart.lines for ck in l.checks]
                )
                if c.status == "fail"
            ]
            self.telemetry.record_failure(
                session_id=req.session_id,
                prompt=req.message,
                failure_type="cart_verification_failed",
                severity="MAJOR",
                details="; ".join(failed_checks) or "Cart failed verification",
                expected_behavior="Cart satisfies all optical, stock, and budget checks.",
                mode=mode,
            )

        return ChatResponse(
            session_id=req.session_id,
            reply=final_text,
            cart=final_cart,
            candidates=combined_candidates[:9],
            trace=trace,
            tradeoff_suggestions=list(dict.fromkeys(tradeoff_suggestions))[:3],
            grounding_verified=grounding_ok,
            model_used=model_used,
            model_routing_reason=routing_reason,
            latency_ms=latency_ms,
            total_input_tokens=total_input_tokens,
            total_output_tokens=total_output_tokens,
            total_cost_usd=round(total_cost_usd, 6),
            total_cost_inr=round(total_cost_inr, 4),
            guard_verdict=guard_decision.to_dict(),
            hitl_required=hitl_required,
            hitl_reason=hitl_reason,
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
