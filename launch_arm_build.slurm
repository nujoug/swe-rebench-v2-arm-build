#!/bin/bash
#SBATCH --partition=YOUR_PARTITION
#SBATCH --job-name=arm64-build
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=1-00:00:00
#SBATCH --exclude=lego-cg1-qs-89
#SBATCH --output=slurm_logs/arm_build_p%x_%A_%a.out
#SBATCH --error=slurm_logs/arm_build_p%x_%A_%a.err

# Usage: sbatch --array=0   launch_arm_build.slurm <part_index> [num_shards]
#        sbatch --array=0-1 launch_arm_build.slurm <part_index>
#
# num_shards: optional override (default: auto from --array size).
#             Use this to retry a single failed chunk from a multi-shard run:
#   e.g. sbatch --array=0   launch_arm_build.slurm 3 2   (retry chunk 0 of a 2-shard split)
#        sbatch --array=0-1 launch_arm_build.slurm 10    (2 chunks, auto NUM_SHARDS=2)
#        sbatch --array=0   launch_arm_build.slurm 2     (1 chunk, all tasks)
#
# Verification:
#   default SKIP_EVAL=1 builds and uploads successful builds without golden eval.
#   set SKIP_EVAL=0 to run golden eval before upload.

PART_INDEX="${1:?Usage: sbatch launch_arm_build.slurm <part_index> [num_shards]}"

# ── Configuration ─────────────────────────────────────────────
NUM_SHARDS="${2:-${SLURM_ARRAY_TASK_COUNT:-1}}"
NUM_WORKERS=8
SCRIPT_DIR="${SLURM_SUBMIT_DIR}"
JSON_FILE="${SCRIPT_DIR}/ready_tasks_part_${PART_INDEX}.json"
SKIP_EVAL="${SKIP_EVAL:-1}"
# ──────────────────────────────────────────────────────────────

if [ ! -f "${JSON_FILE}" ]; then
    echo "ERROR: JSON file not found: ${JSON_FILE}"
    exit 1
fi

TOTAL_TASKS=$(python3 -c "import json; print(len(json.load(open('${JSON_FILE}'))))")
TASKS_PER_SHARD=$(( (TOTAL_TASKS + NUM_SHARDS - 1) / NUM_SHARDS ))
START_INDEX=$(( SLURM_ARRAY_TASK_ID * TASKS_PER_SHARD ))
REMAINING=$(( TOTAL_TASKS - START_INDEX ))
COUNT=$(( REMAINING < TASKS_PER_SHARD ? REMAINING : TASKS_PER_SHARD ))
REPORT_FILE="${SCRIPT_DIR}/eval_report_part_${PART_INDEX}_chunk${SLURM_ARRAY_TASK_ID}.json"
REGISTRY_ARGS=()
if [ -n "${GITLAB_REGISTRY:-}" ]; then
    REGISTRY_ARGS=(--gitlab-registry "${GITLAB_REGISTRY}")
fi
EVAL_ARGS=()
if [ "${SKIP_EVAL}" = "1" ]; then
    EVAL_ARGS=(--skip-eval)
fi

echo "============================================"
echo "Job ID:        ${SLURM_JOB_ID}"
echo "Part index:    ${PART_INDEX}"
echo "Array Task:    ${SLURM_ARRAY_TASK_ID}"
echo "Node:          $(hostname)"
echo "JSON file:     ${JSON_FILE}"
echo "Total tasks:   ${TOTAL_TASKS}"
echo "Start index:   ${START_INDEX}"
echo "Count:         ${COUNT}"
echo "Workers:       ${NUM_WORKERS}"
echo "Report:        ${REPORT_FILE}"
echo "Skip eval:     ${SKIP_EVAL}"
echo "Start time:    $(date)"
echo "============================================"

mkdir -p "${SCRIPT_DIR}/slurm_logs" "${SCRIPT_DIR}/logs"

# ── Load base images from tar files ──
SAVE_DIR="${SCRIPT_DIR}/base_images_tar"
echo "Loading base images from ${SAVE_DIR} ..."
for f in "${SAVE_DIR}"/*.tar; do
    [ -f "$f" ] || continue
    TAG=$(basename "$f" .tar)
    if docker inspect "${TAG}" --format '{{.Id}}' &>/dev/null; then
        echo "  SKIP (exists): ${TAG}"
    else
        echo "  Loading: ${TAG} ..."
        docker load -i "$f"
    fi
done
echo "Base images loaded."
echo "============================================"

python3 "${SCRIPT_DIR}/scripts/build_eval_cleanup.py" \
    --json "${JSON_FILE}" \
    --platform linux/arm64 \
    --max-workers "${NUM_WORKERS}" \
    --start-index "${START_INDEX}" \
    --count "${COUNT}" \
    --report-json "${REPORT_FILE}" \
    --skip-done \
    --skip-uploaded \
    --retry-errors \
    "${EVAL_ARGS[@]}" \
    "${REGISTRY_ARGS[@]}"

EXIT_CODE=$?

echo "============================================"
echo "Array task ${SLURM_ARRAY_TASK_ID} (part ${PART_INDEX}) finished with exit code ${EXIT_CODE}"
echo "End time: $(date)"
echo "============================================"

exit ${EXIT_CODE}
