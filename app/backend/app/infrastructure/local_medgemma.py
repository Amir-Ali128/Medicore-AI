"""Bounded, loopback-only LiteRT-LM client for the local Medicore pilot.

No network fallback, proxy discovery, or SDK credentials. The caller must
provide already-privacy-checked clinical text through the existing gateway.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx


@dataclass(frozen=True)
class LocalCompletion:
    text: str
    stop_reason: str


class LocalMedGemmaError(RuntimeError):
    """A safe error that never contains the clinical prompt or server body."""


def validate_local_base_url(url: str) -> str:
    """Require a literal loopback endpoint with no credentials or redirect."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("LOCAL_LLM_BASE_URL must be a loopback HTTP /v1 URL.") from None
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or not port
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path.rstrip("/") != "/v1"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("LOCAL_LLM_BASE_URL must be a loopback HTTP /v1 URL.")
    return url.rstrip("/")


async def complete_text(
    base_url: str,
    *,
    model: str,
    system: str,
    user_text: str,
    max_tokens: int,
    timeout: float,
    image_data_url: str | None = None,
) -> LocalCompletion:
    """Request a clinician-review draft from the local, registered model."""
    endpoint = validate_local_base_url(base_url) + "/chat/completions"
    # The model server is configured with an 8192-token total context; the
    # caller limits generated tokens and must not silently trim clinical data.
    # A single user message also works with models lacking a system role.
    message: str | list[dict] = system + "\n\nVAKA VERİSİ:\n" + user_text
    if image_data_url is not None:
        # The LiteRT-LM server can resolve image URLs; never let it fetch one.
        prefix, sep, encoded = image_data_url.partition(",")
        if not sep or not re.fullmatch(r"data:image/(jpeg|png|webp);base64", prefix):
            raise LocalMedGemmaError("Yerel model yalnızca gömülü görüntü verisi kabul eder.")
        if not encoded or len(encoded) > 32 * 1024 * 1024:
            raise LocalMedGemmaError("Yerel görüntü boyut sınırı aşıldı.")
        try:
            base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise LocalMedGemmaError("Geçersiz görüntü kodlaması.") from None
        message = [
            {"type": "text", "text": message},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ]
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": message}],
        "max_tokens": max_tokens,
        "stream": False,
    }
    try:
        async with httpx.AsyncClient(
            timeout=timeout, trust_env=False, follow_redirects=False
        ) as client:
            # httpx timeouts are per-operation; cap the whole request too.
            async with asyncio.timeout(timeout):
                response = await client.post(endpoint, json=payload)
                response.raise_for_status()
                choice = response.json()["choices"][0]
                text = choice["message"]["content"]
                finish = choice.get("finish_reason")
        if not isinstance(text, str) or not text.strip():
            raise LocalMedGemmaError("Yerel model boş/geçersiz yanıt döndürdü.")
        if finish not in ("stop", "end_turn", "length", "max_tokens"):
            raise LocalMedGemmaError("Yerel modelin yanıt bitiş durumu doğrulanamadı.")
        return LocalCompletion(
            text=text.strip(),
            stop_reason="max_tokens" if finish in ("length", "max_tokens") else "end_turn",
        )
    except LocalMedGemmaError:
        raise
    except (httpx.HTTPError, TimeoutError, KeyError, IndexError, TypeError, ValueError):
        raise LocalMedGemmaError(
            "Yerel MedGemma isteği tamamlanamadı; sunucuyu, model ayarlarını ve bağlam sınırını kontrol edin."
        ) from None
