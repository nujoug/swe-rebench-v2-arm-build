export HF_TOKEN="${HF_TOKEN:-}"

python3 scripts/eval.py \
    --hf-dataset nebius/SWE-rebench-V2 \
    --hf-config default \
    --hf-split train \
    --max-workers 6 \
    --golden-eval \
    --report-json eval_report.json
