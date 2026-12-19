"""Selfie Face-Structure Analyzer combining browser MediaPipe geometry ratios
with Amazon Bedrock Claude Vision enrichment."""

from __future__ import annotations

import logging
from typing import Any

from .contracts import FaceAnalyzeRequest, FaceFitProfile
from .eyewear_rules import build_face_fit_profile
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)

VISION_SYSTEM_PROMPT = """You are an expert optical stylist analyzing a shopper's selfie for eyewear frame fitting.
Return ONLY a valid JSON object matching this exact schema:
{
  "face_shape": "Round" | "Square" | "Oval" | "Heart" | "Oblong",
  "skin_tone": "Wheatish Fair" | "Wheatish" | "Wheatish Brown" | "Brown" | "Dark Brown" | "Very Dark",
  "face_proportion": "balanced" | "long / narrow" | "wide / short",
  "gender": "Men" | "Women" | "Unisex",
  "confidence": 0.0 to 1.0,
  "reasoning": "1-2 concise sentences explaining jawline, cheekbones, forehead proportions, and why the recommended eyewear frame shapes balance this face."
}
Rules:
- Use the provided MediaPipe geometric ratios alongside visual observation when available.
- Be respectful, objective, and practical about eyewear styling.
- Output ONLY raw JSON with no markdown or extra text."""


def classify_from_geometry(metrics: dict[str, float]) -> tuple[str, str]:
    """Deterministic fallback from MediaPipe facial landmark ratios."""
    length_to_width = metrics.get("length_to_width", 1.32)
    jaw_to_cheek = metrics.get("jaw_to_cheek", 0.80)
    forehead_to_jaw = metrics.get("forehead_to_jaw", 1.05)

    if length_to_width >= 1.46:
        proportion = "long / narrow"
        face_shape = "Oblong"
    elif length_to_width <= 1.24:
        proportion = "wide / short"
        face_shape = "Square" if jaw_to_cheek >= 0.84 else "Round"
    else:
        proportion = "balanced"
        if forehead_to_jaw >= 1.18 and jaw_to_cheek <= 0.78:
            face_shape = "Heart"
        elif jaw_to_cheek >= 0.86:
            face_shape = "Square"
        else:
            face_shape = "Oval"

    return face_shape, proportion


def analyze_face_fit(
    req: FaceAnalyzeRequest, bedrock: BedrockClient
) -> FaceFitProfile:
    geo_shape, geo_prop = classify_from_geometry(req.geometry_metrics)

    # Estimate PD band / mm if browser computed inter-pupillary ratio
    pd_mm = req.geometry_metrics.get("estimated_pd_mm")

    if req.image_base64:
        metrics_str = (
            ", ".join(f"{k}={v:.3f}" for k, v in req.geometry_metrics.items())
            if req.geometry_metrics
            else "none provided"
        )
        user_prompt = (
            f"Analyze this shopper's face for eyewear fitting.\n"
            f"Browser MediaPipe geometry ratios: {metrics_str}\n"
            f"Geometric baseline: face_shape={geo_shape}, face_proportion={geo_prop}.\n"
            f"Optional hints: gender={req.gender_hint or 'unknown'}, vision={req.vision_hint or 'unknown'}.\n"
            "Return ONLY the strict JSON object."
        )
        try:
            parsed: dict[str, Any] = bedrock.converse_vision_json(
                image_base64=req.image_base64,
                system_prompt=VISION_SYSTEM_PROMPT,
                user_prompt=user_prompt,
            )
            return build_face_fit_profile(
                face_shape=str(parsed.get("face_shape", geo_shape)),
                skin_tone=str(parsed.get("skin_tone", "Brown")),
                face_proportion=str(parsed.get("face_proportion", geo_prop)),
                pd_mm=pd_mm,
                vision=req.vision_hint,
                gender=req.gender_hint or parsed.get("gender"),
                source="selfie",
                confidence=float(parsed.get("confidence", 0.88)),
                reasoning=str(parsed.get("reasoning", "")),
                geometry_metrics=req.geometry_metrics,
            )
        except Exception as exc:
            logger.warning("Bedrock Vision analysis failed (%s); using geometry baseline", exc)

    return build_face_fit_profile(
        face_shape=geo_shape,
        skin_tone="Brown",
        face_proportion=geo_prop,
        pd_mm=pd_mm,
        vision=req.vision_hint,
        gender=req.gender_hint,
        source="selfie" if req.geometry_metrics else "manual",
        confidence=0.78 if req.geometry_metrics else 0.70,
        geometry_metrics=req.geometry_metrics,
    )
