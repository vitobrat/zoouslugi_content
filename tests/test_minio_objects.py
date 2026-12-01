"""Verify publication, independent restoration and digest failures on a real MinIO server."""

import os
from pathlib import Path
from uuid import uuid4

import pytest

from workbench.infrastructure.objects import ObjectStoreError, from_env


@pytest.mark.skipif(not os.getenv("PI_TEST_MINIO"), reason="Requires an isolated MinIO service.")
def test_immutable_objects_restore_without_workspace_and_reject_wrong_bytes(tmp_path: Path):
    objects = from_env()
    logical_key = f"acceptance/{uuid4()}/outputs/01.png"
    local = tmp_path / "01.png"
    local.write_bytes(b"first revision")
    original = objects.put(local, logical_key, local.name)
    local.write_bytes(b"second revision")
    changed = objects.put(local, logical_key, local.name)
    assert changed["key"] != original["key"] and changed["sha256"] != original["sha256"]
    local.unlink()
    from_env().fetch(original, local)
    assert local.read_bytes() == b"first revision"
    with pytest.raises(ObjectStoreError):
        objects.fetch({**changed, "sha256": original["sha256"]}, local)
    assert local.read_bytes() == b"first revision"
    objects.fetch(changed, local)
    assert local.read_bytes() == b"second revision"
