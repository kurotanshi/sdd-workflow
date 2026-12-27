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

        abandon = ["abandon", NAME, "--expected-snapshot", self.digest(), "--summary", "x"]
        self.assertEqual(run(*abandon), ["RUNTIME_SKILL_VERSION_SKEW"])
        self.assertEqual(run(*abandon, "--dry-run"), [])

    def test_unicode_space_after_the_status_survives_closure(self) -> None:
        for workflow in ("sdd", "sdd/changes"):
            with self.subTest(workflow=workflow):
                path = self.root / workflow / f"space-{len(workflow)}"
                self.write(path, path.name)
                proposal = path / "proposal.md"
                proposal.write_text(proposal.read_text().replace("\ndraft\n", "\ndraft\u3000\n"))
                self.cli("abandon", path.name, "--expected-snapshot", self.digest(path.name),
                         "--summary", "x")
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

    def test_staged_summary_retry_is_idempotent_after_the_move(self) -> None:
        for workflow in ("legacy", "in-place-v2"):
            with self.subTest(workflow=workflow):
                arguments = self.prepare("archive", workflow)
                self.kill(1, arguments)
                retry = [item if "--summary" not in item else "--staged-summary"
                         for item in arguments]
                self.assertEqual(self.cli(*retry)["result"], "APPLIED")
                self.assertEqual(self.cli(*retry)["result"], "ALREADY_APPLIED")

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
        self.cli("abandon", NAME, "--expected-snapshot", self.digest(), "--summary", "x")
        self.assertEqual(self.status()["change"]["state"], "abandoned")

    def test_unknown_schema_keeps_its_own_diagnosis(self) -> None:
        self.author()
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("schema_version: 2", "schema_version: 999"))
        code, result = self.handoff()
        self.assertEqual((code, codes(result), result["data"]["next_step"]),
                         (1, ["ERROR_UNSUPPORTED_SCHEMA_VERSION"], "stop"))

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

    def test_checked_acceptance_items_are_not_task_progress(self) -> None:
        self.shared()
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "feature")
        tasks = linked / "sdd" / NAME / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- 情境：", "- [x] 情境："))
        self.assertEqual(self.ready()["next_step"], "continue_task")

    def test_upstream_decision_on_a_diverged_branch_stops_takeover(self) -> None:
        def abandon(root) -> None:
            digest = self.status(root=root)["snapshot"]["snapshot_digest"]
            self.cli("abandon", NAME, "--expected-snapshot", digest, "--summary", "x", root=root)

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
                         ("committed", "request_approval"))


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
