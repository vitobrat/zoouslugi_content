"""Verify an explicit, single-slot retry on an isolated acceptance stack."""

import argparse
import os
from pathlib import Path
from uuid import UUID, uuid4

from live_workbench import LiveCheck


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--creative", type=UUID, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", required=True)
    args = parser.parse_args()
    client = LiveCheck(os.environ["PI_TEST_URL"], args.evidence_dir, 2400)
    path = f"creatives/{args.creative}"
    before = client.watch(path, lambda v: (v["status"] in {"ready", "failed"}, v["status"]))
    if before["status"] != "failed":
        raise SystemExit("Already ready; no new model call.")
    client.save("failed", before)
    command = {"id": str(uuid4())}
    client.save("command", command)
    client.call(path + "/retry", command)
    after = client.watch(path, lambda v: (v["status"] in {"ready", "failed"}, v["status"]))
    client.save("detail", after)
    if after["status"] != "ready":
        raise RuntimeError(after["error"])
    original = next(v for v in after["versions"] if v["id"] == after["original_id"])
    hashes = client.files(original, "media")
    owner = client.call(f"ideas/{after['idea_id']}")
    batch = next(b for b in owner["batches"] if any(c["id"] == after["id"] for c in b["creatives"]))
    client.save("lineup", batch)
    print("Lineup:", [(c["slot"], c["status"]) for c in batch["creatives"]], "files:", hashes)
    assert len(batch["creatives"]) == 4 and all(c["status"] == "ready" for c in batch["creatives"])
