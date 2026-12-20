"""Application configuration.

Central, typed settings object loaded from environment variables (or a local
`.env` file). All other modules must depend on `get_settings()` rather than
reading environment variables directly, keeping configuration a single,
injectable source of truth.
"""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote_plus, urlsplit
from typing import Literal

from pydantic import Field, SecretStr, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the MediCore AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -----------------------------------------------------
    app_name: str = "MediCore AI"
    environment: str = "development"
    debug: bool = False
    ai_privacy_mode: Literal["strict"] = "strict"
    api_v1_prefix: str = "/api/v1"

    # Opt-in local AI profile; the ordinary cloud deployment remains unchanged.
    ai_provider: Literal["cloud", "medgemma", "medgemma-hybrid"] = "cloud"
    local_only: bool = False
    local_llm_base_url: str = "http://127.0.0.1:9379/v1"
    local_llm_model: str = "medgemma-2-e4b"
    local_llm_timeout_seconds: float = Field(default=180.0, ge=5.0, le=600.0)
    hybrid_worker_token: SecretStr | None = None
    hybrid_job_timeout_seconds: float = Field(default=180.0, ge=15.0, le=300.0)
    hybrid_max_pending: int = Field(default=1, ge=1, le=4)

    # Optional operator override; otherwise verified local assets prepared at startup.
    clinical_voice_model_path: str | None = None

    consistency_section_enabled: bool = False
    lab_consistency_rules_enabled: bool = False
    report_consistency_enabled: bool = False
    lab_cross_read_enabled: bool = False

    # --- HBYS (hospital information system) integration -----------------
    # Disabled unless a base URL is set. The key is sent as a Bearer token.
    hbys_base_url: str | None = None
    hbys_api_key: str | None = None
    hbys_timeout_seconds: float = 10.0
    # Lets individual (patient-role) accounts use the HBYS page. Honoured ONLY when
    # the connected HBYS identifies itself as the synthetic simulator; it can never
    # open a real hospital system to individual users.
    hbys_individual_access: bool = False

    # --- Render / direct database URL -----------------------------------
    # Render provides DATABASE_URL. Prefer this when present.
    database_url: str | None = None

    # --- PostgreSQL fallback --------------------------------------------
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "medicore"
    postgres_password: str = "medicore"
    postgres_db: str = "medicore"

    # --- SQLAlchemy engine ----------------------------------------------
    db_echo: bool = False
    db_pool_pre_ping: bool = True
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # --- Reference data import ------------------------------------------
    csv_import_default_source: str = "reference_full_demographic_FINAL_v11"

    # --- Claude extraction (Module I) -----------------------------------
    anthropic_api_key: str | None = None
    claude_extraction_model: str | None = None

    # --- Claude clinical hypothesis copilot (Module J) ------------------
    claude_hypothesis_model: str | None = None

    # --- Experimental X-ray / ultrasound image review -------------------
    # Maximum-quality Claude vision profile. Runtime deployments can override this
    # with CLAUDE_VISION_MODEL without changing code.
    claude_vision_model: str = "claude-opus-5"

    # --- OpenAI independent radiology second reader ----------------------
    # Runtime-only secret; the original image is read independently. Prefer the
    # current frontier model when the project has access. Provider isolation in the
    # radiology router keeps Claude/Gemini available if OpenAI access is unavailable.
    openai_api_key: str | None = None
    openai_vision_model: str = "gpt-6-astra"
    openai_radiology_second_reader_enabled: bool = True

    # --- Direct OpenAI/Astra laboratory document reader ------------------
    # Keep the highest-quality multimodal model on extraction, where OCR/table
    # fidelity matters most. Clinical synthesis consumes already-validated structured
    # facts and can use a lower-latency model independently.
    openai_lab_model: str = "gpt-6-astra"
    openai_lab_clinical_model: str = "gpt-5.6-luna"
    openai_lab_extraction_enabled: bool = True
    native_lab_required: bool = True

    # --- Gemini independent radiology third reader -----------------------
    # Maximum-quality multimodal profile. Gemini 3.1 Pro is currently preview;
    # deployments that require GA-only models can override this with
    # GEMINI_VISION_MODEL=gemini-3.8-flash without changing code.
    gemini_api_key: str | None = None
    gemini_vision_model: str = "gemini-3.1-pro-preview"
    gemini_radiology_third_reader_enabled: bool = True

    # --- Production hardening -------------------------------------------
    # External AI calls are optional dependencies. Bound both the number of
    # concurrent requests and the amount of time any request may occupy a worker.
    ai_call_timeout_seconds: float = Field(default=45.0, ge=1.0, le=180.0)
    # Table transcription needs its own budget even when generic AI calls are
    # configured for short responses. Leave room in the 120s document deadline
    # for a 15s audit and the existing 18s fallback.
    lab_document_read_timeout_seconds: float = Field(default=75.0, ge=30.0, le=80.0)
    ai_queue_timeout_seconds: float = Field(default=2.0, ge=0.05, le=30.0)
    ai_max_concurrency: int = Field(default=4, ge=1, le=32)
    ai_circuit_breaker_failures: int = Field(default=3, ge=1, le=20)
    ai_circuit_breaker_recovery_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=600.0,
    )

    # Readiness is intentionally much faster than model calls: health probes must
    # never accumulate while a database or dependency is unhealthy.
    health_check_timeout_seconds: float = Field(default=2.0, ge=0.1, le=10.0)

    # Binary upload limits remain configurable but bounded so an accidental env
    # value cannot turn one worker into an unbounded in-memory file buffer.
    lab_extraction_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1 * 1024 * 1024,
        le=25 * 1024 * 1024,
    )
    radiology_image_max_bytes: int = Field(
        default=15 * 1024 * 1024,
        ge=1 * 1024 * 1024,
        le=25 * 1024 * 1024,
    )

    # The configured ONNX engine is CPU-safe by default on small Render workers.
    # Model manifests still own the clinical batch limit; these settings only bound
    # process resources and concurrent execution.
    onnx_max_concurrency: int = Field(default=2, ge=1, le=16)
    onnx_concurrency_wait_seconds: float = Field(default=2.0, ge=0.05, le=30.0)
    onnx_intra_op_threads: int = Field(default=1, ge=1, le=16)
    onnx_inter_op_threads: int = Field(default=1, ge=1, le=16)

    @model_validator(mode="after")
    def _enforce_local_profile(self) -> Settings:
        hybrid = self.ai_provider == "medgemma-hybrid"
        if not self.local_only and self.ai_provider != "medgemma" and not hybrid:
            return self
        if hybrid:
            if self.local_only:
                raise ValueError("Hybrid mode and LOCAL_ONLY cannot be combined.")
            token = self.hybrid_worker_token.get_secret_value() if self.hybrid_worker_token else ""
            if len(token) < 32 or any(ch.isspace() for ch in token):
                raise ValueError("HYBRID_WORKER_TOKEN requires at least 32 non-whitespace characters.")
        else:
            self.local_only = True
            self.ai_provider = "medgemma"
        from app.infrastructure.local_medgemma import validate_local_base_url
        validate_local_base_url(self.local_llm_base_url)
        if not self.local_llm_model.strip():
            raise ValueError("LOCAL_LLM_MODEL must not be empty.")
        # No fallback to hosted AI, including when an old .env has cloud keys.
        self.anthropic_api_key = None
        self.openai_api_key = None
        self.gemini_api_key = None
        self.openai_radiology_second_reader_enabled = False
        self.gemini_radiology_third_reader_enabled = False
        self.openai_lab_extraction_enabled = False
        self.lab_cross_read_enabled = False
        # Disable external hospital-system export in this local profile.
        self.hbys_base_url = None
        self.hbys_api_key = None
        self.hbys_individual_access = False
        db_host = urlsplit(self.database_url).hostname if self.database_url else self.postgres_host
        if not hybrid and db_host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Local mode requires a local PostgreSQL database; check DATABASE_URL/POSTGRES_HOST.")
        return self

    @staticmethod
    def _with_driver(url: str, driver: str) -> str:
        """Convert Render/Postgres URL into SQLAlchemy driver URL."""
        if url.startswith(f"postgresql+{driver}://"):
            return url

        if url.startswith("postgresql://"):
            return url.replace("postgresql://", f"postgresql+{driver}://", 1)

        if url.startswith("postgres://"):
            return url.replace("postgres://", f"postgresql+{driver}://", 1)

        return url

    @computed_field  # type: ignore[prop-decorator]
    @property
    def async_database_url(self) -> str:
        """SQLAlchemy async URL used by the FastAPI application."""
        if self.database_url:
            return self._with_driver(self.database_url, "asyncpg")

        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)

        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sync_database_url(self) -> str:
        """SQLAlchemy sync URL used by Alembic migrations."""
        if self.database_url:
            return self._with_driver(self.database_url, "psycopg")

        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)

        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached, process-wide `Settings` instance (DI entry point)."""
    return Settings()


settings: Settings = get_settings()
