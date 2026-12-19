from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    bedrock_chat_model: str = os.getenv(
        "BEDROCK_CHAT_MODEL", "us.anthropic.claude-sonnet-4-6"
    )
    bedrock_fast_model: str = os.getenv(
        "BEDROCK_FAST_MODEL", "us.amazon.nova-lite-v1:0"
    )
    bedrock_vision_model: str = os.getenv(
        "BEDROCK_VISION_MODEL", "us.anthropic.claude-sonnet-4-6"
    )
    bedrock_embed_model: str = os.getenv(
        "BEDROCK_EMBED_MODEL", "amazon.titan-embed-text-v2:0"
    )
    embed_dimensions: int = int(os.getenv("EMBED_DIMENSIONS", "256"))

    s3_bucket: str = os.getenv("S3_BUCKET", "visionhack-user3-eyewear-345391062080")
    s3_dataset_key: str = os.getenv(
        "S3_DATASET_KEY", "odin_synthetic_customers_real_catalog.zip"
    )
    s3_embeddings_key: str = os.getenv(
        "S3_EMBEDDINGS_KEY", "catalog_embeddings_titan_v2.npz"
    )
    local_dataset_zip: str = os.getenv(
        "LOCAL_DATASET_ZIP",
        str(Path(__file__).resolve().parents[2] / "odin_synthetic_customers_real_catalog.zip"),
    )
    data_cache_dir: str = os.getenv("DATA_CACHE_DIR", "/tmp/visionhack_data")
    port: int = int(os.getenv("PORT", "8080"))


settings = Settings()
