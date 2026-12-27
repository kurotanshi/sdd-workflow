"""Counterexamples found by an independent review of the in-place workflow."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.in_place_support import NAME, PROPOSAL, TASKS, content
from tests.legacy_runtime import extract_release
from tests.test_delivery import DeliveryCase
from tests.test_handoff import KILLED, HandoffCase, InterruptionTests
from tests.test_parallel import ROWS, ParallelCase
from tests.test_terminal_validation import ROOT, invoke

from sdd_core import terminal_transitions


def codes(result: dict) -> list[str]:
    return [item["code"] for item in result["errors"]]


class DeliveryRegressions(DeliveryCase):
    def test_product_and_record_never_together_is_not_completion(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "app.txt", "new.txt")
        self.commit("same product")
        self.git("revert", "--no-edit", "HEAD")
        self.git("checkout", "feature", "--", "sdd")
        self.commit("proposal only")
        change = self.change()
        self.assertEqual(change["state"], "accepted")
        self.assertEqual(
            change["delivery"]["reasons"], ["product_and_record_not_integrated_together"]
        )

    def test_unaccepted_late_file_in_squash_is_not_completion(self) -> None:
        self.repository()
        self.finished()
        self.commit("proposal only")
        self.accept()
        self.commit("record")
        (self.root / "late.txt").write_text("unreviewed")
        self.commit("late")
        self.merge("squash")
        self.assertEqual(self.change()["state"], "accepted")

    def test_untracking_the_record_later_does_not_waive_it(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "app.txt", "new.txt")
        self.commit("product only")
        self.git("switch", "feature")
        before = self.change()["delivery"]["reasons"]
        self.git("rm", "--cached", f"sdd/{NAME}/.sdd/metadata.json")
        self.assertEqual(self.change()["state"], "accepted")
        self.assertEqual(self.change()["delivery"]["reasons"], before)

    def test_integrated_change_cannot_be_reopened_after_a_prose_edit(self) -> None:
        accepted = self.accepted()
        self.merge("squash")
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text() + "\n")
        code, _ = invoke(self.root, ["withdraw-acceptance", NAME, "--expected-acceptance",
                                     accepted, "--reason", "review"])
        self.assertEqual(code, 1)

    def test_withdrawal_refuses_edited_task_evidence(self) -> None:
        accepted = self.accepted()
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("[x]", "[ ]"))
        self.fails("OUT_OF_BAND_DRIFT", "withdraw-acceptance", NAME,
                   "--expected-acceptance", accepted, "--reason", "review")

    def test_integration_without_approval_evidence_is_not_history(self) -> None:
        self.accepted()
        self.merge("squash")
        (self.path / ".sdd/approval-manifest.json").unlink()
        self.fails("ERROR_APPROVAL_MANIFEST_REQUIRED", "status", NAME)
        self.assertEqual(invoke(self.root, ["list", "--state", "history"])[1]["data"]
                         .get("candidates", []), [])
        self.assertEqual(invoke(self.root, ["doctor"])[0], 1)

    def test_force_added_record_in_ignored_directory_can_be_accepted(self) -> None:
        self.repository(ignored=True)
        self.finished()
        self.git("add", "-f", "sdd")
        self.commit("tracked proposal only")
        self.accept()

    def test_abandonment_is_refused_once_accepted_or_integrated(self) -> None:
        self.accepted()
        self.assertEqual(self.fails("ERROR_ACCEPTANCE_ACTIVE", "abandon-preflight", NAME)
                         ["errors"][0]["action"], "withdraw_acceptance")
        self.merge("squash")
        self.fails("ERROR_INVALID_SOURCE_STATE", "abandon-preflight", NAME)

    def test_confirmation_is_bound_to_the_change_identity(self) -> None:
        self.author()
        first = self.cli("abandon-preflight", NAME)
        shutil.rmtree(self.path)
        self.author()
        hashes = ["--confirmed-proposal-sha256", first["snapshot"]["proposal_sha256"],
                  "--confirmed-tasks-sha256", first["snapshot"]["tasks_sha256"]]
        old = [*hashes, "--confirmed-change-id", first["change"]["change_id"]]
        for arguments in (hashes, old):
            self.fails("ABANDON_CONFIRMATION_STALE", "abandon-preflight", NAME, *arguments)
        current = self.cli("abandon-preflight", NAME)["change"]["change_id"]
        self.assertEqual(self.cli("abandon-preflight", NAME, *hashes, "--confirmed-change-id",
                                  current)["confirmation"], "matched")


    def test_reapplied_record_with_an_unaccepted_file_is_not_completion(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "sdd")
        self.commit("record only")
        self.git("revert", "--no-edit", "HEAD")
        self.git("checkout", "feature", "--", "app.txt", "new.txt")
        self.commit("product")
        self.git("checkout", "feature", "--", "sdd")
        (self.root / "late.txt").write_text("unreviewed")
        self.commit("record again")
        self.assertEqual(self.change()["state"], "accepted")

    def test_proposal_text_arriving_last_completes_the_integration(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "app.txt", "new.txt", f"sdd/{NAME}/.sdd")
        self.commit("product and evidence")
        self.git("checkout", "feature", "--", "sdd")
        self.commit("proposal text")
        self.assertEqual(self.change()["state"], "completed")

    def test_ignored_submodule_changes_are_still_evidence(self) -> None:
        self.repository()
        library = self.root.parent / "library"
        library.mkdir()
        self.git("init", "-b", "main", cwd=library)
        self.git("commit", "--allow-empty", "-m", "one", cwd=library)
        old = self.git("rev-parse", "HEAD", cwd=library)
        self.git("commit", "--allow-empty", "-m", "two", cwd=library)
        new = self.git("rev-parse", "HEAD", cwd=library)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", str(library), "vendor")
        self.git("config", "-f", ".gitmodules", "submodule.vendor.ignore", "all")
        self.git("checkout", old, cwd=self.root / "vendor")
        self.git("add", ".gitmodules")
        self.git("update-index", "--cacheinfo", f"160000,{old},vendor")
        self.git("commit", "-m", "vendor")
        self.git("branch", "-f", "main", "feature")
        self.finished()
        (self.root / "app.txt").write_text("feature\n")
        self.commit("feature")
        self.accept()
        self.commit("record")
        self.git("update-index", "--cacheinfo", f"160000,{new},vendor")
        self.git("commit", "-m", "late submodule update")
        self.git("checkout", new, cwd=self.root / "vendor")
        self.merge("squash")
        change = self.change()
        self.assertEqual(change["state"], "accepted")
        self.assertIn("unaccepted_changes_in_integration", change["delivery"]["reasons"])

    def test_edited_copy_of_an_integrated_record_is_named_not_reopened(self) -> None:
        self.accepted()
        self.merge("squash")
        with (self.path / "proposal.md").open("a") as handle:
            handle.write("\n")
        for arguments in (["status", NAME], ["handoff", NAME]):
            code, result = invoke(self.root, arguments)
            self.assertEqual((code, codes(result)), (1, ["AMBIGUOUS_STATE"]))
        self.assertEqual(result["data"]["next_step"], "stop")


    def test_record_that_arrived_with_an_unaccepted_file_waits_for_a_new_one(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "sdd")
        (self.root / "late.txt").write_text("unreviewed")
        self.commit("record")
        self.git("checkout", "feature", "--", "app.txt", "new.txt")
        self.commit("product")
        change = self.change()
        self.assertEqual((change["state"], change["delivery"]["reasons"]),
                         ("accepted", ["unaccepted_changes_in_integration"]))

    def test_completing_the_record_later_does_not_excuse_what_came_with_it(self) -> None:
        self.accepted()
        folder = f"sdd/{NAME}"
        files = ["app.txt", "new.txt", f"{folder}/.sdd/metadata.json",
                 f"{folder}/.sdd/approval-manifest.json", f"{folder}/proposal.md",
                 f"{folder}/tasks.md"]
        self.git("switch", "main")
        for name in ("proposal.md", "tasks.md"):
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text("an older version\n")
        self.commit("older proposal")
        start = self.git("rev-parse", "HEAD")
        # An unaccepted file taints whichever part it arrives with, in any order.
        for order in (files, files[::-1]):
            for tainted in order:
                with self.subTest(first=order[0], tainted=tainted):
                    self.git("reset", "--hard", start)
                    for name in order:
                        self.git("checkout", "feature", "--", name)
                        if name == tainted:
                            (self.root / "extra.txt").write_text("unreviewed")
                        self.commit(name)
                    self.assertEqual(self.change()["delivery"]["reasons"],
                                     ["unaccepted_changes_in_integration"])
        self.git("rm", "-q", "extra.txt")
        self.commit("only accepted files remain")
        self.assertEqual(self.change()["state"], "completed")

    def test_unaccepted_change_may_be_continued_and_then_undone(self) -> None:
        self.accepted()
        self.git("switch", "main")
        for name, other in (("app.txt", "v2"), ("new.txt", "v3")):
            self.git("checkout", "feature", "--", name)
            (self.root / "other.txt").write_text(other)
            self.commit(name)
        self.git("checkout", "feature", "--", "sdd", "other.txt")
        self.commit("record, and other.txt as it was")
        self.assertEqual(self.change()["state"], "completed")

    def test_product_file_named_like_a_proposal_file_is_still_product(self) -> None:
        self.repository()
        self.finished()
        (self.root / "tasks.md").write_text("product\n")
        self.commit("feature")
        self.accept()
        self.commit("record")
        self.git("switch", "main")
        self.git("checkout", "feature", "--", "sdd")
        (self.root / "tasks.md").write_text("something else\n")
        self.commit("only the record")
        change = self.change()
        self.assertEqual((change["state"], change["delivery"]["reasons"]),
                         ("accepted", ["accepted_product_not_found"]))

    def test_metadata_left_out_of_the_worktree_does_not_downgrade_a_proposal(self) -> None:
        self.repository()
        self.author()
        self.commit("draft")
        self.git("sparse-checkout", "set", "--no-cone", "/*", "!/sdd/*/.sdd/")
        for command in (("approve",), ("abandon", "--summary", "不做了")):
            code, result = invoke(self.root, [
                command[0], NAME, "--expected-snapshot", self.digest(), *command[1:],
            ])
            self.assertEqual((code, result["errors"][0]["code"]),
                             (1, "ERROR_MACHINE_METADATA_INVALID"))
        self.assertFalse((self.path / ".sdd").exists())
        self.git("sparse-checkout", "disable")
        self.git("rm", "-q", f"sdd/{NAME}/.sdd/metadata.json")
        code, result = invoke(
            self.root, ["approve", NAME, "--expected-snapshot", self.digest()]
        )
        self.assertEqual((code, result["errors"][0]["code"]),
                         (1, "ERROR_MACHINE_METADATA_INVALID"))
        self.git("checkout", "HEAD", "--", "sdd")
        self.approve()
        self.assertEqual(self.change()["workflow"], "in-place-v2")

    def test_only_a_commit_that_brings_accepted_content_can_taint_it(self) -> None:
        def write(message: str, **files: str) -> None:
            for name, text in files.items():
                (self.root / f"{name}.txt").write_text(text)
            self.commit(message)

        for overwritten in (False, True):
            with self.subTest(overwritten=overwritten):
                self.setUp()
                self.accepted()
                self.git("switch", "main")
                if overwritten:
                    self.git("checkout", "feature", "--", "app.txt")
                write("mixed", other="v2", **({} if overwritten else {"app": "temporary\n"}))
                if overwritten:
                    write("independent", other="v3")
                    self.git("switch", "feature")
                    self.git("merge", "--no-edit", "main")
                    write("regenerated", other="base\n")
                    self.merge("merge")
                else:
                    write("restore", app="base\n")
                    self.merge("merge")
                change = self.change()
                self.assertEqual((change["state"], change["delivery"]["reasons"]), (
                    ("accepted", ["unaccepted_changes_in_integration"]) if overwritten
                    else ("completed", [])
                ))

    def test_full_revert_keeps_the_completed_history(self) -> None:
        self.repository()
        self.author()
        self.approve()
        self.commit("approved")
        self.git("branch", "-f", "main", "feature")
        self.complete()
        (self.root / "app.txt").write_text("feature\n")
        self.commit("feature")
        self.accept()
        self.commit("record")
        self.merge("merge")
        self.git("revert", "-m", "1", "--no-edit", "HEAD")
        self.git("switch", "feature")
        change = self.change()
        self.assertEqual((change["state"], change["delivery"]["current_product"]),
                         ("completed", "changed"))

    def test_edit_committed_after_integration_never_reopens_the_acceptance(self) -> None:
        accepted = self.accepted()
        self.merge("squash")
        with (self.path / "proposal.md").open("a") as handle:
            handle.write("\n")
        self.commit("formatting")
        code, result = invoke(self.root, ["handoff", NAME])
        self.assertEqual((code, codes(result), result["data"]["next_step"]),
                         (1, ["AMBIGUOUS_STATE"], "stop"))
        code, result = invoke(self.root, [
            "withdraw-acceptance", NAME, "--expected-acceptance", accepted, "--reason", "x"])
        self.assertEqual((code, codes(result)), (1, ["ERROR_INVALID_SOURCE_STATE"]))

    def test_target_needs_its_own_approval_evidence(self) -> None:
        self.accepted()
        manifest = f"sdd/{NAME}/.sdd/approval-manifest.json"
        self.git("switch", "main")
        self.git("merge", "--squash", "feature")
        self.git("rm", "-f", "-q", manifest)
        self.commit("without the approval evidence")
        self.git("switch", "feature")
        change = self.change()
        self.assertEqual((change["state"], change["delivery"]["reasons"]),
                         ("accepted", ["approval_evidence_missing_on_target"]))
        self.git("switch", "main")
        self.git("checkout", "feature", "--", manifest)
        self.commit("add the evidence")
        self.assertEqual(self.change()["state"], "completed")
        # What later leaves the target does not undo a proven integration.
        for name in (manifest, f"sdd/{NAME}/proposal.md"):
            self.git("rm", "-q", name)
            self.commit("cleanup")
            self.git("switch", "feature")
            self.assertEqual(self.change()["state"], "completed")
            self.git("switch", "main")


class DiscoveryRegressions(HandoffCase):
    def write(self, path, name: str) -> None:
        path.mkdir(parents=True)
        (path / "proposal.md").write_text(PROPOSAL.format(name=name))
        (path / "tasks.md").write_text(TASKS.format(name=name))

    def test_proposal_hidden_inside_another_is_never_moved(self) -> None:
        outer = self.root / "sdd/changes"
        self.write(outer, "changes")
        self.write(outer / "hidden", "hidden")
        for arguments in (["status", "changes"], ["create", "hidden"]):
            self.assertEqual(invoke(self.root, arguments)[0], 1, arguments)
        self.assertTrue((outer / "hidden/proposal.md").is_file())

    def test_leftover_machine_directory_never_hides_nested_proposals(self) -> None:
        self.write(self.root / "sdd/changes/hidden", "hidden")
        (self.root / "sdd/changes/.sdd").mkdir()
        code, result = invoke(self.root, ["list", "--state", "active"])
        self.assertEqual((code, codes(result)), (1, ["AMBIGUOUS_STATE"]))

    def test_scripts_refuse_the_identity_of_another_release(self) -> None:
        pack = self.root.parent / "skill"
        shutil.copytree(ROOT / "skills/sdd-workflow", pack)
        identity = pack / "runtime-identity.json"
        value = json.loads(identity.read_text())
        value["required_capabilities"].remove("handoff-v1")
        identity.write_text(json.dumps(value))
        self.author()
        self.approve()

        def run(*arguments: str) -> list[str]:
            process = subprocess.run(
                [sys.executable, "-B", str(pack / "scripts/sdd.py"), "--root", str(self.root),
                 "--json", *arguments], capture_output=True, text=True, check=False,
            )
            return codes(json.loads(process.stdout))

        abandon = self.abandoning()
        self.assertEqual(run(*abandon), ["RUNTIME_SKILL_VERSION_SKEW"])
        self.assertEqual(run(*abandon, "--dry-run"), [])

    def test_unicode_space_after_the_status_survives_closure(self) -> None:
        for workflow in ("sdd", "sdd/changes"):
            with self.subTest(workflow=workflow):
                path = self.root / workflow / f"space-{len(workflow)}"
                self.write(path, path.name)
                proposal = path / "proposal.md"
                proposal.write_text(proposal.read_text().replace("\ndraft\n", "\ndraft\u3000\n"))
                self.cli(*self.abandoning(path.name))
                names = [item["short_name"] for item in
                         self.cli("list", "--state", "history")["candidates"]]
                self.assertIn(path.name, names)

    def test_damaged_metadata_does_not_hide_other_proposals(self) -> None:
        self.author("known")
        self.author()
        self.approve()
        path = self.path / ".sdd/metadata.json"
        value = json.loads(path.read_text())
        value["approval"]["manifest_sha256"] = None
        path.write_text(json.dumps(value))
        names = [item["short_name"] for item in
                 invoke(self.root, ["list", "--state", "active"])[1]["data"]["candidates"]]
        self.assertIn("known", names)
        self.assertEqual(invoke(self.root, ["doctor"])[0], 1)

    def test_lists_are_ordered_by_name_across_layouts(self) -> None:
        self.author("z-last")
        self.write(self.root / "sdd/changes/a-first", "a-first")
        rows = self.cli("list", "--state", "active")["candidates"]
        self.assertEqual([item["short_name"] for item in rows], ["a-first", "z-last"])

    def test_every_write_checks_the_installed_package(self) -> None:
        pack = self.root.parent / "skill"
        shutil.copytree(ROOT / "skills/sdd-workflow", pack)
        with (pack / "SKILL.md").open("a") as handle:
            handle.write("\n")
        self.write(self.root / "sdd/old", "old")
        for arguments in (["approve", "old", "--expected-snapshot", self.digest("old")],
                          ["create", "new"]):
            process = subprocess.run(
                [sys.executable, "-B", str(pack / "scripts/sdd.py"), "--root", str(self.root),
                 "--json", *arguments], capture_output=True, text=True, check=False,
            )
            self.assertEqual(codes(json.loads(process.stdout)), ["RUNTIME_SKILL_VERSION_SKEW"])


class HandoffRegressions(InterruptionTests):
    # The inherited interruption matrix already runs in test_handoff.
    test_every_interruption_point_is_resumable_without_a_summary = None
    test_lost_response_identifies_the_completed_task = None
    test_edit_after_interruption_is_not_presented_as_resumable = None

    def resume(self, data: dict) -> dict:
        resume = data["last_operation"]["resume"]
        return self.cli(resume["command"], NAME, *resume["arguments"])

    def test_edited_or_unproven_closure_is_never_resumable(self) -> None:
        def newline() -> None:
            with (self.path / "tasks.md").open("a") as handle:
                handle.write("\n")

        def identity() -> None:
            path = self.path / ".sdd/metadata.json"
            value = json.loads(path.read_text())
            value["last_operation"]["operation_id"] = "0" * 64
            path.write_text(json.dumps(value))

        def approval() -> None:
            (self.path / ".sdd/approval-manifest.json").unlink()

        for point, damage in ((2, newline), (1, identity), (2, approval)):
            with self.subTest(damage=damage.__name__):
                self.kill(point, self.prepare("archive", "legacy"))
                damage()
                code, result = self.handoff()
                self.assertEqual(code, 1)
                data = result["data"]
                self.assertEqual(data["next_step"], "stop")
                self.assertEqual(data["last_operation"]["state"], "unverified")
                self.assertIsNone(data["last_operation"]["resume"])

    def test_committed_legacy_closure_is_found_after_the_move(self) -> None:
        for point, step in ((3, "rebuild_index"), (4, "none")):
            with self.subTest(point=point):
                self.kill(point, self.prepare("archive", "legacy"))
                data = self.ready()
                self.assertEqual((data["state"], data["next_step"]), ("completed", step))
                if step == "rebuild_index":
                    self.cli("rebuild-index")
                    self.assertEqual(self.ready()["next_step"], "none")

    def test_interrupted_approval_from_a_release_can_be_finished(self) -> None:
        for tag in ("v1.3.0", "v1.4.0"):
            with self.subTest(tag=tag):
                arguments = self.prepare("approve", "legacy")
                entry = extract_release(tag, self.root.parent)
                killed = subprocess.run(
                    [sys.executable, "-B", "-c", KILLED, str(entry.parent), "2",
                     "--root", str(self.root), "--json", *arguments],
                    capture_output=True, check=False,
                )
                self.assertEqual(killed.returncode, 137, killed.stderr)
                self.resume(self.ready())
                self.assertEqual(self.ready()["state"], "approved")

    def test_unusual_summaries_survive_an_interruption(self) -> None:
        for text in ("done\n", "--demo"):
            with self.subTest(text=text):
                arguments = self.prepare("archive", "in-place-v2")
                index = next(i for i, item in enumerate(arguments) if "--summary" in item)
                source = self.root / "summary.txt"
                source.write_text(text)
                arguments[index:index + 1] = (
                    ["--summary-file", str(source)] if "\n" in text else [f"--summary={text}"]
                )
                self.kill(1, arguments)
                self.assertEqual(self.resume(self.ready())["result"], "APPLIED")
                self.assertEqual(self.cli(*arguments)["result"], "ALREADY_APPLIED")

    def test_staged_summary_needs_an_interrupted_closure(self) -> None:
        self.prepare("archive", "in-place-v2")
        self.fails("ERROR_STAGED_SUMMARY_UNAVAILABLE", "archive", NAME, "--local-closure",
                   "--expected-snapshot", self.digest(), "--staged-summary")

    def test_dry_run_never_finishes_an_interrupted_closure(self) -> None:
        for command in ("archive", "abandon"):
            for workflow in ("legacy", "in-place-v2"):
                with self.subTest(command=command, workflow=workflow):
                    arguments = self.prepare(command, workflow)
                    self.kill(1, arguments)
                    before = content(self.root)
                    self.assertEqual(invoke(self.root, [*arguments, "--dry-run"])[0], 1)
                    self.assertEqual(content(self.root), before)

    def test_preview_never_finishes_a_closure_that_starts_meanwhile(self) -> None:
        for command in ("archive", "abandon"):
            with self.subTest(command=command):
                arguments = self.prepare(command, "in-place-v2")
                original = terminal_transitions.fixed_record
                started = []

                def record(paths, **options):
                    result = original(paths, **options)
                    if not started:
                        started.append(True)
                        self.kill(1, arguments)
                    return result

                with patch.object(terminal_transitions, "fixed_record", record):
                    code, result = invoke(self.root, [*arguments, "--dry-run"])
                self.assertTrue(started)
                self.assertFalse((result.get("data") or {}).get("applied"), result)
                self.assertIn("\napproved\n", (self.path / "proposal.md").read_text())

    def test_moved_closure_with_other_content_is_not_an_idempotent_retry(self) -> None:
        arguments = self.prepare("archive", "legacy")
        self.cli(*arguments)
        self.assertEqual(self.cli(*arguments)["result"], "ALREADY_APPLIED")
        tasks = next((self.root / "sdd/archive").glob("*/tasks.md"))
        tasks.write_text(tasks.read_text().replace("- [x]", "- [ ] 後來加入\n- [x]"))
        self.fails("AMBIGUOUS_STATE", *arguments)

    def test_staged_summary_retry_is_idempotent_after_the_move(self) -> None:
        for workflow in ("legacy", "in-place-v2"):
            with self.subTest(workflow=workflow):
                arguments = self.prepare("archive", workflow)
                self.kill(1, arguments)
                retry = [item if "--summary" not in item else "--staged-summary"
                         for item in arguments]
                self.assertEqual(self.cli(*retry)["result"], "APPLIED")
                self.assertEqual(self.cli(*retry)["result"], "ALREADY_APPLIED")

    def test_abandon_writes_only_to_the_confirmed_change(self) -> None:
        self.author()
        confirmed = self.abandoning()
        shutil.rmtree(self.path)
        self.author()
        before = content(self.root)
        for arguments in (confirmed, confirmed[:-2]):
            self.fails("ABANDON_CONFIRMATION_STALE", *arguments)
            self.assertEqual(content(self.root), before)
        self.cli(*self.abandoning())
        self.fails("ABANDON_CONFIRMATION_STALE", *self.prepare("abandon", "legacy"),
                   "--confirmed-change-id", confirmed[-1])

    def test_matched_confirmation_is_not_asked_again_in_text_output(self) -> None:
        self.author()
        status = self.status()
        process = subprocess.run(
            [sys.executable, "-B", str(ROOT / "skills/sdd-workflow/scripts/sdd.py"),
             "--root", str(self.root), "abandon-preflight", NAME,
             "--confirmed-proposal-sha256", status["snapshot"]["proposal_sha256"],
             "--confirmed-tasks-sha256", status["snapshot"]["tasks_sha256"],
             "--confirmed-change-id", status["change"]["change_id"]],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("abandon with this snapshot", process.stdout)
        self.assertNotIn("確認放棄", process.stdout)

    def test_legacy_closure_resumes_without_an_archive_directory(self) -> None:
        for command in ("archive", "abandon"):
            with self.subTest(command=command):
                self.kill(1, self.prepare(command, "legacy"))
                (self.root / "sdd/archive").rmdir()
                self.assertEqual(self.resume(self.ready())["result"], "APPLIED")

    def test_older_prose_about_parallel_work_can_finish_its_approval(self) -> None:
        arguments = self.prepare("approve", "legacy")
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace(
            "新增一個輸出。", "新增一個輸出。\n\n### 平行執行\n- T1 與 T2 可同時執行。"
        ))
        arguments[-1] = self.digest()
        entry = extract_release("v1.4.0", self.root.parent)
        killed = subprocess.run(
            [sys.executable, "-B", "-c", KILLED, str(entry.parent), "2",
             "--root", str(self.root), "--json", *arguments], capture_output=True, check=False,
        )
        self.assertEqual(killed.returncode, 137, killed.stderr)
        self.resume(self.ready())
        self.assertFalse(self.ready()["parallel_plan"])

    def test_approval_interrupted_after_its_first_file_can_restart(self) -> None:
        for tag in ("v1.3.0", "v1.4.0"):
            for prose, edit in ((True, False), (False, True)):
                with self.subTest(tag=tag, prose=prose):
                    self.setUp()
                    self.legacy()
                    proposal, tasks = self.path / "proposal.md", self.path / "tasks.md"
                    tasks.write_text(tasks.read_text().replace("- [ ]", "- [x] 已完成\n- [ ]"))
                    if prose:
                        proposal.write_text(proposal.read_text().replace(
                            "新增一個輸出。", "新增一個輸出。\n\n### 平行執行\n- T1 與 T2 可同時執行。"))
                    entry = extract_release(tag, self.root.parent)
                    killed = subprocess.run(
                        [sys.executable, "-B", "-c", KILLED, str(entry.parent), "1", "--root",
                         str(self.root), "--json", "approve", NAME, "--expected-snapshot",
                         self.digest()], capture_output=True, check=False,
                    )
                    self.assertEqual(killed.returncode, 137, killed.stderr)
                    if edit:
                        tasks.write_text(tasks.read_text().replace("已完成", "改寫已完成"))
                        self.fails("ERROR_METADATA_STATE_MISMATCH", "approve", NAME,
                                   "--expected-snapshot", self.digest())
                        tasks.write_text(tasks.read_text().replace("改寫已完成", "已完成"))
                        proposal.write_text(proposal.read_text().replace("一個輸出", "兩個輸出"))
                    self.assertEqual(self.ready()["next_step"], "request_approval")
                    self.approve()
                    self.assertEqual(self.ready()["next_step"], "continue_task")

    def test_draft_edited_after_an_interrupted_approval_can_be_approved(self) -> None:
        for workflow in ("legacy", "in-place-v2"):
            for point in (1, 2):
                with self.subTest(workflow=workflow, point=point):
                    self.kill(point, self.prepare("approve", workflow))
                    proposal = self.path / "proposal.md"
                    proposal.write_text(proposal.read_text().replace("新增一個輸出", "新增兩個輸出"))
                    self.assertEqual(self.ready()["next_step"], "request_approval")
                    self.approve()
                    self.assertEqual(self.ready()["next_step"], "continue_task")

    def test_revised_draft_can_be_abandoned(self) -> None:
        self.author()
        self.approve()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- [ ]", "- [ ] 另一項\n- [ ]"))
        self.cli(*self.abandoning())
        self.assertEqual(self.status()["change"]["state"], "abandoned")

    def test_unknown_schema_keeps_its_own_diagnosis(self) -> None:
        self.author()
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("schema_version: 2", "schema_version: 999"))
        for prepare in (lambda: None, self.unreadable_sibling):
            prepare()
            code, result = self.handoff()
            self.assertEqual((code, codes(result), result["data"]["next_step"]),
                             (1, ["ERROR_UNSUPPORTED_SCHEMA_VERSION"], "stop"))

    def unreadable_sibling(self) -> None:
        self.repository()
        self.git("worktree", "add", "-b", "other", str(self.root.parent / "linked"), "main")
        tasks = self.path / "tasks.md"
        tasks.write_bytes(tasks.read_text().encode("utf-16"))

    def test_unsupported_and_unproven_records_are_never_continued(self) -> None:
        name = "legacy-statusless"
        shutil.copytree(ROOT / "tests/fixtures/baseline" / name, self.root / "sdd" / name)
        code, result = invoke(self.root, ["handoff", name])
        self.assertEqual((code, codes(result), result["data"]["next_step"]),
                         (1, ["ERROR_LEGACY_MUTATION_UNSUPPORTED"], "stop"))

    def shared(self) -> None:
        self.repository()
        self.two_tasks()
        self.commit("approved")

    def clone(self):
        target = self.root.parent / "clone"
        self.git("clone", "--no-local", str(self.root), str(target))
        return target

    def test_missing_approval_evidence_is_reported_however_it_vanished(self) -> None:
        self.shared()
        clone = self.clone()
        self.git("rm", "-r", f"sdd/{NAME}/.sdd", cwd=clone)
        data = self.blocked("HANDOFF_EVIDENCE_MISSING", root=clone)
        self.assertEqual(len(data["missing_evidence"]), 2)
        self.git("commit", "-m", "removed", cwd=clone)
        self.blocked("ERROR_APPROVAL_MANIFEST_REQUIRED", root=clone)

    def test_progress_elsewhere_stops_before_work_is_repeated(self) -> None:
        self.shared()
        linked, clone = self.root.parent / "linked", self.clone()
        self.git("worktree", "add", "-b", "other", str(linked), "feature")
        self.complete()
        self.assertEqual(self.ready()["next_task"]["ordinal"], 2)
        self.blocked("HANDOFF_PROGRESS_ELSEWHERE", root=linked)
        self.commit("first task")
        self.git("fetch", cwd=clone)
        data = self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)
        self.assertIn("upstream_commits_not_merged", data["portability"]["reasons"])

    def linked(self) -> Path:
        self.shared()
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "feature")
        return linked

    def revise(self, first: str, second: str, root: Path | None = None) -> None:
        def digest() -> str:
            return self.status(root=root)["snapshot"]["snapshot_digest"]

        self.cli("begin-revision", NAME, "--expected-snapshot", digest(), root=root)
        tasks = (root or self.root) / "sdd" / NAME / "tasks.md"
        tasks.write_text(tasks.read_text().replace(first, second))
        self.cli("approve", NAME, "--expected-snapshot", digest(), root=root)

    def test_two_approved_scopes_of_one_change_need_a_choice(self) -> None:
        linked = self.linked()
        self.revise("第一項", "新版第一項")
        self.revise("第一項", "另一版第一項", root=linked)
        for root, other in ((self.root, linked), (linked, self.root)):
            with self.subTest(root=root.name):
                result = self.blocked("HANDOFF_APPROVAL_DIVERGED", root=root)
                found = result["other_worktrees"][0]
                self.assertEqual(found["path"], str(other))
                self.assertTrue(found["approval"]["differences"])
                code, chosen = invoke(root, ["handoff", NAME, "--use-this-worktree"])
                self.assertEqual((code, chosen["data"]["next_step"]), (0, "continue_task"))
                self.assertIn("HANDOFF_APPROVAL_DIVERGED",
                              [item["code"] for item in chosen["warnings"]])

    def test_an_older_approval_elsewhere_blocks_only_that_worktree(self) -> None:
        linked = self.linked()
        self.revise("第一項", "新版第一項")
        # The replaced approval is in this branch's history, committed or not.
        for step in (lambda: None, lambda: self.commit("revised")):
            step()
            self.assertEqual(self.ready()["next_step"], "continue_task")
            self.blocked("HANDOFF_APPROVAL_DIVERGED", root=linked)

    def test_revision_opened_elsewhere_from_an_older_approval_needs_a_choice(self) -> None:
        linked = self.linked()
        self.revise("第一項", "新版第一項")
        self.commit("revised")
        digest = self.status(root=linked)["snapshot"]["snapshot_digest"]
        self.cli("begin-revision", NAME, "--expected-snapshot", digest, root=linked)
        self.blocked("HANDOFF_APPROVAL_DIVERGED")

    def test_two_revisions_opened_from_the_same_approval_need_a_choice(self) -> None:
        linked = self.linked()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        self.commit("revision opened")
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("第一項", "新版第一項"))
        self.approve()
        self.commit("revised")
        digest = self.status(root=linked)["snapshot"]["snapshot_digest"]
        self.cli("begin-revision", NAME, "--expected-snapshot", digest, root=linked)
        self.ready()
        other = linked / "sdd" / NAME / "tasks.md"
        other.write_text(other.read_text().replace("第一項", "另一個第一項"))
        self.blocked("HANDOFF_APPROVAL_DIVERGED")
        # An interrupted closure here must not hide the other scope either.
        self.kill(1, self.abandoning())
        self.assertEqual(self.blocked("HANDOFF_APPROVAL_DIVERGED")["next_step"], "stop")
        for name in ("tasks.md", "proposal.md", ".sdd/approval-manifest.json"):
            file = other.parent / name
            kept = file.read_bytes()
            file.unlink()
            self.blocked("HANDOFF_APPROVAL_DIVERGED")
            file.write_bytes(kept)
        self.assertEqual(self.ready("--use-this-worktree")["next_step"], "resume_operation")

    def test_upstream_version_mixing_known_files_is_still_a_decision(self) -> None:
        self.shared()
        clone = self.clone()
        for root in (self.root, clone):
            digest = self.status(root=root)["snapshot"]["snapshot_digest"]
            self.cli("begin-revision", NAME, "--expected-snapshot", digest, root=root)
        def edit(root, name: str, old: str, new: str) -> None:
            path = root / "sdd" / NAME / name
            path.write_text(path.read_text().replace(old, new))
        self.commit("revision opened")
        edit(self.root, "tasks.md", "第一項", "新版第一項")
        self.commit("tasks")
        edit(self.root, "proposal.md", "新增一個輸出", "新增兩個輸出")
        self.commit("scope")
        edit(clone, "tasks.md", "第一項", "新版第一項")
        self.git("add", "-A", cwd=clone)
        self.git("commit", "-m", "tasks only", cwd=clone)
        edit(clone, "tasks.md", "新版第一項", "第一項")
        edit(clone, "proposal.md", "新增一個輸出", "新增兩個輸出")
        self.git("add", "-A", cwd=clone)
        self.git("commit", "-m", "scope only", cwd=clone)
        self.git("remote", "add", "origin", str(clone))
        self.git("fetch", "-q", "origin")
        self.git("branch", "--set-upstream-to", "origin/feature")
        self.blocked("HANDOFF_UPSTREAM_PROGRESS")

    def test_archived_upstream_is_still_progress_after_a_local_rebase(self) -> None:
        self.repository()
        self.legacy()
        self.approve()
        self.commit("legacy approval")
        clone = self.clone()
        self.git("switch", "main")
        (self.root / "other.txt").write_text("unrelated\n")
        self.commit("main moved")
        self.git("switch", "feature")
        self.complete()
        self.cli("archive", NAME, "--expected-snapshot", self.digest(), "--summary", "完成")
        self.commit("archived")
        self.git("fetch", "-q", cwd=clone)
        self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)
        self.git("rebase", "-q", "origin/main", cwd=clone)
        self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)

    def test_archive_amended_into_the_approval_commit_is_still_progress(self) -> None:
        self.repository()
        self.legacy()
        self.approve()
        self.commit("legacy approval")
        clone = self.clone()
        self.complete()
        self.cli("archive", NAME, "--expected-snapshot", self.digest(), "--summary", "完成")
        self.git("add", "-A")
        self.git("commit", "--amend", "-m", "implement and archive")
        self.git("fetch", "-q", cwd=clone)
        self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)
        self.git("reset", "--soft", "HEAD^", cwd=clone)
        self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)

    def test_sparse_worktree_still_counts_its_approval_and_progress(self) -> None:
        linked = self.linked()
        self.revise("第二項", "新版第二項")
        self.complete()
        self.commit("new approval and first task")
        for patterns in (("/*", "!/sdd/*/.sdd/"), ("**/tasks.md",)):
            self.git("sparse-checkout", "set", "--no-cone", *patterns)
            self.assertFalse((self.path / ".sdd/metadata.json").exists())
            self.blocked("HANDOFF_APPROVAL_DIVERGED", root=linked)
            self.blocked("HANDOFF_PROGRESS_ELSEWHERE", root=linked)
        self.git("sparse-checkout", "disable")
        self.git("rm", "-r", "-q", "--cached", "sdd")
        for name in ("proposal.md", ".sdd/metadata.json", ".sdd/approval-manifest.json"):
            (self.path / name).unlink()
        self.blocked("HANDOFF_APPROVAL_DIVERGED", root=linked)
        self.blocked("HANDOFF_PROGRESS_ELSEWHERE", root=linked)

    def test_two_open_revisions_of_one_approval_need_a_choice(self) -> None:
        linked = self.linked()
        for root in (self.root, linked):
            self.cli("begin-revision", NAME, "--expected-snapshot",
                     self.status(root=root)["snapshot"]["snapshot_digest"], root=root)
        self.assertEqual(self.ready()["next_step"], "request_approval")
        tasks = linked / "sdd" / NAME / "tasks.md"
        tasks.write_text(tasks.read_text().replace("第一項", "另一個第一項"))
        self.blocked("HANDOFF_APPROVAL_DIVERGED")
        self.blocked("HANDOFF_APPROVAL_DIVERGED", root=linked)

    def test_open_revision_elsewhere_blocks_the_old_scope(self) -> None:
        linked = self.linked()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        self.assertEqual(self.ready()["next_step"], "request_approval")
        self.blocked("HANDOFF_APPROVAL_DIVERGED", root=linked)

    def test_unrelated_change_with_the_same_name_needs_no_choice(self) -> None:
        linked = self.linked()
        shutil.rmtree(self.path)
        self.author()
        self.approve()
        self.assertEqual(self.ready()["next_step"], "continue_task")
        self.assertEqual(self.ready(root=linked)["next_step"], "continue_task")

    def test_summary_without_git_covers_only_the_proposal(self) -> None:
        self.author()
        self.approve()
        token = self.ready()["fingerprint"]
        (self.root / "product.txt").write_text("later\n")
        code, result = self.handoff("--expected-fingerprint", token)
        self.assertEqual((code, result["data"]["summary_state"], result["data"]["next_step"]),
                         (0, "proposal_only", "continue_task"))
        self.assertEqual([item["code"] for item in result["warnings"]],
                         ["HANDOFF_PRODUCT_UNVERIFIED"])

    def test_checked_acceptance_items_are_not_task_progress(self) -> None:
        self.shared()
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "feature")
        tasks = linked / "sdd" / NAME / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- 情境：", "- [x] 情境："))
        self.assertEqual(self.ready()["next_step"], "continue_task")

    def test_upstream_decision_on_a_diverged_branch_stops_takeover(self) -> None:
        def abandon(root) -> None:
            self.cli(*self.abandoning(root=root), root=root)

        def revise(root) -> None:
            digest = self.status(root=root)["snapshot"]["snapshot_digest"]
            self.cli("begin-revision", NAME, "--expected-snapshot", digest, root=root)

        for decide in (abandon, revise):
            with self.subTest(decide=decide.__name__):
                self.setUp()
                self.shared()
                clone = self.clone()
                self.git("commit", "--allow-empty", "-m", "local", cwd=clone)
                decide(self.root)
                self.commit("decision")
                self.git("fetch", cwd=clone)
                self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)
                self.git("switch", "--detach", "origin/feature", cwd=clone)
                self.git("switch", "feature", cwd=clone)
                self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)

    def test_upstream_revision_that_restores_known_text_is_still_a_decision(self) -> None:
        self.repository()
        self.author()
        self.commit("draft")
        self.approve()
        self.commit("approved")
        clone = self.clone()
        self.git("commit", "--allow-empty", "-m", "local", cwd=clone)
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        self.commit("revision")
        self.git("fetch", cwd=clone)
        self.blocked("HANDOFF_UPSTREAM_PROGRESS", root=clone)

    def test_amending_a_pushed_commit_is_not_upstream_work(self) -> None:
        self.repository()
        self.author()
        self.commit("draft")
        clone = self.clone()
        digest = self.status(root=clone)["snapshot"]["snapshot_digest"]
        self.cli("approve", NAME, "--expected-snapshot", digest, root=clone)
        self.git("commit", "-a", "--amend", "-m", "approved", cwd=clone)
        data = self.ready(root=clone)
        self.assertGreater(data["worktree"]["upstream_only_commits"], 0)
        self.assertEqual(data["next_step"], "continue_task")

    def test_rebased_branch_is_not_mistaken_for_upstream_work(self) -> None:
        self.shared()
        clone = self.clone()
        self.git("switch", "main")
        (self.root / "other.txt").write_text("moved\n")
        self.commit("main moved")
        self.git("fetch", cwd=clone)
        status = self.status(root=clone)
        self.cli("complete-task", NAME, "1", "--expected-task-digest",
                 status["tasks"][0]["task_digest"], "--expected-snapshot",
                 status["snapshot"]["snapshot_digest"], root=clone)
        self.git("commit", "-am", "first task", cwd=clone)
        self.git("rebase", "origin/main", cwd=clone)
        data = self.ready(root=clone)
        self.assertGreater(data["worktree"]["upstream_only_commits"], 0)
        self.assertEqual(data["next_task"]["ordinal"], 2)

    def test_unrelated_legacy_work_with_the_same_name_does_not_stop_takeover(self) -> None:
        self.repository()
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "feature")
        self.write_legacy(self.root / "sdd" / NAME, "[ ] 新增輸出並驗證")
        for text, blocked in (("[x] 另一件工作", False), ("[x] 新增輸出並驗證", True)):
            with self.subTest(text=text):
                self.write_legacy(linked / "sdd" / NAME, text)
                code, result = self.handoff()
                self.assertEqual(code, int(blocked), result)
                self.assertEqual("HANDOFF_PROGRESS_ELSEWHERE" in codes(result), blocked)

    def write_legacy(self, path, task: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "proposal.md").write_text(PROPOSAL.format(name=NAME))
        (path / "tasks.md").write_text(
            TASKS.format(name=NAME).replace("[ ] 新增輸出並驗證", task)
        )

    def test_undecodable_names_do_not_hide_a_conflict(self) -> None:
        self.shared()
        for branch in ("one", "two"):
            self.git("switch", "-c", branch, "feature")
            (self.root / "app.txt").write_text(branch)
            self.commit(branch)
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "one")
        try:
            with open(os.fsencode(self.root) + b"/bad\xff", "wb"):
                pass
        except OSError:
            self.skipTest("the filesystem rejects undecodable names")
        self.assertEqual(self.blocked("GIT_CONFLICT_UNRESOLVED")["worktree"]["conflicted"],
                         ["app.txt"])

    def test_permission_change_makes_a_summary_stale(self) -> None:
        self.shared()
        (self.root / "app.txt").write_text("changed")
        token = self.ready()["fingerprint"]
        (self.root / "app.txt").chmod(0o755)
        self.assertEqual(self.ready("--expected-fingerprint", token)["summary_state"], "stale")

    def test_worktree_without_sdd_directory_points_to_the_proposal(self) -> None:
        self.repository()
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "main")
        self.author()
        data = self.blocked("ERROR_PROJECT_ROOT_NOT_FOUND", root=linked)
        self.assertEqual([item["path"] for item in data["other_worktrees"]], [str(self.root)])

    def test_creation_and_open_revision_are_committed_operations(self) -> None:
        self.author()
        self.assertEqual(self.ready()["last_operation"]["state"], "committed")
        self.approve()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- [ ]", "- [ ] 另一項\n- [ ]"))
        data = self.ready()
        self.assertEqual((data["last_operation"]["state"], data["next_step"]),
                         ("committed", "approve_tasks_revision"))


class ParallelRegressions(ParallelCase):
    def edit(self, before: str, after: str) -> None:
        proposal = self.path / "proposal.md"
        text = proposal.read_text()
        self.assertIn(before, text)
        proposal.write_text(text.replace(before, after))

    def test_result_containing_a_merge_is_rejected(self) -> None:
        plan = self.start()
        base, (first, second) = plan["base_commit"], plan["ready"]
        merged = self.worker(second, {"lib/b.txt": "done\n"}, base=base)
        tree = self.root.parent / "first"
        self.git("worktree", "add", "-b", first["branch"], str(tree), base)
        self.git("merge", "--no-ff", "--no-edit", merged, cwd=tree)
        self.git("restore", "--source", base, "--staged", "--worktree", ".", cwd=tree)
        (tree / "a.txt").write_text("done\n")
        self.git("add", "-A", cwd=tree)
        self.git("commit", "-m", "T1", cwd=tree)
        result = self.git("rev-parse", "HEAD", cwd=tree)
        arguments = ["check-worker-result", NAME, "T1", "--dispatch-id", first["dispatch_id"],
                     "--base", base, "--result", result]
        self.assertEqual(invoke(self.root, arguments)[0], 1)

    def test_worker_cannot_run_any_managed_write(self) -> None:
        item = self.start()["ready"][0]
        tree = self.root.parent / "w"
        self.git("worktree", "add", "-b", item["branch"], str(tree), "HEAD")
        status = self.status(root=tree)
        complete = ["complete-task", NAME, "1", "--expected-snapshot",
                    status["snapshot"]["snapshot_digest"], "--expected-task-digest",
                    status["tasks"][0]["task_digest"]]
        for arguments in (["create", "new"], ["rebuild-index"], complete):
            self.assertEqual(invoke(tree, arguments)[0], 1, arguments)
        with patch.dict(os.environ, PATH="/nonexistent"):
            self.assertEqual(invoke(tree, complete)[0], 1)
        self.assertEqual(self.git("status", "--porcelain", cwd=tree), "")

    def test_only_one_result_of_a_task_is_integrated(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        first = self.worker(item, {"a.txt": "one\n"}, base=base)
        again = {**item, "branch": item["branch"] + "-2"}
        second = self.worker(again, {"a.txt": "two\n"}, base=base)
        self.git("merge", "--no-ff", "-m", "T1", second)
        batch = self.batch()
        states = {row["branch"]: row["state"] for row in batch["worker_branches"]}
        self.assertEqual(states, {item["branch"]: "superseded",
                                  again["branch"]: "merged_not_recorded"})
        self.assertEqual(batch["next_step"], "resolve_worker_results")
        self.check(item, first, base, error="PARALLEL_RESULT_SUPERSEDED")
        self.assertEqual(self.check(again, second, base)["next_step"], "verify_and_complete")

    def test_worker_commit_after_its_merge_does_not_free_the_task(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        again = {**item, "branch": item["branch"] + "-2"}
        item = {**item, "branch": item["branch"] + "-retry/2"}
        merged = self.worker(item, {"a.txt": "one\n"}, base=base)
        other = self.worker(again, {"a.txt": "two\n"}, base=base)
        self.git("merge", "--no-ff", "-m", "T1", merged)
        self.worker(item, {"a.txt": "later\n"}, base=merged)
        rows = {row["branch"]: row for row in self.batch()["worker_branches"]}
        self.assertEqual((rows[item["branch"]]["state"], rows[item["branch"]]["commit"]),
                         ("merged_not_recorded", merged))
        self.check(again, other, base, error="PARALLEL_RESULT_SUPERSEDED")

    def test_running_worker_keeps_its_scope_in_the_next_batch(self) -> None:
        plan = self.start(
            "- `T1`：前置 無；範圍 `a.txt`\n- `T2`：前置 `T1`；範圍 `b.txt`\n"
            "- `T3`：前置 無；範圍 `b.txt`\n- `T4`：前置 無；範圍 `c.txt`\n", count=4)
        items = {item["task_id"]: item for item in plan["ready"]}
        self.assertEqual(list(items), ["T1", "T3", "T4"])
        base = plan["base_commit"]
        self.git("branch", items["T3"]["branch"], base)
        self.git("merge", "--no-ff", "-m", "T1",
                 self.worker(items["T1"], {"a.txt": "one\n"}, base=base))
        self.finish(1)
        batch = self.batch()
        self.assertEqual([item["task_id"] for item in batch["ready"]], ["T3", "T4"])
        self.assertEqual(batch["deferred"],
                         [{"task_id": "T2", "reason": "scope_overlap", "waits_for": ["T3"]}])
        # Removing the assignment releases its files.
        self.git("branch", "-D", items["T3"]["branch"])
        self.assertEqual([item["task_id"] for item in self.batch()["ready"]], ["T2", "T4"])

    def test_scope_covers_every_commit_not_only_the_final_difference(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        tree = self.root.parent / "w"
        self.git("worktree", "add", "-b", item["branch"], str(tree), base)
        for name, action in (("outside.txt", "write"), ("a.txt", "write"), ("outside.txt", "rm")):
            (tree / name).unlink() if action == "rm" else (tree / name).write_text("x\n")
            self.git("add", "-A", cwd=tree)
            self.git("commit", "-m", name, cwd=tree)
        self.check(item, self.git("rev-parse", "HEAD", cwd=tree), base,
                   error="PARALLEL_SCOPE_VIOLATION")

    def test_delivered_result_comes_before_sequential_work(self) -> None:
        plan = self.start()
        base = plan["base_commit"]
        self.assertEqual(plan["next_step"], "assign_ready_tasks")
        for item, files in zip(plan["ready"], ({"a.txt": "1\n"}, {"lib/x.py": "2\n"})):
            result = self.worker(item, files, base=base)
            if item["task_id"] == "T1":
                self.git("merge", "--no-ff", "-m", "T1", result)
                self.finish(1)
        batch = self.batch()
        self.assertEqual((batch["execution"], batch["next_step"]),
                         ("sequential", "resolve_worker_results"))

    def test_handoff_in_a_worker_worktree_points_to_the_coordinator(self) -> None:
        item = self.start()["ready"][0]
        tree = self.root.parent / "w"
        self.git("worktree", "add", "-b", item["branch"], str(tree), "HEAD")
        code, result = invoke(tree, ["handoff", NAME])
        self.assertEqual((code, codes(result), result["data"]["next_step"]),
                         (1, ["PARALLEL_WORKER_WORKTREE"], "stop"))

    def test_plan_is_read_from_the_approved_projection(self) -> None:
        self.plan()
        self.edit("### 平行執行", "- ### 平行執行")
        self.approve()
        self.commit("approved")
        before = self.batch()["execution"]
        self.edit("- ### 平行執行", "### 平行執行")
        self.assertEqual(self.batch()["execution"], before)

    def test_second_plan_heading_cannot_be_approved(self) -> None:
        self.plan(ROWS + "\n### 決策紀錄\n說明\n### 平行執行\n- `T1`：前置 無；範圍 `sdd/`\n")
        self.assertEqual(invoke(self.root, ["validate", NAME])[0], 1)
        self.assertEqual(invoke(self.root, ["validate", "--all"])[0], 1)
        self.assertEqual(
            invoke(self.root, ["approve", NAME, "--expected-snapshot", self.digest()])[0], 1
        )

    def test_dispatch_is_bound_to_the_change_identity(self) -> None:
        self.repository(ignored=True)
        base = self.git("rev-parse", "HEAD")
        first_root, dispatched = self.root, []
        for index in range(2):
            if index:
                self.root = first_root.parent / "second"
                self.path = self.root / "sdd" / NAME
                self.git("worktree", "add", "-b", "second", str(self.root), base, cwd=first_root)
            self.author()
            self.write(ROWS, ("T1：", "T2：", "T3："))
            self.approve()
            dispatched.append(self.batch()["ready"][0]["dispatch_id"])
        self.assertNotEqual(*dispatched)

    def test_missing_approval_evidence_blocks_assignment(self) -> None:
        self.start()
        (self.path / ".sdd").rename(self.root.parent / "missing")
        self.assertEqual(invoke(self.root, ["parallel-plan", NAME])[0], 1)

    def test_stale_snapshot_wins_over_open_dependencies(self) -> None:
        self.start()
        status = self.status()
        self.finish(1)
        self.fails("ERROR_SNAPSHOT_MISMATCH", "complete-task", NAME, "3",
                   "--expected-snapshot", status["snapshot"]["snapshot_digest"],
                   "--expected-task-digest", status["tasks"][2]["task_digest"])


if __name__ == "__main__":
    unittest.main()
