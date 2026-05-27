# SWE-rebench-V2 ARM Evaluation — Agent Notes

## QEMU binfmt (CRITICAL — must re-run after every node reboot)

ARM Docker builds on this x86 host require QEMU user-mode emulation.
The binfmt registration is lost on reboot. **Always re-register before building:**

```bash
docker run --privileged --rm tonistiigi/binfmt --install arm64
```

Verify with: `docker run --rm --platform linux/arm64 debian:bookworm-slim uname -m`
Expected output: `aarch64`

The exit code 125 / ZFS error from the binfmt container is harmless — ignore it.

## Memory constraints

- Node has 62GB RAM total
- Docker daemon + QEMU emulation is memory-hungry
- **Max 8 concurrent instance builds** is safe when doing build-eval-cleanup (image deleted after each eval)
- **Max 1-2 concurrent base image builds** — base images are larger and take longer
- Previous crash at 3-4 concurrent base builds under QEMU
- Julia `Pkg.instantiate()` under QEMU can use 1GB+ alone

## Pipeline: build_eval_cleanup.py

The main evaluation script. Builds each instance image, runs golden eval, deletes the image immediately:

```bash
python3 scripts/build_eval_cleanup.py \
    --json ready_tasks.json \
    --platform linux/arm64 \
    --max-workers 8 \
    --report-json eval_report.json \
    --skip-done
```

- `--skip-done` resumes from existing report (idempotent)
- Report is written after every task completion
- Instance images are deleted after eval to save disk/memory

## Dockerfile template (combine.Dockerfile.j2)

- Stage names are sanitized with `inst_` prefix (Docker stage names can't start with digits)
- Uses `{{ platform }}` variable (not hardcoded)
- Base image comes from `spec.install_config.base_image_name` (NOT `image_name`)

## Base images

- 34/35 built for ARM. Only `scala_base` is missing (14 tasks blocked)
- scala_base fails due to Foundry toolchain issues under QEMU
- See `TODO_base_images.md` for details
- Build with: `python3 scripts/build_all_arm_bases.py --platform linux/arm64 --only <name>`

## Known Dockerfile fixes applied

- **Java 11/17/21**: mvnd binary doesn't exist for ARM — uses `mvn` wrapper fallback
- **Node 16/18/20**: Chrome replaced with `chromium-browser` (Ubuntu 22.04 package name)
- **Scala**: Added `--break-system-packages` to pip3 (PEP 668)
- **Dart**: Was empty, created full Dockerfile from `dart:stable`
- **All Dockerfiles**: `FROM --platform=linux/amd64` → `FROM --platform=linux/arm64`
