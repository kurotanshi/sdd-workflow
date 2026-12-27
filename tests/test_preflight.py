from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/sdd-workflow/scripts"))

from sdd_core.cli import main  # noqa: E402


HASH_LINE = re.compile(r"^(proposal\.md|tasks\.md) sha256: ([0-9a-f]{64})$", re.MULTILINE)


def invoke(root: Path, *extra: str, json_mode: bool) -> tuple[int, str, str]:
    arguments = ["--root", str(root)]
    if json_mode:
        arguments.append("--json")
    arguments.extend(("abandon-preflight", "abandon-snapshot", *extra))
    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = main(arguments, stdout=stdout, stderr=stderr, cwd=root)
    return exit_code, stdout.getvalue(), stderr.getvalue()


class AbandonmentPreflightTests(unittest.TestCase):
    def make_project(self, directory: str) -> Path:
        root = Path(directory)
        target = root / "sdd/abandon-snapshot"
        target.parent.mkdir(parents=True)
        shutil.copytree(ROOT / "tests/fixtures/baseline/abandon-snapshot", target)
        return root

    def test_human_preflight_prints_both_raw_hashes_and_does_not_mutate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_project(directory)
            proposal = root / "sdd/abandon-snapshot/proposal.md"
            tasks = root / "sdd/abandon-snapshot/tasks.md"
            before = (proposal.read_bytes(), tasks.read_bytes())

            exit_code, stdout, stderr = invoke(root, json_mode=False)

            self.assertEqual(exit_code, 0)
            hashes = dict(HASH_LINE.findall(stdout))
            self.assertEqual(set(hashes), {"proposal.md", "tasks.md"})
            self.assertIn("(unreliable)", stdout)
            self.assertIn("will not be reverted", stdout)
            self.assertIn("reply exactly: 確認放棄 abandon-snapshot", stdout)
            self.assertIn("ERROR_INVALID_TASK_CHECKBOX", stderr)
            self.assertEqual((proposal.read_bytes(), tasks.read_bytes()), before)

    def test_confirmation_hashes_are_compared_by_the_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_project(directory)

            def confirm(*values: str) -> tuple[int, dict]:
                names = ("--confirmed-proposal-sha256", "--confirmed-tasks-sha256")
                extra = [part for pair in zip(names, values) for part in pair]
                code, output, _ = invoke(root, *extra, json_mode=True)
                return code, json.loads(output)

            snapshot = confirm()[1]["data"]["snapshot"]
            reported = (snapshot["proposal_sha256"], snapshot["tasks_sha256"])
            self.assertNotIn("confirmation", confirm()[1]["data"])
            code, result = confirm(*reported)
            self.assertEqual((code, result["data"]["confirmation"]), (0, "matched"))

            tasks = root / "sdd/abandon-snapshot/tasks.md"
            for values in (reported[:1], reported[::-1], reported):
                if values == reported:
                    tasks.write_bytes(tasks.read_bytes() + b"\n")
                code, result = confirm(*values)
                self.assertEqual((code, result["data"]["confirmation"]), (1, "stale"))
                self.assertIn(
                    ("ABANDON_CONFIRMATION_STALE", "request_new_confirmation"),
                    [(item["code"], item["action"]) for item in result["errors"]],
                )

    def test_json_preflight_degrades_task_error_and_contains_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_project(directory)
            exit_code, stdout, stderr = invoke(root, json_mode=True)

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr, "")
            envelope = json.loads(stdout)
            self.assertTrue(envelope["ok"])
            self.assertEqual(envelope["errors"], [])
            self.assertEqual(
                [item["code"] for item in envelope["warnings"]],
                ["ERROR_INVALID_TASK_CHECKBOX"],
            )
            self.assertFalse(envelope["data"]["task_counts_reliable"])
            self.assertFalse(envelope["data"]["working_tree_reverted"])
            snapshot = envelope["data"]["snapshot"]
            for key in ("proposal_sha256", "tasks_sha256", "snapshot_digest"):
                self.assertRegex(snapshot[key], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
