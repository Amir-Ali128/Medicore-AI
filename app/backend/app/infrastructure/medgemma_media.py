"""Local-only, privacy-gated MedGemma structured reply helpers."""
from __future__ import annotations

import json
from typing import Any

from app.infrastructure.ai_privacy_client import privacy_call, private_media
from app.infrastructure.local_medgemma import LocalMedGemmaError, complete_text


def strict_json_object(text: str) -> dict[str, Any]:
    """Never turn malformed or partial generation into a clinical report."""
    cleaned = text.strip()
    if cleaned.startswith("```json\n") and cleaned.endswith("```"):
        cleaned = cleaned[8:-3].strip()
    elif cleaned.startswith("```\n") and cleaned.endswith("```"):
        cleaned = cleaned[4:-3].strip()
    try:
        result = json.loads(cleaned)
    except (ValueError, TypeError):
        raise LocalMedGemmaError("MedGemma geçerli yapılandırılmış yanıt üretmedi.") from None
    if not isinstance(result, dict):
        raise LocalMedGemmaError("MedGemma geçerli yapılandırılmış yanıt üretmedi.")
    return result


async def local_completion(settings, *, system: str, prompt: str, max_tokens: int,
                           content: bytes | None = None, media_type: str | None = None) -> str:
    if not settings.local_only or settings.ai_provider != "medgemma":
        raise LocalMedGemmaError("Yerel MedGemma profili etkin değil.")

    async def request(**safe):
        return await complete_text(
            settings.local_llm_base_url, model=settings.local_llm_model,
            max_tokens=max_tokens, timeout=settings.local_llm_timeout_seconds, **safe,
        )

    payload = {"system": system, "user_text": prompt}
    if content is not None:
        if media_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise LocalMedGemmaError("Desteklenmeyen yerel görüntü biçimi.")
        payload["image_data_url"] = private_media(content, media_type, data_url=True)
    answer = await privacy_call(request, provider="MedGemma", call_site=__name__, **payload)
    if answer.stop_reason != "end_turn":
        raise LocalMedGemmaError("MedGemma yanıtı tamamlanmadı; kısmi sonuç kullanılmadı.")
    return answer.text


LOCAL_REVIEW_LIMITATION = "MedGemma yerel araştırma taslağıdır; klinik doğrulama ve hekim incelemesi gerekir."
