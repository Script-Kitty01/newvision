"""Cloud-powered Claude Sonnet 4.6 (AWS Bedrock) straight-on front-view eyewear
overlay generator for Virtual Try-On.

Inspects a product's real studio photo(s) (even when the primary catalog image
is a 3/4 angled or side view, folded frame, or transparent crystal frame) and
generates a crisp, strictly symmetrical, straight-on front-only transparent SVG
with standardized optical coordinates so the overlay locks onto human eye
landmarks accurately without crooked temple arms or halos.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import settings
from .contracts import TryOnFrontRequest, TryOnFrontResponse
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)

try:
    from curl_cffi import requests as cffi_requests  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    cffi_requests = None  # type: ignore[assignment]

import urllib.request

ALLOWED_TRYON_IMAGE_HOSTS = {
    "static.lenskart.com",
    "static1.lenskart.com",
    "static2.lenskart.com",
    "static3.lenskart.com",
    "static4.lenskart.com",
    "static5.lenskart.com",
}

CACHE_VERSION = "v2"
CACHE_DIR = Path(settings.data_cache_dir) / "tryon_fronts" / CACHE_VERSION
S3_CACHE_PREFIX = f"tryon_fronts/{CACHE_VERSION}"

_MEM_CACHE: dict[str, str] = {}
_LOCKS_GUARD = threading.Lock()
_KEY_LOCKS: dict[str, threading.Lock] = {}

VIEWBOX_WIDTH = 1000
VIEWBOX_HEIGHT = 380
LEFT_LENS_CX = 285.0
RIGHT_LENS_CX = 715.0
LENS_CY = 190.0

SYSTEM_PROMPT = """You are a master eyewear industrial designer and photorealistic SVG illustrator for a virtual try-on studio.
Look carefully at the eyewear product photo(s) (which may be angled, 3/4 view, side view, or folded with temple arms visible) and generate a CLEAN, PHOTOREALISTIC, STRICTLY STRAIGHT-ON SYMMETRICAL FRONT-VIEW SVG of ONLY the glasses front (NO temple arms, NO side legs, NO 3/4 perspective, NO background).

STRICT GEOMETRY RULES (MANDATORY so the glasses align accurately onto human eyes):
- Root tag MUST be: <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 380" width="1000" height="380">
- Transparent background (NEVER add a white or solid background rectangle).
- 100% straight-on front orthographic view, horizontally symmetrical around x = 500.
- To stay fast and guarantee exact mathematical symmetry: draw the LEFT half (x = 40..500) inside `<g id="half">` and mirror it for the right side using `<use href="#half" transform="translate(1000,0) scale(-1,1)"/>`. Put only the bridge center accent and subtle diagonal lens reflections outside `<g id="half">`.
- Outer frame front spans x = 40 to x = 960 (left outer hinge/endpiece at x = 40..95).
- Left lens optical center MUST be at x = 285, y = 190 (so mirrored right lens center is at x = 715, y = 190).
- Nose bridge spans x = 445..555 centered at x = 500, around y = 145..185.
- NEVER draw folded or extended temple arms / side legs behind or beside the lenses.

CRITICAL TRANSPARENT LENS CUTOUT RULE (FAILURE = REJECTED):
- NEVER draw a solid filled outer frame <path> and then put a separate semi-transparent lens <path> on top of it — in SVG that DOES NOT cut a hole and turns the lenses into opaque solid blocks!
- Every frame rim MUST have a real transparent hole for the lens using ONE of these two exact SVG techniques:
  1. Preferred (acetate / thick rims): a SINGLE compound `<path d="M ... Z M ... Z" fill="url(#frameGrad)" fill-rule="evenodd"/>` where the first subpath traces the outer rim contour and the second subpath traces the inner lens opening so the lens center is 100% hollow/transparent.
  2. Alternative (thin metal / wire / half-rim): `<path d="M ... Z" fill="none" stroke="url(#frameGrad)" stroke-width="10"/>` with `fill="none"` so the interior stays completely open.
- Only AFTER the hollow rim is drawn, add a nearly invisible lens tint (`fill-opacity="0.04"` to `"0.08"` for eyeglasses; `"0.78"` to `"0.86"` for sunglasses) inside the inner opening.

PHOTOREALISTIC DETAIL RULES:
- Match the EXACT silhouette from the photo: round, oval, rectangle, square, wayfarer, cat-eye, aviator, geometric, half-rim (thick upper browbar + thin wire or open lower rim), or rimless (lenses + nose bridge + tiny endpiece screws only).
- Match the EXACT rim thickness, colors, two-tone blocks, tortoise/havana mottle, playful kids color accents, or brushed gold/silver/gunmetal metallic gradients seen in the photo.
- If the frame is CLEAR / TRANSPARENT / CRYSTAL / TRANSLUCENT: use semi-transparent acetate fills (opacity 0.42-0.65) with crisp refractive inner/outer edge strokes and glossy white upper-rim specular highlights so it looks like real crystal acetate over skin.
- For eyeglasses lenses: render nearly clear lenses (fill-opacity 0.04-0.08) with a soft diagonal anti-reflective glass glint highlight (opacity 0.14-0.20) so the wearer's eyes stay crystal clear underneath.
- For sunglasses lenses: match the exact dark/gradient/mirror lens tint (opacity 0.78-0.88) with glossy studio reflection.
- Include subtle physical details seen in the product: nose pads on metal/wire frames, keyhole/sculpted/double bridge, tiny metallic hinge pins/rivets on endpieces, inner rim bevel depth, and upper rim specular highlights.
- Keep the SVG compact, clean, valid XML under 5KB. Output ONLY the raw `<svg ...>...</svg>` markup with no markdown fences and no commentary."""

_UNSAFE_SVG_PATTERNS = [
    re.compile(r"<\s*script\b", re.IGNORECASE),
    re.compile(r"<\s*foreignObject\b", re.IGNORECASE),
    re.compile(r"\bon[a-z]+\s*=", re.IGNORECASE),
    re.compile(r"javascript\s*:", re.IGNORECASE),
]


def _get_key_lock(cache_key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _KEY_LOCKS.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _KEY_LOCKS[cache_key] = lock
        return lock


def _make_cache_key(req: TryOnFrontRequest) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", req.product_id.strip())[:48] or "frame"
    sig = hashlib.sha256(
        f"{req.image_url}|{req.side_image_url or ''}|{req.classification}".encode("utf-8")
    ).hexdigest()[:10]
    return f"{safe_id}_{sig}"


def _sniff_image_format(raw: bytes) -> str | None:
    if len(raw) < 12:
        return None
    if raw[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    if raw[:4] == b"GIF8":
        return "gif"
    return None


def _fetch_allowed_image(url: str | None) -> tuple[str, bytes] | None:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_TRYON_IMAGE_HOSTS:
        return None

    raw: bytes | None = None
    try:
        if cffi_requests is not None:
            resp = cffi_requests.get(
                url.strip(),
                impersonate="chrome",
                headers={
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                    "Referer": "https://www.lenskart.com/",
                },
                timeout=15,
            )
            if resp.status_code == 200 and resp.content:
                raw = bytes(resp.content)
        else:
            req = urllib.request.Request(
                url.strip(),
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Referer": "https://www.lenskart.com/",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                if r.status == 200:
                    raw = r.read()
    except Exception as exc:
        logger.warning("Try-on front image fetch failed for %s: %s", url, exc)
        return None

    if not raw or len(raw) > 4 * 1024 * 1024:
        return None
    fmt = _sniff_image_format(raw)
    if fmt is None:
        return None
    return fmt, raw


def _sanitize_and_validate_svg(raw_text: str, *, is_sunglasses: bool = False) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    start = cleaned.find("<svg")
    end = cleaned.rfind("</svg>")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("Model output did not contain a valid <svg>...</svg> block")
    svg = cleaned[start : end + 6].strip()

    for pat in _UNSAFE_SVG_PATTERNS:
        if pat.search(svg):
            raise ValueError("Generated SVG failed safety validation")

    root = ET.fromstring(svg)
    tag_name = root.tag.split("}")[-1].lower()
    if tag_name != "svg":
        raise ValueError(f"Expected <svg> root element, got <{tag_name}>")

    # Guard against the solid-lens bug where an eyeglasses rim is filled without an evenodd/mask cutout
    if not is_sunglasses:
        has_valid_hollow_rim = False
        has_opaque_lens_block = False
        for elem in root.iter():
            el_tag = elem.tag.split("}")[-1].lower()
            if el_tag != "path":
                continue
            d = (elem.attrib.get("d") or "").strip()
            fill = (elem.attrib.get("fill") or "").strip().lower()
            fill_rule = (elem.attrib.get("fill-rule") or "").strip().lower()
            mask = (elem.attrib.get("mask") or "").strip()
            stroke = (elem.attrib.get("stroke") or "").strip().lower()
            style = (elem.attrib.get("style") or "").lower()
            if "fill-rule:evenodd" in style or "fill-rule: evenodd" in style:
                fill_rule = "evenodd"
            if "fill:none" in style or "fill: none" in style:
                fill = "none"

            subpaths = len(re.findall(r"[Mm]\s*[-+]?\d", d))
            if fill_rule == "evenodd" and subpaths >= 2:
                has_valid_hollow_rim = True
            elif mask:
                has_valid_hollow_rim = True
            elif fill == "none" and stroke and stroke != "none":
                has_valid_hollow_rim = True
            elif fill and fill != "none" and subpaths == 1:
                # Detect large filled paths spanning the lens region without a hole
                xs = [float(x) for x in re.findall(r"[-+]?\d+(?:\.\d+)?", d)[0::2]]
                ys = [float(y) for y in re.findall(r"[-+]?\d+(?:\.\d+)?", d)[1::2]]
                if len(xs) >= 4 and len(ys) >= 4:
                    span_x = max(xs) - min(xs)
                    span_y = max(ys) - min(ys)
                    fill_op = float(elem.attrib.get("fill-opacity", elem.attrib.get("opacity", "1")) or "1")
                    if span_x >= 240 and span_y >= 130 and fill_op > 0.35 and "lens" not in fill and "glint" not in fill and "spec" not in fill:
                        has_opaque_lens_block = True

        if has_opaque_lens_block and not has_valid_hollow_rim:
            raise ValueError(
                "Generated eyeglasses SVG has an opaque filled rim without fill-rule='evenodd' cutout or mask"
            )

    if 'xmlns="http://www.w3.org/2000/svg"' not in svg:
        svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    if "viewBox=" not in svg:
        svg = svg.replace(
            "<svg",
            f'<svg viewBox="0 0 {VIEWBOX_WIDTH} {VIEWBOX_HEIGHT}"',
            1,
        )
    return svg


def _read_cached_svg(cache_key: str, bedrock: BedrockClient) -> str | None:
    if cache_key in _MEM_CACHE:
        return _MEM_CACHE[cache_key]

    disk_path = CACHE_DIR / f"{cache_key}.svg"
    if disk_path.exists():
        try:
            svg = disk_path.read_text(encoding="utf-8")
            _MEM_CACHE[cache_key] = svg
            return svg
        except Exception:
            pass

    try:
        obj = bedrock.s3.get_object(
            Bucket=settings.s3_bucket,
            Key=f"{S3_CACHE_PREFIX}/{cache_key}.svg",
        )
        svg = obj["Body"].read().decode("utf-8")
        if svg.startswith("<svg"):
            _MEM_CACHE[cache_key] = svg
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                disk_path.write_text(svg, encoding="utf-8")
            except Exception:
                pass
            return svg
    except Exception:
        pass

    return None


def _write_cached_svg(cache_key: str, svg: str, bedrock: BedrockClient) -> None:
    if len(_MEM_CACHE) < 400:
        _MEM_CACHE[cache_key] = svg
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{cache_key}.svg").write_text(svg, encoding="utf-8")
    except Exception as exc:
        logger.debug("Local try-on front cache write failed: %s", exc)

    try:
        bedrock.s3.put_object(
            Bucket=settings.s3_bucket,
            Key=f"{S3_CACHE_PREFIX}/{cache_key}.svg",
            Body=svg.encode("utf-8"),
            ContentType="image/svg+xml",
        )
    except Exception as exc:
        logger.debug("S3 try-on front cache write skipped: %s", exc)


def generate_front_overlay(
    req: TryOnFrontRequest, bedrock: BedrockClient
) -> TryOnFrontResponse:
    """Return a cached or newly Claude-generated straight-on front-view SVG."""
    cache_key = _make_cache_key(req)

    cached = _read_cached_svg(cache_key, bedrock)
    if cached is not None:
        return TryOnFrontResponse(
            product_id=req.product_id,
            svg=cached,
            model=settings.bedrock_vision_model,
            cached=True,
            viewbox_width=VIEWBOX_WIDTH,
            viewbox_height=VIEWBOX_HEIGHT,
            left_lens_cx=LEFT_LENS_CX,
            right_lens_cx=RIGHT_LENS_CX,
            lens_cy=LENS_CY,
        )

    lock = _get_key_lock(cache_key)
    with lock:
        cached = _read_cached_svg(cache_key, bedrock)
        if cached is not None:
            return TryOnFrontResponse(
                product_id=req.product_id,
                svg=cached,
                model=settings.bedrock_vision_model,
                cached=True,
                viewbox_width=VIEWBOX_WIDTH,
                viewbox_height=VIEWBOX_HEIGHT,
                left_lens_cx=LEFT_LENS_CX,
                right_lens_cx=RIGHT_LENS_CX,
                lens_cy=LENS_CY,
            )

        content: list[dict[str, Any]] = []
        primary = _fetch_allowed_image(req.image_url)
        if primary is not None:
            content.append({"image": {"format": primary[0], "source": {"bytes": primary[1]}}})

        if req.side_image_url and req.side_image_url.strip() != req.image_url.strip():
            secondary = _fetch_allowed_image(req.side_image_url)
            if secondary is not None:
                content.append(
                    {"image": {"format": secondary[0], "source": {"bytes": secondary[1]}}}
                )

        meta_prompt = (
            f"Product Name: {req.product_name}\n"
            f"Brand: {req.brand_name}\n"
            f"Classification: {req.classification}\n"
            f"Frame Shape: {req.frame_shape}\n"
            f"Frame Type: {req.frame_type}\n"
            f"Frame Material: {req.frame_material}\n"
            f"Frame Color: {req.frame_color}\n\n"
            "Inspect the attached product photo(s) carefully. Even if a photo shows a 3/4 angle, "
            "side view, or folded temple arms, generate ONLY the strictly straight-on symmetrical "
            "front-view transparent SVG of the glasses front (no temple arms, no background)."
        )
        content.append({"text": meta_prompt})

        last_err: Exception | None = None
        svg: str | None = None
        is_sunglasses = req.classification == "sunglasses"
        for attempt in range(2):
            try:
                resp = bedrock.converse(
                    messages=[{"role": "user", "content": content}],
                    system_prompt=SYSTEM_PROMPT,
                    model_id=settings.bedrock_vision_model,
                    max_tokens=4096,
                    temperature=0.15 if attempt == 0 else 0.05,
                )
                blocks = resp.get("output", {}).get("message", {}).get("content", [])
                raw_text = "".join(b.get("text", "") for b in blocks if "text" in b)
                svg = _sanitize_and_validate_svg(raw_text, is_sunglasses=is_sunglasses)
                break
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "Claude front-view generation attempt %d failed for %s: %s",
                    attempt + 1,
                    req.product_id,
                    exc,
                )

        if svg is None:
            raise RuntimeError(
                f"Failed to generate front-view glasses overlay: {last_err}"
            )

        _write_cached_svg(cache_key, svg, bedrock)
        return TryOnFrontResponse(
            product_id=req.product_id,
            svg=svg,
            model=settings.bedrock_vision_model,
            cached=False,
            viewbox_width=VIEWBOX_WIDTH,
            viewbox_height=VIEWBOX_HEIGHT,
            left_lens_cx=LEFT_LENS_CX,
            right_lens_cx=RIGHT_LENS_CX,
            lens_cy=LENS_CY,
        )
