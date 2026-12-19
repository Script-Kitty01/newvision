# VisionCart — Agentic Eyewear Shopping Assistant (Track 04)

A Rufus-style eyewear shopping agent deployed live on **AWS App Runner / CloudFront** using **Amazon Bedrock** (`Amazon Nova Lite` + `Claude Sonnet 4.6` deliberate routing, `Titan Embed v2`), **Private Amazon S3**, **SQLite FTS5 + Persistent Context Store**, and **MediaPipe Face Landmarker**.

Turns **one request** (by text, live voice orb, prescription slip, or selfie) into a **verified eyewear cart** across Lenskart's real catalog + live Lenskart scraping (Hooper Kids, Contact Lenses, Specialty).

## One-Command Run on New / Hidden Data
Run the 28-case labelled eval suite against **any new `.zip` or `.csv` dataset** in one command:
```bash
./run_on_new_data.sh /path/to/new_dataset.zip
```
Run evals **and** launch the live FastAPI + React web server on port `8080` against the new dataset:
```bash
./run_on_new_data.sh /path/to/new_dataset.zip --serve
```

## Rubric-Aligned Engineering Architecture (P1–P5)
- **P1 · Job-to-be-Done Completion (`backend/app/catalog.py`, `cart_verifier.py`, `live_lenskart.py`)**: Hybrid SQLite hard filters + Amazon Titan Embed v2 vectors + FTS5 BM25 + 10,471-purchase cohort intelligence, deterministic optical lens pairing (`1.56` / `1.60 Blu` / `1.67` / `1.74` / `Polycarbonate 1.59` / `Progressive` / `Photochromic` / `UV400 Polarized`), budget auto-repair, store stock checks, city delivery-window SLA (e.g., *Pune by Friday*), and Lenskart Gold 2-pair BOGO offer verification.
- **P2 · Modular Skills & Persistent Context Graph (`backend/app/skills.py`, `telemetry_store.py`)**: Five structured domain skills (`Customer`, `SKU`, `Rx`, `Order`, `Store`) over normalized records with SQLite-persisted session context (`session_context`) surviving restarts.
- **P3 · Verification, Evals & Post-Deploy Loop (`evals/run_eval_harness.py`, `telemetry_store.py`)**:
  - Deterministic pre- and post-commit verifier + separated-authority SKU grounding guard (`0` hallucinated SKUs).
  - Step-level trace drawer (`ThinkingStepsBar.tsx`) with per-step latency, token counts, ₹ cost, model routing, guard verdict, and 1-click **Flag → Eval** failure capture.
  - Live autopsy APIs: `GET /api/ops/traces`, `GET /api/ops/failures?format=eval_cases`, `POST /api/ops/failures`.
- **P4 · Independent Guard Model, Hard Policy Engine & Risk-Tiered HITL (`backend/app/guard_policy.py`)**:
  - Strictly separated from the shopping agent's prompt: deterministic sandbox policy rules + independent `Amazon Nova Lite` Guard Model (`POST /api/guard/check`).
  - Pre-commit **HARD BLOCK** on prompt/tool injection, unauthorized refunds/price overrides, PII exfiltration, out-of-stock SKUs, hallucinated SKUs, incomplete astigmatism Rx (CYL without AXIS), and unsafe high-Rx Rimless frames (`>= ±4.0D`).
  - Risk-tiered HITL escalation for expired Rx, prism, anisometropia, pediatric-on-adult fit, and high-value orders (`>= ₹15,000`), plus automatic PII redaction before LLM/log writes.
- **P5 · Deliberate Model Routing & Unit Economics (`backend/app/llm_bedrock.py`)**:
  - Straightforward catalog queries route to **Amazon Nova Lite** (~₹0.04/turn); complex clinical Rx, multi-pair, Hinglish, and vision tasks escalate to **Claude Sonnet 4.6** (~₹2.40/turn), with hard cost (`₹5/turn`) and latency (`25s`) circuit breakers in code.

## Evaluation & Unit Economics (`evals/eval_report.json`, `evals/EVAL_REPORT.md`)
| Metric | Verified Result |
|---|---:|
| Labelled Eval Suite (`evals/run_eval_harness.py`) | **28 / 28 PASS (100.0%)** · **0 BLOCKER fails** |
| Unit Tests (`pytest evals/test_verifier_and_catalog.py`) | **15 / 15 PASS** |
| Hard Limits (Cost, Latency, Correctness, Privacy) | **ALL PASS** |
| Blended Cost per Order (70% Nova Lite / 30% Sonnet 4.6) | **₹0.75 / order** (**-68.8%** vs brute-force frontier, `0.03%` of ₹2,500 AOV) |
| Projected AI Spend at 100M Sessions | **₹7.49 Cr** |

## Confidential Data Hygiene
The Vision Hack dataset (`*.zip`, `*.csv`, `*.db`) and secrets (`.env`) are strictly excluded from GitLab via `.gitignore` and stored only in private AWS S3.

## Running Tests
```bash
./run_on_new_data.sh
pytest evals/test_verifier_and_catalog.py -v
```
