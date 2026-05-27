#!/usr/bin/env python3
"""Build all ARM base images, tagging them to match the dataset's base_image_name values.

Some dataset names don't map 1:1 to Dockerfiles, so this script handles:
- Direct mappings (e.g. rust_1.84 -> Dockerfile_rust_1.84)
- Alias mappings (e.g. python_base_310 -> Dockerfile_python_3.11, kotlin-jdk-11 -> Dockerfile_kotlin)
- Missing Dockerfiles that need to be generated on-the-fly
"""
import argparse
import subprocess
import sys
from pathlib import Path

# Maps dataset base_image_name -> (Dockerfile path relative to base_dockerfiles/, extra docker build args)
# If a Dockerfile doesn't exist, we create it inline.
BASE_DIR = Path(__file__).resolve().parents[1] / "base_dockerfiles"

# Direct mappings: dataset name -> Dockerfile name (without "Dockerfile_" prefix)
DOCKERFILE_MAP = {
    # Direct matches
    "c": "c",
    "clojure_base": "clojure",
    "csharp_base": "csharp",
    "dart_base": "dart",
    "elixir_base": "elixir",
    "go_1.18.10": "go_1.18.10",
    "go_1.19.13": "go_1.19.13",
    "go_1.20.14": "go_1.20.14",
    "go_1.21.13": "go_1.21.13",
    "go_1.22.12": "go_1.22.12",
    "go_1.23.8": "go_1.23.8",
    "java_11": "java_11",
    "java_17": "java_17",
    "java_21": "java_21",
    "julia_base": "julia",
    "lua_base": "lua",
    "node_16": "node_16",
    "node_18": "node_18",
    "node_20": "node_20",
    "ocaml_base": "ocaml",
    "php_8.3.16": "php_8.3.16",
    "php:8.3.16": "php_8.3.16",  # alias with colon
    "r_base": "r",
    "rust_1.77": "rust_1.77",
    "rust_1.78": "rust_1.78",
    "rust_1.79": "rust_1.79",
    "rust_1.81": "rust_1.81",
    "rust_1.83": "rust_1.83",
    "rust_1.84": "rust_1.84",
    "scala_base": "scala",
    "swift_base": "swift",
    # Python aliases: dataset uses python_base_310/37 but we have python_3.11/3.7/3.9
    # python_base_310 -> best match is python_3.11 (closest to 3.10)
    # Actually we should create a proper Python 3.10 Dockerfile
    "python_base_310": "_python_3.10",  # will be generated
    "python_base_37": "python_3.7",
    # Kotlin: single Dockerfile, two JDK variants
    "kotlin-jdk-11": "kotlin",          # already uses JDK 11
    "kotlin-jdk-21": "_kotlin_jdk21",   # will be generated
}


def generate_python310_dockerfile(output: Path) -> None:
    """Generate a Python 3.10 Dockerfile (dataset needs python_base_310)."""
    output.write_text("""\
FROM --platform=linux/arm64 python:3.10-slim

ARG DEBIAN_FRONTEND=noninteractive
ENV TZ=Etc/UTC

RUN apt-get update && apt-get install -y --no-install-recommends \\
    git \\
    curl \\
    wget \\
    unzip \\
    zip \\
    ca-certificates \\
    build-essential \\
    pkg-config \\
    cmake \\
    gnupg \\
    libssl-dev \\
    zlib1g-dev \\
    libffi-dev \\
    && rm -rf /var/lib/apt/lists/*

ENV PIP_CACHE_DIR=/workspace/.cache/pip \\
    PYTHONPYCACHEPREFIX=/workspace/.cache/pycache
RUN mkdir -p /workspace/.cache/pip /workspace/.cache/pycache \\
    && pip install --no-cache-dir pytest

RUN adduser --disabled-password --gecos 'dog' nonroot
WORKDIR /workspace
""")


def generate_kotlin_jdk21_dockerfile(output: Path) -> None:
    """Generate a Kotlin Dockerfile using JDK 21 (dataset needs kotlin-jdk-21)."""
    output.write_text("""\
FROM --platform=linux/arm64 eclipse-temurin:21-jdk

ARG DEBIAN_FRONTEND=noninteractive
ENV TZ=Etc/UTC

RUN apt-get update && apt-get install -y --no-install-recommends \\
    git \\
    curl \\
    wget \\
    unzip \\
    zip \\
    ca-certificates \\
    build-essential \\
    gnupg \\
 && rm -rf /var/lib/apt/lists/*

ENV _JAVA_OPTIONS="-Djava.net.preferIPv6Addresses=true"

ENV SDKMAN_DIR=/usr/local/sdkman \\
    SDKMAN_CANDIDATES_API=https://api.sdkman.io/2 \\
    SDKMAN_DIR_CONTRIB=/usr/local/sdkman
RUN curl -s "https://get.sdkman.io" | bash && \\
    bash -lc "source ${SDKMAN_DIR}/bin/sdkman-init.sh && \\
              export SDKMAN_NON_INTERACTIVE=true && \\
              sdk install kotlin && \\
              sdk install gradle && \\
              kotlin -version && \\
              gradle -v"

ENV PATH="${SDKMAN_DIR}/candidates/kotlin/current/bin:${SDKMAN_DIR}/candidates/gradle/current/bin:${PATH}"

RUN adduser --disabled-password --gecos 'dog' nonroot
WORKDIR /workspace
ENV GRADLE_USER_HOME=/workspace/.gradle
""")


GENERATORS = {
    "_python_3.10": generate_python310_dockerfile,
    "_kotlin_jdk21": generate_kotlin_jdk21_dockerfile,
}


def build_base_image(tag: str, dockerfile: Path, platform: str, dry_run: bool,
                     save_dir: Path | None = None) -> bool:
    cmd = ["docker", "build", "-f", str(dockerfile), "--platform", platform, "-t", tag, str(dockerfile.parent)]
    if dry_run:
        print(f"  [dry-run] {' '.join(cmd)}")
        return True
    print(f"  Building {tag} from {dockerfile.name} ...", flush=True)
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0:
        print(f"  FAILED: {tag}", file=sys.stderr, flush=True)
        lines = (result.stdout or "").strip().split("\n")
        for line in lines[-20:]:
            print(f"    {line}", file=sys.stderr)
        return False
    print(f"  OK: {tag}", flush=True)
    if save_dir:
        tar_path = save_dir / f"{tag}.tar"
        print(f"  Saving {tag} -> {tar_path} ...", flush=True)
        save_result = subprocess.run(["docker", "save", "-o", str(tar_path), tag],
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if save_result.returncode != 0:
            print(f"  SAVE FAILED: {tag}: {save_result.stdout}", file=sys.stderr, flush=True)
            return False
        print(f"  Saved: {tar_path} ({tar_path.stat().st_size / 1024 / 1024:.0f} MB)", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Build all ARM base images for dataset.")
    parser.add_argument("--platform", default="linux/arm64")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--keep-going", action="store_true")
    parser.add_argument("--only", default="", help="Comma-separated list of base_image_names to build.")
    parser.add_argument("--skip-existing", action="store_true", help="Skip if docker image already exists.")
    parser.add_argument("--max-workers", type=int, default=1, help="Number of concurrent builds.")
    parser.add_argument("--save-dir", default="", help="Save built images as .tar files to this directory.")
    args = parser.parse_args()

    save_dir = Path(args.save_dir) if args.save_dir else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
        print(f"Saving images to: {save_dir}", flush=True)

    wanted = set(x.strip() for x in args.only.split(",") if x.strip()) if args.only else None

    generated_dir = BASE_DIR / "_generated"
    generated_dir.mkdir(exist_ok=True)

    failures = 0
    built = 0
    skipped = 0

    # Prepare build jobs: (dataset_name, dockerfile_path)
    jobs = []
    for dataset_name, dockerfile_key in sorted(DOCKERFILE_MAP.items()):
        if wanted and dataset_name not in wanted:
            continue

        if args.skip_existing and not args.dry_run:
            result = subprocess.run(
                ["docker", "inspect", dataset_name, "--format", "{{.Id}}"],
                capture_output=True, text=True,
            )
            if result.returncode == 0:
                print(f"  SKIP (exists): {dataset_name}", flush=True)
                skipped += 1
                continue

        if dockerfile_key.startswith("_"):
            gen_func = GENERATORS.get(dockerfile_key)
            if not gen_func:
                print(f"  ERROR: no generator for {dockerfile_key}", file=sys.stderr)
                failures += 1
                continue
            dockerfile = generated_dir / f"Dockerfile{dockerfile_key}"
            gen_func(dockerfile)
        else:
            dockerfile = BASE_DIR / f"Dockerfile_{dockerfile_key}"
            if not dockerfile.is_file():
                print(f"  ERROR: {dockerfile} not found", file=sys.stderr)
                failures += 1
                if not args.keep_going:
                    return 1
                continue

        jobs.append((dataset_name, dockerfile))

    if args.max_workers > 1 and not args.dry_run:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
            future_to_name = {
                executor.submit(build_base_image, name, df, args.platform, False, save_dir): name
                for name, df in jobs
            }
            for future in as_completed(future_to_name):
                name = future_to_name[future]
                try:
                    if future.result():
                        built += 1
                    else:
                        failures += 1
                        if not args.keep_going:
                            executor.shutdown(wait=False, cancel_futures=True)
                            return 1
                except Exception as exc:
                    failures += 1
                    print(f"  EXCEPTION: {name}: {exc}", file=sys.stderr, flush=True)
                    if not args.keep_going:
                        return 1
    else:
        for name, dockerfile in jobs:
            ok = build_base_image(name, dockerfile, args.platform, args.dry_run, save_dir)
            if ok:
                built += 1
            else:
                failures += 1
                if not args.keep_going:
                    return 1

    print(f"\nDone: {built} built, {skipped} skipped, {failures} failed", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
