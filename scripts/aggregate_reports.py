#!/usr/bin/env python3
"""Merge per-chunk eval JSON reports into a single consolidated report."""
import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggregate eval report chunks.")
    parser.add_argument(
        "--report-dir",
        default="reports",
        help="Directory containing per-chunk eval_*.json reports.",
    )
    parser.add_argument(
        "--output",
        default="eval_report_full.json",
        help="Output path for the merged report.",
    )
    parser.add_argument(
        "--pattern",
        default="eval_*.json",
        help="Glob pattern for report files.",
    )
    args = parser.parse_args()

    report_dir = Path(args.report_dir)
    if not report_dir.is_dir():
        print(f"Report directory not found: {report_dir}", file=sys.stderr)
        return 1

    report_files = sorted(report_dir.glob(args.pattern))
    if not report_files:
        print(f"No reports matching '{args.pattern}' in {report_dir}", file=sys.stderr)
        return 1

    all_items = []
    all_ok = True
    for rfile in report_files:
        data = json.loads(rfile.read_text(encoding="utf-8"))
        items = data.get("items", [])
        all_items.extend(items)
        if not data.get("all_ok", True):
            all_ok = False

    # Deduplicate by instance_id (keep last occurrence)
    seen = {}
    for item in all_items:
        seen[item.get("instance_id", "")] = item
    deduped = list(seen.values())

    ok_count = sum(1 for item in deduped if item.get("passed_match", False) and not item.get("error"))
    error_count = sum(1 for item in deduped if item.get("error"))
    mismatch_count = len(deduped) - ok_count - error_count

    merged = {
        "source_files": [str(f) for f in report_files],
        "total": len(deduped),
        "all_ok": all_ok and error_count == 0 and mismatch_count == 0,
        "ok": ok_count,
        "mismatch": mismatch_count,
        "error": error_count,
        "items": deduped,
    }

    output_path = Path(args.output)
    output_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Merged {len(report_files)} reports -> {output_path}")
    print(f"  Total: {len(deduped)}, OK: {ok_count}, Mismatch: {mismatch_count}, Error: {error_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
