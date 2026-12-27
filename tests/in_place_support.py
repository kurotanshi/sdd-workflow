"""Shared builders for in-place-v2 proposal tests."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_terminal_validation import invoke


NAME = "demo-change"
PROPOSAL = """---
schema_version: 2
---
# {name}

## 狀態
draft

## 類型
新功能

## 為什麼做
需要示範。

## 要改什麼
新增一個輸出。

## 影響範圍
`app.txt`
"""
TASKS = """# {name} 任務

- [ ] 新增輸出並驗證

## 驗收條件
- 情境：輸出存在
"""


def content(root: Path) -> dict[str, bytes | None]:
    """Paths and bytes, including empty directories, excluding Git internals."""

    return {
        item.relative_to(root).as_posix(): item.read_bytes() if item.is_file() else None
        for item in sorted(root.rglob("*")) if ".git" not in item.relative_to(root).parts
    }


class InPlaceCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "project"
        self.root.mkdir()
        self.path = self.root / "sdd" / NAME

    def cli(self, *arguments: str, root: Path | None = None) -> dict:
        code, result = invoke(root or self.root, list(arguments))
        self.assertEqual(code, 0, result)
        return result["data"]

    def fails(self, code: str, *arguments: str) -> dict:
        exit_code, result = invoke(self.root, list(arguments))
        self.assertNotEqual(exit_code, 0, result)
        self.assertEqual(result["errors"][0]["code"], code, result)
        return result

    def status(self, name: str = NAME, root: Path | None = None) -> dict:
        return self.cli("status", name, root=root)

    def digest(self, name: str = NAME) -> str:
        return self.status(name)["snapshot"]["snapshot_digest"]

    def author(self, name: str = NAME) -> str:
        created = self.cli("create", name)
        directory = self.root / "sdd" / name
        (directory / "proposal.md").write_text(PROPOSAL.format(name=name), encoding="utf-8")
        (directory / "tasks.md").write_text(TASKS.format(name=name), encoding="utf-8")
        return created["change_id"]

    def approve(self, name: str = NAME) -> None:
        self.cli("approve", name, "--expected-snapshot", self.digest(name))

    def complete(self, name: str = NAME) -> None:
        status = self.status(name)
        pending = next(item for item in status["tasks"] if not item["completed"])
        self.cli(
            "complete-task", name, str(pending["ordinal"]),
            "--expected-task-digest", pending["task_digest"],
            "--expected-snapshot", status["snapshot"]["snapshot_digest"],
        )

    def abandoning(self, name: str = NAME, root: Path | None = None) -> list[str]:
        """Arguments that abandon exactly the proposal present now."""

        status = self.status(name, root=root)
        change_id = status["change"]["change_id"]
        return [
            "abandon", name, "--expected-snapshot", status["snapshot"]["snapshot_digest"],
            "--summary", "x", *(["--confirmed-change-id", change_id] if change_id else []),
        ]

    def finished(self, name: str = NAME) -> str:
        change_id = self.author(name)
        self.approve(name)
        self.complete(name)
        return change_id

    def git(self, *arguments: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=SDD Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=cwd or self.root, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def repository(self, *, ignored: bool = False) -> None:
        self.git("init", "-b", "main")
        (self.root / "app.txt").write_text("base\n")
        (self.root / "other.txt").write_text("base\n")
        if ignored:
            (self.root / ".gitignore").write_text("/sdd/\n")
        self.git("add", "-A")
        self.git("commit", "-m", "base")
        self.git("switch", "-c", "feature")

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-m", message)

    def accept(self, *extra: str, target: str = "main") -> dict:
        return self.cli(
            "accept", NAME, "--expected-snapshot", self.digest(), "--summary", "輸出完成",
            "--target", target, *extra,
        )
