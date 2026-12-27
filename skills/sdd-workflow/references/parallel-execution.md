# Parallel execution reference

Read this file when splitting a proposal into parallel tasks, or when `status`
reports `data.parallel_plan: true`. The user confirms the goal and judges the
final result. You decide the split, start the tasks, and integrate them without
asking again. Sequential work always reaches the same acceptance result.

## Planning

Plan parallel work when at least two tasks can each deliver their own code and tests
in separate files, for example independent modules, commands, or pages. Do this at
proposal time without being asked. Every worker costs setup and integration, so
join edits of a few lines into one task, and keep a change made only of such edits
sequential. Settle a shared interface in an earlier task that
the others depend on. Start every unchecked task with a stable ID, and keep an ID
when a later revision reorders tasks:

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
missing IDs, unknown prerequisites, cycles, and unsafe scopes. Put only plan rows
under this heading; anything else there belongs to the confirmed goal.

The goal confirmation must say that approval covers temporary worker branches and
worktrees, and local commits that integrate their results. Add a plan later
through `approve --tasks-only` only when the user was told this; otherwise work
sequentially or ask.

## Coordinator

One coordinator owns all proposal writes. Workers never run an SDD command and
never edit `sdd/`.

1. If the current branch is the project's default branch, first create a branch
   for this change. Run `parallel-plan <short-name>` and follow its `next_step`:
   - `resolve_worker_results`: handle the `worker_branches` entries with the
     problem table before other work, even when `execution` is `sequential`. An
     entry shows only that commits exist. If that worker is still running, leave
     it alone and assign the other `ready` tasks.
   - `assign_ready_tasks`: assign every `ready` task that you have a worker for.
     You may do one yourself in this worktree when no worker needs its files.
   - `wait_for_workers`: wait with the host's own notification; do not poll.
   - `work_sequentially`: use the normal implementation steps;
     `sequential_reasons` explains why. `uncommitted_changes` means workers would
     miss local work: commit only your own changes, including this proposal when
     Git does not ignore it. Work left by a previous operator stays as it is; then
     work sequentially.
2. A worker is any Agent that can edit and commit in its own worktree of this
   repository. It needs no SDD Skill. Without one, work sequentially.
3. Create the worktree outside the project directory, on the returned `branch`,
   from `base_commit`. If the host or an agent manager creates it and chooses the
   branch name, make it start from exactly `base_commit` and run `register-worker`
   with the actual branch as soon as it exists. Unregistered work is invisible
   after an interruption. Give the worker the returned `brief` unchanged.
4. When a worker reports, run `check-worker-result` for its commit. Then, one
   result at a time, `git merge --no-ff` it, rerun the task's checks and any
   affected checks on the merged state, compare the merged diff with the
   confirmed goal, and only then call `complete-task` with fresh `status`
   evidence. A worker's own report or tests never complete a task.
5. After each completed task run `parallel-plan` again and assign what became
   ready; do not wait for the whole batch. At the end verify every acceptance
   condition on the integrated result, exactly as in sequential work.

Answer a worker's question from the confirmed goal. Ask the user only when the
goal or an acceptance condition would change or cannot be met, or when more
authorization is needed. Fix a wrong split yourself: `begin-revision`, change only
unchecked tasks and the plan, then `approve --tasks-only`. Running workers whose
own task and scope did not change stay valid.

Commands:

```bash
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json parallel-plan <short-name> [--reassign <task-id>]
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json register-worker <short-name> <task-id> --dispatch-id <digest> --base <commit> --branch <name>
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json check-worker-result <short-name> <task-id> --dispatch-id <digest> --base <commit> --result <commit>
```

## Problems

"Assign again" means `parallel-plan --reassign <task-id>` from the current base.
After the second failed attempt do the task yourself in this worktree.

| Situation | Required behavior |
| --- | --- |
| Worker stops or never reports | Its task stays unchecked. Inspect its branch; assign the task again or do it yourself |
| Several `delivered` entries for one task | Compare them and choose one result to check and merge; the others then become `superseded` |
| `PARALLEL_TASK_ALREADY_COMPLETED`, `PARALLEL_RESULT_SUPERSEDED` | Duplicate report; do not merge it. Verify the result that is already merged |
| `deferred` with `scope_overlap` on a running task | Wait: its worker still owns those files. They are released when that task is completed, or when you cancel it by removing its worktree and branch |
| `PARALLEL_SCOPE_VIOLATION` | A commit touched another file, even if a later one undid it. Do not merge. Assign again within scope, or correct the plan first when the scope itself is wrong |
| `PARALLEL_DISPATCH_STALE` | The goal, that task, its scope, or the base changed, or the result contains other commits; do not merge. Assign again |
| `PARALLEL_WORKER_BRANCH_INVALID` | The branch is missing, is your own, or does not start from the assigned base. Recreate the worktree from `base_commit` before work begins |
| `PARALLEL_RESULT_UNAVAILABLE` | Ask for the exact commit, or treat the worker as stopped |
| `PARALLEL_DEPENDENCY_INCOMPLETE` | Complete the named prerequisites first |
| Merge conflict | `git merge --abort`, then assign again or redo that task from the current base |
| Checks fail after a merge | Leave the task unchecked and fix it within its scope before merging another result |
| The user changes the goal or acceptance | Stop all workers, then use managed revision; earlier assignments are stale |
| `ERROR_APPROVAL_MANIFEST_REQUIRED` | The approval evidence is missing; do not assign or merge. Recover it as the action requires |
| Coordinator interrupted | Run `handoff`, then `parallel-plan`. Each `worker_branches` entry has the `base_commit` and `dispatch_id` for `check-worker-result`. `delivered`: check and merge once the worker stopped; `merged_not_recorded`: check the listed `commit`, verify, and complete, making any later fix yourself; `not_delivered`: the worker committed nothing yet; assign again only when it no longer runs; `stale`, `superseded`: do not merge; `recorded`: nothing to do |
| `PARALLEL_WORKER_WORKTREE` | Return to the coordinator's worktree; proposal progress is never written in a worker worktree |

Remove a worktree and its branch only when you created it, and only after its
task is completed or you cancelled an assignment that holds no work. Never remove one with uncommitted work.
