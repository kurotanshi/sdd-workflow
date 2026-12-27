"""End-to-end checks for fixed proposals alongside flat v1/v2 projects."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_terminal_validation import ROOT, invoke, tree_state
from sdd_core import terminal_transitions as terminal


class InPlaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "sdd/changes/valid-simple"
        shutil.copytree(ROOT / "tests/fixtures/baseline/valid-simple", self.path)
        p = self.path / "proposal.md"
        p.write_text("---\nschema_version: 2\n---\n" + p.read_text())

    def cli(self, *args):
        code, result = invoke(self.root, list(args))
        self.assertEqual(code, 0, result)
        return result["data"]

    def digest(self):
        return self.cli("status", self.path.name)["snapshot"]["snapshot_digest"]

    def finish(self):
        self.cli("approve", self.path.name, "--expected-snapshot", self.digest())
        status = self.cli("status", self.path.name)
        self.cli("complete-task", self.path.name, "2", "--expected-task-digest",
                 status["tasks"][1]["task_digest"], "--expected-snapshot", self.digest())
        return ["archive", self.path.name, "--expected-snapshot", self.digest(), "--summary", "done"]

    def test_complete_retry_and_history_are_local(self):
        args = self.finish()
        before = tree_state(self.root)
        plan = self.cli(*args, "--dry-run")
        self.assertEqual(len(plan["predicted_changes"]), 2)
        self.assertEqual(tree_state(self.root), before)
        self.assertEqual(self.cli(*args)["result"], "APPLIED")
        after = tree_state(self.root)
        self.assertEqual(self.cli(*args)["result"], "ALREADY_APPLIED")
        self.assertEqual(self.cli("status", self.path.name)["status"], "completed")
        self.assertEqual(self.cli("list", "--state", "active")["candidates"], [])
        self.assertEqual(self.cli("list", "--state", "history")["candidates"][0]["summary"], "done")
        self.cli("doctor")
        self.assertEqual(tree_state(self.root), after)
        self.assertFalse((self.root / "sdd/archive").exists())

    def test_abandon_and_detect_modified_record(self):
        self.cli("abandon", self.path.name, "--expected-snapshot", self.digest(), "--summary", "stop")
        self.assertEqual(self.cli("status", self.path.name)["status"], "abandoned")
        self.cli("doctor")
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text() + "\n")
        for command in [["status", self.path.name], ["list", "--state", "history"], ["doctor"]]:
            self.assertNotEqual(invoke(self.root, command)[0], 0)

    def test_interrupted_terminal_dry_run_never_writes(self):
        args = self.finish()
        write = terminal.atomic_replace_bytes
        def interrupted(path, data):
            if path.name == "proposal.md":
                raise OSError("interrupt")
            write(path, data)
        with patch.object(terminal, "atomic_replace_bytes", interrupted):
            self.assertNotEqual(invoke(self.root, args)[0], 0)
        before = tree_state(self.root)
        self.assertNotEqual(invoke(self.root, args + ["--dry-run"])[0], 0)
        self.assertEqual(before, tree_state(self.root))
        self.assertEqual(self.cli(*args)["result"], "APPLIED")
        self.assertEqual(self.cli(*args)["result"], "ALREADY_APPLIED")

    def test_ambiguous_name_fails_closed(self):
        shutil.copytree(self.path, self.root / "sdd" / self.path.name)
        self.assertEqual(invoke(self.root, ["status", self.path.name])[1]["errors"][0]["code"],
                         "AMBIGUOUS_STATE")

    def test_history_preserves_legacy_summary_and_index(self):
        archive = self.root / "sdd/archive"
        shutil.copytree(ROOT / "tests/fixtures/archive/legacy", archive)
        shutil.rmtree(archive / "2025-01-04-missing-summary")
        before = tree_state(archive)
        self.cli(*self.finish())
        rows = self.cli("list", "--state", "history")["candidates"]
        self.assertTrue(any(r["source"] == "legacy" and r["summary"] for r in rows))
        self.assertEqual(tree_state(archive), before)

    def test_unknown_terminal_version_rejected(self):
        self.cli(*self.finish())
        p = self.path / ".sdd/metadata.json"
        data = json.loads(p.read_text())
        data["terminal"]["workflow"] = "future"
        p.write_text(json.dumps(data))
        before = tree_state(self.root)
        for args in [["status", self.path.name], ["list", "--state", "active"], ["doctor"]]:
            self.assertEqual(invoke(self.root, args)[0], 1)
        self.assertEqual(tree_state(self.root), before)

    def test_git_delivery_requires_no_followup_write(self):
        def git(*args):
            return subprocess.run(
                ["git", "-c", "user.name=SDD Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null", *args],
                cwd=self.root, check=True, capture_output=True, text=True,
            ).stdout.strip()

        git("init", "-b", "main")
        git("commit", "--allow-empty", "-m", "base")
        git("switch", "-c", "feature")
        self.cli(*self.finish())
        git("add", "-f", "sdd")
        git("commit", "-m", "feature and acceptance")
        git("switch", "main")
        git("commit", "--allow-empty", "-m", "independent change")
        for mode in ("merge", "squash", "rebase"):
            with self.subTest(mode=mode):
                git("switch", "-c", mode, "main")
                if mode == "merge":
                    git("merge", "--no-ff", "--no-edit", "feature")
                elif mode == "squash":
                    git("merge", "--squash", "feature")
                    git("commit", "-m", "squashed")
                else:
                    git("switch", "-c", "rebased", "feature")
                    git("rebase", mode)
                    git("switch", mode)
                    git("merge", "--ff-only", "rebased")
                head = git("rev-parse", "HEAD")
                self.assertEqual(self.cli("status", self.path.name)["status"], "completed")
                self.cli("list", "--state", "history")
                self.cli("doctor")
                self.assertEqual(git("status", "--porcelain"), "")
                self.assertEqual(git("rev-parse", "HEAD"), head)
                self.assertFalse((self.root / "sdd/archive").exists())
