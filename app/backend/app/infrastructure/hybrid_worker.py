"""Run on the PC, never on Render. Outbound TLS only; no exposed GPU port."""
from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit

import httpx

from app.infrastructure.hybrid_broker import JobPayload, JobResult
from app.infrastructure.local_medgemma import complete_text, validate_local_base_url


def validate_backend_url(url: str) -> str:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or parsed.path not in ("", "/") or parsed.port not in (None, 443)):
        raise ValueError("HYBRID_BACKEND_URL must be an HTTPS origin.")
    return url.rstrip("/")


async def serve() -> None:
    backend = validate_backend_url(os.environ["HYBRID_BACKEND_URL"])
    token = os.environ["HYBRID_WORKER_TOKEN"]
    if len(token) < 32 or any(ch.isspace() for ch in token):
        raise ValueError("Invalid worker token.")
    local_url = validate_local_base_url(
        os.environ.get("LOCAL_LLM_BASE_URL", "http://127.0.0.1:9379/v1")
    )
    model = os.environ.get("LOCAL_LLM_MODEL", "medgemma-2-e4b")
    timeout = float(os.environ.get("LOCAL_LLM_TIMEOUT_SECONDS", "150"))
    if not 5 <= timeout <= 280:
        raise ValueError("Invalid local timeout.")
    print("Hybrid worker started. Waiting for jobs...", flush=True)
    async with httpx.AsyncClient(
        base_url=backend, headers={"Authorization": "Bearer " + token},
        timeout=15, trust_env=False, follow_redirects=False,
    ) as client:
        while True:
            try:
                response = await client.post("/hybrid-worker/claim")
                if response.status_code in (401, 403, 404):
                    print("Worker not authorized or hybrid routes unavailable. Stopped.", flush=True)
                    return
                response.raise_for_status()
                raw = response.json()["job"]
                if raw is None:
                    await asyncio.sleep(2)
                    continue
                job = JobPayload.model_validate(raw)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                print("Worker connection unavailable; retrying in 5 seconds.", flush=True)
                await asyncio.sleep(5)
                continue
            result = JobResult(job_id=job.job_id, lease=job.lease, error=True)
            try:
                if job.model != model:
                    raise ValueError("Unexpected requested model")
                completion = await complete_text(
                    local_url, model=model, system=job.system, user_text=job.user_text,
                    max_tokens=job.max_tokens, timeout=timeout,
                )
                result = JobResult(job_id=job.job_id, lease=job.lease,
                                   text=completion.text, stop_reason=completion.stop_reason)
            except Exception:
                # Do not log prompts, clinical reports, tokens, or server bodies.
                print("Local inference failed.", flush=True)
            try:
                response = await client.post("/hybrid-worker/result", json=result.model_dump())
                if response.status_code in (401, 403, 404):
                    print("Worker not authorized. Stopped.", flush=True)
                    return
                if response.status_code == 409:
                    print("Job expired; result discarded.", flush=True)
                else:
                    response.raise_for_status()
                    print("Job completed." if not result.error else "Job failed.", flush=True)
            except httpx.HTTPError:
                print("Result delivery failed; not replaying job.", flush=True)
            await asyncio.sleep(1)


if __name__ == "__main__":
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        print("Worker stopped.")
    except (KeyError, ValueError):
        raise SystemExit("Check HYBRID_BACKEND_URL, HYBRID_WORKER_TOKEN, and local model settings.") from None
