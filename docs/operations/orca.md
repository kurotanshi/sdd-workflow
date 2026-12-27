# Using Orca with this Skill

[Orca](https://github.com/stablyai/orca) starts and watches Agents in separate
worktrees. This Skill holds the goal, acceptance conditions, and progress. They do
not conflict when one Agent coordinates both. This guide is based on Orca's source
as of 2026-12-27 and has not been verified with a live Orca installation.

## Who does what

| Decision | Owner |
| --- | --- |
| Goal, exclusions, acceptance conditions, final result | You |
| Split, order, checking and integrating results, `sdd/` progress | The coordinator Agent, using this Skill |
| Worktrees, branch names, starting workers, waiting, retries, recovery | Orca |

You do not start or approve subtasks. The Orca workers need no SDD Skill.

## Before you start

- Keep `sdd/` in Git, or keep the coordinator in the main worktree. If Git ignores
  `sdd/`, removing an Orca worktree deletes the proposals in it without a warning.
- Use one coordinator per goal, in a worktree on its own branch. Several goals can
  run at the same time in separate worktrees. Do not put several proposals on one
  branch when each has its own pull request.

Ask the coordinator for the change, for example:

```text
/sdd-workflow 提案 <你的目標>。確認後請用 Orca 分派可獨立進行的任務。
```

It asks missing questions, shows the goal and acceptance conditions, and starts
after you agree.

## What the coordinator does

1. Run `parallel-plan` and write one task file per `ready` item, outside the
   project: the approved `## 要改什麼` text, the task, its acceptance conditions,
   `write_scope`, `base_commit`, `dispatch_id`, and the worker rules from the Skill.
   Orca keeps this text, so the assignment can be found again after an interruption.
2. Start one worker per item:

   ```bash
   orca orchestration worker-start --spec-file <task-file> --worktree new-child \
     --name <name> --base-branch <base_commit> --agent <agent>
   ```

   `--base-branch` is required: without it Orca starts from the project's default
   branch, and the result cannot be integrated.
3. End the turn. Orca wakes the coordinator; it must not poll.
4. On `worker_done`, take the commit from the worker's report or branch, run
   `check-worker-result`, merge, verify, and `complete-task`. Then run `parallel-plan`
   again and start what became ready. `parallel-plan` does not see Orca's branches:
   pass every task that Orca's `worker-list` still shows as active with `--running`,
   so that no new worker touches the same files.
5. When all acceptance conditions are verified, report the final result.

## Avoid

- **Orca `--deps` between these tasks.** Orca releases a dependent task when a worker
  says it succeeded, before the result is merged and verified. Start only what
  `parallel-plan` returns as `ready`.
- **Treating `worker_done` as completion.** It is a worker's own report.
- **Mixing up identifiers.** Orca's Dispatch ID and this Skill's `dispatch_id` are
  different values.
- **Workers running SDD commands or editing `sdd/`.** `check-worker-result` rejects
  such a result.
- **Removing a worktree before its result is merged,** or one with uncommitted work.
