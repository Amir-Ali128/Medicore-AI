"""Single-process, memory-only queue for the synthetic-data hybrid pilot."""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.infrastructure.local_medgemma import LocalCompletion, LocalMedGemmaError


class JobPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job_id: str = Field(min_length=32, max_length=32)
    lease: str = Field(min_length=64, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    system: str = Field(min_length=1, max_length=40000)
    user_text: str = Field(min_length=1, max_length=160000)
    max_tokens: int = Field(ge=1, le=2800)


class JobResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job_id: str = Field(min_length=32, max_length=32)
    lease: str = Field(min_length=64, max_length=64)
    text: str = Field(default="", max_length=64000)
    stop_reason: Literal["end_turn", "max_tokens"] = "end_turn"
    error: bool = False


@dataclass
class _Pending:
    payload: JobPayload
    future: asyncio.Future[LocalCompletion]
    claimed: bool = False


class HybridBroker:
    """All mutations occur without intervening awaits on one event loop."""

    def __init__(self) -> None:
        self._pending: dict[str, _Pending] = {}
        self._last_poll: float | None = None

    async def submit(
        self, *, model: str, system: str, user_text: str,
        max_tokens: int, timeout: float, max_pending: int,
    ) -> LocalCompletion:
        if len(self._pending) >= max_pending:
            raise LocalMedGemmaError("Yerel model meşgul.")
        if self._last_poll is None or (
            not self._pending and time.monotonic() - self._last_poll > 20
        ):
            raise LocalMedGemmaError("Yerel worker çevrimdışı.")
        payload = JobPayload(
            job_id=secrets.token_hex(16), lease=secrets.token_hex(32),
            model=model, system=system, user_text=user_text, max_tokens=max_tokens,
        )
        future = asyncio.get_running_loop().create_future()
        self._pending[payload.job_id] = _Pending(payload, future)
        try:
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(payload.job_id, None)

    def claim(self) -> JobPayload | None:
        self._last_poll = time.monotonic()
        # One active inference at a time for the laptop.
        if any(p.claimed and not p.future.done() for p in self._pending.values()):
            return None
        for pending in self._pending.values():
            if not pending.claimed and not pending.future.done():
                pending.claimed = True
                return pending.payload
        return None

    def finish(self, result: JobResult) -> bool:
        pending = self._pending.get(result.job_id)
        if (pending is None or not pending.claimed or pending.future.done()
                or not secrets.compare_digest(pending.payload.lease, result.lease)):
            return False
        if result.error or not result.text.strip():
            pending.future.set_exception(LocalMedGemmaError("Yerel model işi tamamlayamadı."))
        else:
            pending.future.set_result(LocalCompletion(result.text.strip(), result.stop_reason))
        return True


broker = HybridBroker()
