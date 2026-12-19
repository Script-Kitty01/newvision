# VisionCart — Agentic Eyewear Shopping Assistant (Track 04)

A Rufus-style eyewear shopping agent deployed live on **AWS App Runner** using **Amazon Bedrock** (`Claude Sonnet 4.6`, `Nova Lite`, `Titan Embed v2`), **Private Amazon S3**, and **MediaPipe Face Landmarker**.

Turns **one request** (by text, live voice orb, or selfie) into a **verified eyewear cart** across Lenskart's real catalog.

## Key Capabilities
- **Hybrid Search Engine (`backend/app/catalog.py`)**: Deterministic SQLite hard filters (classification, shape, rim type, normalized color, size, material, gender, brand family, budget) combined with **Amazon Titan Embed v2** semantic vectors, FTS5 BM25 keyword search, and **cohort purchase intelligence** from 10,471 customer records.
- **Deterministic Cart & Verifier (`backend/app/cart_verifier.py`)**: Zero hallucinated SKUs or LLM arithmetic — verifies SKU existence, prescription-safe rim & high-index lens pairing (`1.56` / `1.60 Blu` / `1.67` / `1.74` / `UV400 Polarized`), landed budget caps, PD-to-frame-width alignment, and automatic budget self-repair.
- **Selfie Face Structure Analyzer + 2D Virtual Try-On (`FaceFitModal.tsx`, `TryOnModal.tsx`)**: Browser-side MediaPipe Face Landmarker measures forehead/cheekbone/jaw ratios and eye anchors, enriched by **Bedrock Claude Vision**, with 1-click editable fit chips and 2D studio-keyed glasses try-on.
- **Voice Shopping Orb (`VoiceModal.tsx`)**: Browser Web Speech API voice-to-cart mode with live transcription and pastel glassmorphism UI.
- **Confidential Data Hygiene**: The Vision Hack dataset stays strictly in private AWS S3 and is excluded from GitLab via `.gitignore`.

## Architecture
- **Backend**: FastAPI (`backend/app/`), Python 3.12, boto3 (Bedrock + S3), SQLite FTS5 + NumPy cosine similarity.
- **Frontend**: React 19, Vite, TypeScript, Tailwind CSS v4, `@mediapipe/tasks-vision`.
- **Cloud Deployment**: Single multi-stage Docker container pushed to Amazon ECR and served over HTTPS via AWS App Runner with an IAM Instance Role (no hardcoded AWS keys).

## Running Tests
```bash
python3 evals/test_verifier_and_catalog.py
```
