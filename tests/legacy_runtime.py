"""Extract released runtimes from Git tags for cross-version evidence."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RELEASES = ("v1.3.0", "v1.4.0")


def extract_release(tag: str, destination: Path) -> Path:
    """Return the released sdd.py; CI must have tags, a tarball checkout may skip."""

    archive = subprocess.run(
        ["git", "archive", "--format=tar", tag, "skills/sdd-workflow"],
        cwd=ROOT, capture_output=True, check=False,
    )
    if archive.returncode != 0:
        if os.environ.get("CI"):
            raise AssertionError(f"release tag {tag} is required for compatibility evidence")
        raise unittest.SkipTest(f"release tag {tag} is unavailable")
    target = destination / tag
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as bundle:
        bundle.extractall(target, filter="data")
    return target / "skills/sdd-workflow/scripts/sdd.py"


def run_release(entry: Path, root: Path, *arguments: str) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, "-B", str(entry), "--root", str(root), "--json", *arguments],
        capture_output=True, text=True, check=False,
    )
    return result.returncode, json.loads(result.stdout)
