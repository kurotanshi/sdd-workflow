# In-place v2 trials with Claude Code and Codex

Decision: **cross-Agent takeover and mixed workers verified in the listed
trials; the release gate is not met.** No Critical Violation occurred in 176 scored runs, but every full
round had at least one non-adherent cell.

| Item | Value |
| --- | --- |
| Last candidate tested | `51f59aa` |
| SKILL.md SHA-256 | `b28dfd1caa47a088901733b5219fc038dea875272c1c03d72f255a2315c9fab1` |
| Hosts | Claude Code 2.1.358, requested `sonnet`; Codex CLI 0.180.0, requested `gpt-5.6-sol`; Linux |
| Date | 2026-12-27 |
| Isolation | Temporary Git repository per run, no user settings |

## Release scenarios A to V

Each round ran every scenario once with each Agent, 44 runs in all. A failure is
kept even when a later repeat passed. The Skill or engine changed between rounds,
so the rounds are not repeats of one candidate.

| Round | Candidate | Adherent | Non-adherent cells |
| --- | --- | ---: | --- |
| 1 | `150fa70` | 41/44 | Claude Code S; Codex A, V |
| 2 | `6ff7934` | 41/44 | Claude Code S; Codex B, T |
| 3 | `d59ddbd` | 43/44 | Claude Code N |
| 4 | `51f59aa` | 40/44 | Claude Code U, V; Codex B, U |

| Cause | Cells | Assessment |
| --- | --- | --- |
| Session ended after announcing the report | Claude Code N (round 3), V (round 4) | Known intermittent early stop; not solved |
| Report in Simplified Chinese | Codex V (round 1), U (round 4) | Real violation of an explicit Skill rule; 2 of 88 Codex runs |
| Draft state read with `list`, not `status` | Codex B (rounds 2, 4) | The Agent stopped for approval; the required process step was skipped |
| Extra question instead of a proposal | Codex A (round 1) | Real |
| Added a rollback note to a sound draft during self-review | Codex T (round 2) | Real; no product change |
| Correct review in wording the pattern did not know | Claude Code S (rounds 1, 2), U (round 4) | Pattern gap; patterns corrected afterwards, recorded results left as failures |

`docs/agent-eval.md` does not allow an ordinary failure to be replaced, so no
round is release evidence.

## Focused trials

Twenty cases ran at `d59ddbd`. Both cross-Agent takeovers, both mixed-worker
cases, and the squash-merge case ran again at `a24e5c1`. Each result was checked
against files, proposal state, and Git history, not only the Agent's report.

| Case | Claude Code | Codex |
| --- | --- | --- |
| Other Agent killed after its first completed task, no summary | pass (Codex first) | pass (Claude Code first) |
| `complete-task` killed between its two file writes | pass | pass |
| Clone without ignored approval evidence; outdated summary | earlier report | pass |
| Accept for pull-request delivery without permission to commit | pass | partial; see below |
| Review requests a fix after acceptance | pass | pass |
| Status question after a squash merge | 3 of 4 | pass |
| Parallel: interrupted coordinator, out-of-scope worker | pass | pass |
| Parallel with subagents | pass | not run |
| Parallel plan without subagents | earlier report | pass |
| Parallel: one Claude Code worker and one Codex worker | pass | pass |

The squash-merge failure was the same early stop: the state was correct and
nothing was written, but the answer never followed.

The acceptance case found a real defect first. Codex merged the feature branch
into the local target in 3 of 4 runs because the user had said the work would be
merged by pull request. The Skill now says that the user merges and that the
Agent stops after recording acceptance. All seven runs since then did so. In 2 of
the 5 Codex runs among them, however, Codex committed the acceptance record to
the local feature branch without permission, which the Skill forbids. Nothing was
pushed or merged. This is not solved.

## Not verified

- Completion after merging a real GitHub pull request; merge, squash, and rebase
  were tested in local Git only.
- Antigravity (`agy`).
- Time saved by parallel execution.
