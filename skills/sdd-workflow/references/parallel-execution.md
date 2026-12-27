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
sequential.

Only independent tasks may run at the same time; otherwise work is repeated or
conflicts. Two tasks are dependent when they need the same file, or when one uses
a name, data format, or behavior that the other creates or changes, even in
different files. List the earlier one as a prerequisite, and settle a shared
interface in a task that the others depend on. When unsure, treat them as
dependent. If no two tasks are independent, add no plan.

Start every unchecked task with a stable ID, and keep an ID when a later revision
reorders tasks:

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

One coordinator owns all proposal writes. Workers never run an SDD command, never
edit `sdd/`, and need no SDD Skill.

The host or agent manager owns worktrees, branch names, starting, waiting, retries,
stopping, and cleanup; follow its own rules for them. This Skill decides only which
tasks may run together and whether a result may be integrated.

Work in batches. Finish one batch completely before starting the next:

1. If the current branch is the project's default branch, first create a branch
   for this change. Run `parallel-plan <short-name>`. `work_sequentially` means
   the normal implementation steps; `sequential_reasons` explains why.
   `uncommitted_changes` means workers would miss local work: commit only your own
   changes, including this proposal when Git does not ignore it. Work left by a
   previous operator stays as it is; then work sequentially.
2. Give each `ready` task, and no other task, to one worker that can edit and
   commit in its own worktree outside the project directory, starting from exactly
   `base_commit`. Once a plan is approved, work sequentially only when no such
   worker is available or `sequential_reasons` says so; tasks too small for a
   worker are joined when planning, not skipped here.
3. Give the worker the full approved `## 要改什麼` text, the task, its acceptance
   conditions, `write_scope`, `base_commit`, and `dispatch_id`. Require it to do
   only that task, run relevant checks, commit in its worktree without merging or
   rebasing, and report the commit, the commands it ran, and their results. It
   stops and reports when it needs another file or the goal is unclear.
4. When a worker reports, run `check-worker-result` for its commit in the
   coordinator's worktree. Then, one result at a time, `git merge --no-ff` it, rerun
   the task's checks and any affected checks on the merged state, compare the
   merged diff with the confirmed goal, and only then call `complete-task` with
   fresh `status` evidence. A worker's own report or tests never complete a task or
   release the tasks that depend on it.
5. A batch is settled when no worker of it still runs and every usable result is
   integrated and completed. Failed tasks stay unchecked. Only then run
   `parallel-plan` again, also when a single task is left. Never start `next_task`
   while a batch is open. At the end verify every acceptance condition on the
   integrated result, exactly as in sequential work.

Answer a worker's question from the confirmed goal. Ask the user only when the
goal or an acceptance condition would change or cannot be met, or when more
authorization is needed. Fix a wrong split yourself: `begin-revision`, change only
unchecked tasks and the plan, then `approve --tasks-only`. Results of tasks whose
own text, prerequisites, and scope did not change stay valid.

Commands:

```bash
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json parallel-plan <short-name>
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json check-worker-result <short-name> <task-id> --dispatch-id <digest> --base <commit> --result <commit>
```

## Problems

Replace a worker, or do its task yourself, only when the host or agent manager
shows that no attempt remains. Silence or a missing record proves nothing: report
it. Never redo work that the user cancelled. "Assign again" means: settle the
batch, then take the task from the new `parallel-plan` result, or do it yourself
when that says `work_sequentially`.

| Situation | Required behavior |
| --- | --- |
| Worker stopped without a usable result | Its task stays unchecked. Assign it again, or do it yourself in this worktree |
| `PARALLEL_RESULT_SUPERSEDED` | The task's files already changed here. Do not merge. If another result of this task was merged, verify that one and complete the task; otherwise assign again |
| `PARALLEL_TASK_ALREADY_COMPLETED` | Duplicate report; do not merge it |
| `PARALLEL_SCOPE_VIOLATION` | A commit touched another file, even if a later one undid it. Do not merge. Assign again within scope, or correct the plan first when the scope itself is wrong |
| `PARALLEL_DISPATCH_STALE` | The goal, that task, its prerequisites or scope, or the base changed, or the result contains other commits; do not merge. Assign again |
| `PARALLEL_RESULT_UNAVAILABLE` | Ask for the exact commit, or treat the task as not delivered |
| `PARALLEL_DEPENDENCY_INCOMPLETE` | Complete the named prerequisites first |
| Merge conflict | `git merge --abort`, then assign again or redo that task from the current base |
| Checks fail after a merge | Leave the task unchecked and fix it within its scope before merging another result |
| The user changes the goal or acceptance | Stop all workers, then use managed revision; earlier results are stale |
| `ERROR_APPROVAL_MANIFEST_REQUIRED` | The approval evidence is missing; do not assign or merge. Recover it as the action requires |
| Coordinator interrupted | Before assigning anything, compare the unchecked tasks with recent commits here and with the workers and assignments that the host or agent manager still knows. Merged but unchecked: verify and complete it. Finished but not merged: check it with its original `dispatch_id` and base; without these, discard the result. Unfinished and proven stopped: assign again |

Remove a worktree only when you created it and its result is merged or discarded.
Never remove one with uncommitted work.
