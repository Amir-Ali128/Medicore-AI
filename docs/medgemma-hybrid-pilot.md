# Medicore + local MedGemma: hybrid pilot

Render hosts the existing website/API; a Windows worker makes outbound HTTPS
claims, runs text inference at 127.0.0.1:9379/v1, and returns results over HTTPS.
No public port, tunnels, model-weight upload, hosted AI fallback, or GitHub
secrets. Only the existing simplified clinical text interpretation routes are
wired to the hybrid broker; raw image inference, PDF extraction and other AI
features are not ported. Their cloud providers are disabled in this profile.

## Staging only

Use synthetic cases and a separate staging service/database; do not enable this
on a live patient system. The existing URL
https://medicore-ai-rto3.onrender.com is the production target for later review,
not the initial staging endpoint. Review existing authentication, patient
redaction, logging, output quality and integrity, frontend timeouts, local
model context, and privacy/regulatory requirements before production. In this
hybrid architecture, patient data would still traverse and may reside on
Render even though inference occurs on the PC. De-identification is not a
guarantee of anonymity. This pilot is not a clinical diagnostic system.

For staging use branch medicore-hybrid, root app/backend, the existing build
and start commands, exactly one ASGI worker and one service replica (queue is
in process memory, lost on restart). Configure:

- AI_PROVIDER=medgemma-hybrid
- LOCAL_ONLY=false
- LOCAL_LLM_MODEL=medgemma-2-e4b
- HYBRID_JOB_TIMEOUT_SECONDS=180
- HYBRID_MAX_PENDING=1
- HYBRID_WORKER_TOKEN: generate a random 64-character hexadecimal secret with
  python -c "import secrets; print(secrets.token_hex(32))"
  Store in the Render Environment settings and in the local worker process.
  Never commit/share it. Keep existing unrelated staging settings; use a
  separate database. Do not reuse production patient data.

## Windows setup

Keep your already-working LiteRT-LM server running in the first PowerShell:
```powershell
litert-lm --config "D:\medgemma-config.json" serve --host 127.0.0.1 --port 9379
```
In a second PowerShell:
```powershell
git clone --branch medicore-hybrid https://github.com/Amir-Ali128/Medicore-AI.git
cd Medicore-AI\app\backend
python -m pip install httpx pydantic
$env:HYBRID_BACKEND_URL = "https://YOUR-STAGING-SERVICE.onrender.com"
$env:HYBRID_WORKER_TOKEN = Read-Host "Paste staging worker token"
python -m app.infrastructure.hybrid_worker
```
Clone into a new directory or check out the branch in a clean clone. The
worker does not contact any provider other than your specified staging origin
and loopback LiteRT. Keep both terminals and the PC awake. If the worker
disappears or a request times out, the job fails; no cloud failover or retry
of clinical content. A busy queue rejects more submissions. Staging calls
may take up to the configured timeout (and report validation may trigger a
second model call); verify frontend and hosting request limits.

Test with a synthetic clinical case using the existing Medicore report
button, verify worker shows "Job completed", verify GPU use with nvidia-smi,
and confirm the report meets required headings. Stop the worker, wait at
least 20 seconds, and verify a new report fails instead of using hosted AI.
The single-process queue and static shared secret are pilot measures; before
production, add stronger worker identity, rate limits, durable job design if
required, monitoring and a security/clinical validation review.
