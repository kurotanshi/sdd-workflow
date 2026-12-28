# Let the Agent own the task split after one goal confirmation

## Date
2026-12-27

## Versions
- Engine: `1.4.0`
- Skill: the commit that adds this record
- Environment: Claude Code (`sonnet`), Linux

## Question and gate
[Issue #23](https://github.com/kurotanshi/sdd-workflow/issues/23): can the user
confirm only the goal and acceptance conditions, and judge only the final result,
while the Agent splits the work and starts each subtask by itself? The change must
be rejected if a changed goal can continue without the user, a first proposal can
be approved without the user, or an outdated or out-of-scope result can be
integrated unnoticed.

## Evaluated scenarios
- Splitting again while a worker runs, with and without a change to its own task
- Changed behavior, type, acceptance, prose under the plan heading, or completed
  task text passed off as a new split
- Several new splits in a row, followed by a goal change
- Workers started by a tool that names its own branches

## Observed evidence
- Rules and failure cases: `tests/test_parallel.py`
- Live trial: [Claude Code](../../evals/reports/agent-owned-split-claude.md)
- Orca: only its published source and documentation were read; no live run

## Rejected alternatives
- **Trust the Agent to say that only the split changed.** The last approved
  manifest already holds the confirmed goal, so the CLI compares instead.
- **One proposal and one pull request per subtask.** The user wants one goal and one
  result; separate proposals would return the splitting work to the user.
- **Remove the limit of ten unchecked tasks.** The limit keeps each assignment
  small and status readable. What changed is who reacts: the Agent splits further
  work in stages, instead of asking the user to make the request smaller.
- **Require the Skill on every worker.** Workers may not write proposal files or run
  SDD commands, and their results are checked by the coordinator.
- **Track workers of another tool in the CLI.** An earlier version of this change
  registered foreign branches, reassigned tasks, and reported waiting. That is the
  work of an agent harness, which agent managers already do and which a Skill
  cannot do reliably: it has no process of its own to wait, wake, or enforce. It
  was removed before merging.
- **Rules for one Agent manager inside the Skill.** The Skill stays the same for
  every tool; Orca details are in [`operations/orca.md`](../operations/orca.md).

## Decision
`GO`. The user decided that the developer owns the goal and acceptance conditions,
that the Agent may split and start subtasks without asking, and that a plan-mode
style confirmation comes first. The commands, comparison rules, and limit handling
are technical decisions within that.

## Rollback boundary
No stored format changed. Without the new options, a changed split needs a normal
approval, and existing plans still work.

## Follow-up
- Decide which remaining harness-like features to remove before the next release.
- Run the workflow with a real Orca installation and with Codex as coordinator.
- The comparison is textual. If a live case shows a task adding behavior beyond the
  confirmed goal, reconsider showing task changes in the final report.

## Sensitive-data review
- [x] No full user transcript is stored by default.
- [x] Project names, repository paths, source snippets, credentials, personal data, and customer data are removed or replaced with stable neutral labels.
