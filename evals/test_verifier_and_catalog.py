"""Automated verification tests for catalog normalization, hybrid search,
near-miss conflict detection, deterministic cart math, and budget self-repair."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.cart_verifier import CartVerifierEngine
from backend.app.catalog import CatalogEngine
from backend.app.contracts import CartConstraints, SearchCatalogInput
from backend.app.eyewear_rules import build_face_fit_profile


def _make_offline_catalog() -> CatalogEngine:
    mock_bedrock = MagicMock()
    mock_bedrock.embed_batch.side_effect = lambda docs, max_workers=12: np.ones(
        (len(docs), 8), dtype=np.float32
    ) / np.sqrt(8)
    mock_bedrock.embed_text.return_value = np.ones(8, dtype=np.float32) / np.sqrt(8)
    mock_bedrock.s3.download_file.side_effect = RuntimeError("offline")
    mock_bedrock.s3.upload_file.side_effect = RuntimeError("offline")

    cat = CatalogEngine(mock_bedrock)
    cat.cache_dir = Path("/tmp/visionhack_test_cache")
    cat.cache_dir.mkdir(parents=True, exist_ok=True)
    cat.db_path = cat.cache_dir / "catalog.db"
    cat._load_and_index(ROOT / "odin_synthetic_customers_real_catalog.zip")
    cat.embeddings = np.ones((len(cat.product_ids_ordered), 8), dtype=np.float32) / np.sqrt(8)
    return cat


def test_catalog_loads_real_lenskart_products_and_capabilities() -> None:
    cat = _make_offline_catalog()
    assert len(cat.products_by_id) == 757
    assert cat.total_purchases == 10471
    assert cat.capabilities is not None
    assert "eyeframe" in cat.capabilities.classifications
    assert "sunglasses" in cat.capabilities.classifications
    assert len(cat.customer_samples) >= 5


def test_near_miss_surfaces_when_budget_is_too_tight() -> None:
    cat = _make_offline_catalog()
    res = cat.search(
        SearchCatalogInput(
            query="titanium rimless eyeglasses",
            classification="eyeframe",
            frame_types=["Rimless"],
            frame_materials=["Titanium"],
            max_price=500.0,
        )
    )
    assert res.total_matching == 0
    assert res.excluded_near_miss is not None
    assert res.near_miss_reason is not None
    assert "above your" in res.near_miss_reason


def test_deterministic_cart_high_rx_and_budget_auto_repair() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)
    profile = build_face_fit_profile(
        face_shape="Square",
        skin_tone="Brown",
        face_proportion="wide / short",
        pd_mm=65.0,
        vision="High myopia (beyond −5)",
        sph_right=-5.25,
        sph_left=-5.0,
    )
    cart_engine.set_face_profile("s1", profile)

    # Pick an expensive frame so frame + high-index lens exceeds ₹3,500
    all_frames = cat.search(
        SearchCatalogInput(
            classification="eyeframe",
            frame_types=["Full Rim"],
            top_k=20,
            face_profile=profile,
        )
    ).products
    expensive = max(all_frames, key=lambda p: p.lenskart_price)

    ok, _msg, cart = cart_engine.add_or_replace_slot(
        session_id="s1",
        product_id=expensive.product_id,
        constraints=CartConstraints(
            slot_label="High-Rx Everyday",
            classification="eyeframe",
            frame_types=["Full Rim"],
            max_total_budget=3500.0,
            requires_blue_cut=True,
            max_sphere_abs=5.25,
        ),
    )
    assert ok
    assert cart.lines[0].lens_package.lens_index == "1.67"
    assert cart.lines[0].lens_package.addon_price == 1400.0

    # Auto-repair should swap to a cheaper compliant frame so total <= 3500
    if cart.total_price > 3500.0:
        repaired, notes = cart_engine.auto_repair_budget("s1")
        assert repaired and notes
        repaired_cart = cart_engine.build_verified_cart("s1")
        assert repaired_cart.total_price <= 3500.0
        assert repaired_cart.overall_verified is True


def test_rejects_hallucinated_sku() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)
    ok, msg, cart = cart_engine.add_or_replace_slot(
        session_id="s2",
        product_id="SYN-PFAKE99999999",
        constraints=CartConstraints(slot_label="Fake"),
    )
    assert not ok
    assert "not found" in msg.lower()
    assert len(cart.lines) == 0


if __name__ == "__main__":
    test_catalog_loads_real_lenskart_products_and_capabilities()
    test_near_miss_surfaces_when_budget_is_too_tight()
    test_deterministic_cart_high_rx_and_budget_auto_repair()
    test_rejects_hallucinated_sku()
    print("All deterministic catalog & cart-verifier tests passed!")
