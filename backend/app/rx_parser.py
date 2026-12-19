"""Eye Doctor Prescription Image OCR Parser using Amazon Bedrock Claude Vision
plus deterministic optical validation and Selfie-PD merging."""

from __future__ import annotations

import logging
from typing import Any

from .contracts import PrescriptionProfile, RxParseRequest, RxParseResponse
from .eyewear_rules import validate_prescription
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)

RX_VISION_SYSTEM_PROMPT = """You are an expert optometry prescription transcription assistant.
Carefully read the uploaded eye doctor / optometrist prescription image (printed or handwritten).
Return ONLY a valid JSON object matching this exact schema (use null for any field not clearly visible):
{
  "sph_right": number or null,
  "cyl_right": number or null,
  "axis_right": integer (0-180) or null,
  "add_right": number (positive near addition like 1.50 or 2.00) or null,
  "prism_right": string or null,
  "sph_left": number or null,
  "cyl_left": number or null,
  "axis_left": integer (0-180) or null,
  "add_left": number or null,
  "prism_left": string or null,
  "pd_mm": number (total binocular PD in mm, e.g. 62.5) or null,
  "pd_right": number (monocular right PD in mm, e.g. 31.5) or null,
  "pd_left": number (monocular left PD in mm, e.g. 31.0) or null,
  "rx_type": "single_vision" | "reading" | "computer" | "bifocal" | "progressive" | "zero_power",
  "rx_date": "YYYY-MM-DD" or null,
  "doctor_name": string or null,
  "patient_age_group": "adult" | "teen" | "child" | "senior",
  "confidence": number (0.0 to 1.0),
  "warnings": ["list of any handwriting/sign ambiguity or unreadable fields"],
  "raw_notes": "1 concise sentence summarizing what was read from the prescription"
}
Rules:
- OD / RE / Right Eye maps to *_right; OS / LE / Left Eye maps to *_left.
- Preserve exact + or - signs! "PL" or "Plano" means 0.0. "DS" (Diopter Sphere) means cyl=0.0, axis=null.
- If a single ADD value applies to both eyes, populate both add_right and add_left.
- If PD is written as two numbers like "32/31", set pd_right=32, pd_left=31, pd_mm=63.
- NEVER fabricate values that aren't visible on the image — leave unreadable fields as null and add a warning.
- Output ONLY raw JSON with no markdown fences or commentary."""


def _safe_float(val: Any, lo: float, hi: float) -> float | None:
    if val is None or val == "":
        return None
    try:
        s = str(val).strip().lower()
        if s in {"pl", "plano", "ds", "sph", "none", "nil", "-"}:
            return 0.0
        f = float(s.replace("−", "-").replace("+", ""))
        if lo <= f <= hi:
            return round(f, 2)
    except ValueError:
        pass
    return None


def _safe_int(val: Any, lo: int, hi: int) -> int | None:
    if val is None or val == "":
        return None
    try:
        s = str(val).strip().replace("°", "")
        i = int(round(float(s)))
        if lo <= i <= hi:
            return i
    except ValueError:
        pass
    return None


def parse_prescription_image(
    req: RxParseRequest, bedrock: BedrockClient
) -> RxParseResponse:
    user_prompt = (
        "Extract the structured eye prescription values (OD right eye, OS left eye, SPH, CYL, AXIS, ADD, PD, Prism, Date) "
        "from this prescription image. Return ONLY the strict JSON object."
    )
    warnings: list[str] = []
    raw_notes = ""

    try:
        parsed: dict[str, Any] = bedrock.converse_vision_json(
            image_base64=req.image_base64,
            system_prompt=RX_VISION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=900,
        )
    except Exception as exc:
        logger.warning("Bedrock Vision Rx OCR failed (%s)", exc)
        fallback_rx = PrescriptionProfile(
            pd_mm=req.existing_pd_mm,
            source="rx_scan",
            confidence=0.0,
            warnings=[
                "Could not read prescription image automatically — please enter your OD/OS values manually below."
            ],
        )
        validated, checks = validate_prescription(fallback_rx)
        return RxParseResponse(
            prescription=validated,
            validation_checks=checks,
            raw_notes=f"OCR fallback: {exc}",
        )

    raw_warnings = parsed.get("warnings")
    if isinstance(raw_warnings, list):
        warnings.extend(str(w).strip() for w in raw_warnings if str(w).strip())

    raw_notes = str(parsed.get("raw_notes") or "").strip()

    pd_mm = _safe_float(parsed.get("pd_mm"), 40.0, 82.0)
    pd_right = _safe_float(parsed.get("pd_right"), 20.0, 42.0)
    pd_left = _safe_float(parsed.get("pd_left"), 20.0, 42.0)
    if pd_mm is None and pd_right is not None and pd_left is not None:
        pd_mm = round(pd_right + pd_left, 1)

    # Smart Selfie-PD merge: eye doctors frequently omit PD on paper Rx
    if pd_mm is None and req.existing_pd_mm is not None:
        pd_mm = round(req.existing_pd_mm, 1)
        warnings.append(
            f"PD was not listed on the prescription — pre-filled {pd_mm:.1f}mm from your Selfie Fit scan (confirm with optician if needed)."
        )

    rx_type_raw = str(parsed.get("rx_type") or "single_vision").strip().lower()
    valid_rx_types = {"single_vision", "reading", "computer", "bifocal", "progressive", "zero_power"}
    rx_type = rx_type_raw if rx_type_raw in valid_rx_types else "single_vision"

    age_raw = str(parsed.get("patient_age_group") or "adult").strip().lower()
    age_group = age_raw if age_raw in {"adult", "teen", "child", "senior"} else "adult"

    conf = _safe_float(parsed.get("confidence"), 0.0, 1.0)
    if conf is None:
        conf = 0.8

    rx = PrescriptionProfile(
        sph_right=_safe_float(parsed.get("sph_right"), -20.0, 20.0),
        cyl_right=_safe_float(parsed.get("cyl_right"), -10.0, 10.0),
        axis_right=_safe_int(parsed.get("axis_right"), 0, 180),
        add_right=_safe_float(parsed.get("add_right"), 0.0, 4.5),
        prism_right=str(parsed.get("prism_right")).strip() if parsed.get("prism_right") else None,
        sph_left=_safe_float(parsed.get("sph_left"), -20.0, 20.0),
        cyl_left=_safe_float(parsed.get("cyl_left"), -10.0, 10.0),
        axis_left=_safe_int(parsed.get("axis_left"), 0, 180),
        add_left=_safe_float(parsed.get("add_left"), 0.0, 4.5),
        prism_left=str(parsed.get("prism_left")).strip() if parsed.get("prism_left") else None,
        pd_mm=pd_mm,
        pd_right=pd_right,
        pd_left=pd_left,
        rx_type=rx_type,  # type: ignore[arg-type]
        patient_age_group=age_group,  # type: ignore[arg-type]
        rx_date=str(parsed.get("rx_date")).strip() if parsed.get("rx_date") else None,
        doctor_name=str(parsed.get("doctor_name")).strip() if parsed.get("doctor_name") else None,
        source="rx_scan",
        confidence=conf,
        warnings=warnings,
    )

    validated, checks = validate_prescription(rx)
    return RxParseResponse(
        prescription=validated,
        validation_checks=checks,
        raw_notes=raw_notes or "Prescription extracted — please verify all signs and numbers before applying.",
    )
