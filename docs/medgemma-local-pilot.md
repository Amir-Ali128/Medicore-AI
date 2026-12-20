# MedGemma 2 local multimodal pilot (development only)

This branch extends the local text pilot with a loopback-only image and scanned
report adapter. It preserves the UI, local database, lab validation and report
contracts. Keep the deployed Render branch unchanged. Research/testing only;
this is not clinical validation or a claim of KVKK compliance.

## Windows configuration

With the model already installed, in the model PowerShell:

```powershell
litert-lm --config "D:\medgemma-config.json" serve --host 127.0.0.1 --port 9379
```

In the backend PowerShell, confirm the model and activate the local profile:

```powershell
Invoke-RestMethod http://127.0.0.1:9379/v1/models
$env:AI_PROVIDER = "medgemma"
$env:LOCAL_ONLY = "true"
$env:LOCAL_LLM_BASE_URL = "http://127.0.0.1:9379/v1"
$env:LOCAL_LLM_MODEL = "medgemma-2-e4b"
$env:LOCAL_LLM_TIMEOUT_SECONDS = "180"
```

Use the existing local PostgreSQL DATABASE_URL, credentials and startup
instructions; never point the clinical client to Render. Set
`VITE_API_BASE_URL=http://127.0.0.1:8000` in the separate local frontend
PowerShell. Keep both servers bound to loopback. Never commit model weights,
.env files, patient images, local database files, or credentials.

## Scope and behavior

- Simple-case text synthesis uses MedGemma.
- Simple-case medical image and photographed report reader, and the optional
  radiology image reader, use MedGemma in local mode. The model receives
  privacy-processed embedded image bytes, never an external image URL.
- Scanned generic reports read every rendered page separately (maximum 10
  unencrypted pages). Failed page reads reject the document instead of silently
  dropping pages; successful drafts still require review of the original.
- Structured medical report text summary adapter supports local MedGemma.
- Native laboratory PDF extraction remains deterministic. Lab page images use
  local RapidOCR first-party parsing, not generative guesses at numeric values;
  unreadable tables must be reviewed manually. The existing final clinical
  synthesis uses MedGemma.
- No cloud provider fallback: hosted keys and independent cross-read routes are
  disabled in the local profile; privacy gate rejects hosted provider calls.
- Images with a successful empty OCR result can proceed ONLY to the local
  MedGemma model (e.g. a label-free research radiograph); OCR errors and
  low-confidence tokens still block. Metadata is stripped. Automatic privacy
  redaction is not infallible.
- The existing local voice engine remains separate; this is not an audio
  migration. Volumetric DICOM, native CT/MRI series, all legacy/copilot routes,
  and independent-reader workflows are not implemented by this branch.
- Local structured replies must be complete valid JSON (no malformed prose
  fallback), and uncalibrated model confidence is not a diagnostic probability.

## Verification

In the backend directory with its requirements installed:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_local_medgemma*.py" -v
```

Test with synthetic or properly de-identified research data only. Use a real
LiteRT-LM multimodal model HTTP request and then the existing local UI. Verify
text, image, scanned PDF and lab intake; test server-down and invalid reply
behavior. Test with the internet disconnected, then perform an outbound traffic
audit and security review before any patient data is processed.

The unit tests use mock inference, not a real GPU model or OCR engine. They
do not establish clinical accuracy, availability under real load, security
certification, or compatibility with every LiteRT-LM runtime version.
