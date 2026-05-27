#!/usr/bin/env python3
import argparse
import json
import subprocess
import sys
from pathlib import Path

try:
    from jinja2 import Environment, FileSystemLoader
except ImportError:  # pragma: no cover
    print("Missing dependency: jinja2. Install with `pip install jinja2`.", file=sys.stderr)
    raise


def render_dockerfile(template_path: Path, output_path: Path, spec: dict, registry: str, platform: str) -> None:
    env = Environment(loader=FileSystemLoader(str(template_path.parent)), autoescape=False)
    template = env.get_template(template_path.name)
    content = template.render(spec=spec, base_image_registry=registry, platform=platform)
    output_path.write_text(content, encoding="utf-8")


def build_image(dockerfile: Path, context_dir: Path, tag: str, platform: str | None) -> None:
    cmd = ["docker", "build", "-f", str(dockerfile), "-t", tag]
    if platform:
        cmd.extend(["--platform", platform])
    cmd.append(str(context_dir))
    subprocess.run(cmd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render and build instance images from JSON.")
    parser.add_argument("--json", required=True, help="Path to JSON file with tasks.")
    parser.add_argument(
        "--template",
        default="combine.Dockerfile.j2",
        help="Path to Jinja2 Dockerfile template.",
    )
    parser.add_argument(
        "--output-dir",
        default="dockerfiles",
        help="Directory to write rendered Dockerfiles.",
    )
    parser.add_argument(
        "--base-image-registry",
        default="",
        help="Registry/repo prefix for base images used in template.",
    )
    parser.add_argument(
        "--image-registry",
        default="",
        help="Optional registry/repo prefix for built instance images.",
    )
    parser.add_argument(
        "--tag-prefix",
        default="",
        help="Optional prefix for instance image tags.",
    )
    parser.add_argument(
        "--platform",
        default="linux/amd64",
        help="Target platform for docker build.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=1,
        help="Number of concurrent builds.",
    )
    parser.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="Start index in task list (for splitting across machines).",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="Number of tasks to build (0 means all from start-index).",
    )
    parser.add_argument(
        "--keep-going",
        action="store_true",
        help="Continue building other images on error.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Render Dockerfiles but skip docker build.",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip building if image already exists locally.",
    )
    args = parser.parse_args()

    json_path = Path(args.json)
    if not json_path.is_file():
        print(f"JSON file not found: {json_path}", file=sys.stderr)
        return 1

    template_path = Path(args.template)
    if not template_path.is_file():
        print(f"Template not found: {template_path}", file=sys.stderr)
        return 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("JSON root must be a list of tasks.", file=sys.stderr)
        return 1

    # Apply start-index / count slicing
    if args.start_index > 0 or args.count > 0:
        end = args.start_index + args.count if args.count > 0 else len(data)
        data = data[args.start_index:end]

    skipped = 0

    def process_spec(spec: dict) -> tuple[str, str | None]:
        nonlocal skipped
        if not isinstance(spec, dict):
            return ("", "Each task must be an object.")
        instance_id = spec.get("instance_id")
        if not instance_id:
            return ("", "Task missing instance_id.")

        tag = f"{args.tag_prefix}{instance_id}"
        if args.image_registry:
            tag = f"{args.image_registry}/{tag}"

        if args.skip_existing:
            result = subprocess.run(
                ["docker", "inspect", tag, "--format", "{{.Id}}"],
                capture_output=True, text=True,
            )
            if result.returncode == 0:
                skipped += 1
                return (instance_id, None)

        dockerfile_path = output_dir / f"{instance_id}.Dockerfile"
        render_dockerfile(template_path, dockerfile_path, spec, args.base_image_registry, args.platform)

        if args.dry_run:
            print(f"Rendered {dockerfile_path}")
            return (instance_id, None)

        build_image(dockerfile_path, output_dir, tag, args.platform)
        return (instance_id, None)

    failures = 0
    if args.max_workers > 1 and not args.dry_run:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
            future_to_spec = {executor.submit(process_spec, spec): spec for spec in data}
            for future in as_completed(future_to_spec):
                spec = future_to_spec[future]
                instance_id = spec.get("instance_id", "")
                try:
                    _, error = future.result()
                    if error:
                        failures += 1
                        print(f"Error: {instance_id}: {error}", file=sys.stderr)
                        if not args.keep_going:
                            return 1
                except subprocess.CalledProcessError:
                    failures += 1
                    print(f"Failed to build {instance_id}", file=sys.stderr)
                    if not args.keep_going:
                        return 1
    else:
        for i, spec in enumerate(data):
            instance_id = spec.get("instance_id", "")
            try:
                _, error = process_spec(spec)
                if error:
                    failures += 1
                    print(f"[{i+1}/{len(data)}] Error: {instance_id}: {error}", file=sys.stderr, flush=True)
                    if not args.keep_going:
                        return 1
                else:
                    print(f"[{i+1}/{len(data)}] OK: {instance_id} (skipped={skipped}, failed={failures})", flush=True)
            except subprocess.CalledProcessError:
                failures += 1
                print(f"[{i+1}/{len(data)}] FAILED: {instance_id}", file=sys.stderr, flush=True)
                if not args.keep_going:
                    return 1

    print(f"\nDone: built={len(data)-failures-skipped}, skipped={skipped}, failed={failures}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
