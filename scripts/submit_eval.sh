#!/bin/bash
#SBATCH --job-name=swe-rebench-eval
#SBATCH --output=logs/slurm_%A_%a.out
#SBATCH --error=logs/slurm_%A_%a.err
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
# Set --array=0-N%MAX_CONCURRENT based on your dataset size and desired parallelism.
# Example: --array=0-99%10 for 100 chunks with max 10 concurrent.

set -euo pipefail

# --- Configuration (override via environment or edit below) ---
DATASET="${DATASET:-nebius/SWE-rebench-V2}"
CHUNK_SIZE="${CHUNK_SIZE:-50}"
SIF_DIR="${SIF_DIR:-/scratch/sif/swe-rebench-v2}"
REPORT_DIR="${REPORT_DIR:-reports}"
RUNTIME="${RUNTIME:-apptainer}"
WRITABLE_MODE="${WRITABLE_MODE:-tmpfs}"
MAX_WORKERS="${MAX_WORKERS:-1}"

# --- Derived ---
OFFSET=$((SLURM_ARRAY_TASK_ID * CHUNK_SIZE))

mkdir -p "$REPORT_DIR" logs

echo "Task ${SLURM_ARRAY_TASK_ID}: offset=${OFFSET}, chunk_size=${CHUNK_SIZE}"

python3 scripts/eval.py \
    --hf-dataset "$DATASET" \
    --hf-offset "$OFFSET" \
    --hf-length "$CHUNK_SIZE" \
    --runtime "$RUNTIME" \
    --sif-dir "$SIF_DIR" \
    --writable-mode "$WRITABLE_MODE" \
    --golden-eval \
    --max-workers "$MAX_WORKERS" \
    --report-json "${REPORT_DIR}/eval_${SLURM_ARRAY_TASK_ID}.json"

echo "Task ${SLURM_ARRAY_TASK_ID} complete."
