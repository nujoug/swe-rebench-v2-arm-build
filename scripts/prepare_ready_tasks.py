#!/usr/bin/env python3
"""Prepare ready_tasks.json from the full dataset.

Steps:
1. Load all tasks from JSON (or export from HuggingFace if not present)
2. Optionally filter to 1 task per repo (smallest by patch size)
3. Check which base images are built locally
4. Output only tasks whose base image exists

Usage:
    # From existing JSON:
    python3 scripts/prepare_ready_tasks.py --input one_per_repo_tasks.json --output ready_tasks.json

    # From HuggingFace (exports + filters in one step):
    python3 scripts/prepare_ready_tasks.py --hf-dataset nebius/SWE-rebench-V2 --one-per-repo --output ready_tasks.json

    # Skip base image check (include all):
    python3 scripts/prepare_ready_tasks.py --input one_per_repo_tasks.json --output ready_tasks.json --skip-base-check
"""
import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


def load_from_json(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("JSON root must be a list of tasks.")
    return data


def load_from_hf(dataset: str, config: str, split: str) -> list[dict]:
    try:
        from datasets import load_dataset
    except ImportError:
        print("Missing dependency: datasets. Install with `pip install datasets`.", file=sys.stderr)
        sys.exit(1)
    print(f"Loading {dataset} ({config}, {split})...", flush=True)
    ds = load_dataset(dataset, config, split=split)
    return [row for row in ds]


def filter_one_per_repo(tasks: list[dict]) -> list[dict]:
    """Keep the smallest task (by patch size) per unique repo."""
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for t in tasks:
        repo = t.get("repo", "")
        by_repo[repo].append(t)

    selected = []
    for repo, repo_tasks in by_repo.items():
        smallest = min(repo_tasks, key=lambda t: len(t.get("patch", "") or "") + len(t.get("test_patch", "") or ""))
        selected.append(smallest)

    return selected


def check_base_image_exists(name: str) -> bool:
    result = subprocess.run(
        ["docker", "inspect", name, "--format", "{{.Id}}"],
        capture_output=True, text=True,
    )
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare ready_tasks.json for the eval pipeline.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", help="Path to existing JSON task file.")
    source.add_argument("--hf-dataset", help="HuggingFace dataset id (e.g. nebius/SWE-rebench-V2).")
    parser.add_argument("--hf-config", default="default")
    parser.add_argument("--hf-split", default="train")
    parser.add_argument("--one-per-repo", action="store_true", help="Keep only 1 task per repo (smallest).")
    parser.add_argument("--skip-base-check", action="store_true", help="Skip checking if base images exist locally.")
    parser.add_argument("--output", default="ready_tasks.json", help="Output JSON path.")
    parser.add_argument("--also-export-all", default="", help="Also write the full (pre-filter) task list to this path.")
    args = parser.parse_args()

    # 1. Load tasks
    if args.input:
        print(f"Loading from {args.input}...", flush=True)
        tasks = load_from_json(args.input)
    else:
        tasks = load_from_hf(args.hf_dataset, args.hf_config, args.hf_split)

    print(f"Loaded {len(tasks)} tasks.", flush=True)

    # 2. Optionally export full list
    if args.also_export_all:
        Path(args.also_export_all).write_text(
            json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
        )
        print(f"Wrote full task list to {args.also_export_all}", flush=True)

    # 3. One-per-repo filter
    if args.one_per_repo:
        tasks = filter_one_per_repo(tasks)
        print(f"After one-per-repo filter: {len(tasks)} tasks.", flush=True)

    # 4. Check base images
    if not args.skip_base_check:
        base_names = set(t.get("install_config", {}).get("base_image_name", "") for t in tasks)
        print(f"Checking {len(base_names)} unique base images...", flush=True)

        available = set()
        missing = set()
        for name in sorted(base_names):
            if not name:
                missing.add(name)
                continue
            if check_base_image_exists(name):
                available.add(name)
            else:
                missing.add(name)
                print(f"  MISSING: {name}", flush=True)

        before = len(tasks)
        tasks = [t for t in tasks if t.get("install_config", {}).get("base_image_name", "") in available]
        blocked = before - len(tasks)

        if blocked:
            print(f"Blocked {blocked} tasks (missing base images: {sorted(missing)})", flush=True)
        print(f"Ready: {len(tasks)} tasks.", flush=True)
    else:
        print(f"Skipping base image check. All {len(tasks)} tasks included.", flush=True)

    # 5. Write output
    Path(args.output).write_text(
        json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Wrote {len(tasks)} ready tasks to {args.output}", flush=True)

    # Summary
    from collections import Counter
    bases = Counter(t.get("install_config", {}).get("base_image_name", "") for t in tasks)
    print(f"\nTasks by base image:")
    for b, n in bases.most_common():
        print(f"  {n:4d}  {b}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
