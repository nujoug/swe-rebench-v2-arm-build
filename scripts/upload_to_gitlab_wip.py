"""
Upload Docker images to GitLab registry.

Loads Docker images from tar files and pushes them to the GitLab container registry.

Usage:
    python upload_to_gitlab.py \
        --dataset data.csv \
        --scripts_dir /path/to/scripts/ \
        --num_workers 4
"""

import argparse
import concurrent.futures
import os
import re
import subprocess

import pandas as pd
from tqdm import tqdm

GITLAB_REGISTRY = os.environ.get("GITLAB_REGISTRY", "registry.example.com/namespace/swerebenchv2images")


def load_docker_image_from_tar(tar_path):
    """Load a Docker image from tar file and return the image name/ID."""
    if not os.path.exists(tar_path):
        raise FileNotFoundError(f"Tar file not found: {tar_path}")

    result = subprocess.run(
        ["docker", "load", "-i", tar_path],
        capture_output=True, text=True, timeout=1200,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to load image from {tar_path}: {result.stderr}")

    match = re.search(r"Loaded image: (.+)", result.stdout)
    if match:
        return match.group(1).strip()

    match = re.search(r"Loaded image ID: (sha256:[a-f0-9]+)", result.stdout)
    if match:
        return match.group(1).strip()

    raise RuntimeError(f"Could not parse image name from docker load output: {result.stdout}")


def delete_docker_image(image_name):
    """Delete a Docker image."""
    try:
        subprocess.run(["docker", "rmi", "-f", image_name],
                       capture_output=True, text=True, timeout=60)
    except Exception:
        pass


def upload_docker_image_to_gitlab(image_name, instance_id):
    """Tag and push a Docker image to the GitLab registry."""
    gitlab_image_name = f"{GITLAB_REGISTRY}/sweap.{instance_id}:latest".lower()

    res = subprocess.run(
        ["docker", "tag", image_name, gitlab_image_name],
        capture_output=True, text=True, timeout=1800,
    )
    if res.returncode != 0:
        print(f"Failed to tag image {image_name} to {gitlab_image_name}: {res.stderr}", flush=True)
        return False

    res = subprocess.run(
        ["docker", "push", gitlab_image_name],
        capture_output=True, text=True, timeout=1800,
    )
    if res.returncode != 0:
        print(f"Failed to push image {image_name} to {gitlab_image_name}: {res.stderr}", flush=True)
        return False

    print(f"Uploaded instance {instance_id} docker image to GitLab", flush=True)
    return True


def upload_instance(instance_id, tar_path):
    """Load a tar, push to GitLab, then clean up."""
    try:
        print(f"Loading {instance_id} from {tar_path}", flush=True)
        image_name = load_docker_image_from_tar(tar_path)
        success = upload_docker_image_to_gitlab(image_name, instance_id)
        delete_docker_image(image_name)
        return instance_id, success
    except Exception as e:
        print(f"Error uploading {instance_id}: {e}", flush=True)
        return instance_id, False


def main():
    parser = argparse.ArgumentParser(description="Upload Docker images to GitLab registry")
    parser.add_argument("--dataset", required=True, help="CSV file with instances (needs 'uid' column)")
    parser.add_argument("--scripts_dir", default=None,
                        help="Directory containing instance folders with image.tar.gz files")
    parser.add_argument("--num_workers", type=int, default=4, help="Number of parallel workers")
    parser.add_argument("--filter_status", default=None,
                        help="CSV file mapping instance to status; only uploads instances with TEST_PASSED")
    args = parser.parse_args()

    df = pd.read_csv(args.dataset)

    # Optional status filter
    if args.filter_status:
        df_status = pd.read_csv(args.filter_status)
        passed = set(df_status[df_status["status"] == "TEST_PASSED"]["instance"])
        df = df[df["uid"].isin(passed)]
        print(f"Filtered to {len(df)} instances with TEST_PASSED status")

    # Build list of (instance_id, tar_path) pairs
    tasks = []
    for _, row in df.iterrows():
        instance_id = row["uid"]
        if args.scripts_dir:
            tar_path = os.path.join(args.scripts_dir, instance_id, "image.tar.gz")
        else:
            tar_path = row["tar_file_path"]
        if not os.path.exists(tar_path):
            print(f"Skipping {instance_id}: tar not found at {tar_path}")
            continue
        tasks.append((instance_id, tar_path))

    print(f"\nUploading {len(tasks)} images to {GITLAB_REGISTRY}")
    print(f"Workers: {args.num_workers}\n")

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.num_workers) as executor:
        futures = [executor.submit(upload_instance, iid, tp) for iid, tp in tasks]
        with tqdm(total=len(tasks), desc="Uploading") as pbar:
            for future in concurrent.futures.as_completed(futures):
                instance_id, success = future.result()
                results[instance_id] = success
                uploaded = sum(results.values())
                pbar.set_postfix({"uploaded": f"{uploaded}/{len(results)}"})
                pbar.update(1)

    uploaded = sum(results.values())
    failed = len(results) - uploaded
    print(f"\nDone: {uploaded} uploaded, {failed} failed out of {len(results)} total")


if __name__ == "__main__":
    main()
