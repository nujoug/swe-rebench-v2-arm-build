#!/bin/bash
#SBATCH --partition=gh200-480gb@evt/lego-cg1@qs/1gpu-72cpu-575gb,gh200-480gb@dv2/lego-cg1@dvt/1gpu-72cpu-575gb
#SBATCH --job-name=arm64-bases
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=4:00:00
#SBATCH --output=slurm_logs/arm_bases_%j.out
#SBATCH --error=slurm_logs/arm_bases_%j.err

# Builds all 36 ARM base images on one node.
# Usage: sbatch launch_arm_bases.slurm

SCRIPT_DIR="${SLURM_SUBMIT_DIR}"

echo "============================================"
echo "Job ID:     ${SLURM_JOB_ID}"
echo "Node:       $(hostname)"
echo "Start time: $(date)"
echo "============================================"

mkdir -p "${SCRIPT_DIR}/slurm_logs"

SAVE_DIR="${SCRIPT_DIR}/base_images_tar"

python3 "${SCRIPT_DIR}/scripts/build_all_arm_bases.py" \
    --platform linux/arm64 \
    --keep-going \
    --max-workers 1 \
    --save-dir "${SAVE_DIR}"

echo "Saved base images to: ${SAVE_DIR}"
ls -lh "${SAVE_DIR}"/*.tar 2>/dev/null || true

EXIT_CODE=$?

echo "============================================"
echo "Base image build finished with exit code ${EXIT_CODE}"
echo "End time: $(date)"
echo "============================================"

exit ${EXIT_CODE}
