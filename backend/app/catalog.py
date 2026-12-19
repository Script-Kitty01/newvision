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
    SearchCatalogInput,
    SearchCatalogResult,
)
from .eyewear_rules import (
    LIGHTWEIGHT_MATERIALS,
    normalize_brand_family,
    normalize_color,
)
from .llm_bedrock import BedrockClient

logger = logging.getLogger(__name__)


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
        self.product_ids_ordered: list[str] = []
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

    def _load_and_index(self, zip_path: Path) -> None:
        purchase_counts: collections.Counter[str] = collections.Counter()
        raw_products: dict[str, dict[str, str]] = {}
        cohort_stats: dict[str, dict[str, collections.Counter[str]]] = {}
        customer_rows: dict[str, dict[str, Any]] = {}
        customer_purchase_counts: collections.Counter[str] = collections.Counter()

        with zipfile.ZipFile(zip_path) as zf:
            csv_name = next(
                n
                for n in zf.namelist()
                if n.endswith(".csv") and not n.startswith("__MACOSX")
            )
            with zf.open(csv_name) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
                for row in reader:
                    self.total_purchases += 1
                    pid = row["product_id"].strip()
                    cid = row["customer_id"].strip()
                    purchase_counts[pid] += 1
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
                    stats["face_shape"][row["face_shape"].strip()] += 1
                    stats["skin_tone"][row["skin_tone"].strip()] += 1
                    stats["face_proportion"][row["face_proportion"].strip()] += 1
                    stats["vision"][row["vision"].strip()] += 1
                    stats["pd_band"][row["pd_band"].strip()] += 1
                    stats["gender"][row["customer_gender"].strip()] += 1

                    if cid not in customer_rows:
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
                image_url=(r.get("image_url") or "").strip(),
                side_image_url=(r.get("side_image_url") or "").strip() or None,
                model_name=(r.get("model_name") or "").strip() or None,
                bridge_mm=_to_float(r.get("catalog_bridge_mm")),
                frame_width_mm=_to_float(r.get("catalog_frame_width_mm")),
                lens_width_mm=_to_float(r.get("catalog_lens_width_mm")),
                temple_length_mm=_to_float(r.get("catalog_temple_length_mm")),
                purchase_count=purchase_counts[pid],
            )
            products.append(product)
            self.products_by_id[pid] = product

        self.product_ids_ordered = [p.product_id for p in products]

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
                sph_left=_to_float(r.get("sph_left")) or 0.0,
                cyl_left=_to_float(r.get("cyl_left")) or 0.0,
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
                purchase_count INTEGER NOT NULL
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
            cur.execute(
                """
                INSERT INTO products VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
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
                ),
            )
            cur.execute(
                "INSERT INTO products_fts VALUES (?, ?)",
                (p.product_id, self._build_search_doc(p)),
            )

        conn.commit()
        self.conn = conn

        # Auto-publish CatalogCapabilities (borrowed from NVIDIA blueprint)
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
        return (
            f"{p.product_name} | Brand: {p.brand_name} ({p.brand_family}) | "
            f"Collection: {p.collection_group or ''} | Type: {p.classification} | "
            f"Shape: {p.frame_shape} | Rim: {p.frame_type} | "
            f"Material: {p.frame_material} {p.temple_material or ''} {light} | "
            f"Color: {p.frame_color} ({p.normalized_color}) | "
            f"Size: {p.frame_size or 'Standard'} | Gender: {p.product_gender} | "
            f"Price: INR {p.lenskart_price:.0f} | {dims}"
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

    def get_product(self, product_id: str) -> EyewearProduct | None:
        return self.products_by_id.get(product_id)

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
    ) -> list[str]:
        assert self.conn is not None
        clauses: list[str] = []
        params: list[Any] = []

        if req.classification:
            clauses.append("classification = ?")
            params.append(req.classification)

        if req.frame_shapes:
            placeholders = ",".join("?" for _ in req.frame_shapes)
            clauses.append(f"LOWER(frame_shape) IN ({placeholders})")
            params.extend(s.lower() for s in req.frame_shapes)

        if req.frame_types:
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

        if req.frame_materials:
            mat_clauses = []
            for m in req.frame_materials:
                mat_clauses.append("LOWER(frame_material) LIKE ?")
                params.append(f"%{m.lower()}%")
            clauses.append("(" + " OR ".join(mat_clauses) + ")")

        if req.lightweight_only:
            placeholders = ",".join("?" for _ in LIGHTWEIGHT_MATERIALS)
            clauses.append(f"frame_material IN ({placeholders})")
            params.extend(sorted(LIGHTWEIGHT_MATERIALS))

        if req.frame_sizes and not ignore_size:
            placeholders = ",".join("?" for _ in req.frame_sizes)
            clauses.append(f"LOWER(frame_size) IN ({placeholders})")
            params.extend(s.lower() for s in req.frame_sizes)

        if req.product_genders:
            genders = {g.lower() for g in req.product_genders}
            # Unisex always fits Men or Women requests
            genders.add("unisex")
            placeholders = ",".join("?" for _ in genders)
            clauses.append(f"LOWER(product_gender) IN ({placeholders})")
            params.extend(sorted(genders))

        if req.brands:
            brand_clauses = []
            for b in req.brands:
                brand_clauses.append("(LOWER(brand_family) LIKE ? OR LOWER(brand_name) LIKE ?)")
                params.extend([f"%{b.lower()}%", f"%{b.lower()}%"])
            clauses.append("(" + " OR ".join(brand_clauses) + ")")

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
    ) -> list[EyewearProduct]:
        if not candidate_ids:
            return []

        id_to_idx = {pid: i for i, pid in enumerate(self.product_ids_ordered)}
        q_vec = self._embed_query(query) if query else None
        fts_map = self._fts_scores(query) if query else {}

        sim_scores: dict[str, float] = {}
        if q_vec is not None and self.embeddings is not None:
            idxs = [id_to_idx[pid] for pid in candidate_ids if pid in id_to_idx]
            sub = self.embeddings[idxs]
            dots = sub @ q_vec
            for pid, dot in zip(candidate_ids, dots):
                sim_scores[pid] = float(dot)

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

            price_fit = 0.0
            if max_price is not None and max_price > 0:
                ratio = p.lenskart_price / max_price
                if 0.45 <= ratio <= 1.0:
                    price_fit = 0.06

            total = 0.50 * sem + 0.22 * fts + 0.12 * pop + face_bonus + price_fit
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

    def search(self, req: SearchCatalogInput) -> SearchCatalogResult:
        candidate_ids = self._query_sql_ids(req)
        ranked = self._rank_candidates(
            candidate_ids, req.query, req.face_profile, req.max_price
        )

        excluded_near_miss: EyewearProduct | None = None
        near_miss_reason: str | None = None

        # Borrowed from NVIDIA blueprint: if hard filter empties results, find nearest excluded match
        if not ranked:
            if req.max_price is not None:
                relaxed = self._query_sql_ids(req, ignore_price=True)
                if relaxed:
                    near_ranked = self._rank_candidates(
                        relaxed, req.query, req.face_profile, None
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
                        relaxed, req.query, req.face_profile, req.max_price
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
                        relaxed, req.query, req.face_profile, req.max_price
                    )
                    excluded_near_miss = near_ranked[0]
                    near_miss_reason = (
                        f"No exact size match ({', '.join(req.frame_sizes)}); "
                        f"closest alternative is {excluded_near_miss.frame_size or 'Standard'}."
                    )

        applied = {
            k: v
            for k, v in req.model_dump(exclude={"face_profile", "top_k"}).items()
            if v not in (None, "", [], False)
        }
        return SearchCatalogResult(
            ok=True,
            total_matching=len(ranked),
            products=ranked[: req.top_k],
            excluded_near_miss=excluded_near_miss,
            near_miss_reason=near_miss_reason,
            applied_filters=applied,
        )
