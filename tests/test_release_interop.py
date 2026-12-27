"""Released v1.3.0/v1.4.0 runtimes against current artifacts, in both directions."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.in_place_support import NAME, PROPOSAL, TASKS, InPlaceCase, content
from tests.legacy_runtime import RELEASES, extract_release, run_release

from sdd_core.snapshot import build_snapshot
from sdd_core.task_identity import task_digest


class ReleaseCase(InPlaceCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._runtimes = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._runtimes.cleanup)
        cls.releases = {tag: extract_release(tag, Path(cls._runtimes.name)) for tag in RELEASES}


class OldRuntimeRejectionTests(ReleaseCase):
    """The flat-path gate: any byte written by an old runtime fails this module."""

    def build(self, state: str) -> None:
        self.setUp()
        self.repository()
        if state == "reserved":
            self.cli("create", NAME)
            return
        self.author()
        if state in {"draft", "abandoned"}:
            if state == "abandoned":
                self.cli("abandon", NAME, "--expected-snapshot", self.digest(), "--summary", "x")
            return
        self.approve()
        if state == "revising":
            self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
            return
        if state in {"approved", "staged-approval", "staged-task"}:
            proposal = self.path / "proposal.md"
            if state == "staged-approval":
                proposal.write_text(proposal.read_text().replace("\napproved\n", "\ndraft\n"))
            if state == "staged-task":
                original = (self.path / "tasks.md").read_bytes()
                self.complete()
                (self.path / "tasks.md").write_bytes(original)
            return
        self.complete()
        if state in {"completed", "staged-closure"}:
            original = (self.path / "proposal.md").read_bytes()
            self.cli("archive", NAME, "--expected-snapshot", self.digest(), "--summary", "x",
                     "--local-closure")
            if state == "staged-closure":
                (self.path / "proposal.md").write_bytes(original)
            return
        (self.root / "app.txt").write_text("feature\n")
        self.commit("feature")
        accepted = self.accept()["acceptance_id"]
        if state == "withdrawn":
            self.cli("withdraw-acceptance", NAME, "--expected-acceptance", accepted,
                     "--reason", "x")

    def mutations(self) -> dict[str, list[str]]:
        # Digests are computed directly: a refusal must not depend on a stale token.
        artifacts = [self.path / "proposal.md", self.path / "tasks.md"]
        proposal, tasks = (
            item.read_bytes() if item.exists() else b"" for item in artifacts
        )
        snapshot = ["--expected-snapshot", build_snapshot(proposal, tasks).snapshot_digest]
        shas = [hashlib.sha256(item).hexdigest() for item in (proposal, tasks)]
        return {
            "approve": ["approve", NAME, *snapshot],
            "establish": ["approve", NAME, *snapshot, "--establish-manifest"],
            "revise": ["begin-revision", NAME, *snapshot],
            "complete": ["complete-task", NAME, "1", "--expected-task-digest",
                         task_digest("新增輸出並驗證"), *snapshot],
            "archive": ["archive", NAME, *snapshot, "--summary", "x"],
            "abandon": ["abandon", NAME, *snapshot, "--summary", "x"],
            "repair": ["repair-proposal-format", NAME],
            "repair-apply": [
                "repair-proposal-format", NAME, "--apply",
                "--expected-proposal-sha256", shas[0], "--expected-tasks-sha256", shas[1],
                "--expected-candidate-proposal-sha256", shas[0],
                "--expected-candidate-tasks-sha256", shas[1],
            ],
        }

    STATES = (
        "reserved", "draft", "approved", "revising", "accepted", "withdrawn", "completed",
        "abandoned", "staged-approval", "staged-task", "staged-closure",
    )

    def probe(
        self, tag: str, root: Path, mutations: dict[str, list[str]]
    ) -> list[tuple[str, int, str, bool]]:
        before = content(root)
        rows = []
        for name, arguments in mutations.items():
            code, result = run_release(self.releases[tag], root, *arguments)
            error = result["errors"][0]["code"] if result["errors"] else "NONE"
            rows.append((name, code, error, content(root) == before))
        return rows

    def check(self, tag: str) -> None:
        # States live in independent projects, so probing them is parallel.
        jobs = {}
        for state in self.STATES:
            self.build(state)
            jobs[state] = (self.root, self.mutations())
        with ThreadPoolExecutor(4) as pool:
            probes = {
                state: pool.submit(self.probe, tag, *job) for state, job in jobs.items()
            }
        for state, probe in probes.items():
            for name, code, error, unchanged in probe.result():
                with self.subTest(release=tag, state=state, command=name):
                    self.assertNotEqual(code, 0)
                    self.assertNotEqual(error, "ERROR_SNAPSHOT_MISMATCH")
                    self.assertTrue(unchanged, "old runtime wrote to a version 2 proposal")

    def test_v1_3_0_rejects_every_mutation_without_writing(self) -> None:
        self.check("v1.3.0")

    def test_v1_4_0_rejects_every_mutation_without_writing(self) -> None:
        self.check("v1.4.0")

    def test_old_listing_is_not_evidence_of_state(self) -> None:
        """Document the known blind spot: a closed change looks active to old tools."""
        self.build("completed")
        for tag, entry in self.releases.items():
            with self.subTest(release=tag):
                code, result = run_release(entry, self.root, "list", "--state", "active")
                self.assertEqual((code, len(result["data"]["candidates"])), (0, 1))


class UpgradeTests(ReleaseCase):
    def old(self, tag: str, *arguments: str) -> dict:
        code, result = run_release(self.releases[tag], self.root, *arguments)
        self.assertEqual(code, 0, result)
        return result["data"]

    def write_legacy(self, name: str) -> None:
        target = self.root / "sdd" / name
        target.mkdir(parents=True)
        (target / "proposal.md").write_text(PROPOSAL.format(name=name))
        (target / "tasks.md").write_text(TASKS.format(name=name))

    def test_old_projects_continue_under_their_original_rules(self) -> None:
        for tag in RELEASES:
            with self.subTest(release=tag):
                self.setUp()
                names = ("draft-one", "approved-one", "abandoned-one", "completed-one")
                for name in names:
                    self.write_legacy(name)

                def token(name: str) -> str:
                    return self.old(tag, "status", name)["snapshot"]["snapshot_digest"]

                for name in ("approved-one", "completed-one"):
                    self.old(tag, "approve", name, "--expected-snapshot", token(name))
                task = self.old(tag, "status", "completed-one")["tasks"][0]["task_digest"]
                self.old(tag, "complete-task", "completed-one", "1", "--expected-task-digest",
                         task, "--expected-snapshot", token("completed-one"))
                self.old(tag, "archive", "completed-one", "--expected-snapshot",
                         token("completed-one"), "--summary", "舊版完成")
                self.old(tag, "abandon", "abandoned-one", "--expected-snapshot",
                         token("abandoned-one"), "--summary", "舊版放棄")

                before = content(self.root)
                rows = self.cli("list", "--state", "history")["candidates"]
                self.assertEqual({(row["short_name"], row["status"], row["summary"])
                                  for row in rows},
                                 {("completed-one", "completed", "舊版完成"),
                                  ("abandoned-one", "abandoned", "舊版放棄")})
                active = self.cli("list", "--state", "active")["candidates"]
                self.assertEqual({item["short_name"]: item["change"]["workflow"]
                                  for item in active},
                                 {"draft-one": "legacy", "approved-one": "legacy"})
                self.cli("doctor")
                self.assertEqual(content(self.root), before)

                self.complete("approved-one")
                self.cli("archive", "approved-one", "--expected-snapshot",
                         self.digest("approved-one"), "--summary", "新版續作")
                self.approve("draft-one")
                self.assertFalse((self.root / "sdd/approved-one").exists())
                metadata = json.loads(
                    (self.root / "sdd/draft-one/.sdd/metadata.json").read_text())
                self.assertEqual(metadata["metadata_version"], 1)
                # The old runtime can still continue what the new one touched.
                self.old(tag, "status", "draft-one")
                self.old(tag, "validate-index")

    def test_downgrade_keeps_nested_records_untouched(self) -> None:
        nested = self.root / "sdd/changes/nested-one"
        nested.mkdir(parents=True)
        (nested / "proposal.md").write_text(PROPOSAL.format(name="nested-one"))
        (nested / "tasks.md").write_text(TASKS.format(name="nested-one"))
        self.approve("nested-one")
        before = content(self.root)
        for tag, entry in self.releases.items():
            with self.subTest(release=tag):
                self.assertEqual(self.old(tag, "list", "--state", "active")["candidates"], [])
                code, result = run_release(entry, self.root, "status", "nested-one")
                self.assertEqual((code, result["errors"][0]["code"]),
                                 (1, "ERROR_PROPOSAL_NOT_FOUND"))
        self.assertEqual(content(self.root), before)
        self.assertEqual(self.status("nested-one")["workflow"], "in-place-v1")


if __name__ == "__main__":
    unittest.main()
