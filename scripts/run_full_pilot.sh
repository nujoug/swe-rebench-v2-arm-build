#!/bin/bash
# Full pipeline: build instance images + eval for one-per-repo tasks
# Assumes base images are already built.
set -euo pipefail

TASKS_JSON="${1:-one_per_repo_tasks.json}"
PLATFORM="${PLATFORM:-linux/arm64}"
MAX_WORKERS="${MAX_WORKERS:-4}"
REPORT_JSON="${REPORT_JSON:-one_per_repo_eval_report.json}"
CHUNK_SIZE="${CHUNK_SIZE:-100}"

echo "=== Building instance images ==="
echo "Tasks: $(python3 -c "import json; print(len(json.load(open('$TASKS_JSON'))))")"
echo "Platform: $PLATFORM"
echo ""

# Build instance images with keep-going (some may fail)
python3 scripts/build_instance_images.py \
  --json "$TASKS_JSON" \
  --template combine.Dockerfile.j2 \
  --output-dir dockerfiles \
  --platform "$PLATFORM" \
  --keep-going \
  --max-workers "$MAX_WORKERS" 2>&1 | tee build_instance.log

echo ""
echo "=== Running evaluations ==="
python3 scripts/eval.py \
  --json "$TASKS_JSON" \
  --golden-eval \
  --max-workers "$MAX_WORKERS" \
  --report-json "$REPORT_JSON" 2>&1

echo ""
echo "=== Done ==="
echo "Report: $REPORT_JSON"
