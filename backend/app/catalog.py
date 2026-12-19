"""S3-backed confidential catalog loader, SQLite + FTS5 + Titan Embed v2 hybrid search,
and cohort purchase intelligence engine."""

from __future__ import annotations

import collections
import csv
import io
import logging
import math
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from .config import settings
from .contracts import (
    CatalogCapabilities,
    CustomerSample,
    EyewearProduct,
    FaceFitProfile,
    PrescriptionProfile,
    SearchCatalogInput,
    SearchCatalogResult,
)
from .eyewear_rules import (
    IMPACT_RESISTANT_MATERIALS,
    LIGHTWEIGHT_MATERIALS,
    SPECIALTY_TAG_LABELS,
    UNSUPPORTED_CATEGORIES,
    derive_specialty_tags,
    estimate_frame_weight,
    extract_rx_metrics,
    normalize_brand_family,
    normalize_color,
)
from .image_orientation import normalize_front_side_images
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)

MIN_SEARCH_OPTIONS = 5
# Prescription & optical-lens specialty tags are never relaxed for similar options.
RX_LOCKED_SPECIALTY_TAGS: frozenset[str] = frozenset(
    {"progressive_friendly", "high_rx_friendly", "polarized_sun", "clip_on_switch"}
)


def _to_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(val: str | None, default: int = 0) -> int:
    f = _to_float(val)
    return int(round(f)) if f is not None else default


class CatalogEngine:
    def __init__(self, bedrock: BedrockClient) -> None:
        self.bedrock = bedrock
        self.cache_dir = Path(settings.data_cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.cache_dir / "catalog.db"
        self.conn: sqlite3.Connection | None = None

        self.products_by_id: dict[str, EyewearProduct] = {}
        self.live_products_by_id: dict[str, EyewearProduct] = {}
        self.product_ids_ordered: list[str] = []
        self.placeholder_image_urls: set[str] = set()
        self.embeddings: np.ndarray | None = None
        self.query_embed_cache: dict[str, np.ndarray] = {}

        # Cohort purchase stats from the 10,471 real purchase rows:
        # product_id -> counter dicts for face_shape, skin_tone, proportion, vision, pd_band
        self.cohort_stats: dict[str, dict[str, collections.Counter[str]]] = {}
        self.customer_samples: list[CustomerSample] = []
        self.customers_by_id: dict[str, CustomerSample] = {}
        self.total_purchases: int = 0
        self.total_customers: int = 0
        self.capabilities: CatalogCapabilities | None = None

    def initialize(self) -> None:
        zip_path = self._ensure_dataset_zip()
        self._load_and_index(zip_path)
        self._load_or_build_embeddings()
        logger.info(
            "CatalogEngine ready: %d products, %d purchases, %d customers, embeddings=%s",
            len(self.products_by_id),
            self.total_purchases,
            self.total_customers,
            self.embeddings.shape if self.embeddings is not None else None,
        )

    def _ensure_dataset_zip(self) -> Path:
        local_path = Path(settings.local_dataset_zip)
        if local_path.exists():
            logger.info("Using local dataset zip: %s", local_path)
            return local_path

        cached_zip = self.cache_dir / settings.s3_dataset_key
        if cached_zip.exists():
            logger.info("Using cached S3 dataset zip: %s", cached_zip)
            return cached_zip

        logger.info(
            "Downloading confidential dataset from s3://%s/%s",
            settings.s3_bucket,
            settings.s3_dataset_key,
        )
        self.bedrock.s3.download_file(
            settings.s3_bucket, settings.s3_dataset_key, str(cached_zip)
        )
        return cached_zip

    def _load_and_index(self, dataset_path: Path) -> None:
        self.total_purchases = 0
        purchase_counts: collections.Counter[str] = collections.Counter()
        raw_products: dict[str, dict[str, str]] = {}
        cohort_stats: dict[str, dict[str, collections.Counter[str]]] = {}
        customer_rows: dict[str, dict[str, Any]] = {}
        customer_purchase_counts: collections.Counter[str] = collections.Counter()

        def _iter_rows():
            if dataset_path.suffix.lower() == ".csv":
                with dataset_path.open("r", encoding="utf-8-sig", newline="") as f:
                    yield from csv.DictReader(f)
            else:
                with zipfile.ZipFile(dataset_path) as zf:
                    csv_name = next(
                        n
                        for n in zf.namelist()
                        if n.endswith(".csv") and not n.startswith("__MACOSX")
                    )
                    with zf.open(csv_name) as f:
                        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

        for row in _iter_rows():
            self.total_purchases += 1
            pid = (row.get("product_id") or "").strip()
            cid = (row.get("customer_id") or "").strip()
            if not pid:
                continue
            purchase_counts[pid] += 1
            if cid:
                customer_purchase_counts[cid] += 1

            if pid not in raw_products:
                raw_products[pid] = row
            else:
                # Prefer rows with complete mm dimensions if earlier row lacked them
                if not raw_products[pid].get("catalog_frame_width_mm") and row.get(
                    "catalog_frame_width_mm"
                ):
                    raw_products[pid] = row

            stats = cohort_stats.setdefault(
                pid,
                {
                    "face_shape": collections.Counter(),
                    "skin_tone": collections.Counter(),
                    "face_proportion": collections.Counter(),
                    "vision": collections.Counter(),
                    "pd_band": collections.Counter(),
                    "gender": collections.Counter(),
                },
            )
            if row.get("face_shape"):
                stats["face_shape"][row["face_shape"].strip()] += 1
            if row.get("skin_tone"):
                stats["skin_tone"][row["skin_tone"].strip()] += 1
            if row.get("face_proportion"):
                stats["face_proportion"][row["face_proportion"].strip()] += 1
            if row.get("vision"):
                stats["vision"][row["vision"].strip()] += 1
            if row.get("pd_band"):
                stats["pd_band"][row["pd_band"].strip()] += 1
            if row.get("customer_gender"):
                stats["gender"][row["customer_gender"].strip()] += 1

            if cid and cid not in customer_rows:
                customer_rows[cid] = row

        self.total_customers = len(customer_rows)
        self.cohort_stats = cohort_stats

        # Build normalized EyewearProduct objects
        products: list[EyewearProduct] = []
        for pid, r in sorted(raw_products.items()):
            market_price = _to_float(r.get("market_price")) or 0.0
            lenskart_price = _to_float(r.get("lenskart_price")) or market_price
            discount_pct = (
                round(max(0.0, (market_price - lenskart_price) / market_price * 100.0), 1)
                if market_price > 0
                else 0.0
            )
            raw_color = (r.get("frame_color") or "").strip()
            norm_color = normalize_color(raw_color, r.get("product_name", ""))
            brand_name = (r.get("brand_name") or "").strip()
            front_image_url, side_image_url = normalize_front_side_images(
                pid, r.get("image_url"), r.get("side_image_url")
            )
            product = EyewearProduct(
                product_id=pid,
                product_name=(r.get("product_name") or "").strip(),
                brand_name=brand_name,
                brand_family=normalize_brand_family(brand_name),
                collection_group=(r.get("collection_group") or "").strip() or None,
                classification=(r.get("classification") or "eyeframe").strip(),  # type: ignore[arg-type]
                product_gender=(r.get("product_gender") or "Unisex").strip(),
                frame_shape=(r.get("frame_shape") or "").strip(),
                frame_type=(r.get("frame_type") or "").strip(),
                frame_material=(r.get("frame_material") or "").strip(),
                temple_material=(r.get("temple_material") or "").strip() or None,
                frame_color=raw_color or norm_color,
                normalized_color=norm_color,
                frame_size=(r.get("frame_size") or "").strip() or None,
                market_price=market_price,
                lenskart_price=lenskart_price,
                discount_pct=discount_pct,
                image_url=front_image_url,
                side_image_url=side_image_url,
                model_name=(r.get("model_name") or "").strip() or None,
                bridge_mm=_to_float(r.get("catalog_bridge_mm")),
                frame_width_mm=_to_float(r.get("catalog_frame_width_mm")),
                lens_width_mm=_to_float(r.get("catalog_lens_width_mm")),
                temple_length_mm=_to_float(r.get("catalog_temple_length_mm")),
                purchase_count=purchase_counts[pid],
            )
            est_weight_g, weight_tier = estimate_frame_weight(product)
            product = product.model_copy(
                update={
                    "specialty_tags": derive_specialty_tags(product),
                    "estimated_weight_g": est_weight_g,
                    "weight_tier": weight_tier,
                }
            )
            products.append(product)
            self.products_by_id[pid] = product

        self.product_ids_ordered = [p.product_id for p in products]

        # Identify recycled/placeholder image URLs shared across 3+ distinct SKUs
        img_counts = collections.Counter(p.image_url for p in products if p.image_url)
        self.placeholder_image_urls = {url for url, cnt in img_counts.items() if cnt >= 3}

        # Build curated diverse customer samples (cover every face_shape & vision tier)
        seen_buckets: set[tuple[str, str]] = set()
        samples: list[CustomerSample] = []
        for cid, r in customer_rows.items():
            sample = CustomerSample(
                customer_id=cid,
                customer_name=r["customer_name"].strip(),
                customer_gender=r["customer_gender"].strip(),
                age_years=_to_int(r.get("age_years"), 28),
                zone=r["zone"].strip(),
                face_shape=r["face_shape"].strip(),  # type: ignore[arg-type]
                skin_tone=r["skin_tone"].strip(),
                face_proportion=r["face_proportion"].strip(),  # type: ignore[arg-type]
                vision=r["vision"].strip(),
                astigmatism=r["astigmatism"].strip(),
                sph_right=_to_float(r.get("sph_right")) or 0.0,
                cyl_right=_to_float(r.get("cyl_right")) or 0.0,
                axis_right=_to_int(r.get("axis_right"), 0),
                sph_left=_to_float(r.get("sph_left")) or 0.0,
                cyl_left=_to_float(r.get("cyl_left")) or 0.0,
                axis_left=_to_int(r.get("axis_left"), 0),
                pd_mm=_to_float(r.get("pd_mm")) or 62.0,
                pd_band=r["pd_band"].strip(),
                past_purchases=customer_purchase_counts[cid],
            )
            self.customers_by_id[cid] = sample
            bucket = (sample.face_shape, sample.vision)
            if bucket not in seen_buckets and len(samples) < 15:
                seen_buckets.add(bucket)
                samples.append(sample)
        self.customer_samples = samples

        # Populate SQLite + FTS5
        if self.db_path.exists():
            self.db_path.unlink()
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE products (
                product_id TEXT PRIMARY KEY,
                product_name TEXT NOT NULL,
                brand_name TEXT NOT NULL,
                brand_family TEXT NOT NULL,
                collection_group TEXT,
                classification TEXT NOT NULL,
                product_gender TEXT NOT NULL,
                frame_shape TEXT NOT NULL,
                frame_type TEXT NOT NULL,
                frame_material TEXT NOT NULL,
                temple_material TEXT,
                frame_color TEXT NOT NULL,
                normalized_color TEXT NOT NULL,
                frame_size TEXT,
                market_price REAL NOT NULL,
                lenskart_price REAL NOT NULL,
                bridge_mm REAL,
                frame_width_mm REAL,
                lens_width_mm REAL,
                temple_length_mm REAL,
                purchase_count INTEGER NOT NULL,
                specialty_tags TEXT NOT NULL
            );
            CREATE INDEX idx_class ON products(classification);
            CREATE INDEX idx_shape ON products(frame_shape);
            CREATE INDEX idx_type ON products(frame_type);
            CREATE INDEX idx_color ON products(normalized_color);
            CREATE INDEX idx_price ON products(lenskart_price);
            CREATE INDEX idx_size ON products(frame_size);
            CREATE INDEX idx_brand ON products(brand_family);

            CREATE VIRTUAL TABLE products_fts USING fts5(
                product_id UNINDEXED,
                search_text
            );
            """
        )

        for p in products:
            tags_str = "," + ",".join(p.specialty_tags) + "," if p.specialty_tags else ""
            cur.execute(
                """
                INSERT INTO products VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    p.product_id,
                    p.product_name,
                    p.brand_name,
                    p.brand_family,
                    p.collection_group,
                    p.classification,
                    p.product_gender,
                    p.frame_shape,
                    p.frame_type,
                    p.frame_material,
                    p.temple_material,
                    p.frame_color,
                    p.normalized_color,
                    p.frame_size,
                    p.market_price,
                    p.lenskart_price,
                    p.bridge_mm,
                    p.frame_width_mm,
                    p.lens_width_mm,
                    p.temple_length_mm,
                    p.purchase_count,
                    tags_str,
                ),
            )
            cur.execute(
                "INSERT INTO products_fts VALUES (?, ?)",
                (p.product_id, self._build_search_doc(p)),
            )

        conn.commit()
        self.conn = conn

        # Auto-publish CatalogCapabilities (borrowed from NVIDIA blueprint)
        all_tags = sorted({t for p in products for t in p.specialty_tags})
        self.capabilities = CatalogCapabilities(
            product_count=len(products),
            purchase_count=self.total_purchases,
            customer_count=self.total_customers,
            classifications=sorted({p.classification for p in products}),
            frame_shapes=sorted({p.frame_shape for p in products if p.frame_shape}),
            frame_types=sorted({p.frame_type for p in products if p.frame_type}),
            frame_materials=sorted({p.frame_material for p in products if p.frame_material}),
            frame_sizes=sorted({p.frame_size for p in products if p.frame_size}),
            product_genders=sorted({p.product_gender for p in products if p.product_gender}),
            normalized_colors=sorted({p.normalized_color for p in products}),
            brand_families=sorted({p.brand_family for p in products}),
            specialty_tags=all_tags,
            unsupported_categories=[u["label"] for u in UNSUPPORTED_CATEGORIES],
            min_price=min(p.lenskart_price for p in products),
            max_price=max(p.lenskart_price for p in products),
            lightweight_materials=sorted(LIGHTWEIGHT_MATERIALS),
            products_with_mm_dimensions=sum(
                1 for p in products if p.frame_width_mm is not None
            ),
        )

    @staticmethod
    def _build_search_doc(p: EyewearProduct) -> str:
        light = "lightweight featherlight all-day comfort" if p.frame_material in LIGHTWEIGHT_MATERIALS else ""
        dims = (
            f"width {p.frame_width_mm:.0f}mm bridge {p.bridge_mm or 0:.0f}mm"
            if p.frame_width_mm
            else ""
        )
        spec_labels = " ".join(SPECIALTY_TAG_LABELS.get(t, t) for t in p.specialty_tags)
        return (
            f"{p.product_name} | Brand: {p.brand_name} ({p.brand_family}) | "
            f"Collection: {p.collection_group or ''} | Type: {p.classification} | "
            f"Shape: {p.frame_shape} | Rim: {p.frame_type} | "
            f"Material: {p.frame_material} {p.temple_material or ''} {light} | "
            f"Color: {p.frame_color} ({p.normalized_color}) | "
            f"Size: {p.frame_size or 'Standard'} | Gender: {p.product_gender} | "
            f"Price: INR {p.lenskart_price:.0f} | {dims} | {spec_labels}"
        )

    def _load_or_build_embeddings(self) -> None:
        cache_file = self.cache_dir / settings.s3_embeddings_key

        # 1. Try local cache first
        if not cache_file.exists():
            # 2. Try private S3 cache (instant startup on AWS App Runner)
            try:
                self.bedrock.s3.download_file(
                    settings.s3_bucket, settings.s3_embeddings_key, str(cache_file)
                )
                logger.info("Downloaded precomputed embeddings from S3")
            except Exception:
                logger.info("No precomputed embeddings in S3 yet; generating with Titan Embed v2")

        if cache_file.exists():
            data = np.load(cache_file, allow_pickle=False)
            saved_ids = list(data["product_ids"])
            if saved_ids == self.product_ids_ordered:
                self.embeddings = data["embeddings"].astype(np.float32)
                return

        # Compute fresh embeddings via Bedrock Titan Embed v2
        docs = [self._build_search_doc(self.products_by_id[pid]) for pid in self.product_ids_ordered]
        vecs = self.bedrock.embed_batch(docs, max_workers=12)
        self.embeddings = vecs
        np.savez_compressed(
            cache_file,
            product_ids=np.array(self.product_ids_ordered),
            embeddings=vecs,
        )
        # Best-effort upload back to private S3 so future App Runner starts are instant
        try:
            self.bedrock.s3.upload_file(
                str(cache_file), settings.s3_bucket, settings.s3_embeddings_key
            )
            logger.info("Uploaded precomputed embeddings to S3")
        except Exception as exc:
            logger.warning("Could not upload embeddings cache to S3: %s", exc)

    def _embed_query(self, query: str) -> np.ndarray | None:
        q = query.strip().lower()
        if not q or self.embeddings is None:
            return None
        if q not in self.query_embed_cache:
            try:
                self.query_embed_cache[q] = self.bedrock.embed_text(q)
            except Exception as exc:
                logger.warning("Query embedding failed (%s); falling back to FTS5+SQL", exc)
                return None
        return self.query_embed_cache[q]

    def register_live_products(self, products: list[EyewearProduct]) -> None:
        """Register live-scraped Lenskart products so cart verification & UI actions resolve them deterministically."""
        for p in products:
            self.live_products_by_id[p.product_id] = p

    def get_live_products(self, *, section: str | None = None) -> list[EyewearProduct]:
        items = list(self.live_products_by_id.values())
        if section == "contact_lenses":
            return [p for p in items if p.classification == "contact_lens"]
        if section == "kids":
            return [p for p in items if "kids_pediatric" in p.specialty_tags or p.product_gender.startswith("Kids")]
        return items

    def get_product(self, product_id: str) -> EyewearProduct | None:
        return self.products_by_id.get(product_id) or self.live_products_by_id.get(product_id)

    def get_customer(self, customer_id: str) -> CustomerSample | None:
        return self.customers_by_id.get(customer_id)

    def cohort_fit_for_product(
        self, product_id: str, face_profile: FaceFitProfile | None
    ) -> tuple[int, str | None]:
        if face_profile is None:
            return 0, None
        stats = self.cohort_stats.get(product_id)
        if not stats:
            return 0, None
        fs_count = stats["face_shape"].get(face_profile.face_shape, 0)
        prop_count = stats["face_proportion"].get(face_profile.face_proportion, 0)
        tone_count = stats["skin_tone"].get(face_profile.skin_tone, 0)
        if fs_count > 0:
            parts = [f"{fs_count} buyers with {face_profile.face_shape} face"]
            if prop_count > 0:
                parts.append(f"{prop_count} {face_profile.face_proportion}")
            if tone_count > 0:
                parts.append(f"{tone_count} {face_profile.skin_tone} tone")
            return fs_count, "Historical cohort fit: " + " · ".join(parts)
        return 0, None

    def _query_sql_ids(
        self,
        req: SearchCatalogInput,
        *,
        ignore_price: bool = False,
        ignore_color: bool = False,
        ignore_size: bool = False,
        ignore_rx_filter: bool = False,
        ignore_frame_types: bool = False,
        ignore_lightweight: bool = False,
        ignore_materials: bool = False,
        ignore_shapes: bool = False,
        ignore_brands: bool = False,
        ignore_genders: bool = False,
        relax_soft_specialty_tags: bool = False,
        strict_rx_similar_safety: bool = False,
    ) -> list[str]:
        assert self.conn is not None
        clauses: list[str] = []
        params: list[Any] = []

        if req.classification:
            clauses.append("classification = ?")
            params.append(req.classification)

        if req.frame_shapes and not ignore_shapes:
            placeholders = ",".join("?" for _ in req.frame_shapes)
            clauses.append(f"LOWER(frame_shape) IN ({placeholders})")
            params.extend(s.lower() for s in req.frame_shapes)

        if req.frame_types and not ignore_frame_types:
            placeholders = ",".join("?" for _ in req.frame_types)
            clauses.append(f"LOWER(frame_type) IN ({placeholders})")
            params.extend(t.lower() for t in req.frame_types)

        if req.frame_colors and not ignore_color:
            norm_targets = {normalize_color(c).lower() for c in req.frame_colors}
            raw_targets = {c.lower() for c in req.frame_colors}
            all_targets = sorted(norm_targets | raw_targets)
            placeholders = ",".join("?" for _ in all_targets)
            clauses.append(
                f"(LOWER(normalized_color) IN ({placeholders}) OR LOWER(frame_color) IN ({placeholders}))"
            )
            params.extend(all_targets)
            params.extend(all_targets)

        if req.frame_materials and not ignore_materials:
            mat_clauses = []
            for m in req.frame_materials:
                mat_clauses.append("LOWER(frame_material) LIKE ?")
                params.append(f"%{m.lower()}%")
            clauses.append("(" + " OR ".join(mat_clauses) + ")")

        if req.lightweight_only and not ignore_lightweight:
            placeholders = ",".join("?" for _ in LIGHTWEIGHT_MATERIALS)
            clauses.append(f"frame_material IN ({placeholders})")
            params.extend(sorted(LIGHTWEIGHT_MATERIALS))

        if req.frame_sizes and not ignore_size:
            placeholders = ",".join("?" for _ in req.frame_sizes)
            clauses.append(f"LOWER(frame_size) IN ({placeholders})")
            params.extend(s.lower() for s in req.frame_sizes)

        if req.product_genders and not ignore_genders:
            genders = {g.lower() for g in req.product_genders}
            # Unisex always fits Men or Women requests
            genders.add("unisex")
            placeholders = ",".join("?" for _ in genders)
            clauses.append(f"LOWER(product_gender) IN ({placeholders})")
            params.extend(sorted(genders))

        if req.brands and not ignore_brands:
            brand_clauses = []
            for b in req.brands:
                brand_clauses.append("(LOWER(brand_family) LIKE ? OR LOWER(brand_name) LIKE ?)")
                params.extend([f"%{b.lower()}%", f"%{b.lower()}%"])
            clauses.append("(" + " OR ".join(brand_clauses) + ")")

        active_tags = (
            [t for t in req.specialty_tags if t.strip().lower() in RX_LOCKED_SPECIALTY_TAGS]
            if relax_soft_specialty_tags
            else req.specialty_tags
        )
        if active_tags:
            tag_clauses = []
            for tag in active_tags:
                tag_clauses.append("specialty_tags LIKE ?")
                params.append(f"%,{tag.strip().lower()},%")
            clauses.append("(" + " OR ".join(tag_clauses) + ")")

        # Rx-aware optical safety auto-filter: exclude Rimless for high power (>=4D or +3D hyperopia),
        # and for similar options also exclude Rimless when progressive or high-cyl Rx is active.
        if req.enforce_rx_compatibility and not ignore_rx_filter and (
            req.prescription is not None or req.face_profile is not None
        ):
            m = extract_rx_metrics(rx=req.prescription, face=req.face_profile)
            if (
                m["max_meridian"] >= 4.0
                or m["max_plus_sph"] >= 3.0
                or (strict_rx_similar_safety and (m["needs_progressive"] or m["max_cyl_abs"] >= 2.0))
            ):
                clauses.append("LOWER(frame_type) != 'rimless'")

        if not ignore_price:
            if req.min_price is not None:
                clauses.append("lenskart_price >= ?")
                params.append(req.min_price)
            if req.max_price is not None:
                clauses.append("lenskart_price <= ?")
                params.append(req.max_price)

        if req.exclude_ids:
            placeholders = ",".join("?" for _ in req.exclude_ids)
            clauses.append(f"product_id NOT IN ({placeholders})")
            params.extend(req.exclude_ids)

        where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
        sql = f"SELECT product_id FROM products{where_sql}"
        rows = self.conn.execute(sql, params).fetchall()
        return [r["product_id"] for r in rows]

    def _fts_scores(self, query: str) -> dict[str, float]:
        assert self.conn is not None
        tokens = [
            "".join(ch for ch in tok if ch.isalnum())
            for tok in query.split()
        ]
        tokens = [t for t in tokens if len(t) >= 2]
        if not tokens:
            return {}
        fts_expr = " OR ".join(f"{t}*" for t in tokens[:10])
        try:
            rows = self.conn.execute(
                "SELECT product_id, bm25(products_fts) AS rank FROM products_fts WHERE products_fts MATCH ? ORDER BY rank LIMIT 120",
                (fts_expr,),
            ).fetchall()
        except sqlite3.OperationalError:
            return {}
        scores: dict[str, float] = {}
        for idx, r in enumerate(rows):
            # Convert rank position into bounded [0, 1] score
            scores[r["product_id"]] = 1.0 / (1.0 + idx * 0.08)
        return scores

    def _rank_candidates(
        self,
        candidate_ids: list[str],
        query: str,
        face_profile: FaceFitProfile | None,
        max_price: float | None,
        prescription: PrescriptionProfile | None = None,
        min_price: float | None = None,
    ) -> list[EyewearProduct]:
        if not candidate_ids:
            return []

        id_to_idx = {pid: i for i, pid in enumerate(self.product_ids_ordered)}
        q_vec = self._embed_query(query) if query else None
        fts_map = self._fts_scores(query) if query else {}
        q_low = (query or "").lower()
        wants_luxury = any(
            k in q_low
            for k in (
                "luxury",
                "premium",
                "designer",
                "expensive",
                "mont blanc",
                "marc jacobs",
                "hugo",
                "fossil",
                "tommy",
            )
        )

        sim_scores: dict[str, float] = {}
        if q_vec is not None and self.embeddings is not None:
            idxs = [id_to_idx[pid] for pid in candidate_ids if pid in id_to_idx]
            sub = self.embeddings[idxs]
            dots = sub @ q_vec
            for pid, dot in zip(candidate_ids, dots):
                sim_scores[pid] = float(dot)

        rx_m = (
            extract_rx_metrics(rx=prescription, face=face_profile)
            if (prescription is not None or face_profile is not None)
            else None
        )

        scored: list[tuple[float, EyewearProduct]] = []
        for pid in candidate_ids:
            p = self.products_by_id[pid]
            sem = sim_scores.get(pid, 0.0)
            fts = fts_map.get(pid, 0.0)
            pop = min(1.0, math.log1p(p.purchase_count) / math.log1p(80))

            face_bonus = 0.0
            cohort_count, cohort_note = self.cohort_fit_for_product(pid, face_profile)
            if face_profile is not None:
                if p.frame_shape in face_profile.recommended_frame_shapes:
                    face_bonus += 0.22
                elif p.frame_shape in face_profile.avoid_frame_shapes:
                    face_bonus -= 0.14
                if p.frame_size and p.frame_size in face_profile.recommended_sizes:
                    face_bonus += 0.12
                if p.normalized_color in face_profile.recommended_colors:
                    face_bonus += 0.08
                if cohort_count > 0:
                    face_bonus += min(0.18, math.log1p(cohort_count) * 0.05)

            rx_bonus = 0.0
            if rx_m is not None:
                if rx_m["has_rx"]:
                    if rx_m["max_meridian"] >= 4.0:
                        if "high_rx_friendly" in p.specialty_tags:
                            rx_bonus += 0.20
                        if p.frame_type == "Full Rim":
                            rx_bonus += 0.10
                        if p.lens_width_mm is not None:
                            if p.lens_width_mm <= 52.0:
                                rx_bonus += 0.10
                            elif p.lens_width_mm >= 55.0:
                                rx_bonus -= 0.08
                    elif rx_m["max_meridian"] >= 2.0:
                        if p.frame_type == "Full Rim":
                            rx_bonus += 0.06
                        elif p.frame_type == "Rimless":
                            rx_bonus -= 0.05
                        if p.lens_width_mm is not None and p.lens_width_mm <= 52.0:
                            rx_bonus += 0.06
                    elif (
                        rx_m["activity_use"] != "sports_active"
                        and not rx_m["needs_progressive"]
                        and rx_m["max_cyl_abs"] < 2.0
                    ):
                        if "featherlight" in p.specialty_tags:
                            rx_bonus += 0.05
                        if p.frame_type in {"Half Rim", "Rimless"}:
                            rx_bonus += 0.03

                    if rx_m["needs_progressive"]:
                        if "progressive_friendly" in p.specialty_tags:
                            rx_bonus += 0.18
                        elif p.frame_type == "Rimless":
                            rx_bonus -= 0.18
                    if rx_m["max_cyl_abs"] >= 2.0:
                        if p.frame_type == "Full Rim":
                            rx_bonus += 0.10
                        elif p.frame_type == "Rimless":
                            rx_bonus -= 0.15

                activity = rx_m["activity_use"]
                lens_pref = rx_m["lens_preference"]
                if activity == "sports_active" or rx_m["patient_age_group"] in {"teen", "child"}:
                    if "sports_active" in p.specialty_tags:
                        rx_bonus += 0.18
                    if p.frame_material in IMPACT_RESISTANT_MATERIALS:
                        rx_bonus += 0.08
                    if p.frame_type == "Rimless":
                        rx_bonus -= 0.18
                    if rx_m["patient_age_group"] in {"teen", "child"} and "petite_teen_fit" in p.specialty_tags:
                        rx_bonus += 0.14
                elif activity == "screen_office" or rx_m["rx_type"] == "computer":
                    if "computer_blu" in p.specialty_tags:
                        rx_bonus += 0.14
                    if "featherlight" in p.specialty_tags:
                        rx_bonus += 0.08
                elif activity == "driving":
                    if "polarized_sun" in p.specialty_tags or "clip_on_switch" in p.specialty_tags:
                        rx_bonus += 0.14
                    if "featherlight" in p.specialty_tags and p.frame_type in {"Full Rim", "Half Rim"}:
                        rx_bonus += 0.06
                elif activity == "reading":
                    if "progressive_friendly" in p.specialty_tags:
                        rx_bonus += 0.10
                    if "featherlight" in p.specialty_tags:
                        rx_bonus += 0.06

                if lens_pref == "blue_cut" and "computer_blu" in p.specialty_tags:
                    rx_bonus += 0.10
                elif lens_pref == "photochromic" and p.frame_type == "Full Rim":
                    rx_bonus += 0.06

                # PD alignment works on both frame_size (702/757 SKUs) and exact mm dimensions
                if rx_m["pd_mm"] is not None:
                    pd = rx_m["pd_mm"]
                    sz = p.frame_size or ""
                    if pd < 58.0:
                        if sz == "Extra Narrow":
                            rx_bonus += 0.18
                        elif sz == "Narrow":
                            rx_bonus += 0.12
                        elif sz == "Medium":
                            rx_bonus -= 0.04
                        elif sz == "Wide":
                            rx_bonus -= 0.14
                        elif sz == "Extra Wide":
                            rx_bonus -= 0.22
                    elif pd < 60.0:
                        if sz in {"Narrow", "Extra Narrow"}:
                            rx_bonus += 0.13
                        elif sz == "Medium":
                            rx_bonus += 0.02
                        elif sz == "Wide":
                            rx_bonus -= 0.08
                        elif sz == "Extra Wide":
                            rx_bonus -= 0.18
                    elif pd <= 64.0:
                        if sz == "Medium":
                            rx_bonus += 0.10
                        elif sz in {"Narrow", "Wide"}:
                            rx_bonus += 0.03
                        elif sz in {"Extra Narrow", "Extra Wide"}:
                            rx_bonus -= 0.08
                    else:
                        if sz in {"Wide", "Extra Wide"}:
                            rx_bonus += 0.14
                        elif sz == "Medium":
                            rx_bonus += 0.02
                        elif sz == "Narrow":
                            rx_bonus -= 0.12
                        elif sz == "Extra Narrow":
                            rx_bonus -= 0.18

                    if p.lens_width_mm is not None:
                        frame_pd = p.lens_width_mm + (p.bridge_mm or 18.0)
                        decentration = abs(frame_pd - pd) / 2.0
                        if decentration <= 3.0:
                            rx_bonus += 0.10
                        elif decentration <= 4.5:
                            rx_bonus += 0.05
                        elif decentration >= 7.0:
                            rx_bonus -= 0.10

            # Metadata quality & studio-image hygiene (prevents sparse SKUs & recycled box photos dominating)
            quality_adj = 0.0
            if p.frame_width_mm is not None and p.lens_width_mm is not None:
                quality_adj += 0.06
            if not p.frame_size:
                quality_adj -= 0.10
            if p.normalized_color == "Multi" and p.frame_color == "Multi":
                quality_adj -= 0.08
            if not p.image_url or p.image_url in self.placeholder_image_urls:
                quality_adj -= 0.28

            price_fit = 0.0
            if max_price is not None and max_price > 0:
                ratio = p.lenskart_price / max_price
                if 0.45 <= ratio <= 1.0:
                    price_fit = 0.06
            elif min_price is None and not wants_luxury and p.lenskart_price > 6000.0:
                price_fit = -0.14

            total = (
                0.50 * sem
                + 0.22 * fts
                + 0.12 * pop
                + face_bonus
                + rx_bonus
                + quality_adj
                + price_fit
            )
            enriched = p.model_copy(
                update={
                    "match_score": round(total, 4),
                    "cohort_matches": cohort_count,
                    "cohort_note": cohort_note,
                }
            )
            scored.append((total, enriched))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored]

    @staticmethod
    def _diversify_top_k(
        ranked: list[EyewearProduct],
        top_k: int,
        *,
        fixed_shape: bool = False,
    ) -> list[EyewearProduct]:
        """Greedily select top_k items preserving #1 relevance while avoiding duplicate photos and near-identical repeats."""
        if len(ranked) <= top_k or top_k <= 1:
            return ranked[:top_k]

        pool = list(ranked[: max(top_k * 5, 36)])
        selected: list[EyewearProduct] = [pool.pop(0)]
        seen_images: set[str] = {selected[0].image_url} if selected[0].image_url else set()
        brand_shape_counts: collections.Counter[tuple[str, str]] = collections.Counter(
            [(selected[0].brand_family, selected[0].frame_shape)]
        )
        combo_counts: collections.Counter[tuple[str, str, str]] = collections.Counter(
            [(selected[0].brand_family, selected[0].frame_shape, selected[0].normalized_color)]
        )
        shape_counts: collections.Counter[str] = collections.Counter([selected[0].frame_shape])

        while len(selected) < top_k and pool:
            best_idx = 0
            best_eff = -1e9
            for idx, cand in enumerate(pool):
                eff = cand.match_score
                if cand.image_url and cand.image_url in seen_images:
                    eff -= 0.35
                eff -= 0.12 * combo_counts[(cand.brand_family, cand.frame_shape, cand.normalized_color)]
                eff -= 0.06 * brand_shape_counts[(cand.brand_family, cand.frame_shape)]
                if not fixed_shape:
                    eff -= 0.03 * shape_counts[cand.frame_shape]
                if eff > best_eff:
                    best_eff = eff
                    best_idx = idx
            picked = pool.pop(best_idx)
            selected.append(picked)
            if picked.image_url:
                seen_images.add(picked.image_url)
            brand_shape_counts[(picked.brand_family, picked.frame_shape)] += 1
            combo_counts[(picked.brand_family, picked.frame_shape, picked.normalized_color)] += 1
            shape_counts[picked.frame_shape] += 1

        return selected

    @staticmethod
    def _describe_similar_reason(
        req: SearchCatalogInput,
        product: EyewearProduct,
        *,
        rx_blocked_rimless: bool = False,
    ) -> str:
        diffs: list[str] = []

        if req.max_price is not None and product.lenskart_price > req.max_price:
            over = product.lenskart_price - req.max_price
            diffs.append(f"+₹{over:,.0f} over ₹{req.max_price:,.0f} limit")
        elif req.min_price is not None and product.lenskart_price < req.min_price:
            diffs.append(f"₹{product.lenskart_price:,.0f} (under ₹{req.min_price:,.0f})")

        if req.lightweight_only and product.frame_material not in LIGHTWEIGHT_MATERIALS:
            w_txt = f" (~{product.estimated_weight_g:.0f}g)" if product.estimated_weight_g else ""
            diffs.append(f"{product.frame_material}{w_txt}")
        elif req.frame_materials and not any(
            m.lower() in product.frame_material.lower() for m in req.frame_materials
        ):
            diffs.append(f"{product.frame_material} frame")

        if req.frame_types and product.frame_type.lower() not in {t.lower() for t in req.frame_types}:
            if rx_blocked_rimless:
                diffs.append(f"{product.frame_type} (Rx-safe)")
            else:
                diffs.append(product.frame_type)

        if req.frame_colors:
            norm_targets = {normalize_color(c).lower() for c in req.frame_colors}
            raw_targets = {c.lower() for c in req.frame_colors}
            all_targets = norm_targets | raw_targets
            if (
                product.normalized_color.lower() not in all_targets
                and product.frame_color.lower() not in all_targets
            ):
                diffs.append(f"{product.normalized_color} color")

        if req.frame_shapes and product.frame_shape.lower() not in {
            s.lower() for s in req.frame_shapes
        }:
            diffs.append(f"{product.frame_shape} shape")

        if req.frame_sizes and (product.frame_size or "").lower() not in {
            s.lower() for s in req.frame_sizes
        }:
            diffs.append(f"{product.frame_size or 'Standard'} size")

        if req.brands and not any(
            b.lower() in product.brand_family.lower() or b.lower() in product.brand_name.lower()
            for b in req.brands
        ):
            diffs.append(product.brand_family)

        if req.product_genders:
            allowed_genders = {g.lower() for g in req.product_genders} | {"unisex"}
            if product.product_gender.lower() not in allowed_genders:
                diffs.append(f"{product.product_gender} style")

        if not diffs:
            return "Close frame match"
        return " · ".join(diffs[:2])

    def _find_similar_options(
        self,
        req: SearchCatalogInput,
        exact_products: list[EyewearProduct],
        *,
        target_total: int = MIN_SEARCH_OPTIONS,
        rx_blocked_rimless: bool = False,
    ) -> list[EyewearProduct]:
        """Backfill closest frame/price alternatives when fewer than `target_total` exact hits exist.

        Classification, prescription compatibility (`enforce_rx_compatibility`), and optical-lens
        specialty tags (`RX_LOCKED_SPECIALTY_TAGS`) are NEVER relaxed.
        """
        needed = target_total - len(exact_products)
        if needed <= 0:
            return []

        soft_tags = [t for t in req.specialty_tags if t.strip().lower() not in RX_LOCKED_SPECIALTY_TAGS]
        has_relaxable_filter = any(
            [
                req.lightweight_only,
                bool(req.frame_materials),
                bool(req.frame_colors),
                bool(req.frame_types),
                bool(req.frame_shapes),
                bool(req.frame_sizes),
                bool(req.brands),
                bool(req.product_genders),
                req.max_price is not None,
                req.min_price is not None,
                bool(soft_tags),
            ]
        )
        if not has_relaxable_filter:
            return []

        exact_ids = {p.product_id for p in exact_products}
        best_by_id: dict[str, tuple[float, EyewearProduct]] = {}

        def _consider_pool(
            ids: list[str],
            *,
            base_penalty: float,
            price_relaxed: bool = False,
            lightweight_relaxed: bool = False,
            multi_relaxed: bool = False,
        ) -> None:
            fresh_ids = [pid for pid in ids if pid not in exact_ids]
            if not fresh_ids:
                return
            ranked_pool = self._rank_candidates(
                fresh_ids,
                req.query,
                req.face_profile,
                None if price_relaxed else req.max_price,
                req.prescription,
                min_price=None if price_relaxed else req.min_price,
            )
            for prod in ranked_pool:
                adj = prod.match_score - base_penalty
                if lightweight_relaxed and prod.estimated_weight_g is not None:
                    if prod.estimated_weight_g <= 16.0:
                        adj += 0.045
                    elif prod.estimated_weight_g <= 19.0:
                        adj += 0.025
                if price_relaxed and req.max_price is not None and prod.lenskart_price > req.max_price:
                    over_ratio = (prod.lenskart_price - req.max_price) / max(req.max_price, 500.0)
                    adj -= min(0.24, 0.16 * over_ratio)
                if multi_relaxed:
                    # Reward candidates that satisfy as many original soft frame/price filters as possible
                    if req.max_price is not None and prod.lenskart_price <= req.max_price:
                        adj += 0.07
                    if req.frame_types and prod.frame_type.lower() in {t.lower() for t in req.frame_types}:
                        adj += 0.07
                    if req.frame_colors:
                        norm_targets = {normalize_color(c).lower() for c in req.frame_colors}
                        raw_targets = {c.lower() for c in req.frame_colors}
                        if (
                            prod.normalized_color.lower() in (norm_targets | raw_targets)
                            or prod.frame_color.lower() in (norm_targets | raw_targets)
                        ):
                            adj += 0.06
                    if req.frame_shapes and prod.frame_shape.lower() in {s.lower() for s in req.frame_shapes}:
                        adj += 0.05
                    if req.lightweight_only and prod.frame_material in LIGHTWEIGHT_MATERIALS:
                        adj += 0.07
                    if req.frame_materials and any(
                        m.lower() in prod.frame_material.lower() for m in req.frame_materials
                    ):
                        adj += 0.06
                    if req.frame_sizes and (prod.frame_size or "").lower() in {s.lower() for s in req.frame_sizes}:
                        adj += 0.04

                cur = best_by_id.get(prod.product_id)
                if cur is None or adj > cur[0]:
                    best_by_id[prod.product_id] = (
                        adj,
                        prod.model_copy(update={"match_score": round(adj, 4)}),
                    )

        # Tier 1: relax ONE soft frame/price filter at a time (closest near-misses first)
        single_relaxations: list[tuple[bool, dict[str, Any], float, bool, bool]] = [
            (req.lightweight_only, {"ignore_lightweight": True}, 0.05, False, True),
            (bool(req.frame_materials), {"ignore_materials": True}, 0.06, False, False),
            (bool(req.frame_colors), {"ignore_color": True}, 0.07, False, False),
            (bool(req.frame_sizes), {"ignore_size": True}, 0.07, False, False),
            (bool(req.brands), {"ignore_brands": True}, 0.07, False, False),
            (bool(req.frame_shapes), {"ignore_shapes": True}, 0.08, False, False),
            (
                bool(req.frame_types),
                {"ignore_frame_types": True},
                0.04 if rx_blocked_rimless else 0.09,
                False,
                False,
            ),
            (bool(req.product_genders), {"ignore_genders": True}, 0.09, False, False),
            (bool(soft_tags), {"relax_soft_specialty_tags": True}, 0.08, False, False),
            (
                req.max_price is not None or req.min_price is not None,
                {"ignore_price": True},
                0.08,
                True,
                False,
            ),
        ]
        for enabled, kwargs, penalty, is_price, is_lw in single_relaxations:
            if not enabled:
                continue
            ids = self._query_sql_ids(
                req,
                strict_rx_similar_safety=True,
                **kwargs,
            )
            _consider_pool(
                ids,
                base_penalty=penalty,
                price_relaxed=is_price,
                lightweight_relaxed=is_lw,
            )

        # Tier 2: if single-attribute relaxations still yielded < needed, relax frame/price broadly
        # while STILL keeping classification + Rx safety + Rx-locked specialty tags strictly enforced.
        if len(best_by_id) < needed:
            broad_ids = self._query_sql_ids(
                req,
                ignore_price=True,
                ignore_color=True,
                ignore_size=True,
                ignore_frame_types=True,
                ignore_lightweight=True,
                ignore_materials=True,
                ignore_shapes=True,
                ignore_brands=True,
                ignore_genders=True,
                relax_soft_specialty_tags=True,
                strict_rx_similar_safety=True,
            )
            _consider_pool(
                broad_ids,
                base_penalty=0.35,
                price_relaxed=(req.max_price is not None or req.min_price is not None),
                lightweight_relaxed=req.lightweight_only,
                multi_relaxed=True,
            )

        if not best_by_id:
            return []

        merged = [item[1] for item in sorted(best_by_id.values(), key=lambda x: x[0], reverse=True)]
        # Penalize candidates sharing an exact-match thumbnail so similar picks look visually distinct
        exact_images = {p.image_url for p in exact_products if p.image_url}
        if exact_images:
            merged = [
                p.model_copy(update={"match_score": round(p.match_score - 0.30, 4)})
                if p.image_url in exact_images
                else p
                for p in merged
            ]
            merged.sort(key=lambda p: p.match_score, reverse=True)

        picked = self._diversify_top_k(merged, needed, fixed_shape=False)
        return [
            p.model_copy(
                update={
                    "is_similar_option": True,
                    "similar_reason": self._describe_similar_reason(
                        req, p, rx_blocked_rimless=rx_blocked_rimless
                    ),
                }
            )
            for p in picked
        ]

    def search(self, req: SearchCatalogInput) -> SearchCatalogResult:
        candidate_ids = self._query_sql_ids(req)
        ranked = self._rank_candidates(
            candidate_ids,
            req.query,
            req.face_profile,
            req.max_price,
            req.prescription,
            min_price=req.min_price,
        )

        excluded_near_miss: EyewearProduct | None = None
        near_miss_reason: str | None = None

        rx_m = (
            extract_rx_metrics(rx=req.prescription, face=req.face_profile)
            if (req.prescription is not None or req.face_profile is not None)
            else None
        )
        rx_blocked_rimless = bool(
            req.enforce_rx_compatibility
            and rx_m is not None
            and (rx_m["max_meridian"] >= 4.0 or rx_m["max_plus_sph"] >= 3.0)
            and any(ft.lower() == "rimless" for ft in req.frame_types)
        )

        # Borrowed from NVIDIA blueprint: if hard filter empties results, find nearest excluded match
        if not ranked:
            if rx_blocked_rimless:
                # Surface the best Rx-safe Full Rim / Half Rim match instead of unsafe Rimless
                relaxed = self._query_sql_ids(req, ignore_frame_types=True)
                if relaxed:
                    near_ranked = self._rank_candidates(
                        relaxed, req.query, req.face_profile, req.max_price, req.prescription
                    )
                    excluded_near_miss = near_ranked[0]
                    near_miss_reason = (
                        f"Rimless frames were auto-filtered for optical safety with your ±{rx_m['max_meridian']:.2f}D Rx "
                        f"(drill-mount chipping & exposed thick edges); safest alternative is {excluded_near_miss.frame_type} "
                        f"{excluded_near_miss.brand_name} ({excluded_near_miss.product_id})."
                    )
            if excluded_near_miss is None and req.max_price is not None:
                relaxed = self._query_sql_ids(req, ignore_price=True)
                if relaxed:
                    near_ranked = self._rank_candidates(
                        relaxed, req.query, req.face_profile, None, req.prescription
                    )
                    # Pick cheapest near-miss among top matches
                    near_ranked.sort(key=lambda p: p.lenskart_price)
                    excluded_near_miss = near_ranked[0]
                    near_miss_reason = (
                        f"Closest match costs ₹{excluded_near_miss.lenskart_price:.0f}, "
                        f"which is ₹{excluded_near_miss.lenskart_price - req.max_price:.0f} above your ₹{req.max_price:.0f} frame limit."
                    )
            if excluded_near_miss is None and req.frame_colors:
                relaxed = self._query_sql_ids(req, ignore_color=True)
                if relaxed:
                    near_ranked = self._rank_candidates(
                        relaxed, req.query, req.face_profile, req.max_price, req.prescription
                    )
                    excluded_near_miss = near_ranked[0]
                    near_miss_reason = (
                        f"No exact color match ({', '.join(req.frame_colors)}); "
                        f"closest alternative is {excluded_near_miss.normalized_color}."
                    )
            if excluded_near_miss is None and req.frame_sizes:
                relaxed = self._query_sql_ids(req, ignore_size=True)
                if relaxed:
                    near_ranked = self._rank_candidates(
                        relaxed, req.query, req.face_profile, req.max_price, req.prescription
                    )
                    excluded_near_miss = near_ranked[0]
                    near_miss_reason = (
                        f"No exact size match ({', '.join(req.frame_sizes)}); "
                        f"closest alternative is {excluded_near_miss.frame_size or 'Standard'}."
                    )

        applied = {
            k: v
            for k, v in req.model_dump(
                exclude={"face_profile", "prescription", "top_k", "enforce_rx_compatibility"}
            ).items()
            if v not in (None, "", [], False)
        }
        if req.enforce_rx_compatibility and rx_m is not None and (
            rx_m["max_meridian"] >= 4.0 or rx_m["max_plus_sph"] >= 3.0
        ):
            applied["rx_safety_filter"] = "excluded Rimless for high Rx"
        top_products = self._diversify_top_k(
            ranked,
            req.top_k,
            fixed_shape=(len(req.frame_shapes) == 1),
        )
        similar_products = (
            self._find_similar_options(
                req,
                top_products,
                target_total=MIN_SEARCH_OPTIONS,
                rx_blocked_rimless=rx_blocked_rimless,
            )
            if len(top_products) < MIN_SEARCH_OPTIONS
            else []
        )
        return SearchCatalogResult(
            ok=True,
            total_matching=len(ranked),
            products=top_products,
            similar_products=similar_products,
            excluded_near_miss=excluded_near_miss,
            near_miss_reason=near_miss_reason,
            applied_filters=applied,
        )
