"""Real-time speech-to-text via Amazon Transcribe Streaming (en-IN)."""

from __future__ import annotations

import asyncio
import io
import time
import wave

import boto3
from amazon_transcribe.auth import CredentialResolver, Credentials
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler

from .config import settings


class _Boto3CredentialResolver(CredentialResolver):
    async def get_credentials(self) -> Credentials:
        creds = boto3.Session().get_credentials()
        if creds is None:
            raise RuntimeError("AWS credentials unavailable for Amazon Transcribe")
        frozen = creds.get_frozen_credentials()
        return Credentials(
            access_key_id=frozen.access_key,
            secret_access_key=frozen.secret_key,
            session_token=frozen.token,
        )


class _TranscriptCollector(TranscriptResultStreamHandler):
    def __init__(self, output_stream) -> None:
        super().__init__(output_stream)
        self.final_parts: list[str] = []
        self.last_partial: str = ""

    async def handle_transcript_event(self, transcript_event) -> None:
        for result in transcript_event.transcript.results:
            if not result.alternatives:
                continue
            text = result.alternatives[0].transcript.strip()
            if not text:
                continue
            if result.is_partial:
                self.last_partial = text
            else:
                self.final_parts.append(text)
                self.last_partial = ""


def _extract_pcm_and_rate(audio_bytes: bytes, default_rate: int = 16000) -> tuple[bytes, int]:
    """Accept either a standard WAV file or raw 16-bit mono PCM bytes."""
    if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            rate = wf.getframerate()
            pcm = wf.readframes(wf.getnframes())
            return pcm, rate
    return audio_bytes, default_rate


async def transcribe_pcm_audio(
    audio_bytes: bytes,
    *,
    sample_rate_hz: int = 16000,
    language_code: str = "en-IN",
) -> tuple[str, int]:
    t0 = time.monotonic()
    pcm_bytes, rate = _extract_pcm_and_rate(audio_bytes, default_rate=sample_rate_hz)
    if len(pcm_bytes) < 640:
        return "", int((time.monotonic() - t0) * 1000)

    client = TranscribeStreamingClient(
        region=settings.aws_region,
        credential_resolver=_Boto3CredentialResolver(),
    )
    stream = await client.start_stream_transcription(
        language_code=language_code,
        media_sample_rate_hz=rate,
        media_encoding="pcm",
    )

    async def send_chunks() -> None:
        chunk_size = 8192
        for idx in range(0, len(pcm_bytes), chunk_size):
            await stream.input_stream.send_audio_event(
                audio_chunk=pcm_bytes[idx : idx + chunk_size]
            )
            await asyncio.sleep(0.005)
        await stream.input_stream.end_stream()

    handler = _TranscriptCollector(stream.output_stream)
    await asyncio.wait_for(
        asyncio.gather(send_chunks(), handler.handle_events()),
        timeout=25.0,
    )

    parts = list(handler.final_parts)
    if not parts and handler.last_partial:
        parts.append(handler.last_partial)
    transcript = " ".join(parts).strip()
    return transcript, int((time.monotonic() - t0) * 1000)
