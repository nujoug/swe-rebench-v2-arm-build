#!/usr/bin/env python3
"""Build instance image, run golden eval, remove image — in one pipeline.

Processes tasks with up to --max-workers concurrency.  After each task
finishes (pass or fail), the instance image is deleted to reclaim disk/memory.
A running status line and a JSON report are written continuously.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from jinja2 import Environment, FileSystemLoader
except ImportError:
    print("Missing dependency: jinja2. Install with `pip install jinja2`.", file=sys.stderr)
    raise

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = REPO_ROOT / "lib"
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(LIB_DIR))

from agent import log_parsers  # noqa: E402
import re  # noqa: E402

_TIMING_NORMALIZE_RES = [
    re.compile(r"\s*\[\s*\d+(?:\.\d+)?\s*(?:ms|s)\s*\]\s*$", re.IGNORECASE),
    re.compile(r"\s+in\s+\d+(?:\.\d+)?\s+(?:msec|sec)\b", re.IGNORECASE),
    re.compile(r"\s*\(\s*\d+(?:\.\d+)?\s*(?:ms|s)\s*\)\s*$", re.IGNORECASE),
]


def _normalize_test_name(name: str) -> str:
    for pattern in _TIMING_NORMALIZE_RES:
        name = pattern.sub("", name)
    return name.strip()


LOGS_DIR = Path("logs")
DOCKERFILES_DIR = Path("dockerfiles")

# ---------- rendering ----------

_jinja_env = None
_jinja_lock = threading.Lock()


def _get_jinja_env(template_dir: str) -> Environment:
    global _jinja_env
    if _jinja_env is None:
        with _jinja_lock:
            if _jinja_env is None:
                _jinja_env = Environment(loader=FileSystemLoader(template_dir), autoescape=False)
    return _jinja_env


def render_dockerfile(template_path: Path, output_path: Path, spec: dict, registry: str, platform: str) -> None:
    env = _get_jinja_env(str(template_path.parent))
    template = env.get_template(template_path.name)
    content = template.render(spec=spec, base_image_registry=registry, platform=platform)
    output_path.write_text(content, encoding="utf-8")


# ---------- build ----------

def build_image(dockerfile: Path, tag: str, platform: str) -> tuple[bool, str]:
    cmd = ["docker", "build", "-f", str(dockerfile), "--platform", platform, "-t", tag, str(dockerfile.parent)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output


# ---------- eval ----------

def get_parser(parser_name: str):
    parser = getattr(log_parsers, parser_name, None)
    if parser is None:
        raise ValueError(f"Unknown log parser: {parser_name}")
    return parser


def write_patch(directory: Path, name: str, content: str) -> Path:
    p = directory / name
    p.write_text(content, encoding="utf-8")
    return p


def run_eval(image: str, spec: dict, platform: str = "linux/arm64") -> dict:
    instance_id = spec["instance_id"]
    repo = spec.get("repo", "")
    install_config = spec.get("install_config", {})
    test_cmds = install_config.get("test_cmd", [])
    if isinstance(test_cmds, str):
        test_cmds = [test_cmds]
    parser_name = install_config.get("log_parser")
    parser = get_parser(parser_name)
    patch = spec.get("patch", "")
    test_patch = spec.get("test_patch", "")
    workdir = f"/{repo.split('/')[1]}"

    cmd_lines = [
        "set -x",
        f"cd {workdir}",
        "git reset --hard HEAD",
        "git apply -v --3way --recount --ignore-space-change --whitespace=nowarn /patches/patch.diff",
        "git apply -v --3way --recount --ignore-space-change --whitespace=nowarn /patches/test_patch.diff",
    ]
    cmd_lines.extend(test_cmds)
    script = "\n".join(cmd_lines)

    with tempfile.TemporaryDirectory(prefix="eval_patches_") as tmp:
        patch_dir = Path(tmp)
        write_patch(patch_dir, "patch.diff", patch)
        write_patch(patch_dir, "test_patch.diff", test_patch)

        docker_cmd = [
            "docker", "run", "--rm", "--network", "host",
            "--platform", platform,
            "-e", "_JAVA_OPTIONS=-Djava.net.preferIPv6Addresses=false",
            "-v", f"{patch_dir}:/patches:ro",
            "-w", workdir,
            image, "/bin/bash", "-c", script,
        ]
        result = subprocess.run(docker_cmd, check=False, capture_output=True, text=True, timeout=600)

    output = (result.stdout or "") + (result.stderr or "")

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / f"{instance_id}_log.txt"
    log_path.write_text(output, encoding="utf-8")

    parsed = parser(output)
    parsed = {_normalize_test_name(k): v for k, v in parsed.items()}
    passed = sorted(k for k, v in parsed.items() if v == "PASSED")
    failed = sorted(k for k, v in parsed.items() if v == "FAILED")

    expected_passed = sorted(
        _normalize_test_name(n)
        for n in spec.get("PASS_TO_PASS", []) + spec.get("FAIL_TO_PASS", [])
    )

    fail_to_pass_expected = {_normalize_test_name(n) for n in spec.get("FAIL_TO_PASS", [])}
    pass_to_pass_expected = {_normalize_test_name(n) for n in spec.get("PASS_TO_PASS", [])}
    passed_set = set(passed)
    from_fail_to_pass = sorted(passed_set & fail_to_pass_expected)
    failed_from_pass_to_pass = sorted(pass_to_pass_expected - passed_set)

    return {
        "instance_id": instance_id,
        "passed_match": passed == expected_passed,
        "from_fail_to_pass": from_fail_to_pass,
        "failed_from_pass_to_pass": failed_from_pass_to_pass,
        "exit_code": result.returncode,
        "log_path": str(log_path),
    }


# ---------- registry check ----------

def check_image_in_registry(instance_id: str, gitlab_registry: str, timeout: int = 30) -> bool:
    """Return True if instance_id:latest already exists in the remote registry."""
    gitlab_image = f"{gitlab_registry}/{instance_id}:latest".lower()
    try:
        result = subprocess.run(
            ["docker", "manifest", "inspect", gitlab_image],
            capture_output=True, text=True, timeout=timeout,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def filter_already_uploaded(specs: list[dict], gitlab_registry: str, max_workers: int = 32) -> tuple[list[dict], list[str]]:
    """Check which specs already have images in the registry. Returns (remaining, skipped_ids)."""
    skipped = []
    remaining = []
    total = len(specs)

    print(f"Checking GitLab registry for {total} images...", flush=True)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_spec = {
            executor.submit(check_image_in_registry, spec["instance_id"], gitlab_registry): spec
            for spec in specs
        }
        for i, future in enumerate(as_completed(future_to_spec), 1):
            spec = future_to_spec[future]
            try:
                exists = future.result()
            except Exception:
                exists = False
            if exists:
                skipped.append(spec["instance_id"])
            else:
                remaining.append(spec)
            if i % 100 == 0 or i == total:
                print(f"  Checked {i}/{total} — {len(skipped)} already uploaded", flush=True)

    print(f"Registry check done: {len(skipped)} already uploaded, {len(remaining)} to process", flush=True)
    return remaining, skipped


# ---------- upload ----------

def upload_to_gitlab(local_tag: str, instance_id: str, gitlab_registry: str) -> bool:
    """Tag and push a Docker image to the GitLab registry."""
    gitlab_image = f"{gitlab_registry}/{instance_id}:latest".lower()

    res = subprocess.run(
        ["docker", "tag", local_tag, gitlab_image],
        capture_output=True, text=True, timeout=60,
    )
    if res.returncode != 0:
        print(f"  Failed to tag {local_tag} -> {gitlab_image}: {res.stderr}", file=sys.stderr, flush=True)
        return False

    res = subprocess.run(
        ["docker", "push", gitlab_image],
        capture_output=True, text=True, timeout=1800,
    )
    if res.returncode != 0:
        print(f"  Failed to push {gitlab_image}: {res.stderr}", file=sys.stderr, flush=True)
        # Clean up the gitlab tag even if push failed
        subprocess.run(["docker", "rmi", "-f", gitlab_image], capture_output=True, check=False)
        return False

    # Clean up the gitlab tag (local image stays under original tag until cleanup)
    subprocess.run(["docker", "rmi", "-f", gitlab_image], capture_output=True, check=False)
    return True


# ---------- cleanup ----------

def remove_image(tag: str) -> None:
    subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, check=False)


# ---------- one task pipeline ----------

def process_one(spec: dict, template_path: Path, platform: str, registry: str,
                gitlab_registry: str = "", skip_eval: bool = False) -> dict:
    instance_id = spec["instance_id"]
    tag = instance_id
    t0 = time.time()

    # 1) render dockerfile
    DOCKERFILES_DIR.mkdir(parents=True, exist_ok=True)
    dockerfile = DOCKERFILES_DIR / f"{instance_id}.Dockerfile"
    render_dockerfile(template_path, dockerfile, spec, registry, platform)

    # 2) build
    build_start = time.time()
    ok, build_output = build_image(dockerfile, tag, platform)
    build_secs = time.time() - build_start
    if not ok:
        # save build log
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        (LOGS_DIR / f"{instance_id}_build.txt").write_text(build_output, encoding="utf-8")
        return {"instance_id": instance_id, "error": "build_failed", "log_path": str(LOGS_DIR / f"{instance_id}_build.txt"),
                "build_secs": round(build_secs, 1), "eval_secs": 0, "total_secs": round(time.time() - t0, 1)}

    # 3) eval (unless --skip-eval)
    eval_secs = 0
    if skip_eval:
        result = {"instance_id": instance_id, "passed_match": True, "skipped_eval": True}
    else:
        eval_start = time.time()
        try:
            result = run_eval(tag, spec, platform=platform)
        except Exception as exc:
            result = {"instance_id": instance_id, "error": str(exc)}
        eval_secs = time.time() - eval_start

    # 4) upload to gitlab only if eval passed (or skip_eval)
    uploaded = False
    if gitlab_registry and result.get("passed_match"):
        uploaded = upload_to_gitlab(tag, instance_id, gitlab_registry)

    # 5) cleanup image
    remove_image(tag)

    result["build_secs"] = round(build_secs, 1)
    result["eval_secs"] = round(eval_secs, 1)
    result["total_secs"] = round(time.time() - t0, 1)
    if gitlab_registry:
        result["uploaded"] = uploaded
    return result


# ---------- status ----------

_status_lock = threading.Lock()


def write_status(report_path: Path, items: list, total: int, ok: int, mismatch: int, errors: int, done: int) -> None:
    with _status_lock:
        report = {
            "total": total,
            "completed": done,
            "ok": ok,
            "mismatch": mismatch,
            "errors": errors,
            "items": items,
        }
        tmp = report_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.rename(report_path)


# ---------- main ----------

def main() -> int:
    parser = argparse.ArgumentParser(description="Build, eval, cleanup — one pipeline per task.")
    parser.add_argument("--json", required=True, help="Path to JSON task file.")
    parser.add_argument("--template", default="combine.Dockerfile.j2")
    parser.add_argument("--platform", default="linux/arm64")
    parser.add_argument("--base-image-registry", default="")
    parser.add_argument("--max-workers", type=int, default=8)
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--count", type=int, default=0)
    parser.add_argument("--report-json", default="eval_report.json")
    parser.add_argument("--skip-done", action="store_true", help="Skip tasks already in report.")
    parser.add_argument("--gitlab-registry", default="",
                        help="Container registry to push images to (e.g. registry.example.com/namespace/project).")
    parser.add_argument("--skip-eval", action="store_true",
                        help="Skip eval and upload all successfully built images.")
    parser.add_argument("--skip-uploaded", action="store_true",
                        help="Check GitLab registry and skip tasks whose images already exist.")
    parser.add_argument("--retry-errors", action="store_true",
                        help="Retry tasks that previously failed (build errors, eval errors).")
    args = parser.parse_args()

    json_path = Path(args.json)
    if not json_path.is_file():
        print(f"JSON not found: {json_path}", file=sys.stderr)
        return 1
    template_path = Path(args.template)
    if not template_path.is_file():
        print(f"Template not found: {template_path}", file=sys.stderr)
        return 1

    data = json.loads(json_path.read_text(encoding="utf-8"))
    if args.start_index > 0 or args.count > 0:
        end = args.start_index + args.count if args.count > 0 else len(data)
        data = data[args.start_index:end]

    report_path = Path(args.report_json)

    # Load existing results if resuming
    existing = {}
    if args.skip_done and report_path.is_file():
        try:
            prev = json.loads(report_path.read_text(encoding="utf-8"))
            for item in prev.get("items", []):
                existing[item["instance_id"]] = item
            print(f"Loaded {len(existing)} existing results from {report_path}", flush=True)
        except Exception:
            pass

    # Filter out already-done tasks (optionally retry errored ones)
    if existing:
        if args.retry_errors:
            retry_ids = {iid for iid, item in existing.items() if item.get("error")}
            for iid in retry_ids:
                del existing[iid]
            print(f"Retrying {len(retry_ids)} previously errored tasks", flush=True)
        data = [s for s in data if s["instance_id"] not in existing]

    # Filter out tasks whose images are already in the GitLab registry
    if args.skip_uploaded and args.gitlab_registry and data:
        data, skipped_ids = filter_already_uploaded(data, args.gitlab_registry, max_workers=min(32, len(data)))
        for sid in skipped_ids:
            existing[sid] = {"instance_id": sid, "passed_match": True, "skipped_uploaded": True}

    total = len(data) + len(existing)
    items = list(existing.values())
    ok = sum(1 for i in items if i.get("passed_match"))
    mismatch = sum(1 for i in items if not i.get("error") and not i.get("passed_match"))
    errors = sum(1 for i in items if i.get("error"))
    done = len(items)

    print(f"Tasks to process: {len(data)} (total including done: {total})", flush=True)
    print(f"Max workers: {args.max_workers}", flush=True)
    print(f"Platform: {args.platform}", flush=True)
    print(f"Report: {report_path}", flush=True)
    if args.skip_eval:
        print(f"Eval: SKIPPED (build + upload only)", flush=True)
    if args.gitlab_registry:
        print(f"GitLab upload: {args.gitlab_registry} ({'all builds' if args.skip_eval else 'only matched evals'})", flush=True)

    if not data:
        print("Nothing to do.", flush=True)
        write_status(report_path, items, total, ok, mismatch, errors, done)
        return 0

    start_time = time.time()

    with ThreadPoolExecutor(max_workers=args.max_workers) as executor:
        future_to_id = {
            executor.submit(process_one, spec, template_path, args.platform, args.base_image_registry,
                           gitlab_registry=args.gitlab_registry, skip_eval=args.skip_eval): spec["instance_id"]
            for spec in data
        }

        for future in as_completed(future_to_id):
            iid = future_to_id[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {"instance_id": iid, "error": str(exc)}

            items.append(result)
            done += 1

            if result.get("error"):
                errors += 1
            elif result.get("passed_match"):
                ok += 1
            else:
                mismatch += 1

            elapsed = time.time() - start_time
            rate = (done - len(existing)) / elapsed if elapsed > 0 else 0
            eta = (total - done) / rate / 60 if rate > 0 else 0

            status = "OK" if result.get("passed_match") else ("ERR" if result.get("error") else "MISMATCH")
            task_secs = result.get("total_secs", 0)
            build_s = result.get("build_secs", 0)
            eval_s = result.get("eval_secs", 0)
            print(
                f"[{done}/{total}] {status}: {iid} | "
                f"ok={ok} mismatch={mismatch} err={errors} | "
                f"{rate:.1f}/min eta={eta:.0f}m | "
                f"build={build_s:.0f}s eval={eval_s:.0f}s total={task_secs:.0f}s",
                flush=True,
            )

            # Write report after every completion
            write_status(report_path, items, total, ok, mismatch, errors, done)

    print(f"\nDone: {ok} ok, {mismatch} mismatch, {errors} errors out of {total}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
