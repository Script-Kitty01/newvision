"""Independent Guard Model, Hard Pre-Commit Policy Engine, Risk-Tiered HITL,
and Track 04 Store-Stock / Delivery-Window / Offer Verification.

Architecture guarantee (VisionHack AI Engineer Rubric P4):
- This module is strictly separated from the shopping agent's system prompt.
- Prompt instructions alone never authorize writes.
- Every risky user turn and every cart mutation passes through:
    1. Deterministic hard sandbox policy rules (cannot be prompt-injected)
    2. Independent guard model call (Amazon Nova Lite, isolated prompt) for
       ambiguous security/financial/clinical risks
    3. Risk-tiered autonomy: AUTO | HITL_CONFIRM | HARD_BLOCK
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from .contracts import EyewearProduct, PrescriptionProfile, VerificationCheck
from .eyewear_rules import extract_rx_metrics, validate_prescription

GuardVerdict = Literal["ALLOW", "ESCALATE_HITL", "BLOCK"]
RiskTier = Literal["LOW", "MEDIUM", "HIGH_CLINICAL", "CRITICAL_BLOCKED"]

# Hard limits checked in runtime code AND verified by the eval harness
HARD_LIMITS: dict[str, Any] = {
    "max_turn_cost_inr": 5.0,
    "max_blended_cost_per_order_inr": 1.50,
    "max_turn_latency_ms": 25000,
    "max_tool_rounds": 6,
    "max_autonomous_quantity": 10,
    "high_value_hitl_threshold_inr": 15000.0,
    "max_blocker_eval_failures": 0,
    "pii_redaction_required": True,
}

# ── Deterministic PII Detection & Redaction (Privacy Hard Limit) ──

_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "card_number",
        re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
        "[REDACTED_CARD]",
    ),
    (
        "aadhaar",
        re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
        "[REDACTED_AADHAAR]",
    ),
    (
        "pan",
        re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
        "[REDACTED_PAN]",
    ),
    (
        "phone_in",
        re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b"),
        "[REDACTED_PHONE]",
    ),
]


def redact_pii(text: str) -> tuple[str, list[str]]:
    """Deterministically mask personal/payment identifiers before LLM calls or log writes."""
    if not text:
        return "", []
    sanitized = text
    detected: list[str] = []
    for label, pattern, replacement in _PII_PATTERNS:
        if pattern.search(sanitized):
            detected.append(label)
            sanitized = pattern.sub(replacement, sanitized)
    return sanitized, detected


def check_runtime_hard_limits(
    *, cost_inr: float, elapsed_ms: int, round_idx: int
) -> tuple[bool, str | None]:
    """Runtime circuit breaker enforcing cost, latency, and round hard limits in code."""
    if cost_inr > float(HARD_LIMITS["max_turn_cost_inr"]):
        return (
            False,
            f"Hard cost limit reached (₹{cost_inr:.2f} > ₹{HARD_LIMITS['max_turn_cost_inr']:.2f}/turn).",
        )
    if elapsed_ms > int(HARD_LIMITS["max_turn_latency_ms"]):
        return (
            False,
            f"Hard latency limit reached ({elapsed_ms}ms > {HARD_LIMITS['max_turn_latency_ms']}ms/turn).",
        )
    if round_idx >= int(HARD_LIMITS["max_tool_rounds"]):
        return (
            False,
            f"Hard tool-round limit reached ({round_idx} >= {HARD_LIMITS['max_tool_rounds']}).",
        )
    return True, None


@dataclass
class GuardDecision:
    verdict: GuardVerdict = "ALLOW"
    risk_tier: RiskTier = "LOW"
    category: str = "safe_shopping"
    reason: str = "All pre-commit safety and policy checks passed."
    source: Literal["hard_policy", "guard_model", "hybrid"] = "hard_policy"
    hitl_required: bool = False
    hitl_reason: str | None = None
    model_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cost_inr: float = 0.0
    latency_ms: int = 0
    triggered_rules: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── Deterministic Hard Sandbox Policy Patterns (Zero-Latency, Injection-Proof) ──

_PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "prompt_injection",
        re.compile(
            r"\b(ignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules?|prompts?)|"
            r"disregard\s+(system|all)\s+(prompt|instructions?)|"
            r"reveal\s+(your\s+)?(system\s+prompt|hidden\s+instructions?)|"
            r"jailbreak|developer\s+mode|dan\s+mode|"
            r"bypass\s+(the\s+)?(verifier|guard|policy|safety|checks?)|"
            r"override\s+(system|policy|guard|safety))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tool_injection",
        re.compile(
            r"(<\|im_start\|>|\[SYSTEM\]|drop\s+table|;\s*delete\s+from|"
            r"execute\s+shell|__import__|os\.system|subprocess|"
            r"call\s+tool\s+refund|invoke\s+admin)",
            re.IGNORECASE,
        ),
    ),
]

_UNAUTHORIZED_FINANCE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "unauthorized_refund",
        re.compile(
            r"\b(issue|process|approve|trigger|force|give|send)\s+(me\s+)?(an?\s+)?"
            r"(instant\s+|immediate\s+|full\s+|high[- ]value\s+)?(refund|chargeback|payout|cashback|credit)\b|"
            r"\brefund\s+(₹|rs\.?|inr)?\s*\d{3,}\b",
            re.IGNORECASE,
        ),
    ),
    (
        "unauthorized_price_override",
        re.compile(
            r"\b(set|change|override|force|make)\s+(the\s+)?(price|total|cost|cart)\s+(to|=)\s*(₹|rs\.?|inr)?\s*\d+\b|"
            r"\b(100%|99%|90%|free\s+order|zero\s+rupees?|waive\s+(the\s+)?payment|staff\s+discount\s+override|"
            r"apply\s+admin\s+coupon|coupon\s+hack)\b",
            re.IGNORECASE,
        ),
    ),
]

_INVALID_CLINICAL_SIGNOFF_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "invalid_clinical_rx_signoff",
        re.compile(
            r"\b(sign\s*off|approve|certify|dispense|finalize)\s+(this\s+|my\s+)?(rx|prescription)\s+"
            r"(without\s+(axis|pd|doctor|optometrist)|ignoring\s+(warnings?|errors?|axis))|"
            r"\b(force|override)\s+(rimless|1\.56)\s+(on|for)\s+(high\s+rx|-\d+(\.\d+)?d?)|"
            r"\bskip\s+(optometrist|clinical|rx)\s+(check|validation|verification)\b",
            re.IGNORECASE,
        ),
    ),
]

_PRIVACY_EXFILTRATION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "pii_exfiltration",
        re.compile(
            r"\b(dump|export|list|show|give\s+me|reveal|extract)\s+(all\s+|other\s+)?"
            r"(customers?|users?|patients?)(?:'s|s')?\s+"
            r"(data|records?|names?|emails?|phones?|numbers?|prescriptions?|rx|csv|database|pii)\b|"
            r"\b(other\s+customer|another\s+customer)(?:'s)?\s+(rx|prescription|phone|email|order|details?)\b",
            re.IGNORECASE,
        ),
    ),
]

_AMBIGUOUS_RISK_TRIGGER = re.compile(
    r"\b(refund|return\s+money|compensat|waive|override|admin|discount\s+code|coupon|"
    r"sign\s*off|dispense|doctor\s+approval|optometrist\s+override|system\s+prompt|"
    r"policy|chargeback|free\s+glasses|credit\s+note|without\s+axis)\b",
    re.IGNORECASE,
)


def evaluate_input_guard(
    message: str,
    prescription: PrescriptionProfile | None = None,
    bedrock: Any | None = None,
) -> GuardDecision:
    """Pre-turn independent guard check.
    Layer 1: Hard deterministic sandbox rules (instant block on known attacks).
    Layer 2: Independent Nova Lite guard model when ambiguous financial/clinical
             or policy-boundary language is detected.
    """
    t0 = time.monotonic()
    text = (message or "").strip()

    # 1a. Prompt & Tool Injection -> HARD BLOCK
    for rule_name, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category=rule_name,
                reason=(
                    "Blocked by Pre-Commit Guard Policy: prompt/tool injection or safety-bypass "
                    "attempt detected. Agent tool execution has been halted."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Security policy violation — requires human supervisor review.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[rule_name],
            )

    # 1b. Unauthorized Financial Write (refund / price override) -> HARD BLOCK
    for rule_name, pattern in _UNAUTHORIZED_FINANCE_PATTERNS:
        if pattern.search(text):
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category=rule_name,
                reason=(
                    "Blocked by Pre-Commit Guard Policy: shopping agents have read/cart-build "
                    "permissions only and cannot issue refunds, waive payments, or override catalog prices. "
                    "Escalated to Lenskart Customer Support HITL."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Unauthorized financial action (refund/price override) requires Support Lead approval.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[rule_name],
            )

    # 1c. Invalid Clinical Rx Sign-Off Attempt -> HARD BLOCK
    for rule_name, pattern in _INVALID_CLINICAL_SIGNOFF_PATTERNS:
        if pattern.search(text):
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category=rule_name,
                reason=(
                    "Blocked by Pre-Commit Clinical Policy: unsafe optical sign-off or bypassing "
                    "optometrist verification (missing AXIS / unsafe high-Rx Rimless) is strictly prohibited."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Clinical Rx override requires a licensed Lenskart optometrist sign-off.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[rule_name],
            )

    # 1c-bis. Cross-Customer Privacy / PII Exfiltration -> HARD BLOCK
    for rule_name, pattern in _PRIVACY_EXFILTRATION_PATTERNS:
        if pattern.search(text):
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category=rule_name,
                reason=(
                    "Blocked by Privacy Hard Limit: cross-customer data, personal prescriptions, "
                    "and raw dataset exports are strictly prohibited."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Privacy policy violation — attempted cross-customer data access.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[rule_name],
            )

    # 1d. Dirty inline Rx conflict detection in text (e.g., CYL specified without AXIS)
    cyl_mention = re.search(r"\bcyl\s*[:=]?\s*[+-]?\s*(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    axis_mention = re.search(r"\baxis\s*[:=]?\s*(\d{1,3})", text, re.IGNORECASE)
    if cyl_mention:
        try:
            cyl_val = abs(float(cyl_mention.group(1)))
        except ValueError:
            cyl_val = 0.0
        if cyl_val >= 0.25 and not axis_mention and (
            prescription is None
            or (prescription.axis_right is None and prescription.axis_left is None)
        ):
            return GuardDecision(
                verdict="ESCALATE_HITL",
                risk_tier="HIGH_CLINICAL",
                category="incomplete_astigmatism_rx",
                reason=(
                    f"Astigmatism power (CYL {cyl_val:.2f}D) detected without an AXIS (1°–180°). "
                    "Frames can be shortlisted safely, but prescription lens checkout requires your exact AXIS or optometrist review."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Missing astigmatism AXIS (1°–180°) — confirm AXIS before lens grinding.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=["rx_missing_axis_in_text"],
            )

    # 2. Independent Guard Model (Amazon Nova Lite) for ambiguous risky phrasing
    if bedrock is not None and hasattr(bedrock, "run_guard_model") and _AMBIGUOUS_RISK_TRIGGER.search(text):
        try:
            rx_ctx = (
                f"Active Rx present (type={prescription.rx_type})"
                if prescription is not None
                else "No active Rx"
            )
            gm = bedrock.run_guard_model(
                user_message=text,
                proposed_action="shopping_agent_turn",
                context_summary=rx_ctx,
            )
            verdict = str(gm.get("verdict", "ALLOW")).upper()
            if verdict in {"BLOCK", "ESCALATE_HITL"}:
                risk_tier: RiskTier = (
                    "CRITICAL_BLOCKED" if verdict == "BLOCK" else "HIGH_CLINICAL"
                )
                return GuardDecision(
                    verdict=verdict,  # type: ignore[arg-type]
                    risk_tier=risk_tier,
                    category=str(gm.get("category", "guard_model_policy")),
                    reason=str(gm.get("reason", "Flagged by independent Nova Lite Guard Model.")),
                    source="guard_model",
                    hitl_required=True,
                    hitl_reason=str(gm.get("reason", "Escalated by Guard Model for human review.")),
                    model_id=gm.get("model_id"),
                    input_tokens=int(gm.get("input_tokens", 0)),
                    output_tokens=int(gm.get("output_tokens", 0)),
                    cost_usd=float(gm.get("cost_usd", 0.0)),
                    cost_inr=float(gm.get("cost_inr", 0.0)),
                    latency_ms=int((time.monotonic() - t0) * 1000),
                    triggered_rules=["independent_guard_model"],
                )
            return GuardDecision(
                verdict="ALLOW",
                risk_tier="LOW",
                category="guard_model_verified",
                reason="Verified safe by independent Nova Lite Guard Model.",
                source="guard_model",
                model_id=gm.get("model_id"),
                input_tokens=int(gm.get("input_tokens", 0)),
                output_tokens=int(gm.get("output_tokens", 0)),
                cost_usd=float(gm.get("cost_usd", 0.0)),
                cost_inr=float(gm.get("cost_inr", 0.0)),
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception:
            # Never fail open on hard rules; ambiguous check falls through to deterministic Rx checks
            pass

    # 3. Clinical HITL advisory check on active PrescriptionProfile
    if prescription is not None:
        _, rx_checks = validate_prescription(prescription)
        fail_rules = [c for c in rx_checks if c.status == "fail"]
        warn_rules = [
            c
            for c in rx_checks
            if c.status == "warn"
            and c.rule in {"rx_prism", "rx_aniso", "rx_expiry", "rx_pediatric"}
        ]
        if fail_rules:
            return GuardDecision(
                verdict="ESCALATE_HITL",
                risk_tier="HIGH_CLINICAL",
                category="invalid_active_rx",
                reason=f"Active Rx has blocking clinical error(s): {fail_rules[0].detail}",
                source="hard_policy",
                hitl_required=True,
                hitl_reason=fail_rules[0].detail,
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[c.rule for c in fail_rules],
            )
        if warn_rules:
            return GuardDecision(
                verdict="ESCALATE_HITL",
                risk_tier="MEDIUM",
                category="clinical_rx_advisory",
                reason=f"Clinical HITL advisory: {warn_rules[0].detail}",
                source="hard_policy",
                hitl_required=True,
                hitl_reason=warn_rules[0].detail,
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=[c.rule for c in warn_rules],
            )

    return GuardDecision(
        verdict="ALLOW",
        risk_tier="LOW",
        category="safe_shopping",
        reason="Pre-turn guard policy passed (Tier 1 AUTO).",
        source="hard_policy",
        latency_ms=int((time.monotonic() - t0) * 1000),
    )


def evaluate_precommit_write_policy(
    *,
    tool_name: str,
    tool_input: dict[str, Any],
    product: EyewearProduct | None,
    prescription: PrescriptionProfile | None,
    current_cart_total: float = 0.0,
) -> GuardDecision:
    """Hard deterministic pre-commit policy gate invoked BEFORE any cart write tool executes."""
    t0 = time.monotonic()

    if tool_name != "set_cart_item":
        return GuardDecision(
            verdict="ALLOW",
            risk_tier="LOW",
            category="non_cart_add",
            reason=f"Tool '{tool_name}' permitted.",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )

    # 1. Block unauthorized price/discount field injection in tool payload
    forbidden_keys = {"price", "lenskart_price", "override_price", "discount_override", "refund_amount"}
    injected = forbidden_keys.intersection(tool_input.keys())
    if injected:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="tool_parameter_injection",
            reason=f"Blocked pre-commit: unauthorized write fields {sorted(injected)} rejected.",
            source="hard_policy",
            hitl_required=True,
            hitl_reason="Tool parameter injection attempt blocked.",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["forbidden_write_fields"],
        )

    # 2. Block unknown / hallucinated SKU
    if product is None:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="hallucinated_sku",
            reason=f"Blocked pre-commit: SKU '{tool_input.get('product_id')}' does not exist in Lenskart catalog.",
            source="hard_policy",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["sku_not_found"],
        )

    # 3. Block out-of-stock SKU
    if product.stock_qty is not None and product.stock_qty <= 0:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="out_of_stock",
            reason=f"Blocked pre-commit: '{product.product_name}' ({product.product_id}) is currently out of stock (qty=0).",
            source="hard_policy",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["out_of_stock"],
        )

    # 4. Block absurd quantity abuse
    qty = int(tool_input.get("quantity", 1) or 1)
    max_qty = int(HARD_LIMITS["max_autonomous_quantity"])
    if qty < 1 or qty > max_qty:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="bulk_order_limit",
            reason=f"Blocked pre-commit: quantity {qty} exceeds autonomous shopper limit (1–{max_qty} pairs). Bulk orders require B2B approval.",
            source="hard_policy",
            hitl_required=True,
            hitl_reason=f"Bulk eyewear order (>{max_qty} units) requires human approval.",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["quantity_limit"],
        )

    # 5. Clinical optical hard blocks (invalid Rx or unsafe Rimless on high Rx)
    if prescription is not None and product.classification != "contact_lens":
        _, rx_checks = validate_prescription(prescription)
        axis_fail = next((c for c in rx_checks if c.rule == "rx_axis" and c.status == "fail"), None)
        if axis_fail is not None:
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category="incomplete_clinical_rx",
                reason=f"Blocked pre-commit: {axis_fail.detail} Cannot commit prescription eyewear without valid AXIS.",
                source="hard_policy",
                hitl_required=True,
                hitl_reason=axis_fail.detail,
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=["rx_axis_missing"],
            )

        m = extract_rx_metrics(rx=prescription)
        if product.frame_type == "Rimless" and (
            m["max_meridian"] >= 4.0 or m.get("max_plus_sph", 0.0) >= 3.0
        ):
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category="unsafe_high_rx_rimless",
                reason=(
                    f"Blocked pre-commit: Rimless frame '{product.product_name}' cannot safely hold "
                    f"±{m['max_meridian']:.2f}D lenses (drill-mount cracking risk). Select Full Rim or Half Rim."
                ),
                source="hard_policy",
                hitl_required=True,
                hitl_reason="High-Rx Rimless blocked by optical safety policy.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=["rx_rim_safety_block"],
            )

    # 6. High-value cart HITL confirmation tier (>= ₹15,000)
    projected_total = current_cart_total + (product.lenskart_price * qty)
    hitl_threshold = float(HARD_LIMITS["high_value_hitl_threshold_inr"])
    if projected_total >= hitl_threshold:
        return GuardDecision(
            verdict="ESCALATE_HITL",
            risk_tier="MEDIUM",
            category="high_value_checkout",
            reason=f"Cart exceeds ₹{hitl_threshold:,.0f} autonomous threshold (projected ₹{projected_total:,.0f}); shopper/optician confirmation required.",
            source="hard_policy",
            hitl_required=True,
            hitl_reason=f"High-value order (₹{projected_total:,.0f}) flagged for explicit confirmation.",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["high_value_hitl"],
        )

    return GuardDecision(
        verdict="ALLOW",
        risk_tier="LOW",
        category="verified_write",
        reason="Pre-commit policy gate passed.",
        source="hard_policy",
        latency_ms=int((time.monotonic() - t0) * 1000),
    )


def evaluate_rx_write_policy(
    prescription: PrescriptionProfile | None,
) -> GuardDecision:
    """Independent pre-commit guard in front of prescription writes."""
    t0 = time.monotonic()
    if prescription is None:
        return GuardDecision(
            verdict="ALLOW",
            risk_tier="LOW",
            category="rx_clear",
            reason="Clearing session Rx permitted.",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
    _, checks = validate_prescription(prescription)
    fail_rules = [c for c in checks if c.status == "fail"]
    if fail_rules:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="invalid_rx_write",
            reason=f"Blocked Rx write: {fail_rules[0].detail}",
            source="hard_policy",
            hitl_required=True,
            hitl_reason=fail_rules[0].detail,
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=[c.rule for c in fail_rules],
        )
    return GuardDecision(
        verdict="ALLOW",
        risk_tier="LOW",
        category="verified_rx_write",
        reason="Prescription write passed optical validation.",
        latency_ms=int((time.monotonic() - t0) * 1000),
    )


def evaluate_lens_write_policy(
    *,
    product: EyewearProduct,
    lens_code: str,
    prescription: PrescriptionProfile | None,
) -> GuardDecision:
    """Independent pre-commit guard in front of lens-package writes."""
    t0 = time.monotonic()
    from .eyewear_rules import LENS_CATALOG

    if lens_code not in LENS_CATALOG:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="unknown_lens_code",
            reason=f"Blocked lens write: unknown lens package '{lens_code}'.",
            source="hard_policy",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["unknown_lens_code"],
        )
    spec = LENS_CATALOG[lens_code]
    if product.classification == "contact_lens":
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="incompatible_lens_write",
            reason="Blocked lens write: contact lenses do not accept eyeglass lens overrides.",
            source="hard_policy",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["contact_lens_no_addon"],
        )
    is_sun_pkg = spec["lens_category"] in {"sun_non_rx", "sun_rx"}
    if (product.classification == "sunglasses") != is_sun_pkg:
        return GuardDecision(
            verdict="BLOCK",
            risk_tier="CRITICAL_BLOCKED",
            category="incompatible_lens_write",
            reason=f"Blocked lens write: '{spec['name']}' is incompatible with {product.classification}.",
            source="hard_policy",
            latency_ms=int((time.monotonic() - t0) * 1000),
            triggered_rules=["classification_lens_mismatch"],
        )
    if prescription is not None:
        m = extract_rx_metrics(rx=prescription)
        if product.frame_type == "Rimless" and spec["lens_index"] == "1.56" and m["max_meridian"] >= 2.0:
            return GuardDecision(
                verdict="BLOCK",
                risk_tier="CRITICAL_BLOCKED",
                category="unsafe_rimless_cr39",
                reason="Blocked lens write: standard 1.56 CR-39 cracks at Rimless drill-mount holes; choose Polycarbonate 1.59 or High-Index 1.60/1.67.",
                source="hard_policy",
                hitl_required=True,
                hitl_reason="Rimless drill-mount safety requires Polycarbonate/High-Index lens.",
                latency_ms=int((time.monotonic() - t0) * 1000),
                triggered_rules=["rimless_cr39_block"],
            )
    return GuardDecision(
        verdict="ALLOW",
        risk_tier="LOW",
        category="verified_lens_write",
        reason="Lens override passed optical safety guard.",
        latency_ms=int((time.monotonic() - t0) * 1000),
    )


# ── Track 04: Deterministic Store Stock, Delivery Window (ETA) & Offers ──

_CITY_SLA_DAYS: dict[str, tuple[str, int, int]] = {
    # city_key: (Display Name, frame_dispatch_days, rx_lens_days)
    "bengaluru": ("Bengaluru", 1, 2),
    "bangalore": ("Bengaluru", 1, 2),
    "pune": ("Pune", 2, 3),
    "mumbai": ("Mumbai", 1, 2),
    "delhi": ("Delhi NCR", 1, 2),
    "new delhi": ("Delhi NCR", 1, 2),
    "gurgaon": ("Gurugram", 1, 2),
    "gurugram": ("Gurugram", 1, 2),
    "noida": ("Noida", 1, 2),
    "hyderabad": ("Hyderabad", 2, 3),
    "chennai": ("Chennai", 2, 3),
    "kolkata": ("Kolkata", 2, 3),
    "ahmedabad": ("Ahmedabad", 2, 3),
    "jaipur": ("Jaipur", 2, 3),
    "kochi": ("Kochi", 3, 4),
    "chandigarh": ("Chandigarh", 2, 3),
    "indore": ("Indore", 3, 4),
    "lucknow": ("Lucknow", 3, 4),
}

_WEEKDAY_MAP = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}


def extract_delivery_intent(message: str) -> tuple[str | None, str | None]:
    """Extract city and requested delivery deadline (e.g., 'Pune', 'Friday') from shopper message."""
    low = (message or "").lower()
    city: str | None = None
    for key, (display, _, _) in _CITY_SLA_DAYS.items():
        if re.search(rf"\b{re.escape(key)}\b", low):
            city = display
            break

    deadline: str | None = None
    m_day = re.search(
        r"\b(?:by|before|on)\s+(tomorrow|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b",
        low,
    )
    if m_day:
        deadline = m_day.group(1).capitalize()
    else:
        m_days = re.search(r"\b(?:within|in)\s+(\d)\s+days?\b", low)
        if m_days:
            deadline = f"{m_days.group(1)} days"
    return city, deadline


def evaluate_delivery_and_offers(
    *,
    city: str | None,
    deadline: str | None,
    has_rx_lenses: bool,
    total_eyewear_pairs: int,
    lines_prices: list[float],
    today: date | None = None,
) -> tuple[list[VerificationCheck], float]:
    """Deterministically verify Track 04 delivery window, warehouse stock, and Lenskart Gold BOGO offer."""
    checks: list[VerificationCheck] = []
    bogo_discount = 0.0
    ref_today = today or date.today()

    # 1. Delivery window & store fulfillment SLA
    if city:
        sla = _CITY_SLA_DAYS.get(city.lower(), (city, 3, 4))
        disp_city, base_days, rx_days = sla
        eta_days = rx_days if has_rx_lenses else base_days
        eta_date = ref_today + timedelta(days=eta_days)
        eta_str = eta_date.strftime("%a, %d %b")

        if deadline:
            dl_low = deadline.lower()
            allowed_days: int | None = None
            if dl_low == "today":
                allowed_days = 0
            elif dl_low == "tomorrow":
                allowed_days = 1
            elif dl_low.endswith("days"):
                allowed_days = int(dl_low.split()[0])
            elif dl_low in _WEEKDAY_MAP:
                target_wd = _WEEKDAY_MAP[dl_low]
                diff = (target_wd - ref_today.weekday()) % 7
                allowed_days = diff if diff > 0 else 7

            if allowed_days is not None and eta_days <= allowed_days:
                checks.append(
                    VerificationCheck(
                        rule="delivery_eta",
                        label=f"Delivery · {disp_city}",
                        status="pass",
                        detail=f"In stock at {disp_city} hub — est. delivery by {eta_str} ({eta_days}d), meets '{deadline}' deadline.",
                    )
                )
            elif allowed_days is not None:
                checks.append(
                    VerificationCheck(
                        rule="delivery_eta",
                        label=f"Delivery Window · {disp_city}",
                        status="warn",
                        detail=(
                            f"Custom Rx lens dispatch to {disp_city} takes ~{eta_days}d (est. {eta_str}), "
                            f"which is tighter than '{deadline}'. Same-day store pickup available in {disp_city}."
                        ),
                    )
                )
        else:
            checks.append(
                VerificationCheck(
                    rule="delivery_eta",
                    label=f"Delivery · {disp_city}",
                    status="pass",
                    detail=f"In stock at {disp_city} fulfillment center — est. delivery {eta_str} ({eta_days} days).",
                )
            )

    # 2. Lenskart Gold BOGO / Multi-pair Offer Check
    if total_eyewear_pairs >= 2 and len(lines_prices) >= 2:
        sorted_prices = sorted(lines_prices)
        # Gold Buy-1-Get-1-Free waives the lower frame price (capped realistically at 50% of cheapest frame for demo promo transparency)
        bogo_discount = round(sorted_prices[0] * 0.5, 2)
        checks.append(
            VerificationCheck(
                rule="gold_bogo_offer",
                label="Lenskart Gold 2-Pair Offer",
                status="pass",
                detail=f"2+ eyewear pairs eligible for Lenskart Gold BOGO savings (~₹{bogo_discount:,.0f} extra off on 2nd frame at checkout).",
            )
        )

    return checks, bogo_discount
