"""M1: revocable acceptance, drift detection, and derived completion."""
from __future__ import annotations

import json
import shutil
import unittest
from unittest.mock import patch

from tests.in_place_support import NAME, InPlaceCase, content
from tests.test_terminal_validation import invoke

from sdd_core import delivery


class DeliveryCase(InPlaceCase):
    def ready(self, *, ignored: bool = False) -> None:
        self.repository(ignored=ignored)
        self.finished()
        (self.root / "app.txt").write_text("feature\n")
        (self.root / "new.txt").write_text("new\n")
        self.commit("feature")

    def accepted(self, *, ignored: bool = False) -> str:
        self.ready(ignored=ignored)
        accepted = self.accept()["acceptance_id"]
        if not ignored:
            self.commit("acceptance record")
        return accepted

    def change(self) -> dict:
        return self.status()["change"]

    def merge(self, mode: str) -> None:
        self.git("switch", "main")
        if mode == "merge":
            self.git("merge", "--no-ff", "--no-edit", "feature")
        elif mode == "squash":
            self.git("merge", "--squash", "feature")
            self.git("commit", "-m", "squashed")
        else:
            self.git("switch", "-c", "rebased", "feature")
            self.git("rebase", "main")
            self.git("switch", "main")
            self.git("merge", "--ff-only", "rebased")


class AcceptanceTests(DeliveryCase):
    def test_accept_writes_only_metadata_and_is_retryable(self) -> None:
        self.ready()
        digest = self.digest()
        before = content(self.root)
        first = self.accept()
        after = content(self.root)
        self.assertEqual([key for key in after if after[key] != before.get(key)],
                         [f"sdd/{NAME}/.sdd/metadata.json"])
        self.assertEqual(self.digest(), digest)
        self.assertEqual(self.accept()["result"], "ALREADY_APPLIED")
        self.commit("acceptance record")
        self.assertEqual(self.accept()["result"], "ALREADY_APPLIED")
        self.assertEqual(content(self.root), after)
        status = self.status()
        self.assertEqual((status["status"], status["change"]["state"]), ("approved", "accepted"))
        self.assertEqual(status["change"]["acceptance"]["acceptance_id"], first["acceptance_id"])
        self.assertEqual(status["change"]["delivery"]["reasons"],
                         ["acceptance_record_missing_on_target", "accepted_product_not_found"])

    def test_preconditions_fail_without_writing(self) -> None:
        self.author()
        self.approve()
        base = ["accept", NAME, "--summary", "x", "--target", "main", "--expected-snapshot"]
        self.fails("ERROR_ARCHIVE_TASKS_INCOMPLETE", *base, self.digest())
        self.complete()
        digest = self.digest()
        self.fails("ERROR_GIT_EVIDENCE_REQUIRED", *base, digest)
        self.repository()
        self.fails("ERROR_SNAPSHOT_MISMATCH", *base, "0" * 64)
        self.fails("ERROR_DELIVERY_TARGET_REQUIRED", *base[:4], "--expected-snapshot", digest)
        for target in ("missing", "feature", "HEAD"):
            self.fails("ERROR_DELIVERY_TARGET_INVALID", *base[:4], "--target", target,
                       "--expected-snapshot", digest)
        (self.root / "stray.txt").write_text("not committed")
        before = content(self.root)
        dirty = self.fails("ERROR_ACCEPTANCE_BASELINE_DIRTY", *base, digest)
        self.assertEqual(dirty["data"]["paths"], ["stray.txt"])
        self.assertEqual(content(self.root), before)

    def test_empty_unshared_result_cannot_wait_for_integration(self) -> None:
        self.repository(ignored=True)
        self.finished()
        self.fails("ERROR_ACCEPTANCE_BASELINE_EMPTY", "accept", NAME, "--summary", "x",
                   "--target", "main", "--expected-snapshot", self.digest())

    def test_other_untracked_draft_does_not_block_acceptance(self) -> None:
        self.ready()
        self.author("another-draft")
        self.assertTrue(self.accept()["applied"])

    def test_withdraw_keeps_history_and_blocks_delayed_accept_retry(self) -> None:
        first = self.accepted()
        digest = self.digest()
        self.fails("ERROR_ACCEPTANCE_MISMATCH", "withdraw-acceptance", NAME,
                   "--expected-acceptance", "0" * 64, "--reason", "審查退回")
        withdraw = ["withdraw-acceptance", NAME, "--expected-acceptance", first,
                    "--reason", "審查退回"]
        self.assertEqual(self.cli(*withdraw)["result"], "APPLIED")
        self.assertEqual(self.cli(*withdraw)["result"], "ALREADY_APPLIED")
        self.assertEqual(self.change()["state"], "approved")
        accept = ["accept", NAME, "--expected-snapshot", digest, "--summary", "輸出完成",
                  "--target", "main"]
        before = content(self.root)
        error = self.fails("ERROR_ACCEPTANCE_SUPERSEDES_MISMATCH", *accept)
        self.assertEqual(error["data"]["expected_supersedes"], first)
        self.assertEqual(content(self.root), before)
        (self.root / "app.txt").write_text("fixed\n")
        self.commit("fix review")
        second = self.cli(*accept, "--supersedes", first)["acceptance_id"]
        self.assertNotEqual(first, second)
        value = json.loads((self.path / ".sdd/metadata.json").read_text())
        self.assertEqual(value["acceptance"]["supersedes"], first)
        self.assertEqual(value["acceptance_history"][0]["withdrawn"]["reason"], "審查退回")

    def test_scope_change_requires_withdrawal_revision_and_reapproval(self) -> None:
        first = self.accepted()
        digest = self.digest()
        self.fails("ERROR_ACCEPTANCE_ACTIVE", "begin-revision", NAME, "--expected-snapshot", digest)
        self.fails("ERROR_ACCEPTANCE_ACTIVE", "abandon", NAME, "--expected-snapshot", digest,
                   "--summary", "x")
        self.fails("ERROR_ACCEPTANCE_ACTIVE", "archive", NAME, "--expected-snapshot", digest,
                   "--summary", "x", "--local-closure")
        self.cli("withdraw-acceptance", NAME, "--expected-acceptance", first, "--reason", "改需求")
        self.cli("begin-revision", NAME, "--expected-snapshot", digest)
        tasks = self.path / "tasks.md"
        tasks.write_text(tasks.read_text().replace(
            "\n\n## 驗收條件", "\n- [ ] 新增第二個輸出\n\n## 驗收條件"))
        self.fails("ERROR_INVALID_SOURCE_STATE", "accept", NAME, "--expected-snapshot",
                   self.digest(), "--summary", "x", "--target", "main", "--supersedes", first)
        self.approve()
        self.complete()
        self.commit("revised")
        self.assertTrue(self.accept("--supersedes", first)["applied"])
        self.assertEqual(self.change()["last_withdrawn_acceptance"]["acceptance_id"], first)

    def test_interrupted_write_and_lost_response(self) -> None:
        self.ready()
        before = content(self.root)
        arguments = ["accept", NAME, "--expected-snapshot", self.digest(), "--summary", "輸出完成",
                     "--target", "main"]
        with patch.object(delivery, "atomic_replace_bytes", side_effect=OSError("crash")):
            self.assertNotEqual(invoke(self.root, arguments)[0], 0)
        self.assertEqual(content(self.root), before)
        self.assertEqual(self.cli(*arguments)["result"], "APPLIED")
        self.assertEqual(self.cli(*arguments)["result"], "ALREADY_APPLIED")

    def test_hand_edited_acceptance_is_not_trusted(self) -> None:
        self.accepted()
        path = self.path / ".sdd/metadata.json"
        original = path.read_text()
        for mutate in (
            lambda value: value["acceptance"].update(head_commit="0" * 40),
            lambda value: value["acceptance"].update(changes=[]),
            lambda value: value["acceptance"].update(target_ref="refs/heads/feature"),
            lambda value: value.pop("acceptance"),
        ):
            value = json.loads(original)
            mutate(value)
            path.write_text(json.dumps(value))
            self.assertNotEqual(invoke(self.root, ["status", NAME])[0], 0)
            self.assertNotEqual(invoke(self.root, ["doctor"])[0], 0)


class CandidateTests(DeliveryCase):
    def candidate(self) -> dict:
        result = invoke(self.root, ["status", NAME])[1]
        candidate = result["data"]["change"]["acceptance"]["candidate"]
        codes = [item["code"] for item in result["warnings"]]
        self.assertEqual("ACCEPTANCE_CANDIDATE_CHANGED" in codes, candidate["state"] == "changed")
        return candidate

    def test_ci_rerun_and_record_commit_keep_acceptance(self) -> None:
        self.accepted()
        self.commit("rerun ci")
        self.assertEqual(self.candidate()["state"], "unchanged")

    def test_product_push_dirty_edit_and_foreign_proposal_file_invalidate(self) -> None:
        for relative, committed in (("app.txt", True), ("app.txt", False), ("extra.txt", False),
                                    (f"sdd/{NAME}/notes.md", True)):
            with self.subTest(path=relative, committed=committed):
                self.setUp()
                self.accepted()
                (self.root / relative).write_text("later\n")
                if committed:
                    self.commit("late push")
                candidate = self.candidate()
                self.assertEqual((candidate["state"], candidate["changed_paths"]),
                                 ("changed", [relative]))

    def test_merging_target_requires_a_new_decision(self) -> None:
        self.accepted()
        self.git("switch", "main")
        (self.root / "other.txt").write_text("main moved\n")
        self.commit("main moved")
        self.git("switch", "feature")
        self.git("merge", "--no-edit", "main")
        self.assertEqual(self.candidate()["changed_paths"], ["other.txt"])

    def test_prose_edit_changes_the_accepted_snapshot(self) -> None:
        self.accepted()
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("需要示範。", "需要更多示範。"))
        self.assertEqual(self.candidate()["state"], "changed")
        self.assertIn("proposal_snapshot_changed", self.change()["delivery"]["reasons"])


class IntegrationTests(DeliveryCase):
    def test_tracked_and_ignored_delivery_needs_no_followup_write(self) -> None:
        for ignored in (False, True):
            for mode in ("merge", "squash", "rebase"):
                with self.subTest(mode=mode, ignored=ignored):
                    self.setUp()
                    self.accepted(ignored=ignored)
                    self.git("switch", "main")
                    (self.root / "other.txt").write_text("independent\n")
                    self.commit("independent change")
                    self.merge(mode)
                    self.git("branch", "-D", "feature")
                    head, before = self.git("rev-parse", "HEAD"), content(self.root)
                    index = (self.root / ".git/index").read_bytes()
                    change = self.change()
                    self.assertEqual(change["state"], "completed", change)
                    self.assertEqual(change["delivery"]["current_product"], "present")
                    self.assertEqual(self.cli("list", "--state", "active")["candidates"], [])
                    row = self.cli("list", "--state", "history")["candidates"][0]
                    self.assertEqual((row["status"], row["summary"]), ("completed", "輸出完成"))
                    self.assertTrue(row["closed_on"])
                    self.cli("doctor")
                    self.assertEqual(self.git("status", "--porcelain"), "")
                    self.assertEqual(self.git("rev-parse", "HEAD"), head)
                    self.assertEqual(content(self.root), before)
                    self.assertEqual((self.root / ".git/index").read_bytes(), index)

    def test_fresh_clone_derives_completion_without_feature_objects(self) -> None:
        self.accepted()
        self.merge("squash")
        self.git("branch", "-D", "feature")
        clone = self.root.parent / "clone"
        self.git("clone", "--no-local", str(self.root), str(clone))
        self.assertEqual(self.status(root=clone)["change"]["state"], "completed")

    def test_integrated_change_cannot_be_reopened(self) -> None:
        accepted = self.accepted()
        self.merge("merge")
        before = content(self.root)
        self.fails("ERROR_INVALID_SOURCE_STATE", "withdraw-acceptance", NAME,
                   "--expected-acceptance", accepted, "--reason", "重開")
        self.assertEqual(content(self.root), before)

    def assert_pending(self, reason: str) -> None:
        change = self.change()
        self.assertEqual(change["state"], "accepted")
        self.assertIsNone(change["delivery"]["integrated_commit"])
        self.assertIn(reason, change["delivery"]["reasons"])

    def test_copied_proposal_or_partial_product_is_not_completion(self) -> None:
        for paths in (["sdd"], ["sdd", "new.txt"]):
            with self.subTest(paths=paths):
                self.setUp()
                self.accepted()
                self.git("switch", "main")
                self.git("checkout", "feature", "--", *paths)
                self.commit("copied")
                self.assert_pending("accepted_product_not_found")

    def test_unaccepted_push_inside_merge_or_squash_stays_pending(self) -> None:
        for mode in ("merge", "squash"):
            with self.subTest(mode=mode):
                self.setUp()
                self.accepted()
                (self.root / "late.txt").write_text("unreviewed\n")
                self.commit("late push")
                self.merge(mode)
                self.assert_pending("unaccepted_changes_in_integration")

    def test_ancestry_without_content_is_not_completion(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("merge", "-s", "ours", "--no-edit", "feature")
        self.git("switch", "feature")
        self.assert_pending("accepted_product_not_found")

    def test_overlapping_target_edit_stays_pending(self) -> None:
        self.repository()
        lines = [f"line {number}\n" for number in range(20)]
        self.git("switch", "main")
        (self.root / "app.txt").write_text("".join(lines))
        self.commit("long file")
        self.git("switch", "feature")
        self.git("merge", "--ff-only", "main")
        self.finished()
        (self.root / "app.txt").write_text("".join(["feature\n", *lines[1:]]))
        self.commit("feature")
        self.accept()
        self.commit("record")
        self.git("switch", "main")
        (self.root / "app.txt").write_text("".join([*lines[:-1], "main\n"]))
        self.commit("overlap")
        self.merge("merge")
        self.assert_pending("accepted_product_not_found")

    def test_closed_unmerged_missing_target_and_no_git_stay_pending(self) -> None:
        self.accepted()
        self.assert_pending("accepted_product_not_found")
        self.git("branch", "-m", "main", "trunk")
        self.assert_pending("target_ref_unavailable")
        shutil.rmtree(self.root / ".git")
        self.assert_pending("git_unavailable")

    def test_multiple_commits_and_later_target_history(self) -> None:
        self.repository()
        self.finished()
        (self.root / "app.txt").write_text("step one\n")
        self.commit("one")
        (self.root / "app.txt").write_text("step two\n")
        (self.root / "other.txt").unlink()
        self.commit("two")
        self.accept()
        self.commit("record")
        self.merge("rebase")
        (self.root / "app.txt").write_text("later feature\n")
        self.commit("later")
        change = self.change()
        self.assertEqual((change["state"], change["delivery"]["current_product"]),
                         ("completed", "changed"))

    def test_revert_keeps_history_and_reports_current_product(self) -> None:
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                self.setUp()
                self.accepted(ignored=ignored)
                self.merge("squash")
                self.git("revert", "--no-edit", "HEAD")
                self.git("switch", "feature")
                change = self.change()
                self.assertEqual((change["state"], change["delivery"]["current_product"]),
                                 ("completed", "changed"))

    def test_record_left_out_of_a_tracked_pull_request_is_reported(self) -> None:
        self.ready()
        self.accept()
        self.git("stash")
        self.merge("squash")
        self.git("stash", "pop")
        self.assert_pending("acceptance_record_missing_on_target")

    def test_independent_branches_do_not_share_state(self) -> None:
        self.accepted()
        self.git("switch", "main")
        self.git("switch", "-c", "second")
        self.finished("second-change")
        (self.root / "second.txt").write_text("second\n")
        self.commit("second")
        self.cli("accept", "second-change", "--expected-snapshot", self.digest("second-change"),
                 "--summary", "第二項", "--target", "main")
        self.commit("second record")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "--no-edit", "feature")
        self.git("merge", "--no-ff", "--no-edit", "second")
        rows = self.cli("list", "--state", "history")["candidates"]
        self.assertEqual({row["short_name"] for row in rows}, {NAME, "second-change"})
        self.assertFalse((self.root / "sdd/archive").exists())

    def test_project_in_repository_subdirectory(self) -> None:
        self.git("init", "-b", "main", cwd=self.root.parent)
        (self.root / "app.txt").write_text("base\n")
        self.commit("base")
        self.git("switch", "-c", "feature")
        self.finished()
        (self.root / "app.txt").write_text("feature\n")
        self.commit("feature")
        self.accept()
        self.commit("record")
        self.assertEqual(self.change()["tracking"]["mode"], "tracked")
        self.merge("merge")
        self.assertEqual(self.change()["state"], "completed")

    def test_legacy_workflow_rejects_new_commands(self) -> None:
        from tests.in_place_support import PROPOSAL, TASKS

        target = self.root / "sdd/legacy-one"
        target.mkdir(parents=True)
        (target / "proposal.md").write_text(PROPOSAL.format(name="legacy-one"))
        (target / "tasks.md").write_text(TASKS.format(name="legacy-one"))
        self.approve("legacy-one")
        self.complete("legacy-one")
        digest = self.digest("legacy-one")
        self.fails("ERROR_WORKFLOW_UNSUPPORTED", "accept", "legacy-one",
                   "--expected-snapshot", digest, "--summary", "x")
        self.cli("archive", "legacy-one", "--expected-snapshot", digest, "--summary", "舊流程")
        self.assertFalse(target.exists())
        self.assertTrue((self.root / "sdd/archive/INDEX.md").is_file())


if __name__ == "__main__":
    unittest.main()
