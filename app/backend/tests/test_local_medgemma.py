"""Tests for the loopback-only MedGemma text pilot; no real patient data."""
import json
import unittest
from unittest.mock import patch

import httpx

from app.core.config import Settings
from app.infrastructure.local_medgemma import (
    LocalMedGemmaError,
    complete_text,
    validate_local_base_url,
)


class LocalMedGemmaTests(unittest.IsolatedAsyncioTestCase):
    def test_loopback_only(self):
        self.assertEqual(
            validate_local_base_url("http://127.0.0.1:9379/v1/"),
            "http://127.0.0.1:9379/v1",
        )
        for invalid in (
            "https://api.openai.com/v1",
            "http://127.0.0.1.evil.test:9379/v1",
            "http://user@127.0.0.1:9379/v1",
            "http://127.0.0.1:9379/v1?x=1",
            "http://127.0.0.1:9379/wrong",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_local_base_url(invalid)

    def test_local_profile_disables_cloud_and_hbys(self):
        config = Settings(
            _env_file=None,
            local_only=True,
            database_url="postgresql://u:p@localhost:5432/db",
            anthropic_api_key="synthetic",
            openai_api_key="synthetic",
            gemini_api_key="synthetic",
            hbys_base_url="https://example.test",
        )
        self.assertEqual(config.ai_provider, "medgemma")
        self.assertIsNone(config.anthropic_api_key)
        self.assertIsNone(config.openai_api_key)
        self.assertIsNone(config.gemini_api_key)
        self.assertIsNone(config.hbys_base_url)
        self.assertFalse(config.openai_radiology_second_reader_enabled)
        self.assertFalse(config.lab_cross_read_enabled)

    def test_reject_remote_database(self):
        with self.assertRaises(ValueError):
            Settings(
                _env_file=None, local_only=True,
                database_url="postgresql://u:p@db.example.test:5432/db",
            )

    async def _call(self, handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch("app.infrastructure.local_medgemma.httpx.AsyncClient", return_value=client) as create:
            result = await complete_text(
                "http://127.0.0.1:9379/v1", model="medgemma-2-e4b",
                system="Synthetic instructions", user_text="Synthetic case",
                max_tokens=100, timeout=5,
            )
            self.assertFalse(create.call_args.kwargs["trust_env"])
            self.assertFalse(create.call_args.kwargs["follow_redirects"])
            return result

    async def test_completion_contract(self):
        def handler(request):
            self.assertEqual(str(request.url), "http://127.0.0.1:9379/v1/chat/completions")
            data = json.loads(request.content)
            self.assertEqual(data["model"], "medgemma-2-e4b")
            self.assertIn("Synthetic case", data["messages"][0]["content"])
            return httpx.Response(200, json={"choices": [{
                "message": {"content": "Synthetic reply"}, "finish_reason": "stop"
            }]})
        answer = await self._call(handler)
        self.assertEqual(answer.text, "Synthetic reply")
        self.assertEqual(answer.stop_reason, "end_turn")

    async def test_truncation(self):
        answer = await self._call(lambda _: httpx.Response(200, json={
            "choices": [{"message": {"content": "Partial"}, "finish_reason": "length"}]
        }))
        self.assertEqual(answer.stop_reason, "max_tokens")

    async def test_no_remote_redirect_or_empty_response(self):
        with self.assertRaises(LocalMedGemmaError):
            await self._call(lambda _: httpx.Response(302, headers={
                "Location": "https://example.test/v1/chat/completions"
            }))
        with self.assertRaises(LocalMedGemmaError):
            await self._call(lambda _: httpx.Response(200, json={"choices": []}))
