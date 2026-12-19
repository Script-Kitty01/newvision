# VisionCart — Agentic Eyewear Shopping Assistant (Track 04)

> ### 🚀 Live Deployment: [https://d1to71w87z5ozu.cloudfront.net/](https://d1to71w87z5ozu.cloudfront.net/)
> **🎬 Demo Video (Loom):** [https://www.loom.com/share/616d107a30754a77ada23a8be0b53ab6](https://www.loom.com/share/616d107a30754a77ada23a8be0b53ab6)
> GitLab: git@gitlab-visionhack.lenskart.com:bushraaamira06/visionhack.git

A Rufus-style eyewear shopping agent deployed live on **AWS** (EC2 / CloudFront + Private S3) using **Amazon Bedrock** (`Amazon Nova Lite` + `Claude Sonnet 4.6` deliberate routing, `Amazon Titan Embed Text v2`), **Amazon Transcribe Streaming**, **SQLite FTS5 + Persistent Context Store**, and **MediaPipe Face Landmarker**.

VisionCart turns **one shopper request** — via **text (English/Hinglish), live voice orb, prescription slip upload, or selfie** — into a **clinically verified eyewear cart** across Lenskart's real catalog plus live Lenskart scraping (Hooper Kids, Contact Lenses, and Specialty frames).

---

## Key Capabilities
- **Multimodal Shopping Entry:**
  - **Conversational Chat (`POST /api/chat`, `/api/chat/stream`)**: Natural-language & Hinglish shopping with tile-grid recommendations, quick Add-to-Cart (`Ctrl+Enter`), and a collapsible step-level thinking/trace drawer.
  - **Live Voice Orb (`POST /api/voice/transcribe`)**: Cross-browser microphone capture streamed through Amazon Transcribe.
  - **Prescription Slip OCR (`POST /api/rx/parse`, `/api/rx/validate`)**: Extracts and validates SPH / CYL / AXIS / ADD / PD, flags incomplete astigmatism prescriptions (CYL without AXIS), expired Rx, prism, and anisometropia.
  - **Selfie Face Fit & 2D Virtual Try-On (`POST /api/face/analyze`, `/api/tryon/generate-front`)**: MediaPipe Face Landmarker (with automatic CPU fallback) measures face shape and frame width suitability and previews frames directly on the shopper's face.
- **Verified Cart Engine (`backend/app/cart_verifier.py`, `eyewear_rules.py`)**:
  - Deterministic optical lens pairing (`1.56`, `1.60 Blu`, `1.67`, `1.74`, `Polycarbonate 1.59`, `Progressive`, `Photochromic`, `UV400 Polarized`).
  - Automatic budget auto-repair, multi-quantity pricing, store stock checks, city delivery-window SLA (e.g., *Pune by Friday*), and Lenskart Gold 2-pair BOGO offer verification.

---

## One-Command Run on New / Hidden Data
Run the 28-case labelled eval suite against **any new `.zip` or `.csv` dataset** in one command:
```bash
./run_on_new_data.sh /path/to/new_dataset.zip
```
Run evals **and** launch the live FastAPI + React web server on port `8080` against the new dataset:
```bash
./run_on_new_data.sh /path/to/new_dataset.zip --serve
```

---

## Rubric-Aligned Engineering Architecture (P1–P5)
- **P1 · Job-to-be-Done Completion ([catalog.py](./backend/app/catalog.py), [cart_verifier.py](./backend/app/cart_verifier.py), [live_lenskart.py](./backend/app/live_lenskart.py))**: Hybrid SQLite hard filters + Amazon Titan Embed v2 vectors + FTS5 BM25 + 10,471-purchase cohort intelligence, deterministic optical lens pairing, budget auto-repair, store stock checks, city delivery-window SLA, and Gold 2-pair BOGO offer verification.
- **P2 · Modular Skills & Persistent Context Graph ([skills.py](./backend/app/skills.py), [telemetry_store.py](./backend/app/telemetry_store.py))**: Five structured domain skills (`Customer`, `SKU`, `Rx`, `Order`, `Store`) over normalized records with SQLite-persisted session context (`session_context`) surviving restarts.
- **P3 · Verification, Evals & Post-Deploy Loop ([run_eval_harness.py](./evals/run_eval_harness.py), [telemetry_store.py](./backend/app/telemetry_store.py))**:
  - Deterministic pre- and post-commit verifier + separated-authority SKU grounding guard (`0` hallucinated SKUs).
  - Step-level trace drawer ([ThinkingStepsBar.tsx](./frontend/src/components/ThinkingStepsBar.tsx)) with per-step latency, token counts, ₹ cost, model routing, guard verdict, and 1-click **Flag → Eval** failure capture.
  - Live autopsy APIs: `GET /api/ops/traces`, `GET /api/ops/failures?format=eval_cases`, `POST /api/ops/failures`.
- **P4 · Independent Guard Model, Hard Policy Engine & Risk-Tiered HITL ([guard_policy.py](./backend/app/guard_policy.py))**:
  - Strictly separated from the shopping agent's prompt: deterministic sandbox policy rules + independent `Amazon Nova Lite` Guard Model (`POST /api/guard/check`).
  - Pre-commit **HARD BLOCK** on prompt/tool injection, unauthorized refunds/price overrides, PII exfiltration, out-of-stock SKUs, hallucinated SKUs, incomplete astigmatism Rx (CYL without AXIS), and unsafe high-Rx Rimless frames (`>= ±4.0D`).
  - Risk-tiered HITL escalation for expired Rx, prism, anisometropia, pediatric-on-adult fit, and high-value orders (`>= ₹15,000`), plus automatic PII redaction before LLM/log writes.
- **P5 · Deliberate Model Routing & Unit Economics ([llm_bedrock.py](./backend/app/llm_bedrock.py))**:
  - Straightforward catalog queries route to **Amazon Nova Lite** (~₹0.04/turn); complex clinical Rx, multi-pair, Hinglish, and vision tasks escalate to **Claude Sonnet 4.6** (~₹2.40/turn), with hard cost (`₹5/turn`), latency (`25s`), and tool-round (`6`) circuit breakers enforced in code.

---

## Evaluation & Unit Economics
Full breakdown: [evals/EVAL_REPORT.md](./evals/EVAL_REPORT.md) · Machine-readable report: [evals/eval_report.json](./evals/eval_report.json)

| Metric | Verified Result |
|---|---:|
| Labelled Eval Suite (`evals/run_eval_harness.py`) | **28 / 28 PASS (100.0%)** · **0 BLOCKER fails** |
| Unit Tests (`pytest evals/test_verifier_and_catalog.py`) | **15 / 15 PASS** |
| Hard Limits (Cost, Latency, Correctness, Privacy) | **ALL PASS** |
| Blended Cost per Order (70% Nova Lite / 30% Sonnet 4.6) | **₹0.75 / order** (**-68.8%** vs brute-force frontier, `0.03%` of ₹2,500 AOV) |
| Projected AI Spend at 100M Sessions | **₹7.49 Cr** |

---

## Repository Structure
```text
.
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py              # FastAPI server + REST/streaming endpoints
│       ├── agent.py             # Orchestrator, model routing, tool execution & grounding
│       ├── catalog.py           # Hybrid SQLite + FTS5 BM25 + Titan v2 vector search
│       ├── cart_verifier.py     # Deterministic cart verification, BOGO & budget auto-repair
│       ├── eyewear_rules.py     # Optical lens-index & frame safety physics
│       ├── guard_policy.py      # Independent Nova Lite guard + hard pre-commit policy engine
│       ├── skills.py            # 5 modular domain skills (Customer, SKU, Rx, Order, Store)
│       ├── rx_parser.py         # Prescription slip OCR & clinical validation
│       ├── vision.py            # Selfie face-fit analysis
│       ├── tryon_front.py       # 2D frame superimposition / virtual try-on
│       ├── voice.py             # Amazon Transcribe streaming voice handler
│       ├── live_lenskart.py     # Live Lenskart catalog scrapers (Kids, Contact Lenses, Specialty)
│       ├── llm_bedrock.py       # Bedrock client, deliberate routing & INR/USD cost metering
│       └── telemetry_store.py   # Persistent SQLite session context, traces & failure-to-eval queue
├── frontend/                    # React + Vite + TypeScript UI (Chat, Verified Cart, Face Fit, Voice, Rx, Try-On)
├── evals/
│   ├── run_eval_harness.py      # 28-case severity-tiered eval harness (P1–P5 + stress tests)
│   ├── test_verifier_and_catalog.py
│   ├── EVAL_REPORT.md
│   └── eval_report.json
├── Dockerfile                   # Multi-stage Node 22 + Python 3.12 container
├── run_on_new_data.sh           # One-command eval + optional server launch on any new dataset
└── .env.example                 # Environment variable template
```

---

## Local Development & Docker

### 1. Configure Environment
Copy [.env.example](./.env.example) to `.env` and fill in your AWS credentials / dataset path:
```bash
cp .env.example .env
```

### 2. Run Backend + Built Frontend Locally
```bash
# Backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8080 --reload

# Frontend (separate terminal, dev server)
cd frontend && npm install && npm run dev
```

### 3. Run via Docker
```bash
docker build -t visioncart .
docker run -p 8080:8080 --env-file .env visioncart
```

### 4. Run Tests & Eval Harness
```bash
./run_on_new_data.sh
pytest evals/test_verifier_and_catalog.py -v
```

---

## Core API Endpoints
- **Health & Ops:** `GET /api/health`, `GET /api/ops/traces`, `GET/POST /api/ops/failures`, `POST /api/guard/check`
- **Catalog & Live Feeds:** `GET /api/catalog/capabilities`, `POST /api/catalog/search`, `GET /api/live/kids`, `GET /api/live/contact-lenses`, `GET /api/live/specialty`
- **Agent & Multimodal:** `POST /api/chat`, `POST /api/chat/stream`, `POST /api/voice/transcribe`, `POST /api/rx/parse`, `POST /api/rx/validate`, `POST /api/face/analyze`, `POST /api/tryon/generate-front`
- **Verified Cart:** `GET /api/cart/{session_id}`, `POST /api/cart/add`, `POST /api/cart/quantity`, `POST /api/cart/lens`, `POST /api/cart/swap`, `POST /api/cart/remove`, `POST /api/cart/clear/{session_id}`

---

## Confidential Data Hygiene
The Vision Hack dataset (`*.zip`, `*.csv`, `*.db`) and secrets (`.env`, `*.pem`, `*.key`) are strictly excluded from Git and GitHub via [.gitignore](./.gitignore) and stored only in private AWS S3.
