"""Multimodal extraction for scanned/image-only medical report PDFs.

This service is extraction-only. It converts a scanned medical report PDF into
source-faithful de-identified text so the existing universal medical-report
clinical summary layer can process it exactly like a text PDF or pasted report.
"""

from __future__ import annotations

from app.domain.privacy_gateway import PrivacyViolation

from app.infrastructure.ai_privacy_client import privacy_call, private_media

import json
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI

from app.core.config import get_settings
from app.domain.report_document_image_ai import review_radiology_media


@dataclass(frozen=True)
class ScannedMedicalReportExtraction:
    deidentified_text: str
    document_type: str
    warnings: tuple[str, ...]
    confidence: float
    model: str


_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["deidentified_text", "document_type", "warnings", "confidence"],
    "properties": {
        "deidentified_text": {"type": "string"},
        "document_type": {"type": "string"},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}

_INSTRUCTIONS = """
You are MediCore's scanned medical-report extraction component.

Read every visible page of the attached PDF. The PDF may be image-only/scanned and
may contain any kind of medical report: radiology, ultrasound, CT, MRI, pathology,
cytology, endoscopy, cardiology, ECG, echo, Holter, EEG, EMG, pulmonary function,
sleep study, genetics, microbiology, operation/procedure note, discharge summary,
consultation, clinic/emergency note, obstetrics/gynecology, ophthalmology, dental,
dermatology, or another medical report.

This pass is EXTRACTION ONLY:
- Transcribe clinically relevant report text faithfully. Preserve headings when visible.
- Preserve negation, uncertainty and qualifiers exactly in meaning: e.g. "not seen",
  "cannot be excluded", "suspicious", "compatible with", "may represent".
- Preserve measurements, units, dates of examinations/results, grades/stages and
  comparison statements when they are part of the clinical report.
- Do not diagnose, reinterpret, rank probabilities, prescribe, recommend new tests,
  or invent missing content.
- Remove direct identifiers from output: patient name, national ID, protocol/file
  number, phone, address, email and exact date of birth. Age/sex may remain if they
  are clinically printed in the report.
- Do not include signatures, barcodes, QR codes, administrative billing text or
  irrelevant page furniture unless clinically meaningful.
- If some text is unreadable, do not guess; mention that in warnings.
- deidentified_text must be complete enough that another clinician-oriented model
  can summarize the report without seeing the original PDF.
- document_type should be a short source-grounded label such as "Ultrasonografi",
  "Patoloji", "Epikriz", "EKG", or "Diğer tıbbi rapor".

Return only the strict JSON object.
""".strip()


class ScannedMedicalReportExtractionError(RuntimeError):
    pass


async def _extract_with_anthropic_pages(
    *,
    content: bytes,
    file_name: str,
) -> ScannedMedicalReportExtraction | None:
    """Render image-only PDF pages and read them with the existing document vision layer."""
    settings = get_settings()
    if not settings.anthropic_api_key:
        return None

    try:
        import fitz
    except PrivacyViolation:
        raise
    except Exception:
        return None

    page_texts: list[str] = []
    document_types: list[str] = []
    warnings: list[str] = []

    try:
        with fitz.open(stream=content, filetype="pdf") as document:
            for page_index, page in enumerate(document, start=1):
                pix = page.get_pixmap(matrix=fitz.Matrix(1.7, 1.7), alpha=False)
                png = pix.tobytes("png")
                review = await review_radiology_media(
                    content=png,
                    media_type="image/png",
                    modality="AUTO",
                    body_part=None,
                )
                if review is None:
                    warnings.append(f"Sayfa {page_index} görüntü okuyucusu kullanılamadı.")
                    continue

                visible = (review.visible_text or "").strip()
                if visible:
                    page_texts.append(f"[Sayfa {page_index}]\n{visible}")
                elif review.result_text or review.key_findings:
                    derived = "\n".join(
                        part
                        for part in [
                            review.result_text,
                            *review.key_findings,
                            *review.recommendations,
                        ]
                        if part
                    ).strip()
                    if derived:
                        page_texts.append(f"[Sayfa {page_index}]\n{derived}")

                if review.report_type and review.report_type != "UNKNOWN":
                    document_types.append(review.report_type)
                warnings.extend(review.limitations)

    except PrivacyViolation:
        raise
    except Exception as exc:
        raise ScannedMedicalReportExtractionError(
            f"Taranmış PDF sayfa görüntü çıkarımı başarısız: {exc}"
        ) from exc

    text = "\n\n".join(page_texts).strip()
    if len(text) < 10:
        return None

    return ScannedMedicalReportExtraction(
        deidentified_text=text[:250_000],
        document_type=(document_types[0] if document_types else "Tıbbi rapor"),
        warnings=tuple(dict.fromkeys(warnings))[:20],
        confidence=0.9,
        model=settings.claude_vision_model or "anthropic-vision",
    )


async def _extract_local_pages(content: bytes) -> ScannedMedicalReportExtraction:
    import fitz
    from app.infrastructure.medgemma_media import local_completion, strict_json_object

    settings = get_settings()
    pages: list[str] = []
    warnings = ["MedGemma ile taslak metin çıkarımı; özgün belge ve tüm sayısal değerler hekimce doğrulanmalı.",
                "Model güven skoru kalibre edilmemiştir."]
    try:
        with fitz.open(stream=content, filetype="pdf") as document:
            if document.needs_pass or not 1 <= len(document) <= 10:
                raise ScannedMedicalReportExtractionError("Yerel taranmış PDF sınırı 1–10 şifresiz sayfadır.")
            for number, page in enumerate(document, 1):
                scale = min(2.5, 2400 / max(page.rect.width, page.rect.height))
                png = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
                output = await local_completion(
                    settings, system=_INSTRUCTIONS,
                    prompt=('Bu tek sayfayı kaynak metne sadık kalarak aktar. '
                            'Yalnızca JSON: {"deidentified_text":"...", "warnings":[], "document_type":"..."}'),
                    content=png, media_type="image/png", max_tokens=3000,
                )
                result = strict_json_object(output)
                visible = result.get("deidentified_text")
                page_warnings = result.get("warnings")
                if not isinstance(visible, str) or len(visible.strip()) < 10 or not isinstance(page_warnings, list):
                    raise ScannedMedicalReportExtractionError(f"Sayfa {number} yeterli metin döndürmedi; kısmi belge kullanılmadı.")
                pages.append(f"[Sayfa {number}]\n{visible.strip()}")
                warnings.extend(f"Sayfa {number}: {w[:300]}" for w in page_warnings if isinstance(w, str))
    except (PrivacyViolation, ScannedMedicalReportExtractionError):
        raise
    except Exception:
        raise ScannedMedicalReportExtractionError("Yerel taranmış PDF çıkarımı tamamlanamadı; kısmi belge kullanılmadı.") from None

    return ScannedMedicalReportExtraction(
        deidentified_text="\n\n".join(pages), document_type="Tıbbi rapor",
        warnings=tuple(dict.fromkeys(warnings)), confidence=0.0, model=settings.local_llm_model,
    )


async def extract_scanned_medical_report_pdf(
    *,
    content: bytes,
    file_name: str,
) -> ScannedMedicalReportExtraction | None:
    if not content:
        raise ValueError("Boş PDF değerlendirilemez.")

    settings = get_settings()
    if getattr(settings, "local_only", False):
        return await _extract_local_pages(content)
    if not settings.openai_api_key:
        return None
    model = (settings.openai_lab_model or "").strip()
    if not model:
        return None

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    try:
        response = await privacy_call(client.responses.create, provider='OpenAI', call_site=__name__,
            model=model,
            store=False,
            max_output_tokens=14000,
            instructions=_INSTRUCTIONS,
            text={
                "format": {
                    "type": "json_schema",
                    "name": "medicore_scanned_medical_report_extraction_v1",
                    "strict": True,
                    "schema": _SCHEMA,
                }
            },
            input=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": (
                                f"Extract this scanned medical report faithfully. "
                                f"Source filename: {(file_name or 'report.pdf')[:512]}"
                            ),
                        },
                        {
                            "type": "input_file",
                            "filename": (file_name or "report.pdf")[:512],
                            "file_data": private_media(content, 'application/pdf', data_url=True),
                        },
                    ],
                }
            ],
        )
    except PrivacyViolation:
        raise
    except Exception as exc:
        fallback = await _extract_with_anthropic_pages(
            content=content,
            file_name=file_name,
        )
        if fallback is not None:
            return fallback
        raise ScannedMedicalReportExtractionError(
            f"Taranmış PDF tıbbi metin çıkarımı başarısız: {exc}"
        ) from exc

    output_text = str(getattr(response, "output_text", "") or "").strip()
    if not output_text:
        raise ScannedMedicalReportExtractionError(
            "Taranmış PDF modeli boş yanıt döndürdü."
        )
    try:
        payload = json.loads(output_text)
    except json.JSONDecodeError as exc:
        raise ScannedMedicalReportExtractionError(
            "Taranmış PDF modeli geçerli JSON döndürmedi."
        ) from exc

    text = "\n".join(str(payload.get("deidentified_text") or "").splitlines()).strip()
    if len(text) < 10:
        raise ScannedMedicalReportExtractionError(
            "Taranmış PDF'den yeterli klinik metin çıkarılamadı."
        )

    warnings = tuple(
        " ".join(str(item).split()).strip()[:1000]
        for item in (payload.get("warnings") or [])
        if str(item).strip()
    )[:20]
    try:
        confidence = float(payload.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(confidence, 1.0))

    return ScannedMedicalReportExtraction(
        deidentified_text=text[:250_000],
        document_type=" ".join(str(payload.get("document_type") or "").split()).strip()[:160]
        or "Tıbbi rapor",
        warnings=warnings,
        confidence=confidence,
        model=model,
    )
