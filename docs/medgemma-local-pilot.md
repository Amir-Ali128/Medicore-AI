# MedGemma 2 local text pilot (development only)

This branch adds an opt-in local, loopback-only text integration to the existing
simple-case clinical assessment endpoints. Do not merge into the deployed
Render branch without review. This is not a clinical-use authorization.

## Windows prerequisites

Start the previously installed LiteRT-LM model server on the same machine as
the backend:

```powershell
litert-lm --config "D:\medgemma-config.json" serve --host 127.0.0.1 --port 9379
Invoke-RestMethod http://127.0.0.1:9379/v1/models
```

The configured model alias must be `medgemma-2-e4b`. Confirm that CPU/GPU and
context settings match your installed runtime. Keep the model weights outside
Git; do not commit patients, model weights, credentials, or local .env files.

Use an independent local PostgreSQL database (not the Render DB). In the
backend's local `.env`, set:

```dotenv
AI_PROVIDER=medgemma
LOCAL_ONLY=true
LOCAL_LLM_BASE_URL=http://127.0.0.1:9379/v1
LOCAL_LLM_MODEL=medgemma-2-e4b
LOCAL_LLM_TIMEOUT_SECONDS=180
```

Preserve the project's existing local startup, auth and migration instructions.
The frontend must point at the local FastAPI backend, not Render.

## Pilot scope

- Text synthesis through the existing simple-case AI-interpretation routes.
- Existing deterministic lab status, privacy gateway and report headings remain.
- Hosted AI keys are disabled and the provider-send boundary rejects hosted calls.
- External HBYS export is disabled and remote PostgreSQL is rejected.
- This is **not** a complete local migration. Raw imaging, direct PDF readers,
  the compact clinical copilot, and independent cross-read routes still require
  separate adapters; they are unavailable or may return a non-AI fallback.
  Never present repeated calls to one model as independent model reviews.
- Existing OCR, local voice, assets and database setup must be verified offline.
  Model output, especially the quantized checkpoint and Turkish medical text,
  requires independent specialist evaluation. No model-generated diagnosis is
  a clinical decision.

## Verification

In the backend directory, run:

```powershell
python -m unittest discover -s tests -p test_local_medgemma.py
```

Then, with the real local server running, use the existing simple-case UI with
synthetic data or de-identified research examples. Check all report headings,
the returned model name, deterministic lab classification, no truncation, and
the behavior when the local server is stopped. Verify with network blocked
before considering any offline deployment. The mocked tests do not establish
clinical accuracy or runtime compatibility on a specific GPU.
