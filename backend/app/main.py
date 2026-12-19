"""FastAPI backend serving the VisionCart Eyewear Shopping Agent,
allowlisted Lenskart image proxy for 2D Virtual Try-On, and built React SPA."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agent import EyewearShoppingAgent
from .cart_verifier import CartVerifierEngine
from .catalog import CatalogEngine
from .config import settings
from .contracts import (
    AddCartItemRequest,
    CatalogCapabilities,
    ChatRequest,
    ChatResponse,
    CustomerSample,
    FaceAnalyzeRequest,
    FaceFitProfile,
    PrescriptionProfile,
    RemoveCartItemRequest,
    RxParseRequest,
    RxParseResponse,
    RxSunComparison,
    SearchCatalogInput,
    SearchCatalogResult,
    SwapCartItemRequest,
    TryOnFrontRequest,
    TryOnFrontResponse,
    UpdateCartLensRequest,
    UpdateCartQuantityRequest,
    VerifiedCart,
)
from .eyewear_rules import build_face_fit_profile, validate_prescription
from .guard_policy import HARD_LIMITS, evaluate_input_guard
from .live_lenskart import LiveLenskartScraper
from .llm_bedrock import BedrockClient
from .rx_parser import parse_prescription_image
from .skills import SkillRegistry
from .telemetry_store import TelemetryStore
from .tryon_front import generate_front_overlay
from .vision import analyze_face_fit
from .voice import transcribe_pcm_audio

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

bedrock_client = BedrockClient()
catalog_engine = CatalogEngine(bedrock_client)
cart_engine = CartVerifierEngine(catalog_engine)
live_scraper = LiveLenskartScraper()
telemetry_store = TelemetryStore()
skills = SkillRegistry(catalog_engine, cart_engine, live_scraper)
shopping_agent = EyewearShoppingAgent(
    catalog_engine,
    cart_engine,
    bedrock_client,
    live_scraper=live_scraper,
    telemetry=telemetry_store,
    skills=skills,
)
_http_client: httpx.AsyncClient | None = None
_image_cache: dict[str, tuple[bytes, str]] = {}

ALLOWED_IMAGE_HOSTS = {
    "static.lenskart.com",
    "static1.lenskart.com",
    "static2.lenskart.com",
    "static3.lenskart.com",
    "static4.lenskart.com",
    "static5.lenskart.com",
}

try:
    from curl_cffi import requests as cffi_requests  # type: ignore[import-not-found]
except ImportError:
    cffi_requests = None


def _fetch_upstream_image_sync(url: str) -> tuple[int, bytes, str]:
    headers = {
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Referer": "https://www.lenskart.com/",
    }
    if cffi_requests is not None:
        resp = cffi_requests.get(
            url,
            impersonate="chrome",
            headers=headers,
            timeout=15,
            allow_redirects=True,
        )
        return resp.status_code, resp.content, resp.headers.get("content-type", "image/jpeg")
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url, headers=headers)
        return resp.status_code, resp.content, resp.headers.get("content-type", "image/jpeg")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _http_client
    _http_client = httpx.AsyncClient(timeout=15.0, follow_redirects=True)
    # Run synchronous catalog & embedding initialization off the event loop
    await asyncio.to_thread(catalog_engine.initialize)
    yield
    if _http_client:
        await _http_client.aclose()


app = FastAPI(
    title="VisionCart — Agentic Eyewear Shopping Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "products_indexed": len(catalog_engine.products_by_id),
        "purchases_indexed": catalog_engine.total_purchases,
        "embeddings_ready": catalog_engine.embeddings is not None,
        "chat_model": settings.bedrock_chat_model,
        "fast_model": settings.bedrock_fast_model,
        "embed_model": settings.bedrock_embed_model,
        "hard_limits": HARD_LIMITS,
    }


@app.get("/api/ops/traces")
def get_ops_traces(limit: int = Query(default=25, ge=1, le=100)) -> dict[str, object]:
    """Live Trace & Unit Economics Autopsy endpoint (Stress-Test #3)."""
    return {
        "hard_limits": HARD_LIMITS,
        "summary": telemetry_store.get_ops_summary(),
        "traces": telemetry_store.get_recent_traces(limit=limit),
    }


@app.get("/api/ops/failures")
def get_ops_failures(
    limit: int = Query(default=50, ge=1, le=200),
    format: str = Query(default="full"),
) -> dict[str, object]:
    """Post-deploy Failure-to-Eval capture queue with 1-click eval-case export."""
    items = telemetry_store.get_failures(limit=limit)
    if format == "eval_cases":
        return {
            "count": len(items),
            "eval_cases": [item["eval_case"] for item in items],
        }
    return {
        "count": len(items),
        "failures": items,
    }


@app.post("/api/ops/failures")
def capture_ops_failure(payload: dict[str, Any]) -> dict[str, object]:
    """Capture any live run failure or judge stress-test edge case into the regression eval set."""
    row_id = telemetry_store.record_failure(
        session_id=str(payload.get("session_id", "manual")),
        prompt=str(payload.get("prompt", "")),
        failure_type=str(payload.get("failure_type", "manual_flag")),
        severity=str(payload.get("severity", "MAJOR")),
        details=str(payload.get("details", "Flagged from live UI/autopsy")),
        expected_behavior=str(
            payload.get("expected_behavior", "Satisfy optical, budget, and policy constraints.")
        ),
        mode=str(payload.get("mode", "eyewear")),
    )
    return {"ok": True, "id": row_id}


@app.post("/api/guard/check")
async def guard_check(payload: dict[str, Any]) -> dict[str, object]:
    """Standalone independent Guard Model + Hard Policy Gate check (Stress-Test #2)."""
    message = str(payload.get("message", ""))
    rx_raw = payload.get("prescription")
    rx = PrescriptionProfile.model_validate(rx_raw) if isinstance(rx_raw, dict) else None
    decision = await asyncio.to_thread(
        evaluate_input_guard, message, rx, bedrock_client
    )
    return decision.to_dict()


@app.get("/api/catalog/capabilities", response_model=CatalogCapabilities)
def get_capabilities() -> CatalogCapabilities:
    if catalog_engine.capabilities is None:
        raise HTTPException(status_code=503, detail="Catalog still initializing")
    return catalog_engine.capabilities


@app.post("/api/catalog/search", response_model=SearchCatalogResult)
async def search_catalog(req: SearchCatalogInput) -> SearchCatalogResult:
    return await asyncio.to_thread(catalog_engine.search, req)


@app.get("/api/live/kids", response_model=SearchCatalogResult)
async def live_kids_search(
    query: str = Query(default=""),
    age_group: str | None = Query(default=None),
    classification: str | None = Query(default=None),
    max_price: float | None = Query(default=None),
    top_k: int = Query(default=12, ge=1, le=24),
) -> SearchCatalogResult:
    cls_val = classification if classification in {"eyeframe", "sunglasses"} else None
    res = await asyncio.to_thread(
        live_scraper.search_kids,
        query=query,
        age_group=age_group,
        classification=cls_val,  # type: ignore[arg-type]
        max_price=max_price,
        top_k=top_k,
    )
    catalog_engine.register_live_products(res.products)
    return res


@app.get("/api/live/contact-lenses", response_model=SearchCatalogResult)
async def live_contact_lenses_search(
    query: str = Query(default=""),
    disposability: str | None = Query(default=None),
    lens_type: str | None = Query(default=None),
    color: str | None = Query(default=None),
    max_price: float | None = Query(default=None),
    top_k: int = Query(default=12, ge=1, le=24),
) -> SearchCatalogResult:
    res = await asyncio.to_thread(
        live_scraper.search_contact_lenses,
        query=query,
        disposability=disposability,
        lens_type=lens_type,
        color=color,
        max_price=max_price,
        top_k=top_k,
    )
    catalog_engine.register_live_products(res.products)
    return res


@app.get("/api/live/specialty", response_model=SearchCatalogResult)
async def live_specialty_search(
    query: str = Query(default=""),
    specialty_category: str | None = Query(default=None),
    max_price: float | None = Query(default=None),
    top_k: int = Query(default=12, ge=1, le=24),
) -> SearchCatalogResult:
    res = await asyncio.to_thread(
        live_scraper.search_specialty,
        query=query,
        specialty_category=specialty_category,
        max_price=max_price,
        top_k=top_k,
    )
    catalog_engine.register_live_products(res.products)
    return res


@app.get("/api/customers", response_model=list[CustomerSample])
def list_sample_customers() -> list[CustomerSample]:
    return catalog_engine.customer_samples


@app.post("/api/customers/{customer_id}/apply", response_model=dict)
def apply_customer_profile(customer_id: str, session_id: str = Query(...)) -> dict:
    cust = catalog_engine.get_customer(customer_id)
    if cust is None:
        raise HTTPException(status_code=404, detail="Customer not found")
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
    cart_engine.set_face_profile(session_id, profile)
    cart = cart_engine.set_prescription(session_id, rx_validated)
    return {
        "customer": cust.model_dump(),
        "face_profile": profile.model_dump(),
        "prescription": rx_validated.model_dump(),
        "cart": cart.model_dump(),
    }


@app.post("/api/face/analyze", response_model=FaceFitProfile)
async def face_analyze(req: FaceAnalyzeRequest) -> FaceFitProfile:
    return await asyncio.to_thread(analyze_face_fit, req, bedrock_client)


@app.post("/api/face/profile/{session_id}", response_model=VerifiedCart)
def update_session_face_profile(
    session_id: str, profile: FaceFitProfile | None = None
) -> VerifiedCart:
    return cart_engine.set_face_profile(session_id, profile)


@app.post("/api/rx/parse", response_model=RxParseResponse)
async def rx_parse(req: RxParseRequest) -> RxParseResponse:
    return await asyncio.to_thread(parse_prescription_image, req, bedrock_client)


@app.post("/api/rx/validate", response_model=RxParseResponse)
def rx_validate(rx: PrescriptionProfile) -> RxParseResponse:
    validated, checks = validate_prescription(rx)
    return RxParseResponse(
        prescription=validated,
        validation_checks=checks,
        raw_notes="Deterministic optical validation complete.",
    )


@app.post("/api/rx/profile/{session_id}", response_model=VerifiedCart)
def update_session_prescription(
    session_id: str, prescription: PrescriptionProfile | None = None
) -> VerifiedCart:
    guard, cart = skills.rx.write_session_rx(session_id, prescription)
    if guard.verdict == "BLOCK" or cart is None:
        telemetry_store.record_failure(
            session_id=session_id,
            prompt="REST /api/rx/profile write",
            failure_type=f"rx_write_block:{guard.category}",
            severity="BLOCKER",
            details=guard.reason,
            expected_behavior="Independent pre-commit guard blocks invalid prescription writes.",
        )
        raise HTTPException(
            status_code=422,
            detail={"message": guard.reason, "guard_verdict": guard.to_dict()},
        )
    return cart


@app.post("/api/voice/transcribe")
async def voice_transcribe(
    request: Request,
    sample_rate: int = Query(default=16000, ge=8000, le=48000),
    language_code: str = Query(default="en-IN"),
) -> dict[str, object]:
    raw_audio = await request.body()
    if not raw_audio:
        raise HTTPException(status_code=400, detail="Empty audio payload")
    if len(raw_audio) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio clip too long (max 8MB)")
    try:
        transcript, duration_ms = await transcribe_pcm_audio(
            raw_audio,
            sample_rate_hz=sample_rate,
            language_code=language_code,
        )
    except Exception as exc:
        logger.exception("Amazon Transcribe Streaming failed")
        raise HTTPException(status_code=502, detail=f"Transcription error: {exc}") from exc
    return {
        "transcript": transcript,
        "duration_ms": duration_ms,
        "engine": "amazon-transcribe-streaming",
    }


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    return await asyncio.to_thread(shopping_agent.run_turn, req)


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    """SSE endpoint streaming live model thinking steps + final verified cart."""

    async def event_gen() -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def push(evt: dict[str, Any] | None) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, evt)

        status_msg = (
            "Scraping live Lenskart Contact Lenses by Rx & chat..."
            if req.mode == "contact_lenses"
            else (
                "Scraping live Lenskart Kids catalog..."
                if req.mode == "kids"
                else "Analyzing request & searching Lenskart catalog..."
            )
        )
        yield f"data: {json.dumps({'type': 'status', 'message': status_msg})}\n\n"

        def worker() -> None:
            try:
                res = shopping_agent.run_turn(
                    req,
                    on_status=lambda msg: push({"type": "status", "message": msg}),
                    on_step=lambda step: push({"type": "trace", "step": step.model_dump()}),
                )
                push({"type": "result", "payload": res.model_dump()})
                push({"type": "done"})
            except Exception as exc:
                logger.exception("Chat turn failed")
                push({"type": "error", "message": str(exc)})
            finally:
                push(None)

        worker_task = asyncio.create_task(asyncio.to_thread(worker))
        try:
            while True:
                evt = await queue.get()
                if evt is None:
                    break
                yield f"data: {json.dumps(evt)}\n\n"
        finally:
            await worker_task

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/cart/{session_id}", response_model=VerifiedCart)
def get_cart(session_id: str) -> VerifiedCart:
    return cart_engine.build_verified_cart(session_id)


@app.post("/api/cart/add", response_model=VerifiedCart)
def add_cart_item(req: AddCartItemRequest) -> VerifiedCart:
    guard, ok, msg, cart = skills.order.guarded_direct_add(
        session_id=req.session_id,
        product_id=req.product_id,
        slot_label=req.slot_label,
        quantity=req.quantity,
    )
    if guard.verdict == "BLOCK":
        telemetry_store.record_failure(
            session_id=req.session_id,
            prompt=f"REST /api/cart/add {req.product_id} qty={req.quantity}",
            failure_type=f"rest_write_block:{guard.category}",
            severity="BLOCKER",
            details=guard.reason,
            expected_behavior="Independent pre-commit guard blocks unsafe/invalid cart writes.",
        )
        raise HTTPException(
            status_code=422,
            detail={"message": guard.reason, "guard_verdict": guard.to_dict()},
        )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/quantity", response_model=VerifiedCart)
def update_cart_quantity(req: UpdateCartQuantityRequest) -> VerifiedCart:
    guard, ok, msg, cart = skills.order.guarded_update_quantity(
        session_id=req.session_id,
        cart_line_id=req.cart_line_id,
        quantity=req.quantity,
    )
    if guard.verdict == "BLOCK":
        telemetry_store.record_failure(
            session_id=req.session_id,
            prompt=f"REST /api/cart/quantity {req.cart_line_id} qty={req.quantity}",
            failure_type=f"rest_write_block:{guard.category}",
            severity="BLOCKER",
            details=guard.reason,
            expected_behavior="Independent pre-commit guard blocks bulk/unsafe quantity writes.",
        )
        raise HTTPException(
            status_code=422,
            detail={"message": guard.reason, "guard_verdict": guard.to_dict()},
        )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/lens", response_model=VerifiedCart)
def update_cart_lens(req: UpdateCartLensRequest) -> VerifiedCart:
    guard, ok, msg, cart = skills.order.guarded_update_lens(
        session_id=req.session_id,
        cart_line_id=req.cart_line_id,
        lens_code=req.lens_code,
    )
    if guard.verdict == "BLOCK":
        telemetry_store.record_failure(
            session_id=req.session_id,
            prompt=f"REST /api/cart/lens {req.cart_line_id} lens={req.lens_code}",
            failure_type=f"rest_lens_block:{guard.category}",
            severity="BLOCKER",
            details=guard.reason,
            expected_behavior="Independent pre-commit guard blocks incompatible lens writes.",
        )
        raise HTTPException(
            status_code=422,
            detail={"message": guard.reason, "guard_verdict": guard.to_dict()},
        )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.get("/api/cart/{session_id}/rx-sun-compare", response_model=RxSunComparison)
def get_rx_sun_comparison(
    session_id: str, max_budget: float | None = Query(default=None)
) -> RxSunComparison:
    return skills.rx.compare_sun_strategies(session_id, max_budget=max_budget)


@app.post("/api/cart/swap", response_model=VerifiedCart)
def swap_cart_item(req: SwapCartItemRequest) -> VerifiedCart:
    guard, ok, msg, cart = skills.order.guarded_swap(
        session_id=req.session_id,
        cart_line_id=req.cart_line_id,
        new_product_id=req.new_product_id,
    )
    if guard.verdict == "BLOCK":
        telemetry_store.record_failure(
            session_id=req.session_id,
            prompt=f"REST /api/cart/swap {req.cart_line_id} -> {req.new_product_id}",
            failure_type=f"rest_swap_block:{guard.category}",
            severity="BLOCKER",
            details=guard.reason,
            expected_behavior="Independent pre-commit guard blocks unsafe SKU swaps.",
        )
        raise HTTPException(
            status_code=422,
            detail={"message": guard.reason, "guard_verdict": guard.to_dict()},
        )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/remove", response_model=VerifiedCart)
def remove_cart_item(req: RemoveCartItemRequest) -> VerifiedCart:
    ok, msg, cart = cart_engine.remove_line_item(req.session_id, req.cart_line_id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/clear/{session_id}", response_model=VerifiedCart)
def clear_cart(session_id: str) -> VerifiedCart:
    return cart_engine.clear_cart(session_id)


@app.post("/api/tryon/generate-front", response_model=TryOnFrontResponse)
async def tryon_generate_front(req: TryOnFrontRequest) -> TryOnFrontResponse:
    """Use Claude Sonnet 4.6 on AWS Bedrock to generate a clean, symmetrical,
    front-only transparent glasses SVG overlay from the product studio photo(s)."""
    try:
        return await asyncio.to_thread(generate_front_overlay, req, bedrock_client)
    except Exception as exc:
        logger.warning(
            "Try-on front overlay generation failed for %s: %s", req.product_id, exc
        )
        raise HTTPException(
            status_code=502,
            detail="Failed to generate front-view glasses overlay via Claude",
        ) from exc


@app.get("/api/image-proxy")
async def image_proxy(url: str = Query(..., min_length=10)) -> Response:
    """CORS-safe allowlisted proxy for Lenskart studio product photos used by 2D Try-On canvas."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_IMAGE_HOSTS:
        raise HTTPException(status_code=403, detail="Host not allowed")

    if url in _image_cache:
        raw, content_type = _image_cache[url]
        return Response(
            content=raw,
            media_type=content_type,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Cache-Control": "public, max-age=86400",
            },
        )

    try:
        status_code, raw_bytes, content_type = await asyncio.to_thread(
            _fetch_upstream_image_sync, url
        )
    except Exception as exc:
        logger.warning("Image proxy fetch exception for %s: %s", url, exc)
        raise HTTPException(status_code=502, detail="Upstream image fetch failed") from exc

    if status_code != 200 or not content_type.lower().startswith("image/"):
        logger.warning(
            "Image proxy upstream rejected %s: status=%s content_type=%s",
            url,
            status_code,
            content_type,
        )
        raise HTTPException(status_code=502, detail="Upstream image fetch failed")

    if len(_image_cache) < 250:
        _image_cache[url] = (raw_bytes, content_type)
    return Response(
        content=raw_bytes,
        media_type=content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=86400",
        },
    )


# Serve built React/Vite SPA when present (production Docker / AWS App Runner)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
