# Leave harness work to the host or agent manager

## Date
2026-12-27

## Versions
- Engine: `1.4.0`
- Skill: the commit that adds this record
- Environment: Claude Code (`sonnet`), Linux; independent review by GPT-6.3 Astra

## Question and gate
Which parts of the Skill do the work of an agent harness, and should be left to the
host or to an agent development environment (ADE) such as Orca? A part may go only
if no silent wrong result becomes possible that Git, the host, or a remaining check
does not catch. The Skill must still work without an ADE.

## Boundary
| Owner | Knows |
| --- | --- |
| Skill and CLI | What the user confirmed, which tasks may run together, whether a result belongs to its assignment, what was verified, and whether SDD files are intact |
| Host or ADE | Where work runs, who still runs, waiting, retries, recovery, and cleanup |
| Coordinator Agent | Compares both, integrates results, and verifies the product |

## Evaluated scenarios
| Part | Decision | Deciding reason |
| --- | --- | --- |
| Worker branch names, discovery, and states | Removed | A second, incomplete scheduler that cannot see branches named by an ADE |
| Refusing writes on a worker branch | Removed | Only worked for our own branch names; `check-worker-result` rejects changes under `sdd/` |
| Comparing the Skill package of a worker | Removed | Workers no longer need the Skill |
| Handoff fingerprint, local change lists, and readiness for another machine | Removed | Git reports them, and a stale fingerprint only produced a warning |
| Goal comparison, dependencies, separate files, and result checks | Kept | Neither Git nor an ADE knows the confirmed goal or file ownership |
| Resuming an interrupted SDD write, and newer progress or another approval elsewhere | Kept | Otherwise work continues from an outdated approval without a warning |
| Acceptance and the completion check after a merge | Kept | A merged pull request does not prove that the accepted result was merged |

## Observed evidence
- Failure cases: `tests/test_parallel.py`, `tests/test_review_regressions.py`
- Live trials: [Claude Code](../../evals/reports/agent-owned-split-claude.md)
- The review changed the draft in four places, and a second round found errors in
  the implementation, such as a merged result that was missed after its files had
  moved. Batches are now fixed: a new one
  starts only after the current one is settled, so the CLI need not know what is
  running. An assignment now includes its prerequisites. A second result of one task
  is rejected because a commit already touched its files, whatever its branch is
  called.
  Detection of newer progress elsewhere was kept instead of removed.

## Rejected alternatives
- **Remove the parallel commands and keep only rules.** Independence would then be
  only a promise of the model.
- **Pass the running tasks to `parallel-plan`.** It allows more parallel work, but
  a forgotten task lets two workers change the same file. No measurement shows that
  the gain is worth it.
- **Remove the limits on broad file searches now.** They are unrelated to an ADE,
  and no trial supports removing them.

## Decision
`GO`. The user delegated the boundary and asked for a review by GPT-6.3 Astra. All
removed parts were added after `v1.4.0` and never released.

## Rollback boundary
No stored format changed. Existing plans and proposals keep working.

## Follow-up
- Decide separately whether to stop repairing old proposal and archive formats.
- Test a live Orca installation and measure time and cost before adding anything
  that schedules or recovers workers.

## Sensitive-data review
- [x] No full user transcript is stored by default.
- [x] Project names, repository paths, source snippets, credentials, personal data, and customer data are removed or replaced with stable neutral labels.
