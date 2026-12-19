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

from backend.app.agent import EyewearShoppingAgent
from backend.app.cart_verifier import CartVerifierEngine
from backend.app.catalog import CatalogEngine
from backend.app.contracts import (
    CartConstraints,
    ChatRequest,
    PrescriptionProfile,
    RxParseRequest,
    SearchCatalogInput,
)
from backend.app.eyewear_rules import (
    build_face_fit_profile,
    detect_unsupported_categories,
    detect_unsupported_category,
    estimate_lens_thickness,
    get_unsupported_category_guardrail,
    validate_prescription,
)
from backend.app.live_lenskart import (
    LiveLenskartScraper,
    normalize_live_contact_lens,
    normalize_live_kids_product,
    normalize_live_specialty_product,
)
from backend.app.rx_parser import parse_prescription_image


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


def test_prescription_validation_and_ocr_selfie_pd_merge() -> None:
    # Missing axis when CYL != 0 should fail validation
    bad_rx = PrescriptionProfile(
        sph_right=-2.0,
        cyl_right=-1.25,
        axis_right=None,
        sph_left=-2.0,
    )
    _, checks = validate_prescription(bad_rx)
    assert any(c.rule == "rx_axis" and c.status == "fail" for c in checks)

    # Dual PD merges into binocular PD; ADD promotes to progressive; expired Rx warns
    good_rx = PrescriptionProfile(
        sph_right=-1.5,
        cyl_right=-0.5,
        axis_right=90,
        add_right=2.0,
        sph_left=-4.0,
        add_left=2.0,
        pd_right=31.5,
        pd_left=31.0,
        rx_date="2020-01-15",
    )
    validated, checks2 = validate_prescription(good_rx)
    assert validated.pd_mm == 62.5
    assert validated.rx_type == "progressive"
    assert any(c.rule == "rx_aniso" and c.status == "warn" for c in checks2)
    assert any(c.rule == "rx_expiry" and c.status == "warn" for c in checks2)

    # OCR parser merges Selfie PD when paper Rx omits PD
    mock_bedrock = MagicMock()
    mock_bedrock.converse_vision_json.return_value = {
        "sph_right": -3.25,
        "cyl_right": -0.75,
        "axis_right": 175,
        "sph_left": -3.0,
        "cyl_left": 0.0,
        "pd_mm": None,
        "rx_type": "single_vision",
        "confidence": 0.92,
        "warnings": [],
        "raw_notes": "Clear printed optometry slip.",
    }
    parsed = parse_prescription_image(
        RxParseRequest(image_base64="data:image/jpeg;base64,AAAAAAAAAAAAAAAAAAAA", existing_pd_mm=63.0),
        mock_bedrock,
    )
    assert parsed.prescription.sph_right == -3.25
    assert parsed.prescription.pd_mm == 63.0
    assert any("Selfie Fit" in w for w in parsed.prescription.warnings)


def test_rx_compatibility_thickness_and_auto_filter() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)
    high_rx = PrescriptionProfile(
        sph_right=-6.25,
        cyl_right=-1.25,
        axis_right=175,
        sph_left=-5.75,
        cyl_left=-1.0,
        axis_left=10,
        pd_mm=62.0,
        lens_preference="blue_cut",
    )
    cart_engine.set_prescription("s-rx", high_rx)

    # Auto-filter excludes Rimless for high Rx and surfaces optical safety near-miss when Rimless is forced
    rimless_attempt = cat.search(
        SearchCatalogInput(
            query="rimless eyeglasses",
            classification="eyeframe",
            frame_types=["Rimless"],
            prescription=high_rx,
        )
    )
    assert rimless_attempt.total_matching == 0
    assert rimless_attempt.excluded_near_miss is not None
    assert "optical safety" in (rimless_attempt.near_miss_reason or "").lower()

    # Adding a Rimless frame manually triggers a deterministic fail check
    any_rimless = next(p for p in cat.products_by_id.values() if p.frame_type == "Rimless")
    ok, _msg, cart_rimless = cart_engine.add_or_replace_slot(
        session_id="s-rx",
        product_id=any_rimless.product_id,
        constraints=CartConstraints(slot_label="Rimless Test", classification="eyeframe"),
    )
    assert ok
    assert any(c.rule == "rx_rim_safety" and c.status == "fail" for c in cart_rimless.lines[0].checks)
    assert cart_rimless.overall_verified is False

    # Edge-thickness physics: higher index strictly reduces edge thickness
    thickness = estimate_lens_thickness(product=any_rimless, rx=high_rx)
    by_idx = {t.index: t.edge_mm for t in thickness}
    assert by_idx["1.74"] < by_idx["1.67"] < by_idx["1.60"] < by_idx["1.56"]

    # Switching to a Full Rim frame + interactive lens configurator update works cleanly
    full_rim = cat.search(
        SearchCatalogInput(
            classification="eyeframe",
            specialty_tags=["high_rx_friendly"],
            prescription=high_rx,
            top_k=5,
        )
    ).products[0]
    ok2, _m2, cart_full = cart_engine.add_or_replace_slot(
        session_id="s-rx",
        product_id=full_rim.product_id,
        constraints=CartConstraints(slot_label="Rimless Test", classification="eyeframe"),
    )
    assert ok2
    assert cart_full.lines[0].lens_package.lens_index == "1.74"
    assert len(cart_full.lines[0].available_lens_packages) >= 6

    ok3, _m3, cart_switched = cart_engine.update_line_lens(
        "s-rx", cart_full.lines[0].cart_line_id, "PHOTO_167"
    )
    assert ok3
    assert cart_switched.lines[0].lens_package.code == "PHOTO_167"
    assert cart_switched.lines[0].lens_package.addon_price == 1900.0


def test_specialty_tags_rx_sun_compare_and_unsupported_guardrails() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)

    # Derived real specialty tags exist in catalog
    clip_ons = cat.search(
        SearchCatalogInput(classification="eyeframe", specialty_tags=["clip_on_switch"])
    )
    assert clip_ons.total_matching >= 4
    assert all("clip_on_switch" in p.specialty_tags for p in clip_ons.products)

    # Rx+Sun comparison returns all 3 real strategies
    cart_engine.set_prescription(
        "s-sun",
        PrescriptionProfile(sph_right=-4.5, sph_left=-4.25, pd_mm=63.0),
    )
    comp = cart_engine.compare_rx_sun_options("s-sun")
    strategies = {o.strategy for o in comp.options}
    assert strategies == {"clip_on_switch", "photochromic", "two_pair"}
    assert comp.recommended_strategy == "clip_on_switch"

    # Honest guardrails catch unsupported categories without false positives;
    # Kids and Contact Lenses are now supported via live Lenskart scraping.
    assert detect_unsupported_category("Need glasses for my 7 year old kid") is None
    assert detect_unsupported_category("Daily disposable contact lenses") is None

    swim = detect_unsupported_category("Looking for prescription swimming goggles")
    assert swim is not None and swim["category"] == "swimming_goggles"

    safety = detect_unsupported_category("Do you sell ANSI Z87.1 safety goggles?")
    assert safety is not None and safety["category"] == "ansi_safety"

    assert detect_unsupported_category("Lightweight black square eyeglasses under 3000") is None


def test_frame_weight_estimates_and_cart_toggle_remove() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)

    # Every loaded SKU has a deterministic positive weight estimate and valid tier
    valid_tiers = {"Featherlight", "Lightweight", "Balanced", "Substantial"}
    for p in cat.products_by_id.values():
        assert p.estimated_weight_g is not None and p.estimated_weight_g >= 8.0
        assert p.weight_tier in valid_tiers

    # Featherlight titanium/TR90 eyeframes should weigh less than full-rim acetate sunglasses
    tr90_eye = next(
        p
        for p in cat.products_by_id.values()
        if p.classification == "eyeframe" and p.frame_material == "TR90"
    )
    acetate_sun = next(
        p
        for p in cat.products_by_id.values()
        if p.classification == "sunglasses" and "Acetate" in p.frame_material
    )
    assert tr90_eye.estimated_weight_g < acetate_sun.estimated_weight_g

    # Adding and then removing a product cleanly empties the cart line
    ok, _msg, cart_added = cart_engine.add_direct_item("s-toggle", tr90_eye.product_id)
    assert ok and len(cart_added.lines) == 1
    line_id = cart_added.lines[0].cart_line_id

    ok_rm, _msg_rm, cart_removed = cart_engine.remove_line_item("s-toggle", line_id)
    assert ok_rm and len(cart_removed.lines) == 0 and cart_removed.total_quantity == 0


def test_pediatric_warning_clears_on_age_change_and_flags_adult_cart() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)

    ocr_note = "PD was not listed on the prescription — pre-filled 62.0mm from your Selfie Fit scan."
    child_rx = PrescriptionProfile(
        sph_right=-1.5,
        sph_left=-1.5,
        pd_mm=62.0,
        patient_age_group="child",
        warnings=[ocr_note],
    )
    validated_child, child_checks = validate_prescription(child_rx)
    assert any(c.rule == "rx_pediatric" and c.status == "warn" for c in child_checks)
    assert any("Child/pediatric profile selected" in w for w in validated_child.warnings)
    assert ocr_note in validated_child.warnings

    # Applying child Rx onto an adult catalog frame emits a Pediatric Sizing Advisory check
    any_eye = next(p for p in cat.products_by_id.values() if p.classification == "eyeframe")
    cart_engine.add_direct_item("s-ped", any_eye.product_id)
    cart_with_child = cart_engine.set_prescription("s-ped", validated_child)
    assert any(
        c.rule == "pediatric_fit" and c.status == "warn"
        for c in cart_with_child.lines[0].checks
    )

    # Switching back to adult clears the stale pediatric warning while keeping genuine OCR notes
    adult_rx = validated_child.model_copy(update={"patient_age_group": "adult"})
    validated_adult, adult_checks = validate_prescription(adult_rx)
    assert not any(c.rule == "rx_pediatric" for c in adult_checks)
    assert not any("Child/pediatric profile selected" in w for w in validated_adult.warnings)
    assert ocr_note in validated_adult.warnings

    # Structured guardrail helper still resolves unsupported categories like swimming_goggles
    guardrail = get_unsupported_category_guardrail("swimming_goggles")
    assert guardrail is not None and guardrail["category"] == "swimming_goggles"


def test_ranking_adapts_to_pd_activity_and_avoids_placeholders() -> None:
    cat = _make_offline_catalog()
    assert len(cat.placeholder_image_urls) >= 1

    # Narrow PD (56.5mm) vs Wide PD (67mm) under same sports_active query must shift top results
    narrow_rx = PrescriptionProfile(
        sph_right=0.0, sph_left=-1.5, pd_mm=56.5, activity_use="sports_active"
    )
    wide_rx = PrescriptionProfile(
        sph_right=0.0, sph_left=-1.5, pd_mm=67.0, activity_use="sports_active"
    )
    narrow_res = cat.search(
        SearchCatalogInput(
            query="sports active eyeglasses",
            classification="eyeframe",
            specialty_tags=["sports_active"],
            prescription=narrow_rx,
            top_k=6,
        )
    )
    wide_res = cat.search(
        SearchCatalogInput(
            query="sports active eyeglasses",
            classification="eyeframe",
            specialty_tags=["sports_active"],
            prescription=wide_rx,
            top_k=6,
        )
    )
    assert [p.product_id for p in narrow_res.products] != [p.product_id for p in wide_res.products]
    assert narrow_res.products[0].frame_size in {"Extra Narrow", "Narrow"}
    assert wide_res.products[0].frame_size in {"Wide", "Extra Wide"}

    # No recycled placeholder images or duplicate images in top-6 sports picks, and no >6000 outlier at #1
    for res in (narrow_res, wide_res):
        imgs = [p.image_url for p in res.products if p.image_url]
        assert len(imgs) == len(set(imgs))
        assert all(url not in cat.placeholder_image_urls for url in imgs)
        assert res.products[0].lenskart_price <= 6000.0

    # Different activities (sports_active vs screen_office) produce distinct recommendations
    screen_rx = PrescriptionProfile(
        sph_right=-1.5,
        sph_left=-1.5,
        pd_mm=62.0,
        activity_use="screen_office",
        lens_preference="blue_cut",
    )
    screen_res = cat.search(
        SearchCatalogInput(
            query="eyeglasses",
            classification="eyeframe",
            prescription=screen_rx,
            top_k=6,
        )
    )
    sports_med_res = cat.search(
        SearchCatalogInput(
            query="eyeglasses",
            classification="eyeframe",
            prescription=PrescriptionProfile(
                sph_right=-1.5, sph_left=-1.5, pd_mm=62.0, activity_use="sports_active"
            ),
            top_k=6,
        )
    )
    assert [p.product_id for p in screen_res.products] != [p.product_id for p in sports_med_res.products]


def test_similar_options_backfill_under_five_without_relaxing_prescription() -> None:
    cat = _make_offline_catalog()

    # 1. Exact user scenario: lightweight black half-rim under ₹2,500 has 1 exact hit -> backfills 4 similar (total 5)
    sparse = cat.search(
        SearchCatalogInput(
            query="lightweight black half-rim coding glasses",
            classification="eyeframe",
            frame_types=["Half Rim"],
            frame_colors=["Black"],
            lightweight_only=True,
            max_price=2500.0,
            top_k=6,
        )
    )
    assert sparse.total_matching == 1
    assert len(sparse.products) == 1
    assert sparse.products[0].is_similar_option is False
    assert len(sparse.similar_products) == 4
    assert len(sparse.products) + len(sparse.similar_products) == 5
    exact_ids = {p.product_id for p in sparse.products}
    assert all(
        sp.is_similar_option
        and bool(sp.similar_reason)
        and sp.classification == "eyeframe"
        and sp.product_id not in exact_ids
        for sp in sparse.similar_products
    )

    # 2. High-Rx & progressive searches NEVER relax optical safety (no Rimless, keep progressive_friendly & eyeframe)
    high_prog_rx = PrescriptionProfile(
        sph_right=-5.5,
        sph_left=-5.25,
        add_right=2.0,
        add_left=2.0,
        pd_mm=63.0,
        rx_type="progressive",
    )
    rx_sparse = cat.search(
        SearchCatalogInput(
            query="lightweight black rimless progressive glasses",
            classification="eyeframe",
            frame_types=["Rimless"],
            frame_colors=["Black"],
            lightweight_only=True,
            specialty_tags=["progressive_friendly"],
            max_price=1500.0,
            prescription=high_prog_rx,
            top_k=6,
        )
    )
    assert rx_sparse.total_matching == 0
    assert len(rx_sparse.similar_products) == 5
    assert all(
        sp.is_similar_option
        and sp.classification == "eyeframe"
        and sp.frame_type != "Rimless"
        and "progressive_friendly" in sp.specialty_tags
        for sp in rx_sparse.similar_products
    )

    # 3. Searches with >= 5 exact matches do NOT attach similar_products
    plenty = cat.search(
        SearchCatalogInput(
            query="black eyeglasses",
            classification="eyeframe",
            frame_colors=["Black"],
            top_k=6,
        )
    )
    assert len(plenty.products) >= 5
    assert plenty.similar_products == []

    # 4. Agent wiring merges exact + similar into ChatResponse.candidates (total = 5) and keeps grounding valid
    cart_engine = CartVerifierEngine(cat)
    mock_bedrock = MagicMock()
    exact_id = sparse.products[0].product_id
    sim_id = sparse.similar_products[0].product_id
    mock_bedrock.converse.side_effect = [
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-search",
                                "name": "search_catalog",
                                "input": {
                                    "query": "lightweight black half-rim coding glasses",
                                    "classification": "eyeframe",
                                    "frame_types": ["Half Rim"],
                                    "frame_colors": ["Black"],
                                    "lightweight_only": True,
                                    "max_price": 2500.0,
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-cart",
                                "name": "set_cart_item",
                                "input": {
                                    "product_id": exact_id,
                                    "slot_label": "Coding Eyeglasses",
                                    "classification": "eyeframe",
                                    "max_total_budget": 3000.0,
                                    "requires_blue_cut": True,
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "text": (
                                f"Added exact match {exact_id} with Blu lenses, plus 4 similar frame "
                                f"alternatives like {sim_id} in the picker."
                            )
                        }
                    ],
                }
            }
        },
    ]
    agent = EyewearShoppingAgent(cat, cart_engine, mock_bedrock)
    chat_resp = agent.run_turn(
        ChatRequest(
            session_id="s-sim",
            message="Find lightweight black half-rim coding glasses with blue-cut under 3000",
        )
    )
    assert chat_resp.grounding_verified is True
    assert len(chat_resp.candidates) == 5
    assert chat_resp.candidates[0].product_id == exact_id
    assert chat_resp.candidates[0].is_similar_option is False
    assert sum(1 for c in chat_resp.candidates if c.is_similar_option) == 4


def test_live_kids_and_contact_lenses_rx_only_mode() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)

    # 1. Normalize a live Lenskart Hooper Kids frame & verify Polycarbonate safety + pediatric PASS
    raw_kid = {
        "id": "204382",
        "searchProductName": "Pink Full Rim Rectangle Hooper Flex HP E15084M Eyeglasses",
        "brand_name": "Hooper",
        "model_name": "HP E15084M",
        "size": "5-8 yrs",
        "width": "121 mm",
        "frameColor": "Pink",
        "gender": "Girls",
        "image_url": "https://static5.lenskart.com/sample-kid.jpg",
        "product_url": "https://www.lenskart.com/hooper-hp-e15084m.html",
        "prices": [
            {"name": "Market Price", "currency_code": "INR", "price": 1000},
            {"name": "Sales Price", "currency_code": "INR", "price": 800},
        ],
        "hashtagList": [
            {"name": "Rectangle", "property": "frame_shape_id"},
            {"name": "Full Rim", "property": "frametype_id"},
        ],
        "purchaseCount": 87000,
        "avgRating": 4.85,
        "qty": 500,
    }
    kid_prod = normalize_live_kids_product(raw_kid, category_hint="5-8 yrs")
    assert kid_prod is not None
    assert kid_prod.source == "live_lenskart"
    assert kid_prod.age_group == "5-8 yrs"
    assert kid_prod.frame_width_mm == 121.0
    assert "kids_pediatric" in kid_prod.specialty_tags

    cat.register_live_products([kid_prod])
    assert len(cat.products_by_id) == 757  # CSV catalog untouched
    assert cat.get_product("204382") is not None

    child_rx = PrescriptionProfile(
        sph_right=-1.75, sph_left=-1.5, pd_mm=52.0, patient_age_group="child"
    )
    cart_engine.set_prescription("s-kids", child_rx)
    ok_k, _mk, kids_cart = cart_engine.add_or_replace_slot(
        session_id="s-kids",
        product_id="204382",
        constraints=CartConstraints(slot_label="Kids School Glasses", classification="eyeframe"),
    )
    assert ok_k
    assert kids_cart.lines[0].lens_package.lens_material == "Polycarbonate"
    assert any(c.rule == "pediatric_fit" and c.status == "pass" for c in kids_cart.lines[0].checks)

    # 2. Normalize live Contact Lenses (Toric & Spherical) and verify Contact Lenses mode ignores face photos
    raw_toric = {
        "id": "135218",
        "brand_name": "Aqualens",
        "model_name": "Aqualens Toric Monthly Disposable 24Hrs",
        "classification": "contact_lens",
        "image_url": "https://static5.lenskart.com/sample-toric.png",
        "product_url": "https://www.lenskart.com/aqualens-24h-toric.html",
        "prices": [
            {"name": "Market Price", "currency_code": "INR", "price": 1100},
            {"name": "Sales Price", "currency_code": "INR", "price": 1099},
        ],
        "specifications": [
            {
                "name": "general",
                "items": [
                    {"name": "Packaging", "value": "3 Lens per Box"},
                    {"name": "Usage Duration", "value": "24H"},
                ],
            }
        ],
        "hashtagList": [
            {"name": "Monthly Disposable", "property": "contact_disposable_type"},
            {"name": "3 Lens per Box", "property": "contact_packaging"},
        ],
        "qty": 200,
    }
    toric_prod = normalize_live_contact_lens(raw_toric, category_key="toric")
    assert toric_prod is not None
    assert toric_prod.classification == "contact_lens"
    assert toric_prod.cl_pack_size == "3 Lens per Box"
    assert toric_prod.cl_disposability == "Monthly Disposable"
    assert "contact_toric" in toric_prod.specialty_tags

    mock_scraper = MagicMock(spec=LiveLenskartScraper)
    from backend.app.contracts import SearchCatalogResult

    mock_scraper.search_contact_lenses.return_value = SearchCatalogResult(
        ok=True,
        total_matching=1,
        products=[toric_prod],
        applied_filters={"source": "live_lenskart", "section": "contact_lenses", "lens_type": "toric"},
    )
    mock_bedrock = MagicMock()
    mock_bedrock.converse.side_effect = [
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-live-cl",
                                "name": "search_live_lenskart",
                                "input": {
                                    "section": "contact_lenses",
                                    "lens_type": "toric",
                                    "query": "monthly toric contact lenses",
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-cl-cart",
                                "name": "set_cart_item",
                                "input": {
                                    "product_id": "135218",
                                    "slot_label": "Monthly Toric Contacts",
                                    "classification": "contact_lens",
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"text": "Added Aqualens Toric Monthly Disposable 24Hrs (135218) for ₹1,099."}
                    ],
                }
            }
        },
    ]

    agent = EyewearShoppingAgent(cat, cart_engine, mock_bedrock, live_scraper=mock_scraper)
    dummy_face = build_face_fit_profile(face_shape="Round", skin_tone="Brown", pd_mm=63.0)
    astig_rx = PrescriptionProfile(
        sph_right=-2.25, cyl_right=-1.25, axis_right=180, sph_left=-2.0
    )
    cl_resp = agent.run_turn(
        ChatRequest(
            session_id="s-cl-only",
            message="Find monthly toric contact lenses for my astigmatism",
            mode="contact_lenses",
            face_profile=dummy_face,
            prescription=astig_rx,
        )
    )
    # Contact Lenses mode MUST ignore face_profile completely
    assert cart_engine.get_state("s-cl-only").face_profile is None
    assert not any(t.step == "face_profile" for t in cl_resp.trace)
    assert len(cl_resp.cart.lines) == 1
    cl_line = cl_resp.cart.lines[0]
    assert cl_line.product.classification == "contact_lens"
    assert cl_line.lens_package.addon_price == 0.0
    assert cl_line.unit_total == 1099.0
    assert any(c.rule == "cl_toric_match" and c.status == "pass" for c in cl_line.checks)
    assert not any(c.rule in {"face_fit", "pd_fit"} for c in cl_line.checks)


def test_front_side_image_orientation_normalized() -> None:
    cat = _make_offline_catalog()

    # Known swapped SKU (LA E13255-C5): source CSV had angled shot g_9990_3 as image_url
    # and straight-on front shot g_9989_2 as side_image_url; catalog must normalize to front-first.
    swapped = cat.products_by_id["SYN-Pf5f6aa2a954e4aa4"]
    assert swapped.image_url.endswith("_g_9989_2.jpg")
    assert swapped.side_image_url is not None and swapped.side_image_url.endswith("_g_9990_3.jpg")

    # Known normal SKU (Vincent Chase VC E18873) must remain untouched.
    normal = next(
        p for p in cat.products_by_id.values() if "vc-e18873" in p.image_url.lower()
    )
    assert "dsc0543" in normal.image_url.lower()
    assert normal.side_image_url is not None and "dsc0544" in normal.side_image_url.lower()


def test_thinking_steps_streamed_live_with_reasoning() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)
    sample_frame = next(
        p for p in cat.products_by_id.values() if p.classification == "eyeframe"
    )

    mock_bedrock = MagicMock()
    mock_bedrock.converse.side_effect = [
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"text": "Checking lightweight black eyeframes first."},
                        {
                            "toolUse": {
                                "toolUseId": "tu-search-1",
                                "name": "search_catalog",
                                "input": {
                                    "query": "lightweight black eyeglasses",
                                    "classification": "eyeframe",
                                    "frame_colors": ["Black"],
                                    "max_price": 2500.0,
                                },
                            }
                        },
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-cart-1",
                                "name": "set_cart_item",
                                "input": {
                                    "product_id": sample_frame.product_id,
                                    "slot_label": "Primary Eyeglasses",
                                    "classification": "eyeframe",
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"text": f"Picked {sample_frame.product_name} ({sample_frame.product_id})."}
                    ],
                }
            }
        },
    ]

    streamed_steps: list[str] = []
    streamed_statuses: list[str] = []
    agent = EyewearShoppingAgent(cat, cart_engine, mock_bedrock)
    resp = agent.run_turn(
        ChatRequest(
            session_id="s-think",
            message="Find lightweight black eyeglasses under 2500",
            mode="eyewear",
        ),
        on_status=streamed_statuses.append,
        on_step=lambda s: streamed_steps.append(s.step),
    )

    assert streamed_steps == [t.step for t in resp.trace]
    assert streamed_steps[0] == "intent"
    assert "thinking" in streamed_steps
    assert "search_catalog" in streamed_steps
    assert "set_cart_item" in streamed_steps
    assert streamed_steps[-1] == "response"
    thinking_step = next(t for t in resp.trace if t.step == "thinking")
    assert "Checking lightweight black eyeframes first." in thinking_step.detail
    assert len(streamed_statuses) >= 2


def test_live_specialty_scraping_and_multi_guardrail() -> None:
    cat = _make_offline_catalog()
    cart_engine = CartVerifierEngine(cat)

    # 1. Plain non-Rx swimming/safety queries do NOT trip unsupported guardrails,
    #    while prescription swim + ANSI Z87.1 triggers BOTH guardrails together.
    assert detect_unsupported_categories("Show me swimming goggles") == []
    assert detect_unsupported_categories("Show me safety goggles") == []
    both = detect_unsupported_categories(
        "Do you have prescription swimming goggles or ANSI Z87.1 industrial safety goggles?"
    )
    assert {g["category"] for g in both} == {"swimming_goggles", "ansi_safety"}
    assert all(g.get("live_specialty_category") for g in both)

    # 2. Live specialty normalizer tags non-power plano swim & safety goggles cleanly
    raw_swim = {
        "id": "207980",
        "brand_name": "Lenskart Boost Online",
        "model_name": "LKB S15546",
        "searchProductName": "Navy Blue Full Rim Round Lenskart Boost Sports LKB S15546 Swimming Goggles",
        "classification": "non_power_reading",
        "size": "Medium",
        "width": "135 mm",
        "frameColor": "Blue",
        "gender": "Unisex",
        "image_url": "https://static5.lenskart.com/swim-plano.jpg",
        "product_url": "https://www.lenskart.com/lenskart-boost-lkb-s15546-c1-swimming-goggles.html",
        "prices": [
            {"name": "Market Price", "currency_code": "INR", "price": 1500},
            {"name": "Sales Price", "currency_code": "INR", "price": 500},
        ],
        "qty": 50,
    }
    raw_safety = {
        "id": "141212",
        "brand_name": "Lenskart Safety Goggles",
        "model_name": "L E13335",
        "searchProductName": "Black Transparent Half Rim Square Size-150 Lenskart Safety Goggles L E13335-C1",
        "classification": "non_power_reading",
        "size": "Wide",
        "frameColor": "Transparent",
        "gender": "Unisex",
        "image_url": "https://static5.lenskart.com/safety.jpg",
        "product_url": "https://www.lenskart.com/safety-goggles.html",
        "prices": [
            {"name": "Market Price", "currency_code": "INR", "price": 1000},
            {"name": "Sales Price", "currency_code": "INR", "price": 500},
        ],
        "qty": 25,
    }

    swim_prod = normalize_live_specialty_product(raw_swim, category_key="swimming_goggles")
    safety_prod = normalize_live_specialty_product(raw_safety, category_key="safety_goggles")
    assert swim_prod is not None and "swimming_goggles" in swim_prod.specialty_tags
    assert "non_power_plano" in swim_prod.specialty_tags
    assert "computer_blu" not in swim_prod.specialty_tags
    assert safety_prod is not None and "safety_goggles" in safety_prod.specialty_tags

    # Adding a pre-fitted/plano live specialty SKU pairs ₹0 pre-fitted lenses (not Rx add-ons)
    cat.register_live_products([swim_prod, safety_prod])
    cart_engine.set_prescription("s-spec", PrescriptionProfile(sph_right=-5.0, sph_left=-5.0))
    ok, _msg, spec_cart = cart_engine.add_direct_item("s-spec", "207980")
    assert ok and spec_cart.lines[0].lens_package.code == "PREFITTED_NON_RX"
    assert spec_cart.lines[0].lens_package.addon_price == 0.0
    assert spec_cart.lines[0].unit_total == 500.0

    # 3. LiveLenskartScraper.search_specialty interleaves multi-category hits & supports dynamic search fallback
    scraper = LiveLenskartScraper()
    def _fake_fetch(cid: int, page_size: int = 24, page: int = 0) -> list[dict]:
        if cid == 7477:
            return [raw_swim]
        if cid == 8413:
            return [raw_safety]
        if cid == 99999:
            return [raw_safety]
        return []

    scraper._fetch_category_raw = _fake_fetch  # type: ignore[method-assign]
    scraper._resolve_live_search_category_id = lambda q: 99999  # type: ignore[method-assign]

    multi = scraper.search_specialty(
        query="Do you have prescription swimming goggles or ANSI Z87.1 industrial safety goggles?"
    )
    assert {p.product_id for p in multi.products} == {"207980", "141212"}
    assert set(multi.applied_filters["specialty_categories"]) == {"swimming_goggles", "safety_goggles"}

    dyn = scraper.search_specialty(query="night driving yellow lens glasses")
    assert len(dyn.products) == 1 and dyn.products[0].product_id == "141212"

    # 4. Agent invokes search_live_lenskart(section="specialty") and emits both guardrails + live hits
    mock_bedrock = MagicMock()
    mock_bedrock.converse.side_effect = [
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tu-live-spec",
                                "name": "search_live_lenskart",
                                "input": {
                                    "section": "specialty",
                                    "specialty_category": "auto",
                                    "query": "swimming goggles safety goggles",
                                },
                            }
                        }
                    ],
                }
            }
        },
        {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "text": (
                                "Live Lenskart does not carry prescription swimming goggles or ANSI Z87.1 "
                                "industrial safety goggles, but we found live non-Rx Lenskart Boost Swimming "
                                "Goggles (207980, ₹500) and general Lenskart Safety Goggles (141212, ₹500)."
                            )
                        }
                    ],
                }
            }
        },
    ]
    agent = EyewearShoppingAgent(cat, cart_engine, mock_bedrock, live_scraper=scraper)
    resp = agent.run_turn(
        ChatRequest(
            session_id="s-spec-agent",
            message="Do you have prescription swimming goggles or ANSI Z87.1 industrial safety goggles?",
            mode="eyewear",
        )
    )
    assert resp.grounding_verified is True
    assert {c.product_id for c in resp.candidates} == {"207980", "141212"}
    guardrail_steps = [t for t in resp.trace if t.step == "capability_guardrail"]
    assert len(guardrail_steps) == 2
    assert any(t.step == "search_live_lenskart" for t in resp.trace)


if __name__ == "__main__":
    test_catalog_loads_real_lenskart_products_and_capabilities()
    test_near_miss_surfaces_when_budget_is_too_tight()
    test_deterministic_cart_high_rx_and_budget_auto_repair()
    test_rejects_hallucinated_sku()
    test_prescription_validation_and_ocr_selfie_pd_merge()
    test_rx_compatibility_thickness_and_auto_filter()
    test_specialty_tags_rx_sun_compare_and_unsupported_guardrails()
    test_frame_weight_estimates_and_cart_toggle_remove()
    test_pediatric_warning_clears_on_age_change_and_flags_adult_cart()
    test_ranking_adapts_to_pd_activity_and_avoids_placeholders()
    test_similar_options_backfill_under_five_without_relaxing_prescription()
    test_live_kids_and_contact_lenses_rx_only_mode()
    test_front_side_image_orientation_normalized()
    test_thinking_steps_streamed_live_with_reasoning()
    test_live_specialty_scraping_and_multi_guardrail()
    print("All deterministic catalog, optical compatibility & cart-verifier tests passed!")
