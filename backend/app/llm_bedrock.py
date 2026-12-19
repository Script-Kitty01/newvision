"""Amazon Bedrock client wrapper for Converse (chat, tool calling, vision)
and Titan Text Embeddings v2."""

from __future__ import annotations

import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import boto3
import numpy as np
from botocore.config import Config as BotoConfig

from .config import settings

logger = logging.getLogger(__name__)


class BedrockClient:
    def __init__(self) -> None:
        boto_cfg = BotoConfig(
            region_name=settings.aws_region,
            retries={"max_attempts": 4, "mode": "adaptive"},
            read_timeout=60,
            connect_timeout=10,
        )
        self.runtime = boto3.client("bedrock-runtime", config=boto_cfg)
        self.s3 = boto3.client("s3", config=boto_cfg)

    def embed_text(self, text: str) -> np.ndarray:
        cleaned = (text or "eyeglasses").strip()[:6000]
        body = json.dumps(
            {
                "inputText": cleaned,
                "dimensions": settings.embed_dimensions,
                "normalize": True,
            }
        )
        resp = self.runtime.invoke_model(
            modelId=settings.bedrock_embed_model,
            body=body,
            contentType="application/json",
            accept="application/json",
        )
        payload = json.loads(resp["body"].read().decode("utf-8"))
        vec = np.array(payload["embedding"], dtype=np.float32)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec

    def embed_batch(self, texts: list[str], max_workers: int = 12) -> np.ndarray:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            vectors = list(pool.map(self.embed_text, texts))
        return np.vstack(vectors).astype(np.float32)

    def converse(
        self,
        *,
        messages: list[dict[str, Any]],
        system_prompt: str,
        tools: list[dict[str, Any]] | None = None,
        model_id: str | None = None,
        max_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        target_model = model_id or settings.bedrock_chat_model
        kwargs: dict[str, Any] = {
            "modelId": target_model,
            "system": [{"text": system_prompt}],
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": max_tokens,
                "temperature": temperature,
            },
        }
        if tools:
            kwargs["toolConfig"] = {"tools": tools}

        try:
            return self.runtime.converse(**kwargs)
        except Exception as exc:
            if target_model != settings.bedrock_fast_model:
                logger.warning(
                    "Primary Bedrock model %s failed (%s); falling back to %s",
                    target_model,
                    exc,
                    settings.bedrock_fast_model,
                )
                kwargs["modelId"] = settings.bedrock_fast_model
                return self.runtime.converse(**kwargs)
            raise

    def converse_vision_json(
        self,
        *,
        image_base64: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 700,
    ) -> dict[str, Any]:
        img_format = "jpeg"
        raw_b64 = image_base64.strip()
        if raw_b64.startswith("data:image/"):
            header, _, data = raw_b64.partition(",")
            raw_b64 = data
            if "png" in header.lower():
                img_format = "png"
            elif "webp" in header.lower():
                img_format = "webp"

        img_bytes = base64.b64decode(raw_b64)
        messages = [
            {
                "role": "user",
                "content": [
                    {"image": {"format": img_format, "source": {"bytes": img_bytes}}},
                    {"text": user_prompt},
                ],
            }
        ]
        resp = self.converse(
            messages=messages,
            system_prompt=system_prompt,
            model_id=settings.bedrock_vision_model,
            max_tokens=max_tokens,
            temperature=0.1,
        )
        content_blocks = resp.get("output", {}).get("message", {}).get("content", [])
        text = "".join(b.get("text", "") for b in content_blocks if "text" in b).strip()
        return _extract_json_object(text)


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        ).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    return json.loads(cleaned)
