# Parallel execution reference

Read this file when the user asks for parallel work in a proposal, or when
`status` reports `data.parallel_plan: true`. Sequential work is the default and
always reaches the same acceptance result.

## Planning

Only write a plan when the user asks for parallel execution of this proposal.
Never add one to an existing proposal on your own; an approved proposal needs
managed revision first. Start every unchecked task with a stable ID, and keep an
ID when a later revision reorders tasks:

```text
- [ ] T1：新增匯出格式並通過其測試
```

Inside `## 要改什麼`, add one line per task:

```text
### 平行執行
- `T1`：前置 無；範圍 `src/export.py`、`tests/test_export.py`
- `T2`：前置 `T1`；範圍 `src/report/`
```

A scope is one project file, or a directory ending in `/`. Wildcards are not
accepted. List a task after its prerequisites. Include every file the task may
create, change, or delete, including tests and shared registries; tasks that
need the same file are run one after another. `validate` and `approve` reject
missing IDs, unknown prerequisites, cycles, and unsafe scopes.

Before asking for approval, tell the user that approving this plan also
authorizes temporary worker branches and worktrees, and local commits that
integrate their results into the current branch. It does not authorize a push.

## Coordinator

One coordinator owns all proposal writes. Workers never run a mutating SDD
command and never edit `sdd/`.

1. Run `parallel-plan <short-name>` and follow its `next_step`.
   `resolve_worker_results` comes first, even when `execution` is `sequential`:
   handle the `worker_branches` entries with the problem table before starting
   other work, so finished work is not repeated. `work_sequentially` means the
   normal implementation steps; `sequential_reasons` explains why.
   `uncommitted_changes` means workers would miss local work: commit only your
   own changes, and only when commits are authorized. Otherwise, including work
   left by a previous operator, keep them and work sequentially.
2. Use only workers that can edit in a separate worktree. Have each run its own
   `discover-runtime.py` and pass the reported `skill_sha256` as
   `--worker-skill-sha256`. Exclude a worker that cannot report it or is
   rejected. With no compatible worker, work sequentially.
3. Skip a `ready` task that already has a `worker_branches` entry until you have
   resolved that entry with the problem table. For each other `ready` task create
   a worktree outside the project directory, on the
   returned `branch`, from `base_commit`. Keep the returned name: it carries the
   assignment through an interruption. Add only a suffix such as `-2` when that
   branch exists. Give the worker only: the full approved `## 要改什麼` text, the
   task, its acceptance conditions, `write_scope`, worktree path, and
   `dispatch_id`. Names and interfaces come from that text, not from guesses.
   Require it to implement only that task, run relevant checks, commit in its
   worktree without merging or rebasing onto other commits, and report the
   commit, the commands it ran, and their results.
4. For each returned commit run `check-worker-result` with the coordinator's
   worktree as `--root`. Then, one result at a time, `git merge --no-ff` it, rerun
   the task's checks and any affected checks on the merged state, compare the
   merged diff with the approved scope, and only then call `complete-task` with
   fresh `status` evidence.
   A worker's own report or tests never complete a task.
5. Run `parallel-plan` again for the next batch. At the end verify every
   acceptance condition on the integrated result, exactly as in sequential work.

Commands:

```bash
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json parallel-plan <short-name> [--worker-skill-sha256 <digest>]
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json check-worker-result <short-name> <task-id> --dispatch-id <digest> --base <commit> --result <commit>
```

## Problems

| Situation | Required behavior |
| --- | --- |
| Worker stops or never reports | Its task stays unchecked. Inspect its branch; assign the task again or do it yourself |
| Several `delivered` entries for one task | Compare them and choose one result to check and merge; the others then become `superseded` |
| `PARALLEL_TASK_ALREADY_COMPLETED`, `PARALLEL_RESULT_SUPERSEDED` | Duplicate report; do not merge it. Verify the result that is already merged |
| `deferred` with `scope_overlap` on a running task | Wait: its worker still owns those files. They are released when that task is completed, or when you cancel it by removing its worktree and branch |
| `PARALLEL_SCOPE_VIOLATION` | A commit touched another file, even if a later one undid it. Do not merge. Assign again within scope; use revision when the scope itself is wrong |
| `PARALLEL_DISPATCH_STALE` | The plan or base changed, or the result contains other commits; do not merge. Assign again from a new `parallel-plan` |
| `PARALLEL_RESULT_UNAVAILABLE` | Ask for the exact commit, or treat the worker as stopped |
| `PARALLEL_DEPENDENCY_INCOMPLETE` | Complete the named prerequisites first |
| Merge conflict | `git merge --abort`, then redo that task from the current base |
| Checks fail after a merge | Leave the task unchecked and fix it within its scope before merging another result |
| Requirement change | Stop all workers, then use managed revision; assignments from a different approved plan are stale |
| `ERROR_APPROVAL_MANIFEST_REQUIRED` | The approval evidence is missing; do not assign or merge. Recover it as the action requires |
| Coordinator interrupted | Run `handoff`, then `parallel-plan`. Each `worker_branches` entry has the `base_commit` and `dispatch_id` for `check-worker-result`. `delivered`: check and merge; `merged_not_recorded`: check the listed `commit`, verify, and complete, making any later fix yourself; `not_delivered`: the worker committed nothing; `stale`, `superseded`: do not merge; `recorded`: nothing to do |
| `PARALLEL_WORKER_WORKTREE` | Return to the coordinator's worktree; proposal progress is never written in a worker worktree |

Remove a worktree and its branch only when you created it, and only after its
task is completed or you cancelled an assignment that holds no work. Never remove one with uncommitted work.
