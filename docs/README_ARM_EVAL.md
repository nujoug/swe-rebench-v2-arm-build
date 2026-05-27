# ARM Evaluation — Step-by-Step Guide

End-to-end instructions to build ARM Docker images and run golden eval validation for SWE-rebench-V2.

## Prerequisites

- Docker with buildx
- Python 3.10+ with `pip install jinja2 datasets`
- ~60GB RAM recommended (QEMU emulation is memory-hungry)

## Step 0: QEMU Setup

**Must run after every node reboot.** Registers ARM binary emulation on x86 host.

```bash
docker run --privileged --rm tonistiigi/binfmt --install arm64

# Verify:
docker run --rm --platform linux/arm64 debian:bookworm-slim uname -m
# Expected: aarch64
```

## Step 1: Build ARM Base Images

Build all 35 base images (Go, Rust, Python, Node, Java, PHP, etc.):

```bash
python3 scripts/build_all_arm_bases.py \
    --platform linux/arm64 \
    --keep-going \
    --max-workers 8
```

Build a specific base image:

```bash
python3 scripts/build_all_arm_bases.py \
    --platform linux/arm64 \
    --only python_base_310,rust_1.84,node_16
```

Check which base images are built:

```bash
python3 scripts/build_all_arm_bases.py --platform linux/arm64 --skip-existing --dry-run
```

## Step 2: Prepare Task Data

### Option A: From HuggingFace (first time)

Export full dataset, filter to 1 task per repo, check base images:

```bash
python3 scripts/prepare_ready_tasks.py \
    --hf-dataset nebius/SWE-rebench-V2 \
    --output ready_tasks.json \
    --also-export-all one_per_repo_tasks.json
```

### Option B: From existing JSON (subsequent runs)

```bash
python3 scripts/prepare_ready_tasks.py \
    --input one_per_repo_tasks.json \
    --output ready_tasks.json
```

This checks which base images exist locally and only includes runnable tasks.

### Inspect the data

```bash
python3 -c "
import json
with open('ready_tasks.json') as f:
    tasks = json.load(f)
from collections import Counter
bases = Counter(t['install_config']['base_image_name'] for t in tasks)
print(f'Total tasks: {len(tasks)}')
print(f'Unique base images: {len(bases)}')
for b, n in bases.most_common():
    print(f'  {n:4d}  {b}')
"
```

### Split tasks for parallel runs

For large runs, split the task file into N equal parts:

```bash
# Split into 10 parts (default)
python3 scripts/split_ready_tasks.py

# Custom: 5 parts, custom output directory
python3 scripts/split_ready_tasks.py --input ready_tasks.json --parts 5 --output-dir splits/

# All options
python3 scripts/split_ready_tasks.py \
    --input ready_tasks.json \
    --parts 10 \
    --output-dir . \
    --prefix ready_tasks_part
```

This produces `ready_tasks_part_1.json` through `ready_tasks_part_10.json` with all tasks evenly distributed.

## Step 3: Run Evaluation

The pipeline builds each instance image, runs golden eval, uploads matched images to GitLab, deletes the image, and writes results:

```bash
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report.json \
    --skip-done
```

### With GitLab upload (only matched evals)

```bash
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report.json \
    --skip-done \
    --gitlab-registry registry.example.com/namespace/swerebenchv2images
```

Make sure to `docker login <registry-host>` first.

### Build + upload only (skip eval)

Skip validation and upload all successfully built images:

```bash
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks_part_1.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report_part1.json \
    --skip-done --skip-eval \
    --gitlab-registry registry.example.com/namespace/swerebenchv2images
```

### Using split files for parallel runs on same node

```bash
# Terminal 1:
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks_part1.json \
    --platform linux/arm64 --max-workers 4 \
    --report-json eval_report_part1.json --skip-done

# Terminal 2:
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks_part2.json \
    --platform linux/arm64 --max-workers 4 \
    --report-json eval_report_part2.json --skip-done
```

### SLURM multi-node

```bash
# 3603 tasks, 100 per chunk = 37 chunks, max 8 nodes
sbatch --array=0-36%8 scripts/submit_build_eval.sh

# With GitLab upload
GITLAB_REGISTRY=registry.example.com/namespace/swerebenchv2images \
  sbatch --array=0-36%8 scripts/submit_build_eval.sh
```

Each SLURM node automatically sets up QEMU, builds missing base images, and processes its chunk. Merge results afterward with `aggregate_reports.py`.

| Flag | Description |
|------|-------------|
| `--max-workers 8` | Concurrent tasks (tune for available RAM) |
| `--skip-done` | Resume from existing report |
| `--skip-eval` | Skip eval, upload all built images |
| `--skip-uploaded` | Check GitLab registry and skip tasks whose images already exist |
| `--gitlab-registry URL` | Push matched (or all with `--skip-eval`) images to GitLab |
| `--start-index N` | Start from task N (for splitting across machines) |
| `--count N` | Process only N tasks |

### Monitor progress

Live output:

```bash
# Find the output file from the background task
tail -f /tmp/claude-*/tasks/*.output
```

Report summary:

```bash
python3 -c "
import json
with open('eval_report.json') as f:
    d = json.load(f)
print(f'Progress: {d[\"completed\"]}/{d[\"total\"]} ({d[\"completed\"]/d[\"total\"]*100:.1f}%)')
print(f'OK:       {d[\"ok\"]} ({d[\"ok\"]/max(d[\"completed\"],1)*100:.1f}%)')
print(f'Mismatch: {d[\"mismatch\"]}')
print(f'Errors:   {d[\"errors\"]}')
"
```

Breakdown by error type:

```bash
python3 -c "
import json
from collections import Counter
with open('eval_report.json') as f:
    d = json.load(f)
with open('ready_tasks.json') as f:
    tasks = {t['instance_id']: t for t in json.load(f)}
errors = [i for i in d['items'] if i.get('error')]
bases = Counter()
for e in errors:
    base = tasks.get(e['instance_id'], {}).get('install_config', {}).get('base_image_name', '?')
    bases[base] += 1
print(f'Errors by base image ({len(errors)} total):')
for b, n in bases.most_common():
    print(f'  {n:3d}  {b}')
"
```

### Check individual task logs

```bash
# Eval log:
cat logs/<instance_id>_log.txt

# Build failure log:
cat logs/<instance_id>_build.txt
```

## Step 4: Analyze Results

### Quick summary

```bash
python3 -c "
import json
with open('eval_report.json') as f:
    d = json.load(f)
ok = [i for i in d['items'] if i.get('passed_match')]
mm = [i for i in d['items'] if not i.get('error') and not i.get('passed_match')]
err = [i for i in d['items'] if i.get('error')]
print(f'OK:       {len(ok)} — golden patch works, all tests match')
print(f'Mismatch: {len(mm)} — tests ran but results differ from expected')
print(f'Errors:   {len(err)} — build or eval failed (timeout, crash, etc.)')
"
```

### Diagnose mismatches

```bash
python3 -c "
import json, os
with open('eval_report.json') as f:
    d = json.load(f)
with open('ready_tasks.json') as f:
    tasks = {t['instance_id']: t for t in json.load(f)}
mm = [i for i in d['items'] if not i.get('error') and not i.get('passed_match')]
for m in mm[:10]:
    iid = m['instance_id']
    base = tasks.get(iid, {}).get('install_config', {}).get('base_image_name', '?')
    f2p = len(m.get('from_fail_to_pass', []))
    f2p_exp = len(tasks.get(iid, {}).get('FAIL_TO_PASS', []))
    p2p_reg = len(m.get('failed_from_pass_to_pass', []))
    print(f'{iid} ({base}): F2P={f2p}/{f2p_exp} P2P_regressions={p2p_reg} exit={m.get(\"exit_code\")}')
"
```

### Aggregate reports (if split across chunks/machines)

```bash
python3 scripts/aggregate_reports.py \
    --inputs eval_report_chunk*.json \
    --output eval_report_combined.json
```

## File Reference

| File | Purpose |
|------|---------|
| `scripts/build_all_arm_bases.py` | Build ARM base images |
| `scripts/prepare_ready_tasks.py` | Filter tasks to those with available base images |
| `scripts/build_eval_cleanup.py` | Main pipeline: build → eval → upload → cleanup |
| `scripts/submit_build_eval.sh` | SLURM array job wrapper for multi-node runs |
| `scripts/export_dataset_tasks.py` | Export HuggingFace dataset to JSON |
| `scripts/split_ready_tasks.py` | Split task JSON into N equal parts for parallel runs |
| `scripts/aggregate_reports.py` | Merge eval reports from multiple runs |
| `combine.Dockerfile.j2` | Jinja2 template for instance Dockerfiles |
| `base_dockerfiles/Dockerfile_*` | Base image Dockerfiles |
| `AGENTS.md` | Operational notes (QEMU, memory limits) |

## Troubleshooting

### "exec format error"
QEMU not registered. Run Step 0 again.

### Build timeouts
Increase timeout in `build_eval_cleanup.py` (currently 600s) or reduce `--max-workers`.

### Out of memory / node crash
Reduce `--max-workers`. 8 workers needs ~40GB free RAM. For 16GB machines use 2-3 workers.

### All tasks show MISMATCH
Check that `docker run` uses `--platform linux/arm64`. Without it, QEMU won't emulate and arm64 binaries crash.

### Resuming after crash
Just re-run with `--skip-done`. The report file is written after every task completion.

```bash
# Re-register QEMU after reboot
docker run --privileged --rm tonistiigi/binfmt --install arm64

# Resume
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report.json \
    --skip-done
```
