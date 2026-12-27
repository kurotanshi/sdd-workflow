# Add opt-in parallel execution without a second progress writer

## Date
2026-12-27

## Versions
- Engine: `1.4.0`
- Skill: the commit that adds this record
- Environment: Claude Code 2.1.358 (`sonnet`) and Codex CLI 0.180.0, Linux

## Question and gate
Can independent tasks run in parallel while approval, per-task verification,
single-writer progress, and older proposals stay unchanged? The mode must be
rejected if a worker can record progress, an out-of-scope or outdated result can
be integrated unnoticed, or sequential work can no longer finish the proposal.

## Evaluated scenarios
- Two independent tasks and one dependent task, with and without workers
- Interrupted coordinator, stopped worker, duplicate report, out-of-scope result
- Revision during outstanding work, and a merge conflict during integration

## Observed evidence
- Rules and failure cases: `tests/test_parallel.py`
- Live trials: [Claude Code](../../evals/reports/m4-parallel-claude.md),
  [Codex and mixed workers](../../evals/reports/in-place-v2-cross-agent.md)
- The first live trials found two gaps: a new coordinator could not recover the
  original assignment, and a worker worktree could record progress. Branch names
  now carry the assignment, and the CLI refuses proposal writes there.

## Rejected alternatives
- **New schema version or metadata for the plan.** The approved scope section
  already provides approval, comparison, and revision. Older runtimes read the
  plan as text and work sequentially.
- **Generated task IDs in metadata.** An ID in the task text is visible, approved
  with the task, and survives reordering.
- **Wildcard scopes.** Exact files and directories make overlap decidable.
- **Workers record their own progress.** This needs locking across worktrees and
  would accept unverified claims.
- **Automatic migration of older proposals.** Not needed; a user can add a plan
  through revision.
- **A merge command in the CLI.** Git and the coordinator already own integration;
  the CLI only checks evidence.

## Decision
`GO` as an opt-in mode that is off by default. The user approved adding the
parallel execution rules; the format and checks above are technical decisions
within that approval.

The opt-in default and the rule that only the user starts a plan were later
replaced by [agent-owned task splitting](2026-12-27-agent-owned-task-split.md).
Worker branch names and the write refusal in worker worktrees were removed; see
[leaving harness work to the host](2026-12-27-harness-boundary.md).

## Rollback boundary
Removing the commands needs no migration. Existing plans remain ordinary scope
text, and their tasks can be completed sequentially by this or an earlier
runtime.

## Follow-up
- Verify with Codex and with mixed Agents before recommending the mode to teams.
- Measure elapsed time only if a performance claim is needed; none is made here.

## Sensitive-data review
- [x] No full user transcript is stored by default.
- [x] Project names, repository paths, source snippets, credentials, personal data, and customer data are removed or replaced with stable neutral labels.
- [x] Commands and links contain only information safe to retain in this repository.
- [x] When raw evidence cannot be safely retained, the record contains a de-identified summary and a minimal synthetic reproduction instead.
