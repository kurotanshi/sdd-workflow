"""Opt-in parallel plans: safe batches, bound worker results, one writer."""

from __future__ import annotations

import json
import subprocess
import unittest

from tests.in_place_support import NAME, PROPOSAL, InPlaceCase, content

from sdd_core.git_state import GitRepository
from tests.test_terminal_validation import invoke


ROWS = """- `T1`：前置 無；範圍 `a.txt`
- `T2`：前置 無；範圍 `lib/`
- `T3`：前置 `T1`、`T2`；範圍 `c.txt`、`lib/`
"""


class ParallelCase(InPlaceCase):
    def plan(self, rows: str = ROWS, count: int = 3, names: tuple[str, ...] = ()) -> None:
        self.repository()
        self.author()
        self.write(rows, names or tuple(f"T{i}：" for i in range(1, count + 1)))

    def write(self, rows: str, names: tuple[str, ...]) -> None:
        proposal = self.path / "proposal.md"
        head, _, tail = proposal.read_text().partition("新增一個輸出。")
        self.assertTrue(tail)
        proposal.write_text(f"{head}新增一個輸出。\n\n### 平行執行\n{rows}{tail}")
        (self.path / "tasks.md").write_text(
            f"# {NAME} 任務\n\n" + "".join(f"- [ ] {name}建立輸出\n" for name in names)
            + "\n## 驗收條件\n- 情境：輸出存在\n"
        )

    def start(self, *arguments: str, count: int = 3) -> dict:
        self.plan(*arguments, count=count)
        self.approve()
        self.commit("approved")
        return self.batch()

    def batch(self) -> dict:
        before = content(self.root)
        data = self.cli("parallel-plan", NAME)
        self.assertEqual(content(self.root), before)
        return data

    def worker(self, item: dict, files: dict[str, str], *, base: str) -> str:
        """Commit files on the worker branch in its own worktree."""

        tree = self.root.parent / f"worker-{item['task_id']}-{len(list(self.root.parent.iterdir()))}"
        self.git("worktree", "add", "--detach", str(tree), base)
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        self.git("add", "-A", cwd=tree)
        self.git("commit", "--allow-empty", "-m", item["task_id"], cwd=tree)
        result = self.git("rev-parse", "HEAD", cwd=tree)
        self.git("branch", "-f", item["branch"], result)
        return result

    def check(self, item: dict, result: str, base: str, *, error: str | None = None) -> dict:
        arguments = ["check-worker-result", NAME, item["task_id"], "--dispatch-id",
                     item["dispatch_id"], "--base", base, "--result", result]
        before = content(self.root)
        data = self.cli(*arguments) if error is None else self.fails(error, *arguments)
        self.assertEqual(content(self.root), before)
        return data

    def finish(self, ordinal: int) -> dict:
        status = self.status()
        return self.cli(
            "complete-task", NAME, str(ordinal),
            "--expected-task-digest", status["tasks"][ordinal - 1]["task_digest"],
            "--expected-snapshot", status["snapshot"]["snapshot_digest"],
        )


class PlanTests(ParallelCase):
    def test_batches_follow_dependencies_and_scopes(self) -> None:
        data = self.start()
        self.assertEqual((data["execution"], data["sequential_reasons"]), ("parallel", []))
        self.assertEqual([item["task_id"] for item in data["ready"]], ["T1", "T2"])
        self.assertEqual(data["deferred"],
                         [{"task_id": "T3", "reason": "dependency", "waits_for": ["T1", "T2"]}])
        self.assertTrue(self.status()["parallel_plan"])
        self.assertTrue(self.cli("handoff", NAME)["parallel_plan"])
        self.finish(1)
        self.finish(2)
        last = self.batch()
        self.assertEqual((last["execution"], last["sequential_reasons"], last["ready"]),
                         ("sequential", ["no_parallel_batch"], []))

    def test_overlapping_scopes_are_serialized(self) -> None:
        for first, second in (("lib/", "lib/x.py"), ("lib/x.py", "LIB/X.py"), ("lib", "lib/x.py")):
            with self.subTest(first=first, second=second):
                self.setUp()
                data = self.start(
                    f"- `T1`：前置 無；範圍 `{first}`\n- `T2`：前置 無；範圍 `{second}`\n"
                    "- `T3`：前置 無；範圍 `pages/[id].tsx`\n")
                self.assertEqual([item["task_id"] for item in data["ready"]], ["T1", "T3"])
                self.assertEqual(data["deferred"], [
                    {"task_id": "T2", "reason": "scope_overlap", "waits_for": ["T1"]}])

    def test_unsafe_plans_cannot_be_approved(self) -> None:
        one = "- `T1`：前置 無；範圍 `a.txt`\n"
        cases = {
            "PARALLEL_DEPENDENCY_CYCLE": [
                "- `T1`：前置 `T2`；範圍 `a.txt`\n- `T2`：前置 `T1`；範圍 `b.txt`\n",
                one + "- `T2`：前置 `T2`；範圍 `b.txt`\n",
            ],
            "PARALLEL_PLAN_INVALID": [
                one,
                one + "- `T2`：前置 `T9`；範圍 `b.txt`\n",
                one + one + "- `T2`：前置 無；範圍 `b.txt`\n",
                "- `T1`：前置 `T2`；範圍 `a.txt`\n- `T2`：前置 無；範圍 `b.txt`\n",
                one + "- `T2`：範圍 `b.txt`\n",
                one + "說明文字\n- `T2`：前置 無；範圍 `b.txt`\n",
                *(one + f"- `T2`：前置 無；範圍 `{bad}`\n" for bad in (
                    "/etc/x", "../x", "a/../b", "sdd/x", "SDD/", ".git/config", "*.py", "./b", "a//b")),
            ],
        }
        for code, plans in cases.items():
            for rows in plans:
                with self.subTest(code=code, rows=rows):
                    self.setUp()
                    self.plan(rows, count=2)
                    self.fails(code, "validate", NAME)
                    before = content(self.root)
                    self.fails(code, "approve", NAME, "--expected-snapshot", self.digest())
                    self.assertEqual(content(self.root), before)

    def test_task_ids_are_required_and_unique(self) -> None:
        rows = "- `T1`：前置 無；範圍 `a.txt`\n- `T2`：前置 無；範圍 `b.txt`\n"
        for names in (("T1：", ""), ("T1：", "T1：")):
            with self.subTest(names=names):
                self.setUp()
                self.plan(rows, names=names)
                self.fails("PARALLEL_PLAN_INVALID", "validate", NAME)

    def test_ordinary_proposals_stay_sequential(self) -> None:
        self.repository()
        self.author()
        self.approve()
        self.commit("approved")
        data = self.batch()
        self.assertEqual((data["execution"], data["sequential_reasons"], data["ready"]),
                         ("sequential", ["not_enabled"], []))
        self.assertNotIn("parallel_plan", self.status())
        self.finish(1)

    def test_similar_text_in_an_older_approval_does_not_block_work(self) -> None:
        self.path.mkdir(parents=True)
        (self.path / "proposal.md").write_text(PROPOSAL.format(name=NAME))
        self.write("- 兩人分工\n", ("",))
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("draft", "approved"))
        self.cli("approve", NAME, "--expected-snapshot", self.digest(), "--establish-manifest")
        self.assertEqual(self.finish(1)["result"], "APPLIED")

    def test_unsafe_environment_falls_back_to_sequential(self) -> None:
        self.start()
        (self.root / "app.txt").write_text("uncommitted\n")
        data = self.batch()
        self.assertEqual((data["execution"], data["sequential_reasons"], data["ready"]),
                         ("sequential", ["uncommitted_changes"], []))
        self.assertIsNone(self.fails("PARALLEL_WORKER_INCOMPATIBLE", "parallel-plan", NAME,
                                     "--worker-skill-sha256", "0" * 64)["data"].get("ready"))
        self.git("checkout", "app.txt")
        expected = self.batch()["required_worker_skill_sha256"]
        self.assertEqual(
            self.cli("parallel-plan", NAME, "--worker-skill-sha256", expected)["execution"],
            "parallel")

    def test_no_git_falls_back_to_sequential(self) -> None:
        self.author()
        self.write(ROWS, ("T1：", "T2：", "T3："))
        self.approve()
        data = self.batch()
        self.assertEqual((data["execution"], data["sequential_reasons"]),
                         ("sequential", ["git_unavailable"]))

    def test_sequential_execution_enforces_the_same_dependencies(self) -> None:
        self.start()
        status = self.status()
        before = content(self.root)
        self.fails("PARALLEL_DEPENDENCY_INCOMPLETE", "complete-task", NAME, "3",
                   "--expected-task-digest", status["tasks"][2]["task_digest"],
                   "--expected-snapshot", status["snapshot"]["snapshot_digest"])
        self.assertEqual(content(self.root), before)
        for ordinal in (1, 2, 3):
            self.finish(ordinal)
        self.assertEqual(self.status()["completed_count"], 3)


class WorkerResultTests(ParallelCase):
    def test_parallel_run_reaches_the_same_acceptance_as_sequential(self) -> None:
        plan = self.start()
        base = plan["base_commit"]
        results = [
            (item, self.worker(item, {name: "x\n"}, base=base))
            for item, name in zip(plan["ready"], ("a.txt", "lib/b.txt"))
        ]
        for ordinal, (item, result) in enumerate(results, start=1):
            self.assertEqual(self.check(item, result, base)["next_step"], "integrate")
            self.git("merge", "--no-ff", "-m", item["task_id"], result)
            data = self.check(item, result, base)
            self.assertEqual((data["merged"], data["next_step"]), (True, "verify_and_complete"))
            self.finish(ordinal)
            self.check(item, result, base, error="PARALLEL_TASK_ALREADY_COMPLETED")
        (self.root / "c.txt").write_text("x\n")
        self.finish(3)
        self.commit("feature")
        self.accept()
        self.assertEqual(self.status()["change"]["state"], "accepted")

    def test_results_outside_the_assignment_are_rejected(self) -> None:
        plan = self.start()
        base, (first, second) = plan["base_commit"], plan["ready"]
        for files in ({"a.txt": "x", "other.txt": "x"}, {"A.txt": "x"},
                      {"a.txt": "x", f"sdd/{NAME}/tasks.md": "x"}):
            with self.subTest(files=sorted(files)):
                self.check(first, self.worker(first, files, base=base), base,
                           error="PARALLEL_SCOPE_VIOLATION")
        self.check(first, self.worker(first, {}, base=base), base,
                   error="PARALLEL_RESULT_UNAVAILABLE")
        self.check(first, "missing-branch", base, error="PARALLEL_RESULT_UNAVAILABLE")
        good = self.worker(first, {"a.txt": "x"}, base=base)
        self.check({**first, "dispatch_id": second["dispatch_id"]}, good, base,
                   error="PARALLEL_DISPATCH_STALE")
        self.check({**first, "task_id": "T9"}, good, base, error="PARALLEL_DISPATCH_STALE")
        self.check(first, good, "main", error="PARALLEL_DISPATCH_STALE")
        self.check(first, good, base)

    def test_deleting_or_renaming_an_out_of_scope_file_is_rejected(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        tree = self.root.parent / "rename"
        self.git("worktree", "add", "--detach", str(tree), base)
        self.git("mv", "app.txt", "a.txt", cwd=tree)
        self.git("commit", "-m", "rename", cwd=tree)
        self.check(item, self.git("rev-parse", "HEAD", cwd=tree), base,
                   error="PARALLEL_SCOPE_VIOLATION")

    def test_revision_invalidates_outstanding_work(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        result = self.worker(item, {"a.txt": "x"}, base=base)
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        self.check(item, result, base, error="PARALLEL_DISPATCH_STALE")
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("新增一個輸出。", "新增兩個輸出。"))
        self.approve()
        self.check(item, result, base, error="PARALLEL_DISPATCH_STALE")

    def test_progress_of_other_tasks_does_not_invalidate_a_result(self) -> None:
        plan = self.start()
        base, (first, second) = plan["base_commit"], plan["ready"]
        late = self.worker(second, {"lib/b.txt": "x"}, base=base)
        (self.root / "a.txt").write_text("x\n")
        self.finish(1)
        self.commit("T1 by the coordinator")
        self.assertEqual(self.check(second, late, base)["next_step"], "integrate")
        self.check(first, self.worker(first, {"a.txt": "y"}, base=base), base,
                   error="PARALLEL_TASK_ALREADY_COMPLETED")

    def test_interrupted_coordinator_recovers_from_worker_branches(self) -> None:
        plan = self.start()
        base, (first, second) = plan["base_commit"], plan["ready"]
        merged = self.worker(first, {"a.txt": "x"}, base=base)
        waiting = self.worker(second, {"lib/b.txt": "x"}, base=base)
        self.git("merge", "--no-ff", "-m", "T1", merged)
        # The first task was merged but never recorded; the second only delivered.
        # A new session has no assignment notes; the branches are enough.
        rows = self.batch()["worker_branches"]
        self.assertEqual([(row["task_id"], row["state"], row["commit"]) for row in rows],
                         [("T1", "merged_not_recorded", merged), ("T2", "delivered", waiting)])
        steps = [self.check(row, row["commit"], row["base_commit"])["next_step"] for row in rows]
        self.assertEqual(steps, ["verify_and_complete", "integrate"])
        self.finish(1)
        self.assertEqual(self.states(), ["recorded", "delivered"])
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        proposal = self.path / "proposal.md"
        proposal.write_text(proposal.read_text().replace("新增一個輸出。", "新增兩個輸出。"))
        self.approve()
        self.assertEqual(self.states(), ["stale", "stale"])

    def states(self) -> list[str]:
        return [row["state"] for row in self.batch()["worker_branches"]]

    def test_worker_that_never_delivered_is_visible(self) -> None:
        plan = self.start()
        self.git("branch", plan["ready"][0]["branch"], plan["base_commit"])
        self.assertEqual(self.states(), ["not_delivered"])
        (self.root / "a.txt").write_text("x\n")
        self.commit("other work")
        self.assertEqual(self.states(), ["not_delivered"])

    def test_worker_worktree_cannot_write_progress(self) -> None:
        plan = self.start()
        tree = self.root.parent / "tree"
        self.git("worktree", "add", "-b", plan["ready"][0]["branch"], str(tree), "HEAD")
        status = self.status(root=tree)
        before = content(tree)
        token = ["--expected-snapshot", status["snapshot"]["snapshot_digest"]]
        for arguments in (
            ["complete-task", NAME, "1", "--expected-task-digest",
             status["tasks"][0]["task_digest"], *token],
            ["begin-revision", NAME, *token],
            ["abandon", NAME, "--summary", "x", *token],
            ["parallel-plan", NAME],
        ):
            code, result = invoke(tree, arguments)
            self.assertEqual((code, result["errors"][0]["code"]),
                             (1, "PARALLEL_WORKER_WORKTREE"), result)
        self.assertEqual(content(tree), before)
        self.finish(1)

    def test_failed_integration_leaves_progress_unchanged(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        result = self.worker(item, {"a.txt": "worker\n"}, base=base)
        (self.root / "a.txt").write_text("other\n")
        self.commit("conflicting change")
        self.check(item, result, base)
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "--no-ff", "-m", "T1", result)
        code, handoff = invoke(self.root, ["handoff", NAME])
        self.assertEqual((code, handoff["data"]["completed_count"]), (1, 0), json.dumps(handoff))
        self.git("merge", "--abort")
        waiting = self.batch()
        self.assertEqual((waiting["next_step"], [row["task_id"] for row in waiting["ready"]]),
                         ("resolve_worker_results", ["T2"]))
        again = self.cli("parallel-plan", NAME, "--reassign", "T1")
        fresh = next(row for row in again["ready"] if row["task_id"] == "T1")
        self.assertEqual(again["next_step"], "assign_ready_tasks")
        self.assertNotEqual(fresh["dispatch_id"], item["dispatch_id"])
        redone = self.worker(fresh, {"a.txt": "both\n"}, base=again["base_commit"])
        self.assertEqual({row["branch"]: row["state"] for row in self.batch()["worker_branches"]},
                         {item["branch"]: "superseded", fresh["branch"]: "delivered"})
        self.check(fresh, redone, again["base_commit"])


    def test_running_work_frees_slots_without_a_batch_barrier(self) -> None:
        plan = self.start(
            "- `T1`：前置 無；範圍 `a.txt`\n- `T2`：前置 無；範圍 `lib/`\n"
            "- `T3`：前置 `T1`；範圍 `c.txt`\n- `T4`：前置 `T2`、`T3`；範圍 `d.txt`\n", count=4)
        base, (first, second) = plan["base_commit"], plan["ready"]
        for item in (first, second):
            self.git("branch", item["branch"], base)
        self.assertEqual((self.batch()["next_step"], self.batch()["ready"]),
                         ("wait_for_workers", []))
        result = self.worker(first, {"a.txt": "x"}, base=base)
        self.assertEqual(self.batch()["next_step"], "resolve_worker_results")
        self.git("merge", "--no-ff", "-m", "T1", result)
        self.finish(1)
        after = self.batch()
        self.assertEqual(
            (after["execution"], after["next_step"], [row["task_id"] for row in after["ready"]]),
            ("parallel", "assign_ready_tasks", ["T3"]))

    def test_brief_is_complete_without_the_skill_or_proposal(self) -> None:
        item = self.start()["ready"][0]
        for text in ("T1：建立輸出", "- a.txt", "新增一個輸出。", "- 情境：輸出存在",
                     "- T2：建立輸出", self.git("rev-parse", "HEAD"), "do not edit `sdd/`"):
            self.assertIn(text, item["brief"])
        self.assertNotIn("平行執行", item["brief"])


class OwnBranchNameTests(ParallelCase):
    """A tool such as an agent manager may name the worker branch itself."""

    def register(self, item: dict, branch: str, base: str) -> list[str]:
        return ["register-worker", NAME, item["task_id"], "--dispatch-id", item["dispatch_id"],
                "--base", base, "--branch", branch]

    def tree(self, branch: str, base: str):
        path = self.root.parent / branch.replace("/", "-")
        self.git("worktree", "add", "-b", branch, str(path), base)
        return path

    def test_registered_branch_is_protected_recovered_and_integrated(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        tree = self.tree("someone/Fix.login-1", base)
        before = content(self.root)
        refs = self.git("for-each-ref")
        first = self.cli(*self.register(item, "someone/Fix.login-1", base))
        again = self.cli(*self.register(item, "refs/heads/someone/Fix.login-1", base))
        self.assertEqual((first["result"], again["result"]), ("APPLIED", "ALREADY_APPLIED"))
        self.assertEqual((content(self.root), self.git("for-each-ref")), (before, refs))
        self.assertEqual([row["task_id"] for row in self.batch()["ready"]], ["T2"])
        code, refused = invoke(tree, ["begin-revision", NAME, "--expected-snapshot", self.digest()])
        self.assertEqual((code, refused["errors"][0]["code"]), (1, "PARALLEL_WORKER_WORKTREE"))
        (tree / "a.txt").write_text("x\n")
        self.git("add", "-A", cwd=tree)
        self.git("commit", "-m", "work", cwd=tree)
        row, = self.batch()["worker_branches"]
        self.assertEqual((row["task_id"], row["state"], row["dispatch_id"], row["base_commit"]),
                         ("T1", "delivered", item["dispatch_id"], base))
        self.check(row, row["commit"], row["base_commit"])
        self.git("merge", "--no-ff", "-m", "T1", row["commit"])
        self.assertEqual(self.batch()["worker_branches"][0]["state"], "merged_not_recorded")
        self.finish(1)
        self.assertEqual(self.batch()["worker_branches"][0]["state"], "recorded")
        self.git("worktree", "remove", str(tree))
        self.git("branch", "-D", "someone/Fix.login-1")
        self.assertEqual(self.batch()["worker_branches"], [])

    def test_wrong_branches_are_refused_without_a_record(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        self.git("branch", "someone/from-main", "main")
        for branch in ("someone/from-main", "feature", "missing", "--all"):
            with self.subTest(branch=branch):
                arguments = self.register(item, branch, base)
                arguments[-2:] = [f"--branch={branch}"]
                self.fails("PARALLEL_WORKER_BRANCH_INVALID", *arguments)
        self.git("branch", "someone/good", base)
        self.fails("PARALLEL_DISPATCH_STALE", *self.register(
            {**item, "dispatch_id": "0" * 64}, "someone/good", base))
        self.assertEqual(self.batch()["worker_branches"], [])

    def test_registration_belongs_to_one_proposal(self) -> None:
        plan = self.start()
        self.tree("someone/w", plan["base_commit"])
        self.cli(*self.register(plan["ready"][0], "someone/w", plan["base_commit"]))
        self.author("other-change")
        self.assertEqual(self.cli("parallel-plan", "other-change")["worker_branches"], [])


class AgentOwnedSplitTests(ParallelCase):
    """The user confirms the goal once; only its split may change without asking."""

    def revise(self, *replacements: tuple[str, str], file: str = "tasks.md") -> None:
        self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
        self.edit(*replacements, file=file)

    def edit(self, *replacements: tuple[str, str], file: str = "tasks.md") -> None:
        path = self.path / file
        text = path.read_text()
        for old, new in replacements:
            self.assertIn(old, text)
            text = text.replace(old, new)
        path.write_text(text)

    def tasks_only(self) -> list[str]:
        return ["approve", NAME, "--tasks-only", "--expected-snapshot", self.digest()]

    def test_new_split_needs_no_user_and_keeps_running_work(self) -> None:
        plan = self.start()
        base, (first, second) = plan["base_commit"], plan["ready"]
        running = self.worker(second, {"lib/b.txt": "x"}, base=base)
        self.revise(("- [ ] T3：建立輸出", "- [ ] T3：建立前半\n- [ ] T4：建立後半"))
        self.edit(("- `T3`：前置 `T1`、`T2`；範圍 `c.txt`、`lib/`",
                   "- `T3`：前置 `T1`；範圍 `c.txt`\n- `T4`：前置 `T2`；範圍 `d.txt`"),
                  file="proposal.md")
        self.assertEqual(self.status()["revision_scope"], "tasks")
        self.assertEqual(self.cli("handoff", NAME)["next_step"], "approve_tasks_revision")
        self.assertTrue(self.cli(*self.tasks_only())["tasks_only"])
        self.assertNotIn("revision_scope", self.status())
        self.assertEqual(self.check(second, running, base)["next_step"], "integrate")
        self.assertEqual([row["task_id"] for row in self.batch()["ready"]], ["T1"])

    def test_a_large_goal_is_split_in_stages_after_one_confirmation(self) -> None:
        def rows(ordinals) -> str:
            return "".join(f"- `T{n}`：前置 無；範圍 `f{n}.txt`\n" for n in ordinals)

        self.start(rows(range(1, 11)), count=10)
        done = 0
        for stage in range(1, 4):
            for _ in range(9):
                done += 1
                self.finish(done)
            # The last task named the remaining work; now it becomes ten more tasks.
            last = done + 1
            self.cli("begin-revision", NAME, "--expected-snapshot", self.digest())
            self.edit((f"- `T{last}`：前置 無；範圍 `f{last}.txt`\n", rows(range(last, last + 10))),
                      file="proposal.md")
            self.edit((f"- [ ] T{last}：建立輸出\n", "".join(
                f"- [ ] T{n}：第 {stage} 批\n" if n == last else f"- [ ] T{n}：建立輸出\n"
                for n in range(last, last + 10))))
            self.cli(*self.tasks_only())
        status = self.status()
        self.assertEqual((status["completed_count"], status["task_count"]), (27, 37))

    def test_changed_scope_of_a_running_task_invalidates_it(self) -> None:
        plan = self.start()
        base, item = plan["base_commit"], plan["ready"][0]
        running = self.worker(item, {"a.txt": "x"}, base=base)
        self.revise(("範圍 `a.txt`", "範圍 `z.txt`"), file="proposal.md")
        self.cli(*self.tasks_only())
        self.check(item, running, base, error="PARALLEL_DISPATCH_STALE")

    def test_any_goal_change_needs_the_user(self) -> None:
        cases = {
            "behavior": ("proposal.md", ("新增一個輸出。", "新增兩個輸出。")),
            "type": ("proposal.md", ("新功能", "重構")),
            "prose beside the plan": (
                "proposal.md", ("### 平行執行", "### 補充\n也要寄信\n\n### 平行執行")),
            "acceptance": ("tasks.md", ("- 情境：輸出存在", "- 情境：輸出可省略")),
            "less acceptance": (
                "tasks.md", ("- 情境：輸出存在", "- 情境：輸出存在\n- 情境：另一個")),
        }
        for name, (file, change) in cases.items():
            with self.subTest(name):
                self.setUp()
                self.start()
                self.revise(change, file=file)
                self.assertEqual(self.status()["revision_scope"], "goal")
                self.assertEqual(self.cli("handoff", NAME)["next_step"], "request_approval")
                before = content(self.root)
                refused = self.fails("ERROR_GOAL_CONFIRMATION_REQUIRED", *self.tasks_only())
                self.assertTrue(refused["data"]["differences"])
                self.assertEqual(content(self.root), before)
                self.approve()

    def test_first_approval_always_needs_the_user(self) -> None:
        self.plan()
        before = content(self.root)
        self.fails("ERROR_GOAL_CONFIRMATION_REQUIRED", *self.tasks_only())
        self.assertEqual(content(self.root), before)
        self.assertNotIn("revision_scope", self.status())

    def test_completed_work_cannot_be_reworded(self) -> None:
        self.start()
        self.finish(1)
        self.revise(("T1：建立輸出", "T1：建立別的輸出"))
        self.fails("ERROR_GOAL_CONFIRMATION_REQUIRED", *self.tasks_only())

    def test_repeated_splits_cannot_drift_from_the_confirmed_goal(self) -> None:
        self.start()
        for text in ("甲", "乙"):
            self.revise(("- [ ] T3：", f"- [ ] T3：{text}"))
            self.cli(*self.tasks_only())
        self.revise(("新增一個輸出。", "新增一個輸出，並寄信。"), file="proposal.md")
        self.fails("ERROR_GOAL_CONFIRMATION_REQUIRED", *self.tasks_only())

    def test_prose_under_the_plan_heading_is_part_of_the_goal(self) -> None:
        self.repository()
        self.author()
        self.write("- 兩人分工\n", ("",))
        self.approve()
        self.revise(("- 兩人分工", "- 三人分工"), file="proposal.md")
        self.fails("ERROR_GOAL_CONFIRMATION_REQUIRED", *self.tasks_only())

    def test_unedited_revision_can_return_to_work(self) -> None:
        self.start()
        self.revise()
        self.assertEqual(self.status()["revision_scope"], "none")
        self.assertEqual(self.cli("handoff", NAME)["next_step"], "request_approval")
        self.cli(*self.tasks_only())


class RetentionWarningTests(ParallelCase):
    def test_ignored_proposal_in_a_linked_worktree_is_reported(self) -> None:
        self.repository(ignored=True)
        self.git("worktree", "add", "-b", "someone/w", str(self.root.parent / "w"))
        for root, expected in ((self.root, []),
                               (self.root.parent / "w", ["PROPOSAL_LOST_WITH_WORKTREE"])):
            code, result = invoke(root, ["create", "local-change"])
            self.assertEqual((code, [item["code"] for item in result["warnings"]]), (0, expected))
        self.assertTrue(GitRepository(self.root.parent / "w").linked())


if __name__ == "__main__":
    unittest.main()
