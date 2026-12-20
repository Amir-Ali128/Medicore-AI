"""Worker-only routes. Disabled outside the hybrid pilot profile."""
from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.infrastructure.hybrid_broker import JobResult, broker


async def require_worker(authorization: Annotated[str | None, Header()] = None) -> None:
    settings = get_settings()
    if settings.ai_provider != "medgemma-hybrid" or settings.hybrid_worker_token is None:
        raise HTTPException(status_code=404)
    expected = "Bearer " + settings.hybrid_worker_token.get_secret_value()
    if authorization is None or not secrets.compare_digest(
        authorization.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Worker authentication required")


router = APIRouter(
    prefix="/hybrid-worker", dependencies=[Depends(require_worker)], include_in_schema=False
)


@router.post("/claim")
async def claim():
    job = broker.claim()
    return JSONResponse(
        {"job": job.model_dump() if job is not None else None},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/result")
async def result(payload: JobResult):
    if not broker.finish(payload):
        raise HTTPException(status_code=409, detail="Job expired or invalid lease")
    return JSONResponse({"accepted": True}, headers={"Cache-Control": "no-store"})
