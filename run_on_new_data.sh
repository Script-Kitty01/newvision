#!/usr/bin/env bash
# One-command runner for VisionCart on any new/unseen dataset (.zip or .csv).
# Usage:
#   ./run_on_new_data.sh /path/to/new_dataset.zip
#   ./run_on_new_data.sh /path/to/new_dataset.csv --serve
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATASET="${1:-$ROOT_DIR/odin_synthetic_customers_real_catalog.zip}"
SERVE_FLAG="${2:-}"

if [[ ! -f "$DATASET" ]]; then
  echo "ERROR: Dataset not found at $DATASET" >&2
  exit 1
fi

PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi

echo "==> Running VisionCart 28-case labelled eval harness on: $DATASET"
"$PYTHON_BIN" "$ROOT_DIR/evals/run_eval_harness.py" --dataset "$DATASET"

if [[ "$SERVE_FLAG" == "--serve" ]]; then
  echo "==> Starting VisionCart server on port ${PORT:-8080} with LOCAL_DATASET_ZIP=$DATASET"
  export LOCAL_DATASET_ZIP="$DATASET"
  exec "$PYTHON_BIN" -m uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8080}"
fi
