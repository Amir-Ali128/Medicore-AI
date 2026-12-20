"""Synthetic-only tests for the outbound worker protocol."""
import asyncio
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from app.api.routes import hybrid_worker
from app.core.config import Settings
from app.infrastructure.hybrid_broker import HybridBroker, JobResult
from app.infrastructure.hybrid_worker import validate_backend_url
from app.infrastructure.local_medgemma import LocalMedGemmaError


TOKEN = "test-only-not-a-real-token-" + "0" * 40


def settings(**kwargs):
    values = dict(ai_provider="medgemma-hybrid", hybrid_worker_token=TOKEN,
                  database_url="postgresql://u:p@db.example.test:5432/db")
    values.update(kwargs)
    return Settings(_env_file=None, **values)


def submit(broker, timeout=1):
    return broker.submit(model="medgemma-2-e4b", system="Synthetic instructions",
                         user_text="Synthetic case", max_tokens=50,
                         timeout=timeout, max_pending=1)


class HybridTests(unittest.IsolatedAsyncioTestCase):
    def test_config(self):
        s = settings(anthropic_api_key="test", openai_api_key="test",
                     gemini_api_key="test", hbys_base_url="https://example.test")
        self.assertFalse(s.local_only)
        for name in ("anthropic_api_key", "openai_api_key", "gemini_api_key", "hbys_base_url"):
            self.assertIsNone(getattr(s, name))
        for invalid in ({"hybrid_worker_token": None}, {"hybrid_worker_token": "short"},
                        {"local_only": True}):
            with self.assertRaises(ValueError):
                settings(**invalid)

    def test_https_origin(self):
        self.assertEqual(validate_backend_url("https://example.test/"), "https://example.test")
        for url in ("http://example.test", "https://user:pw@example.test",
                    "https://example.test/path", "https://example.test?x=1"):
            with self.assertRaises(ValueError):
                validate_backend_url(url)

    async def test_offline_queue_timeout_and_lease(self):
        b = HybridBroker()
        with self.assertRaises(LocalMedGemmaError):
            await submit(b)
        self.assertIsNone(b.claim())
        task = asyncio.create_task(submit(b))
        await asyncio.sleep(0)
        with self.assertRaises(LocalMedGemmaError):
            await submit(b)
        job = b.claim()
        self.assertIsNone(b.claim())
        bad = JobResult(job_id=job.job_id, lease="0" * 64, text="wrong")
        self.assertFalse(b.finish(bad))
        result = JobResult(job_id=job.job_id, lease=job.lease, text="Synthetic response")
        self.assertTrue(b.finish(result))
        self.assertFalse(b.finish(result))
        self.assertEqual((await task).text, "Synthetic response")
        timed = asyncio.create_task(submit(b, 0.01))
        await asyncio.sleep(0)
        job = b.claim()
        with self.assertRaises(TimeoutError):
            await timed
        self.assertFalse(b.finish(JobResult(job_id=job.job_id, lease=job.lease, text="late")))

    async def test_authorized_worker_roundtrip(self):
        b = HybridBroker()
        app = FastAPI()
        app.include_router(hybrid_worker.router)
        auth = {"Authorization": "Bearer " + TOKEN}
        with patch.object(hybrid_worker, "get_settings", return_value=settings()), patch.object(hybrid_worker, "broker", b):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://example.test") as client:
                self.assertEqual((await client.post("/hybrid-worker/claim")).status_code, 401)
                self.assertEqual((await client.post("/hybrid-worker/claim", headers={"Authorization":"Bearer wrong"})).status_code, 401)
                self.assertIsNone((await client.post("/hybrid-worker/claim", headers=auth)).json()["job"])
                task = asyncio.create_task(submit(b))
                await asyncio.sleep(0)
                response = await client.post("/hybrid-worker/claim", headers=auth)
                self.assertEqual(response.headers["cache-control"], "no-store")
                job = response.json()["job"]
                data = {"job_id": job["job_id"], "lease": job["lease"], "text": "Synthetic reply"}
                self.assertEqual((await client.post("/hybrid-worker/result", headers=auth, json=data)).status_code, 200)
                self.assertEqual((await task).text, "Synthetic reply")
                self.assertEqual((await client.post("/hybrid-worker/result", headers=auth, json=data)).status_code, 409)
