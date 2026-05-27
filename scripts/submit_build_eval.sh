#!/bin/bash
#SBATCH --job-name=swe-arm-eval
#SBATCH --output=logs/slurm_%A_%a.out
#SBATCH --error=logs/slurm_%A_%a.err
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=12:00:00
# Set --array based on total tasks / CHUNK_SIZE.
# Example: 3603 tasks, CHUNK_SIZE=100 → --array=0-36%8 (37 chunks, max 8 nodes)
#
# Submit:
#   sbatch --array=0-36%8 scripts/submit_build_eval.sh
#
# Or override defaults:
#   CHUNK_SIZE=50 GITLAB_REGISTRY=registry.example.com/namespace/swerebenchv2images \
#     sbatch --array=0-72%8 scripts/submit_build_eval.sh

set -euo pipefail

# --- Configuration (override via environment or edit below) ---
JSON_FILE="${JSON_FILE:-ready_tasks.json}"
CHUNK_SIZE="${CHUNK_SIZE:-100}"
PLATFORM="${PLATFORM:-linux/arm64}"
MAX_WORKERS="${MAX_WORKERS:-8}"
REPORT_DIR="${REPORT_DIR:-reports}"
TEMPLATE="${TEMPLATE:-combine.Dockerfile.j2}"
GITLAB_REGISTRY="${GITLAB_REGISTRY:-}"
BASE_IMAGE_REGISTRY="${BASE_IMAGE_REGISTRY:-}"

# --- Derived ---
TASK_ID="${SLURM_ARRAY_TASK_ID:-0}"
START_INDEX=$((TASK_ID * CHUNK_SIZE))
REPORT_FILE="${REPORT_DIR}/eval_chunk_${TASK_ID}.json"

mkdir -p "$REPORT_DIR" logs dockerfiles

echo "============================================="
echo "SLURM Job: ${SLURM_JOB_ID:-local}, Array Task: ${TASK_ID}"
echo "Chunk: start_index=${START_INDEX}, count=${CHUNK_SIZE}"
echo "Platform: ${PLATFORM}"
echo "Max workers: ${MAX_WORKERS}"
echo "Report: ${REPORT_FILE}"
echo "GitLab registry: ${GITLAB_REGISTRY:-none}"
echo "============================================="

# --- QEMU setup (required on every node for ARM emulation) ---
echo "Setting up QEMU binfmt for ARM..."
docker run --privileged --rm tonistiigi/binfmt --install arm64 2>/dev/null || true

# Verify QEMU works
ARCH=$(docker run --rm --platform linux/arm64 debian:bookworm-slim uname -m 2>/dev/null || echo "FAILED")
if [ "$ARCH" != "aarch64" ]; then
    echo "ERROR: QEMU ARM emulation not working (got: $ARCH)" >&2
    exit 1
fi
echo "QEMU ARM emulation OK"

# --- Build base images if not present ---
echo "Checking base images..."
python3 scripts/build_all_arm_bases.py \
    --platform "$PLATFORM" \
    --skip-existing \
    --keep-going \
    --max-workers 1

# --- Run build-eval-cleanup pipeline ---
CMD=(
    python3 scripts/build_eval_cleanup.py
    --json "$JSON_FILE"
    --template "$TEMPLATE"
    --platform "$PLATFORM"
    --max-workers "$MAX_WORKERS"
    --start-index "$START_INDEX"
    --count "$CHUNK_SIZE"
    --report-json "$REPORT_FILE"
    --skip-done
)

if [ -n "$GITLAB_REGISTRY" ]; then
    CMD+=(--gitlab-registry "$GITLAB_REGISTRY")
fi

if [ -n "$BASE_IMAGE_REGISTRY" ]; then
    CMD+=(--base-image-registry "$BASE_IMAGE_REGISTRY")
fi

echo "Running: ${CMD[*]}"
"${CMD[@]}"

echo "============================================="
echo "Chunk ${TASK_ID} complete. Report: ${REPORT_FILE}"
echo "============================================="
