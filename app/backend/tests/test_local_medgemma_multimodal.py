"""Synthetic data only; mock the model HTTP service and privacy OCR."""
import base64
import io
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image

from app.core.config import Settings
from app.domain.privacy_gateway import PrivacyViolation
from app.infrastructure.ai_privacy_client import privacy_call
from app.infrastructure.local_medgemma import LocalMedGemmaError, complete_text
from app.infrastructure.medgemma_media import local_completion, strict_json_object


def local_settings():
    return Settings(_env_file=None, local_only=True,
                    database_url="postgresql://local:synthetic@127.0.0.1:5432/test")


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def mock_reply(text, reason="stop"):
    return httpx.Response(200, json={"choices": [
        {"message": {"content": text}, "finish_reason": reason}
    ]})


class MedGemmaMultimodalTests(unittest.IsolatedAsyncioTestCase):
    async def test_image_via_privacy_boundary(self):
        config = local_settings()
        safe_image = png_bytes()

        def handler(request):
            self.assertEqual(str(request.url), "http://127.0.0.1:9379/v1/chat/completions")
            payload = json.loads(request.content)
            parts = payload["messages"][0]["content"]
            self.assertEqual(payload["model"], "medgemma-2-e4b")
            self.assertIn("Synthetic instructions", parts[0]["text"])
            self.assertEqual(parts[1]["image_url"]["url"], "data:image/png;base64," + base64.b64encode(safe_image).decode())
            return mock_reply('{"summary":"Synthetic"}')

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch("app.core.config.get_settings", return_value=config), \
             patch("app.infrastructure.ai_privacy_client._sanitize_image", return_value=(safe_image, {})) as sanitize, \
             patch("app.infrastructure.local_medgemma.httpx.AsyncClient", return_value=client):
            result = await local_completion(config, system="Synthetic instructions",
                                            prompt="Synthetic image", max_tokens=128,
                                            content=b"raw synthetic input", media_type="image/png")
        sanitize.assert_called_once()
        self.assertEqual(strict_json_object(result), {"summary": "Synthetic"})

    def test_empty_successful_ocr_only_allowed_for_local_images(self):
        from app.domain.privacy_gateway import _sanitize_image

        def empty_ocr(_image, *, allow_empty=False):
            if not allow_empty:
                raise PrivacyViolation()
            return []

        with patch("app.domain.privacy_gateway._ocr_tokens", side_effect=empty_ocr):
            with self.assertRaises(PrivacyViolation):
                _sanitize_image(png_bytes(), "image/png", ())
            sanitized, counts = _sanitize_image(png_bytes(), "image/png", (), allow_empty_ocr=True)
            self.assertTrue(sanitized.startswith(b"\x89PNG"))
            self.assertEqual(counts, {})

    async def test_disallow_external_urls_and_bad_base64(self):
        with patch("app.infrastructure.local_medgemma.httpx.AsyncClient") as client:
            for image in ("https://example.test/x.png", "file:///x.png", "data:image/png;base64,%%%"):
                with self.subTest(image=image), self.assertRaises(LocalMedGemmaError):
                    await complete_text("http://127.0.0.1:9379/v1", model="medgemma-2-e4b",
                                        system="test", user_text="test", max_tokens=100,
                                        timeout=5, image_data_url=image)
            client.assert_not_called()

    async def test_no_cloud_fallback(self):
        config = local_settings()
        op = AsyncMock()
        with patch("app.core.config.get_settings", return_value=config):
            for provider in ("Anthropic", "OpenAI", "Gemini"):
                with self.assertRaises(PrivacyViolation):
                    await privacy_call(op, provider=provider, call_site="synthetic", text="test")
        op.assert_not_awaited()

    async def test_incomplete_output_rejected(self):
        config = local_settings()
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: mock_reply("partial", "length")))
        with patch("app.core.config.get_settings", return_value=config), \
             patch("app.infrastructure.local_medgemma.httpx.AsyncClient", return_value=client):
            with self.assertRaises(LocalMedGemmaError):
                await local_completion(config, system="test", prompt="test", max_tokens=1)

    def test_json_does_not_recover_partial_or_prose(self):
        for reply in ('{"summary":', 'prefix {"summary":"test"}', '[]'):
            with self.assertRaises(LocalMedGemmaError):
                strict_json_object(reply)
        self.assertEqual(strict_json_object('```json\n{"summary":"test"}\n```'), {"summary": "test"})

    async def test_active_image_route_uses_local_model(self):
        from app.domain.report_document_image_ai import review_radiology_media
        response = json.dumps({"document_kind": "MEDICAL_IMAGE", "summary": "Synthetic",
                               "visible_text": "", "observations": ["Synthetic observation"],
                               "limitations": [], "detected_modality": "XRAY"})
        with patch("app.domain.report_document_image_ai.get_settings", return_value=local_settings()), \
             patch("app.domain.report_document_image_ai.AsyncAnthropic") as cloud, \
             patch("app.infrastructure.medgemma_media.local_completion", new=AsyncMock(return_value=response)) as local:
            result = await review_radiology_media(content=png_bytes(), media_type="image/png", modality="XRAY")
        cloud.assert_not_called()
        local.assert_awaited_once()
        self.assertEqual(result.model, "medgemma-2-e4b")
        self.assertTrue(any("MedGemma" in x for x in result.limitations))

    async def test_scanned_pdf_no_partial_pages(self):
        import fitz
        from app.domain.scanned_medical_report_pdf_ai import (
            extract_scanned_medical_report_pdf, ScannedMedicalReportExtractionError,
        )
        with fitz.open() as pdf:
            pdf.new_page(width=200, height=200)
            pdf.new_page(width=200, height=200)
            data = pdf.tobytes()
        good = '{"deidentified_text":"Synthetic report draft", "warnings":[]}'
        with patch("app.domain.scanned_medical_report_pdf_ai.get_settings", return_value=local_settings()), \
             patch("app.domain.scanned_medical_report_pdf_ai.AsyncOpenAI") as cloud, \
             patch("app.infrastructure.medgemma_media.local_completion", new=AsyncMock(side_effect=[good, "{}"])):
            with self.assertRaises(ScannedMedicalReportExtractionError):
                await extract_scanned_medical_report_pdf(content=data, file_name="test.pdf")
            cloud.assert_not_called()
        with patch("app.domain.scanned_medical_report_pdf_ai.get_settings", return_value=local_settings()), \
             patch("app.infrastructure.medgemma_media.local_completion", new=AsyncMock(side_effect=[good, good])):
            result = await extract_scanned_medical_report_pdf(content=data, file_name="test.pdf")
            self.assertIn("[Sayfa 2]", result.deidentified_text)
            self.assertEqual(result.confidence, 0.0)
