"""Counterexamples found by an independent review of the in-place workflow."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest

from tests.in_place_support import NAME, PROPOSAL, TASKS, InPlaceCase
from tests.test_delivery import DeliveryCase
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
        code, result = invoke(self.root, ["status", NAME])
        self.assertEqual((code, codes(result)), (1, ["AMBIGUOUS_STATE"]))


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
        self.assertEqual(codes(invoke(self.root, ["status", NAME])[1]), ["AMBIGUOUS_STATE"])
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


class DiscoveryRegressions(InPlaceCase):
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
        value["required_capabilities"].remove("acceptance-v1")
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

    def test_revised_draft_can_be_abandoned(self) -> None:
        self.author()
        self.approve()
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace("- [ ]", "- [ ] 另一項\n- [ ]"))
        self.cli(*self.abandoning())
        self.assertEqual(self.status()["change"]["state"], "abandoned")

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


if __name__ == "__main__":
    unittest.main()
