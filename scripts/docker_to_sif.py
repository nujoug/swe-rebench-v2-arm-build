#!/usr/bin/env python3
"""Batch-convert Docker images to Apptainer .sif files."""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def convert_image(image: str, instance_id: str, output_dir: Path, source: str) -> tuple[str, str | None]:
    sif_path = output_dir / f"{instance_id}.sif"
    if sif_path.exists():
        print(f"Skipping {instance_id}: {sif_path} already exists")
        return (instance_id, None)

    if source == "daemon":
        src_uri = f"docker-daemon://{image}"
    else:
        src_uri = f"docker://{image}"

    cmd = ["apptainer", "build", str(sif_path), src_uri]
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        error_msg = (result.stderr or result.stdout or "").strip()
        return (instance_id, f"apptainer build failed (exit {result.returncode}): {error_msg}")

    print(f"Converted {instance_id} -> {sif_path}")
    return (instance_id, None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert Docker images to Apptainer .sif files.")
    parser.add_argument(
        "--image-list",
        required=True,
        help="JSON file with list of objects containing instance_id and image_name fields.",
    )
    parser.add_argument(
        "--source",
        choices=["daemon", "registry"],
        default="daemon",
        help="Pull from local Docker daemon or remote registry.",
    )
    parser.add_argument(
        "--output-dir",
        default="sif_files",
        help="Directory to write .sif files.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=1,
        help="Number of concurrent conversions.",
    )
    parser.add_argument(
        "--keep-going",
        action="store_true",
        help="Continue on individual conversion failures.",
    )
    args = parser.parse_args()

    image_list_path = Path(args.image_list)
    if not image_list_path.is_file():
        print(f"Image list not found: {image_list_path}", file=sys.stderr)
        return 1

    data = json.loads(image_list_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("JSON root must be a list.", file=sys.stderr)
        return 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    failures = 0
    if args.max_workers > 1:
        with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
            futures = {
                executor.submit(
                    convert_image,
                    item.get("image_name", ""),
                    item.get("instance_id", ""),
                    output_dir,
                    args.source,
                ): item
                for item in data
            }
            for future in as_completed(futures):
                item = futures[future]
                instance_id = item.get("instance_id", "")
                try:
                    _, error = future.result()
                    if error:
                        failures += 1
                        print(f"Error: {instance_id}: {error}", file=sys.stderr)
                        if not args.keep_going:
                            return 1
                except Exception as exc:
                    failures += 1
                    print(f"Error: {instance_id}: {exc}", file=sys.stderr)
                    if not args.keep_going:
                        return 1
    else:
        for item in data:
            instance_id = item.get("instance_id", "")
            image = item.get("image_name", "")
            try:
                _, error = convert_image(image, instance_id, output_dir, args.source)
                if error:
                    failures += 1
                    print(f"Error: {instance_id}: {error}", file=sys.stderr)
                    if not args.keep_going:
                        return 1
            except Exception as exc:
                failures += 1
                print(f"Error: {instance_id}: {exc}", file=sys.stderr)
                if not args.keep_going:
                    return 1

    # Write index file
    index = {}
    for sif_file in sorted(output_dir.glob("*.sif")):
        iid = sif_file.stem
        index[iid] = str(sif_file)
    index_path = output_dir / "index.json"
    index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"Index written: {index_path} ({len(index)} entries)")

    if failures:
        print(f"{failures} conversion(s) failed.", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
