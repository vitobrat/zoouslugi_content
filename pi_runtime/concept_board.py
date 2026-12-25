"""Commit an independently drafted concept against a reviewed brief snapshot."""

import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path


def similar(first: str, second: str) -> bool:
    """Detect near-verbatim reuse; the author compares different wording."""
    def words(value):
        return set(re.findall(r"\w+", value.lower().replace("ё", "е")))

    left, right = words(first), words(second)
    return bool(left and right and len(left & right) >= 0.8 * len(left | right))


def submit(group: Path, slot: str, concept: dict, reviewed: str, *, preview: bool = False) -> dict:
    """Serialize a short commit, never the research or model call."""
    board = group / "concepts.json"
    with (group / "concepts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        others = json.loads(board.read_bytes()) if board.exists() else {}
        others.pop(slot, None)
        version = hashlib.sha256(json.dumps(others, sort_keys=True).encode()).hexdigest()
        duplicate = any(similar(other["story"], concept["story"]) or (
            similar(other["mechanism"], concept["mechanism"]) and similar(other["image"], concept["image"])
        ) for other in others.values())
        if preview or (others and (version != reviewed or duplicate)):
            return {"status": "compare", "version": version, "others": list(others.values()), "duplicate": duplicate}
        with tempfile.NamedTemporaryFile(dir=group, mode="w", delete=False) as out:
            json.dump({**others, slot: concept}, out, ensure_ascii=False)
        os.replace(out.name, board)
        return {"status": "committed", "concept": concept, "checked": len(others)}


if __name__ == "__main__":
    print(json.dumps(submit(Path(os.environ["PI_IDEA_REFERENCE_GROUP"]), os.environ["PI_IDEA_REFERENCE_SLOT"],
                            json.loads(sys.argv[1]), sys.argv[2], preview=sys.argv[3] == "preview"), ensure_ascii=False))
