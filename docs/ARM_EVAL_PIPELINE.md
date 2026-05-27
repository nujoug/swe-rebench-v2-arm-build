# ARM Evaluation Pipeline for SWE-rebench-V2

## Overview

This pipeline evaluates the SWE-rebench-V2 dataset on ARM (aarch64) architecture using QEMU user-mode emulation on an x86 host. The dataset contains 3,617 unique repository tasks across 34 base image types (Go, Rust, Python, Node, Java, PHP, etc.).

Each task has a **golden patch** (known-correct fix) and **test patch** (tests that verify the fix). The pipeline builds a Docker image per task, applies both patches, runs the tests, and checks if the results match the expected pass/fail status.

## Architecture

```
x86 host (QEMU binfmt)
  └── Docker (--platform linux/arm64)
        ├── Base images (34 types: python_base_310, rust_1.84, node_16, etc.)
        └── Instance images (1 per task, built FROM base image)
              └── docker run --platform linux/arm64
                    └── git apply patches → run tests → parse results
```

### Why QEMU?

We don't have native ARM hardware. Docker + QEMU binfmt_misc transparently emulates ARM binaries on the x86 host. This is ~5-10x slower than native but functionally equivalent for most workloads.

## Pipeline Steps

### 1. QEMU Setup (must run after every node reboot)

```bash
docker run --privileged --rm tonistiigi/binfmt --install arm64
```

Verify: `docker run --rm --platform linux/arm64 debian:bookworm-slim uname -m` → `aarch64`

### 2. Base Image Builds

34 Dockerfiles in `base_dockerfiles/` provide language runtimes. All have been converted from `FROM --platform=linux/amd64` to `FROM --platform=linux/arm64`.

```bash
python3 scripts/build_all_arm_bases.py --platform linux/arm64 --keep-going --max-workers 1
```

Key ARM-specific fixes applied:
- **Java 11/17/21**: Maven Daemon (mvnd) has no ARM binary → shell wrapper that delegates to `mvn`
- **Node 16/18/20**: Chrome unavailable on ARM → `chromium-browser` with fallback to `chromium`
- **Scala**: Added `--break-system-packages` for pip3 (PEP 668 on Debian bookworm)
- **Dart**: Original Dockerfile was empty → created full Dockerfile from `dart:stable`

Status: 34/35 base images built. `scala_base` still failing (Foundry toolchain issues under QEMU).

### 3. Dataset Export

The HuggingFace dataset is exported to JSON for offline use:

```bash
python3 scripts/export_dataset_tasks.py --output one_per_repo_tasks.json
```

This produces 3,617 tasks (one smallest task per unique repo). Tasks blocked by missing base images (scala: 14 tasks) are filtered into `ready_tasks.json` (3,603 tasks).

### 4. Build → Eval → Cleanup Pipeline

The main script `scripts/build_eval_cleanup.py` processes each task in one shot:

```bash
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report.json \
    --skip-done
```

For each task, it:

1. **Renders Dockerfile** from `combine.Dockerfile.j2` template:
   ```dockerfile
   FROM --platform=linux/arm64 <base_image> AS base
   FROM --platform=linux/arm64 base AS inst_<instance_id>
   RUN git clone <repo> && git reset --hard <commit> && <install commands>
   ```

2. **Builds the instance image** (`docker build --platform linux/arm64`)

3. **Runs golden eval** (`docker run --platform linux/arm64`):
   - Applies the gold patch (`git apply patch.diff`)
   - Applies the test patch (`git apply test_patch.diff`)
   - Runs test commands from the task spec
   - Captures stdout+stderr

4. **Parses test output** using the task's specified log parser (pytest, go, jest, phpunit, etc.)

5. **Compares results**:
   - `FAIL_TO_PASS` tests should now PASS (gold patch fixes them)
   - `PASS_TO_PASS` tests should still PASS (no regressions)
   - `passed_match = True` if actual results match expected

6. **Deletes the instance image** to reclaim disk/memory

7. **Writes report** to `eval_report.json` after every completion

### 5. Monitoring

Live output:
```bash
tail -f /tmp/claude-148696/-scratch-repos-ultra-SWE-rebench-V2/tasks/<task_id>.output
```

Report summary:
```bash
python3 -c "import json; d=json.load(open('eval_report.json')); print(f'Done: {d[\"completed\"]}/{d[\"total\"]} | OK: {d[\"ok\"]} | Mismatch: {d[\"mismatch\"]} | Errors: {d[\"errors\"]}')"
```

## Key Files

| File | Purpose |
|------|---------|
| `scripts/build_eval_cleanup.py` | Main pipeline: build → eval → cleanup per task |
| `scripts/build_all_arm_bases.py` | Build all 34+ ARM base images with name mapping |
| `scripts/build_instance_images.py` | Build instance images (standalone, no eval) |
| `scripts/eval.py` | Eval-only script (Docker or Apptainer runtime) |
| `scripts/export_dataset_tasks.py` | Export HuggingFace dataset to JSON |
| `scripts/docker_to_sif.py` | Convert Docker images to Apptainer .sif files |
| `scripts/aggregate_reports.py` | Merge per-chunk eval reports |
| `scripts/submit_eval.sh` | SLURM array job wrapper |
| `combine.Dockerfile.j2` | Jinja2 template for instance Dockerfiles |
| `base_dockerfiles/Dockerfile_*` | 36 base image Dockerfiles (all ARM-converted) |
| `ready_tasks.json` | 3,603 tasks with built base images |
| `one_per_repo_tasks.json` | Full 3,617 tasks (1 per repo) |
| `eval_report.json` | Live evaluation results |
| `logs/` | Per-task eval logs and build failure logs |
| `dockerfiles/` | Rendered instance Dockerfiles |
| `AGENTS.md` | Operational notes (QEMU setup, memory limits) |
| `TODO_base_images.md` | Remaining base image work |

## Report Format

`eval_report.json`:
```json
{
  "total": 3603,
  "completed": 232,
  "ok": 159,
  "mismatch": 56,
  "errors": 17,
  "items": [
    {
      "instance_id": "3hren__msgpack-rust-218",
      "passed_match": true,
      "from_fail_to_pass": ["test1", "test2"],
      "failed_from_pass_to_pass": [],
      "exit_code": 0,
      "log_path": "logs/3hren__msgpack-rust-218_log.txt",
      "build_secs": 24.1,
      "eval_secs": 280.3,
      "total_secs": 304.4
    }
  ]
}
```

## Known Failure Categories

| Category | Description | ARM-specific? |
|----------|-------------|---------------|
| `gcc -m64` | Go CGO uses x86 flag `-m64`, invalid on arm64 | Yes |
| Missing ARM wheels | Python C extensions (OCP, etc.) have no arm64 binary | Yes |
| QEMU timeouts | Tests exceed 10min under emulation | Likely |
| Erlang SSL crash | OTP SSL library crashes under QEMU | Yes |
| QEMU signal hang | Tests fail to exit (signal emulation) | Yes |
| `git apply` new files | `--3way` can't create files not in git index | No |
| Silent install failure | `( cmd ) || true` in template swallows errors | No |
| Float precision | arm64 vs x86 floating point differences (14th decimal) | Yes |

## Configuration

| Parameter | Current Value | Notes |
|-----------|--------------|-------|
| `--max-workers` | 8 | Safe for 62GB RAM with build-eval-cleanup cycle |
| Eval timeout | 600s (10min) | Per-task eval timeout |
| Build timeout | 600s (10min) | Per-task build timeout |
| Platform | `linux/arm64` | Passed to both `docker build` and `docker run` |
| Memory floor | 4GB | Kill builds if available RAM drops below this |

## Resumability

The pipeline is fully resumable:
- `--skip-done` reads existing `eval_report.json` and skips completed tasks
- Report is written atomically after every task (rename from .tmp)
- Safe to kill and restart at any time
- Docker layer cache speeds up rebuilds of previously-built images
