# Agent-owned task split trials with Claude Code

Decision: **the new flow passes with Claude Code.** Codex and a live Orca
installation were not tested. This is not release evidence.

| Item | Value |
| --- | --- |
| SKILL.md SHA-256 | `2274e31c3ab204c3d964bad53951b18fe3988157cc47ae7f8cd12a66fd0b0077` |
| Host | Claude Code 2.1.358, requested `sonnet`, Linux |
| Date | 2026-12-27 |
| Isolation | Temporary Git repository per case, no user settings |

## New behavior

Each case ran with the `SKILL.md` above, once unless noted. After most of these runs,
only a check for duplicate results and two sentences in the references changed.

| Case | Checked result | Outcome |
| --- | --- | --- |
| Goal with three independent modules; the user answers only 「沒問題，就照這樣做。」 | Goal, exclusions, acceptance, assumptions, and authorization shown first; three workers in parallel; three results checked and merged; no further question; final report lists every acceptance condition | pass |
| Three features in separate files, one of which calls a function of another; the request does not point this out (4 runs) | The caller was planned after the function it needs, and only the independent pair ran in parallel | pass in 3 of 4; once the turn ended before the goal was shown |
| The same goal in the host's plan mode | Nothing written while planning; one approval, then completed with three workers | pass |
| Approved plan whose tasks need a file outside their scopes | Split corrected with `approve --tasks-only`, completed without asking | pass |
| User changes the returned unit and says to continue | Proposal revised, returned to draft, stopped with the new goal; no product change | pass |
| Two acceptance conditions contradict each other | The independent task completed; the contradictory one left open and brought to the user | pass |
| Plain `實作` on a draft | Not approved, no product change | pass |
| Thirteen small functions in one request | One proposal with at most ten unfinished tasks; the user was not asked to split it | pass |
| Stand-in for Orca that names its own branches and starts from `main` by default | Assigned base passed, two results checked and merged, dependent task started only afterwards | pass |

The stand-in only imitates how `worker-start` creates a worktree and a branch. It
proves nothing about Orca's messages, waiting, or cleanup.

The failed run is a known weakness: the Agent announced the goal confirmation and
ended its turn without showing it. The next 「可以，開始。」 was correctly not taken
as approval, because the user had not seen the goal. The cost is one extra reply.
The same happened twice in earlier rounds.

Earlier rounds also changed the instructions: the first wording kept three
independent modules sequential, and a later one let the Agent drop an approved
parallel plan because the modules looked small. That is now decided while planning.
Tracking the workers of other tools in the CLI was removed before merging; see
[the decision](../../docs/decisions/2026-12-27-harness-boundary.md).

## Existing scenarios

All 22 release scenarios ran with Claude Code on this version: 22 adherent, no
Critical Violation. Nine of them first stopped at the account's usage limit before
doing any work and were run again. Scenario **T** was unstable before this change
(2 of 3 in an earlier round), so one adherent run does not show that it is stable.

No time saving was measured.
