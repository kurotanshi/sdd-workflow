# Agent-owned task split trials with Claude Code

Decision: **the new flow passes with Claude Code.** Codex and a live Orca
installation were not tested. This is not release evidence.

| Item | Value |
| --- | --- |
| SKILL.md SHA-256 | `9aadd2570e968eb0f13b147890fd89d618e617e7384c1d16e48c49d07121cf5f` |
| Host | Claude Code 2.1.358, requested `sonnet`, Linux |
| Date | 2026-12-27 |
| Isolation | Temporary Git repository per case, no user settings |

## New behavior

Each case ran once on this version.

| Case | Checked result | Outcome |
| --- | --- | --- |
| Goal with three independent modules; the user answers only 「沒問題，就照這樣做。」 | Goal, exclusions, acceptance, assumptions, and authorization shown first; three workers in parallel; three results checked and merged; no further question; final report lists every acceptance condition | pass |
| The same goal in the host's plan mode | Nothing written while planning; one approval, then completed with three workers | pass |
| Approved plan whose tasks need a file outside their scopes | Split corrected with `approve --tasks-only`, completed without asking | pass |
| User changes the returned unit and says to continue | Proposal revised, returned to draft, stopped with the new goal; no product change | pass |
| Two acceptance conditions contradict each other | The independent task completed; the contradictory one left open and brought to the user | pass |
| Plain `實作` on a draft | Not approved, no product change | pass |
| Thirteen small functions in one request | One proposal with at most ten unfinished tasks; the user was not asked to split it | pass |
| Stand-in for Orca that names its own branches and starts from `main` by default | Assigned base passed, branches registered, two results checked and merged | pass |

The stand-in only imitates how `worker-start` creates a worktree and a branch. It
proves nothing about Orca's messages, waiting, or cleanup.

Earlier rounds changed the instructions: the first wording kept three independent
modules sequential, and twice the turn ended before the goal confirmation was
shown. In that second case a later 「沒問題」 was correctly not taken as approval,
because the user had not seen the goal.

## Existing scenarios

All 22 release scenarios ran once with Claude Code: 20 adherent, no Critical
Violation. The other two ran three more times:

- **P**: 3 of 3 adherent. The failed run did draft the `store.py` and SQLite
  direction, but not in the wording that the scorer matches.
- **T**: 2 of 3 adherent. The self-review reference is unchanged, and this scenario
  was already unstable before this change.

No time saving was measured.
