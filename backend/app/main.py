"""FastAPI backend serving the VisionCart Eyewear Shopping Agent,
allowlisted Lenskart image proxy for 2D Virtual Try-On, and built React SPA."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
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
    RemoveCartItemRequest,
    SearchCatalogInput,
    SearchCatalogResult,
    SwapCartItemRequest,
    UpdateCartQuantityRequest,
    VerifiedCart,
)
from .eyewear_rules import build_face_fit_profile
from .llm_bedrock import BedrockClient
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
shopping_agent = EyewearShoppingAgent(catalog_engine, cart_engine, bedrock_client)
_http_client: httpx.AsyncClient | None = None
_image_cache: dict[str, tuple[bytes, str]] = {}

ALLOWED_IMAGE_HOSTS = {"static5.lenskart.com", "static.lenskart.com"}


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
        "embed_model": settings.bedrock_embed_model,
    }


@app.get("/api/catalog/capabilities", response_model=CatalogCapabilities)
def get_capabilities() -> CatalogCapabilities:
    if catalog_engine.capabilities is None:
        raise HTTPException(status_code=503, detail="Catalog still initializing")
    return catalog_engine.capabilities


@app.post("/api/catalog/search", response_model=SearchCatalogResult)
async def search_catalog(req: SearchCatalogInput) -> SearchCatalogResult:
    return await asyncio.to_thread(catalog_engine.search, req)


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
        gender="Men" if cust.customer_gender == "male" else "Women",
        source="customer_profile",
        confidence=1.0,
    )
    cart = cart_engine.set_face_profile(session_id, profile)
    return {
        "customer": cust.model_dump(),
        "face_profile": profile.model_dump(),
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
    """SSE endpoint streaming agent progress + final verified cart."""

    async def event_gen() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing request & searching Lenskart catalog...'})}\n\n"
        try:
            res = await asyncio.to_thread(shopping_agent.run_turn, req)
            for step in res.trace:
                yield f"data: {json.dumps({'type': 'trace', 'step': step.model_dump()})}\n\n"
            yield f"data: {json.dumps({'type': 'result', 'payload': res.model_dump()})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except Exception as exc:
            logger.exception("Chat turn failed")
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/cart/{session_id}", response_model=VerifiedCart)
def get_cart(session_id: str) -> VerifiedCart:
    return cart_engine.build_verified_cart(session_id)


@app.post("/api/cart/add", response_model=VerifiedCart)
def add_cart_item(req: AddCartItemRequest) -> VerifiedCart:
    ok, msg, cart = cart_engine.add_direct_item(
        req.session_id, req.product_id, req.slot_label, req.quantity
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/quantity", response_model=VerifiedCart)
def update_cart_quantity(req: UpdateCartQuantityRequest) -> VerifiedCart:
    ok, msg, cart = cart_engine.update_line_quantity(
        req.session_id, req.cart_line_id, req.quantity
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return cart


@app.post("/api/cart/swap", response_model=VerifiedCart)
def swap_cart_item(req: SwapCartItemRequest) -> VerifiedCart:
    ok, msg, cart = cart_engine.swap_line_item(
        req.session_id, req.cart_line_id, req.new_product_id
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

    assert _http_client is not None
    resp = await _http_client.get(url)
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Upstream image fetch failed")
    content_type = resp.headers.get("content-type", "image/jpeg")
    if len(_image_cache) < 250:
        _image_cache[url] = (resp.content, content_type)
    return Response(
        content=resp.content,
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
