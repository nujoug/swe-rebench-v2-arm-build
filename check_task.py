#!/usr/bin/env python3
from datasets import load_dataset
import json, sys

ds = load_dataset("nebius/SWE-rebench-V2", "default", split="train")
for row in ds:
    if row.get("instance_id") == "phpbench__phpbench-823":
        json.dump(row, sys.stdout, indent=2, default=str)
        print()
        break
else:
    print("instance_id not found")
