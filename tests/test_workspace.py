"""Verify that generated files never widen the set of downloadable paths."""

import os
from uuid import uuid4

import pytest

from creation.infrastructure.workspace import Workspace


def test_linked_files_are_excluded_and_published_paths_are_rechecked(tmp_path):
    workspace = Workspace(tmp_path)
    key = uuid4()
    workspace.prepare(key, None)
    outside = tmp_path / "elsewhere.txt"
    outside.write_bytes(b"private")
    output = workspace.path(key) / "output"
    normal = output / "result.txt"
    normal.write_bytes(b"result")
    os.link(outside, output / "linked.txt")
    (output / "symbolic.txt").symlink_to(outside)
    assert set(workspace.collect(key)) == {"result.txt", "Материалы.zip"}
    normal.unlink()
    normal.symlink_to(outside)
    with pytest.raises(FileNotFoundError):
        workspace.artifact(key, normal.name)
