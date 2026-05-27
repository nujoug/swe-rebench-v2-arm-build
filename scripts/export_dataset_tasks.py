#!/usr/bin/env python3
"""Extract HuggingFace dataset to JSON for use with build_instance_images.py."""
import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Export HF dataset to JSON.")
    parser.add_argument(
        "--dataset",
        default="nebius/SWE-rebench-V2",
        help="HuggingFace dataset id.",
    )
    parser.add_argument(
        "--config",
        default="default",
        help="HF dataset config name.",
    )
    parser.add_argument(
        "--split",
        default="train",
        help="HF dataset split name.",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Start row offset.",
    )
    parser.add_argument(
        "--length",
        type=int,
        default=0,
        help="Number of rows (0 means all).",
    )
    parser.add_argument(
        "--output",
        default="tasks.json",
        help="Output JSON file path.",
    )
    args = parser.parse_args()

    try:
        from datasets import load_dataset
    except ImportError:
        print("Missing dependency: datasets. Install with `pip install datasets`.", file=sys.stderr)
        return 1

    print(f"Loading dataset {args.dataset} ({args.config}, {args.split})...", flush=True)
    ds = load_dataset(args.dataset, args.config, split=args.split)

    if args.offset > 0 or args.length > 0:
        end = args.offset + args.length if args.length > 0 else len(ds)
        ds = ds.select(range(args.offset, min(end, len(ds))))

    rows = [row for row in ds]
    print(f"Exporting {len(rows)} tasks to {args.output}...", flush=True)

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2, default=str)

    print(f"Done. Wrote {len(rows)} tasks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
