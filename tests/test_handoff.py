"""Takeover evidence, rebuilt by a second session without a written summary."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from tests.in_place_support import NAME, PROPOSAL, TASKS, InPlaceCase, content
from tests.test_terminal_validation import invoke


SCRIPTS = str(Path(__file__).resolve().parents[1] / "skills/sdd-workflow/scripts")
# Terminates like SIGKILL: no exception handling, no cleanup of temporary files.
KILLED = """
import os, sys
sys.path.insert(0, sys.argv[1])
limit = int(sys.argv[2])
from sdd_core import cli
done = 0
def wrap(original):
    def call(*args, **kwargs):
        global done
        if done == limit:
            os._exit(137)
        result = original(*args, **kwargs)
        done += 1
        return result
    return call
os.replace = wrap(os.replace)
os.rename = wrap(os.rename)
cli.main(sys.argv[3:])
os._exit(137)
"""


class HandoffCase(InPlaceCase):
    def handoff(self, *extra: str, root=None) -> tuple[int, dict]:
        root = root or self.root
        before = content(root)
        index = root / ".git/index"
        stored = index.read_bytes() if index.is_file() else None
        code, result = invoke(root, ["handoff", NAME, *extra])
        self.assertEqual(content(root), before, "handoff must be read-only")
        self.assertEqual(index.read_bytes() if index.is_file() else None, stored)
        return code, result

    def ready(self, *extra: str, root=None) -> dict:
        code, result = self.handoff(*extra, root=root)
        self.assertEqual(code, 0, result)
        return result["data"]

    def blocked(self, error: str, *, root=None) -> dict:
        code, result = self.handoff(root=root)
        self.assertEqual(code, 1, result)
        self.assertIn(error, [item["code"] for item in result["errors"]])
        return result["data"]

    def two_tasks(self) -> None:
        self.author()
        self.path.joinpath("tasks.md").write_text(
            TASKS.format(name=NAME).replace("- [ ] 新增輸出並驗證", "- [ ] 第一項\n- [ ] 第二項")
        )
        self.approve()


class InterruptionTests(HandoffCase):
    """Kill every multi-file command between each write, then take over."""

    def legacy(self) -> None:
        self.path.mkdir(parents=True)
        (self.path / "proposal.md").write_text(PROPOSAL.format(name=NAME))
        (self.path / "tasks.md").write_text(TASKS.format(name=NAME))

    def prepare(self, command: str, workflow: str) -> list[str]:
        self.setUp()
        self.legacy() if workflow == "legacy" else self.author()
        if command in {"complete-task", "begin-revision", "archive", "abandon"}:
            self.approve()
        if command == "archive":
            self.complete()
        status = self.status()
        arguments = [command, NAME]
        if command == "complete-task":
            arguments += ["1", "--expected-task-digest", status["tasks"][0]["task_digest"]]
        arguments += ["--expected-snapshot", status["snapshot"]["snapshot_digest"]]
        if command in {"archive", "abandon"}:
            arguments += ["--summary=中斷測試"]
        if command == "archive" and workflow != "legacy":
            arguments.append("--local-closure")
        if command == "abandon" and workflow != "legacy":
            arguments += ["--confirmed-change-id", status["change"]["change_id"]]
        return arguments

    def kill(self, writes: int, arguments: list[str]) -> None:
        killed = subprocess.run(
            [sys.executable, "-B", "-c", KILLED, SCRIPTS, str(writes),
             "--root", str(self.root), "--json", *arguments],
            capture_output=True, check=False,
        )
        self.assertEqual(killed.returncode, 137, killed.stderr)

    def test_every_interruption_point_is_resumable_without_a_summary(self) -> None:
        # Number of files each command replaces; the last index is a lost response.
        writes = {"approve": 3, "complete-task": 2, "begin-revision": 3,
                  "archive": 2, "abandon": 2}
        final = {"approve": "approved", "complete-task": "approved", "begin-revision": "draft",
                 "archive": "completed", "abandon": "abandoned"}
        staged = 0
        for workflow in ("in-place-v2", "legacy"):
            for command, count in writes.items():
                for point in range(count + 1):
                    with self.subTest(workflow=workflow, command=command, writes=point):
                        arguments = self.prepare(command, workflow)
                        self.kill(point, arguments)
                        data = self.ready()
                        operation = data["last_operation"] or {}
                        if operation.get("state") == "staged":
                            staged += 1
                            self.assertEqual(data["next_step"], "resume_operation")
                            resume = operation["resume"]
                            self.assertEqual(resume["command"], command)
                            retry = [command, NAME, *resume["arguments"]]
                            self.assertEqual(sorted(retry), sorted(arguments))
                            self.cli(*retry)
                        elif point == 0 or (command == "approve" and point == 1):
                            self.cli(*arguments)
                        else:
                            self.assertEqual(point, count, "a partial write was not recognised")
                            self.assertEqual(operation["state"], "committed")
                        if workflow == "legacy" and command in {"archive", "abandon"}:
                            rows = self.cli("list", "--state", "history")["candidates"]
                            self.assertEqual([row["status"] for row in rows], [final[command]])
                            continue
                        after = self.ready()
                        self.assertEqual(after["state"], final[command])
                        self.assertEqual(after["last_operation"]["state"], "committed")
                        self.assertEqual(
                            after["completed_count"], int(command in {"complete-task", "archive"})
                        )
        self.assertGreaterEqual(staged, 8)

    def test_lost_response_identifies_the_completed_task(self) -> None:
        self.two_tasks()
        self.complete()
        data = self.ready()
        self.assertEqual((data["last_operation"]["kind"], data["last_operation"]["task_ordinal"]),
                         ("complete-task", 1))
        self.assertEqual((data["next_step"], data["next_task"]["ordinal"]), ("continue_task", 2))

    def test_edit_after_interruption_is_not_presented_as_resumable(self) -> None:
        arguments = self.prepare("complete-task", "in-place-v2")
        self.kill(1, arguments)
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("新增一個輸出", "新增兩個輸出"))
        data = self.blocked("OUT_OF_BAND_DRIFT")
        self.assertEqual(data["last_operation"]["state"], "unverified")
        self.assertIsNone(data["last_operation"]["resume"])
        self.assertEqual(data["next_step"], "stop")


class TakeoverTests(HandoffCase):
    def test_uncommitted_work_is_reported_and_summary_staleness_detected(self) -> None:
        self.repository()
        self.two_tasks()
        self.commit("approved")
        (self.root / "app.txt").write_text("half\n")
        (self.root / "new.txt").write_text("draft\n")
        (self.root / "other.txt").write_text("staged\n")
        self.git("add", "other.txt")
        first = self.ready()
        tree = first["worktree"]
        self.assertEqual((tree["staged"], tree["unstaged"], tree["untracked"], tree["branch"]),
                         (["other.txt"], ["app.txt"], ["new.txt"], "feature"))
        self.assertEqual(first["verification"], "not_recorded")
        self.assertEqual(first["writer_activity"], "not_verified")
        self.assertEqual(first["summary_state"], "not_provided")
        token = first["fingerprint"]
        self.assertEqual(
            self.ready("--expected-fingerprint", token)["summary_state"], "current")
        for change in (
            lambda: (self.root / "app.txt").write_text("more\n"),
            lambda: (self.root / "new.txt").write_text("again\n"),
            lambda: self.git("add", "app.txt"),
            lambda: self.commit("move head"),
            self.complete,
        ):
            change()
            _, result = self.handoff("--expected-fingerprint", token)
            self.assertEqual(result["data"]["summary_state"], "stale")
            self.assertIn("HANDOFF_SUMMARY_STALE", [item["code"] for item in result["warnings"]])
            token = result["data"]["fingerprint"]

    def test_next_step_follows_the_lifecycle(self) -> None:
        self.repository()
        self.author()
        self.assertEqual(self.ready()["next_step"], "request_approval")
        self.approve()
        self.assertEqual(self.ready()["next_step"], "continue_task")
        (self.root / "app.txt").write_text("done\n")
        self.complete()
        self.assertEqual(self.ready()["next_step"], "request_acceptance")
        self.commit("feature")
        self.accept()
        self.assertEqual(self.ready()["next_step"], "await_integration")
        (self.root / "app.txt").write_text("changed\n")
        self.assertEqual(self.ready()["next_step"], "rework_acceptance")
        self.git("checkout", "app.txt")
        self.commit("record")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "-m", "merge", "feature")
        self.assertEqual(self.ready()["next_step"], "none")

    def test_changed_scope_requires_reapproval(self) -> None:
        self.author()
        self.approve()
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("新增一個輸出", "新增兩個輸出"))
        self.assertEqual(
            self.blocked("ERROR_APPROVED_PLAN_CHANGED")["next_step"], "revise_and_reapprove")

    def test_other_machine_missing_ignored_approval_evidence_stops(self) -> None:
        for pattern, name in (("approval-manifest.json", "approval-manifest.json"),
                              (".sdd/", "metadata.json")):
            with self.subTest(ignored=pattern):
                self.setUp()
                self.repository()
                (self.root / ".gitignore").write_text(pattern + "\n")
                self.author()
                self.approve()
                self.commit("share proposal")
                outgoing = self.ready()["portability"]
                self.assertEqual(outgoing["other_machine"], "incomplete")
                self.assertIn("proposal_files_not_in_git", outgoing["reasons"])
                clone = self.root.parent / "clone"
                self.git("clone", "--no-local", str(self.root), str(clone))
                data = self.blocked("HANDOFF_EVIDENCE_MISSING", root=clone)
                self.assertIn(f"sdd/{NAME}/.sdd/{name}", data["missing_evidence"])
                self.assertEqual(data["next_step"], "stop")
                before = content(clone)
                digest = self.digest()
                for command in ("complete-task", "archive", "begin-revision"):
                    extra = {"complete-task": ["1", "--expected-task-digest", "0" * 64],
                             "archive": ["--summary", "x"], "begin-revision": []}[command]
                    code, _ = invoke(clone, [command, NAME, *extra, "--expected-snapshot", digest])
                    self.assertNotEqual(code, 0)
                self.assertEqual(content(clone), before)

    def test_shared_clone_continues_and_reports_what_is_not_shared(self) -> None:
        self.repository()
        self.two_tasks()
        self.complete()
        self.commit("progress")
        clone = self.root.parent / "clone"
        self.git("clone", "--no-local", str(self.root), str(clone))
        data = self.ready(root=clone)
        self.assertEqual((data["next_task"]["ordinal"], data["portability"]["other_machine"]),
                         (2, "matches_last_fetch"))
        self.assertEqual(self.ready()["portability"]["reasons"], ["no_upstream"])
        (clone / "app.txt").write_text("local\n")
        self.assertEqual(self.ready(root=clone)["portability"]["reasons"],
                         ["product_changes_uncommitted"])

    def test_wrong_worktree_points_to_the_proposal(self) -> None:
        self.repository()
        self.commit("base two")
        linked = self.root.parent / "linked"
        self.git("worktree", "add", "-b", "other", str(linked), "main")
        self.author()
        (linked / "sdd").mkdir(exist_ok=True)
        code, result = self.handoff(root=linked)
        self.assertEqual((code, result["errors"][0]["code"]), (1, "ERROR_PROPOSAL_NOT_FOUND"))
        self.assertEqual(result["data"]["other_worktrees"],
                         [{"path": str(self.root), "branch": "feature", "proposal": f"sdd/{NAME}"}])

    def test_unresolved_conflict_and_missing_git_are_explicit(self) -> None:
        self.author()
        self.approve()
        data = self.ready()
        self.assertEqual((data["worktree"]["git"], data["portability"]["other_machine"]),
                         ("unavailable", "unknown"))
        self.git("init", "-b", "main")
        (self.root / "app.txt").write_text("base\n")
        self.commit("base")
        for branch, text in (("one", "1\n"), ("two", "2\n")):
            self.git("switch", "-c", branch, "main")
            (self.root / "app.txt").write_text(text)
            self.commit(branch)
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "one")
        data = self.blocked("GIT_CONFLICT_UNRESOLVED")
        self.assertEqual(data["worktree"]["conflicted"], ["app.txt"])

    def test_human_output_names_the_next_step(self) -> None:
        self.author()
        shown = subprocess.run(
            [sys.executable, "-B", f"{SCRIPTS}/sdd.py", "--root", str(self.root), "handoff", NAME],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("next=request_approval", shown)
        self.assertIn("next action: request approval", shown)


if __name__ == "__main__":
    unittest.main()
