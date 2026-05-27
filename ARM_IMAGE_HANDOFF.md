# SWE-rebench V2 ARM Image Handoff

This repo contains the ARM64 build/eval/upload scripts for `nebius/SWE-rebench-V2`.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -U pip
python3 -m pip install -r requirements.txt
```

## QEMU Setup

```bash
docker run --privileged --rm tonistiigi/binfmt --install arm64
docker run --rm --platform linux/arm64 debian:bookworm-slim uname -m
```

The verification command should print `aarch64`.

## Build Base Images

```bash
python3 scripts/build_all_arm_bases.py \
  --platform linux/arm64 \
  --keep-going \
  --max-workers 8
```

## Prepare Tasks

```bash
python3 scripts/prepare_ready_tasks.py \
  --hf-dataset nebius/SWE-rebench-V2 \
  --output ready_tasks.json \
  --also-export-all one_per_repo_tasks.json

python3 scripts/split_ready_tasks.py \
  --input ready_tasks.json \
  --parts 10 \
  --output-dir . \
  --prefix ready_tasks_part
```

## Build And Upload

```bash
python3 scripts/build_eval_cleanup.py \
  --json ready_tasks_part_1.json \
  --platform linux/arm64 \
  --max-workers 8 \
  --report-json eval_report_part_1.json \
  --skip-done \
  --skip-eval \
  --gitlab-registry registry.example.com/namespace/swerebenchv2images
```

Failed-instance lists are under `handoff/failed_instances/`.
