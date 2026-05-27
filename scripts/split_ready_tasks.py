#!/usr/bin/env python3
"""Split ready_tasks.json into N equal parts, keeping ALL tasks (not just 1 per repo)."""

import argparse
import json
import math
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Split ready_tasks.json into N parts")
    parser.add_argument("--input", default="ready_tasks.json", help="Input JSON file")
    parser.add_argument("--parts", type=int, default=10, help="Number of parts to split into")
    parser.add_argument("--output-dir", default=".", help="Output directory for split files")
    parser.add_argument("--prefix", default="ready_tasks_part", help="Output file prefix")
    args = parser.parse_args()

    with open(args.input) as f:
        tasks = json.load(f)

    total = len(tasks)
    chunk_size = math.ceil(total / args.parts)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for i in range(args.parts):
        start = i * chunk_size
        end = min(start + chunk_size, total)
        chunk = tasks[start:end]
        if not chunk:
            break
        out_path = out_dir / f"{args.prefix}_{i+1}.json"
        with open(out_path, "w") as f:
            json.dump(chunk, f, indent=2)
        print(f"Part {i+1}: {len(chunk)} tasks -> {out_path}")

    print(f"\nTotal: {total} tasks split into {min(args.parts, math.ceil(total / chunk_size))} parts")


if __name__ == "__main__":
    main()
