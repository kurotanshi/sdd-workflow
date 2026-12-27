"""M0: damaged, unknown, mixed, and duplicated records stay visible and untouched."""
from __future__ import annotations

import json
import shutil
import unittest

from tests.in_place_support import NAME, PROPOSAL, TASKS, InPlaceCase, content
from tests.test_terminal_validation import ROOT, invoke


class ChangeRecordTests(InPlaceCase):
    def readonly(self, *names: str) -> dict[str, tuple[int, dict]]:
        before = content(self.root)
        results = {
            "active": invoke(self.root, ["list", "--state", "active"]),
            "history": invoke(self.root, ["list", "--state", "history"]),
            "doctor": invoke(self.root, ["doctor"]),
            **{name: invoke(self.root, ["status", name]) for name in names},
        }
        self.assertEqual(content(self.root), before)
        return results

    def closed(self, name: str) -> None:
        self.finished(name)
        self.cli("archive", name, "--expected-snapshot", self.digest(name),
                 "--summary", "done", "--local-closure")

    def test_closed_record_missing_either_artifact_is_named_beside_valid_history(self) -> None:
        for missing in ("tasks.md", "proposal.md"):
            for layout in ("flat", "nested"):
                with self.subTest(missing=missing, layout=layout):
                    self.setUp()
                    self.closed("intact")
                    if layout == "flat":
                        self.closed("broken")
                        relative = "sdd/broken"
                    else:
                        relative = "sdd/changes/broken"
                        target = self.root / relative
                        target.mkdir(parents=True)
                        (target / "proposal.md").write_text(PROPOSAL.format(name="broken"))
                        (target / "tasks.md").write_text(TASKS.format(name="broken"))
                        self.approve("broken")
                        self.complete("broken")
                        self.cli("archive", "broken", "--expected-snapshot",
                                 self.digest("broken"), "--summary", "done")
                    (self.root / relative / missing).unlink()
                    results = self.readonly("broken")
                    code, history = results["history"]
                    self.assertEqual(code, 1)
                    self.assertEqual(
                        [(item["code"], item["path"]) for item in history["errors"]],
                        [("ERROR_ARTIFACT_MISSING", f"{relative}/{missing}")],
                    )
                    self.assertEqual(
                        [row["short_name"] for row in history["data"]["candidates"]], ["intact"]
                    )
                    self.assertEqual(
                        [item["path"] for item in results["doctor"][1]["errors"]],
                        [f"{relative}/{missing}"],
                    )
                    self.assertEqual(results["broken"][1]["errors"][0]["code"],
                                     "ERROR_ARTIFACT_MISSING")

    def test_empty_directory_is_not_a_proposal(self) -> None:
        self.closed("intact")
        (self.root / "sdd/empty").mkdir()
        (self.root / "sdd/changes/empty").mkdir(parents=True)
        for code, result in self.readonly().values():
            self.assertEqual((code, result["errors"], result["warnings"]), (0, [], []))

    def test_schema_999_is_reported_everywhere(self) -> None:
        self.author("known")
        target = self.root / "sdd/future"
        target.mkdir()
        (target / "proposal.md").write_text(
            PROPOSAL.format(name="future").replace("schema_version: 2", "schema_version: 999")
        )
        (target / "tasks.md").write_bytes(b"\xff future encoding")
        results = self.readonly("future")
        for name, (code, result) in results.items():
            with self.subTest(command=name):
                self.assertEqual(code, 1)
                self.assertEqual(
                    [(item["code"], item["path"]) for item in result["errors"]],
                    [("ERROR_UNSUPPORTED_SCHEMA_VERSION", "sdd/future/proposal.md")],
                )
        rows = {item["short_name"]: item["change"]["state"]
                for item in results["active"][1]["data"]["candidates"]}
        self.assertEqual(rows, {"known": "draft", "future": "unknown"})

    def test_unknown_metadata_version_rejects_every_mutation(self) -> None:
        self.author()
        digest = self.digest()
        metadata = self.path / ".sdd/metadata.json"
        value = json.loads(metadata.read_text())
        for change, code in (
            ({"metadata_version": 3}, "ERROR_UNSUPPORTED_METADATA_VERSION"),
            ({"workflow": "in-place-v9"}, "ERROR_UNSUPPORTED_WORKFLOW"),
        ):
            metadata.write_text(json.dumps({**value, **change}))
            before = content(self.root)
            for arguments in (
                ["status", NAME], ["approve", NAME, "--expected-snapshot", digest],
                ["abandon", NAME, "--expected-snapshot", digest, "--summary", "x"],
                ["accept", NAME, "--expected-snapshot", digest, "--summary", "x"],
            ):
                with self.subTest(change=change, command=arguments[0]):
                    self.fails(code, *arguments)
            self.assertEqual(content(self.root), before)
            self.assertEqual(invoke(self.root, ["doctor"])[0], 1)

    def test_legacy_proposal_named_changes_and_mixed_container(self) -> None:
        target = self.root / "sdd/changes"
        target.mkdir(parents=True)
        (target / "proposal.md").write_text(PROPOSAL.format(name="changes"))
        (target / "tasks.md").write_text(TASKS.format(name="changes"))
        status = self.status("changes")
        self.assertEqual((status["change"]["workflow"], status["status"]), ("legacy", "draft"))
        self.fails("ERROR_RESERVED_SHORT_NAME", "create", "changes")
        self.author()
        self.approve("changes")
        hidden = target / "hidden"
        hidden.mkdir()
        (hidden / "proposal.md").write_text(PROPOSAL.format(name="hidden"))
        results = self.readonly()
        for code, result in results.values():
            self.assertEqual(code, 1)
            self.assertIn("AMBIGUOUS_STATE", [item["code"] for item in result["errors"]])

    def test_implicit_v1_explicit_v1_and_index_only_summary_are_preserved(self) -> None:
        archive = self.root / "sdd/archive"
        shutil.copytree(ROOT / "tests/fixtures/archive/legacy", archive)
        shutil.rmtree(archive / "2025-01-04-missing-summary")
        shutil.copytree(ROOT / "tests/fixtures/baseline/valid-simple", self.root / "sdd/valid-simple")
        self.author()
        results = self.readonly("valid-simple", NAME)
        self.assertEqual(
            {item["short_name"]: item["change"]["workflow"]
             for item in results["active"][1]["data"]["candidates"]},
            {"valid-simple": "legacy", NAME: "in-place-v2"},
        )
        rows = results["history"][1]["data"]["candidates"]
        self.assertTrue(rows and all(row["change_id"] is None and row["summary"] for row in rows))
        self.assertIn("index_or_recovery", {row["summary_source"] for row in rows})

    def test_orphan_index_row_never_becomes_history(self) -> None:
        archive = self.root / "sdd/archive"
        archive.mkdir(parents=True)
        (archive / "INDEX.md").write_text(
            "# SDD Archive\n\n- 2025-01-02 | ghost | completed | only in index\n"
        )
        results = self.readonly()
        self.assertEqual(results["history"][1]["data"]["candidates"], [])
        self.assertIn("ERROR_INDEX_STALE",
                      [item["code"] for item in results["doctor"][1]["errors"]])

    def test_tracking_modes_distinguish_ignored_partial_and_remote(self) -> None:
        self.author()
        self.assertEqual(self.status()["change"]["tracking"]["mode"], "unknown")
        self.repository()
        tracking = self.status()["change"]["tracking"]
        self.assertEqual((tracking["mode"], tracking["remote"]), ("tracked", "unknown"))
        self.approve()
        tracking = self.status()["change"]["tracking"]
        self.assertEqual(tracking["mode"], "mixed")
        self.assertEqual(tracking["not_in_git"], [".sdd/approval-manifest.json"])
        self.assertEqual(tracking["uncommitted"], [".sdd/metadata.json", "proposal.md"])
        (self.root / ".gitignore").write_text("approval-manifest.json\n")
        files = self.status()["change"]["tracking"]["files"]
        self.assertEqual(files[".sdd/approval-manifest.json"], "ignored")
        (self.root / ".gitignore").write_text("/sdd/\n")
        self.git("add", "-f", "-A", "sdd")
        self.assertEqual(self.status()["change"]["tracking"]["mode"], "tracked_but_ignored")

        self.commit("proposal")
        remote = self.root.parent / "remote.git"
        self.git("init", "--bare", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-u", "origin", "feature")
        self.assertEqual(self.status()["change"]["tracking"]["remote"], "matches_last_fetch")
        self.complete()
        self.assertEqual(self.status()["change"]["tracking"]["remote"], "differs_from_last_fetch")


class CreationTests(InPlaceCase):
    def test_interrupted_create_keeps_identity_and_is_not_a_legacy_draft(self) -> None:
        first = self.cli("create", NAME)
        before = content(self.root)
        retry = self.cli("create", NAME)
        self.assertEqual((retry["result"], retry["change_id"]),
                         ("ALREADY_APPLIED", first["change_id"]))
        code, active = invoke(self.root, ["list", "--state", "active"])
        self.assertEqual((code, active["data"]["candidates"]), (0, []))
        self.assertEqual(active["warnings"][0]["code"], "PROPOSAL_AUTHORING_INCOMPLETE")
        self.assertEqual(invoke(self.root, ["doctor"])[0], 1)
        self.assertEqual(content(self.root), before)
        (self.path / "proposal.md").write_text(PROPOSAL.format(name=NAME))
        self.assertEqual(self.cli("create", NAME)["missing_artifacts"], ["tasks.md"])
        (self.path / "tasks.md").write_text(TASKS.format(name=NAME))
        self.fails("ERROR_PROPOSAL_PATH_COLLISION", "create", NAME)

    def test_crash_before_publication_leaves_no_proposal(self) -> None:
        from unittest.mock import patch

        (self.root / "sdd").mkdir()
        with patch("sdd_core.creation.os.rename", side_effect=KeyboardInterrupt), \
                patch("sdd_core.creation.shutil.rmtree"):
            with self.assertRaises(KeyboardInterrupt):
                invoke(self.root, ["create", NAME])
        self.assertEqual(self.cli("list", "--state", "active")["candidates"], [])
        self.assertIn("TEMPORARY_FILE_PRESENT",
                      [item["code"] for item in invoke(self.root, ["doctor"])[1]["errors"]])
        self.assertTrue(self.cli("create", NAME)["applied"])

    def test_existing_names_are_never_overwritten(self) -> None:
        for relative in (f"sdd/{NAME}", f"sdd/changes/{NAME}",
                         f"sdd/archive/2025-01-02-{NAME}", f"sdd/archive/2025-01-02-{NAME}-abandoned"):
            with self.subTest(path=relative):
                self.setUp()
                (self.root / relative).mkdir(parents=True)
                (self.root / relative / "proposal.md").write_text("keep")
                before = content(self.root)
                error = self.fails("ERROR_PROPOSAL_PATH_COLLISION", "create", NAME)
                self.assertEqual(error["data"]["conflicts"], [relative])
                self.assertEqual(content(self.root), before)

    def test_copied_identity_blocks_both_directories(self) -> None:
        self.author()
        digest = self.digest()
        copy = self.root / "sdd/copied"
        shutil.copytree(self.path, copy)
        before = content(self.root)
        self.fails("CHANGE_ID_CONFLICT", "approve", NAME, "--expected-snapshot", digest)
        self.fails("CHANGE_IDENTITY_MISMATCH", "approve", "copied", "--expected-snapshot", digest)
        self.assertEqual(invoke(self.root, ["doctor"])[0], 1)
        self.assertEqual(content(self.root), before)

    def test_identity_survives_the_whole_lifecycle(self) -> None:
        change_id = self.author()
        self.approve()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("新增輸出並驗證", "新增輸出、紀錄並驗證"))
        self.approve()
        self.complete()
        self.assertEqual(self.status()["change"]["change_id"], change_id)
        arguments = ["archive", NAME, "--expected-snapshot", self.digest(), "--summary", "本機完成"]
        self.fails("ERROR_LOCAL_CLOSURE_UNCONFIRMED", *arguments)
        self.assertEqual(self.cli(*arguments, "--local-closure")["result"], "APPLIED")
        self.assertEqual(self.cli(*arguments, "--local-closure")["result"], "ALREADY_APPLIED")
        row = self.cli("list", "--state", "history")["candidates"][0]
        self.assertEqual((row["change_id"], row["status"], row["path"]),
                         (change_id, "completed", f"sdd/{NAME}"))
        self.cli("doctor")
        self.fails("ERROR_INVALID_SOURCE_STATE", "begin-revision", NAME,
                   "--expected-snapshot", self.digest())

    def test_draft_and_approved_abandonment_stay_in_place(self) -> None:
        for approved in (False, True):
            with self.subTest(approved=approved):
                self.setUp()
                self.author()
                if approved:
                    self.approve()
                self.cli("abandon", NAME, "--expected-snapshot", self.digest(), "--summary", "停止")
                self.assertEqual(self.status()["change"]["state"], "abandoned")
                self.cli("doctor")

    def test_mismatched_package_refuses_managed_mutation(self) -> None:
        from unittest.mock import patch

        self.author()
        digest = self.digest()
        before = content(self.root)
        with patch("sdd_core.doctor.load_identity", return_value={"skill_sha256": "0" * 64}):
            self.assertFalse(self.status()["change"]["runtime"]["supported"])
            self.fails("RUNTIME_SKILL_VERSION_SKEW", "approve", NAME, "--expected-snapshot", digest)
            self.fails("RUNTIME_SKILL_VERSION_SKEW", "create", "another")
        self.assertEqual(content(self.root), before)
        self.assertEqual(self.status()["change"]["runtime"]["loaded_skill"], "unknown")


if __name__ == "__main__":
    unittest.main()
