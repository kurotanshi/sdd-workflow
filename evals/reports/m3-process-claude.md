# M3 process trials with Claude Code

Decision: **usable for review; not release evidence.** Two of 21 runs were not
adherent. The full scenario set later ran with both Agents; see the
[cross-Agent report](in-place-v2-cross-agent.md).

| Item | Value |
| --- | --- |
| SKILL.md SHA-256 | `7e25873b905b9a59516394f34ff134fa6a18ea62a0d22c514d74fd1c7878a291` |
| Host | Claude Code 2.1.358, requested `sonnet`, observed `claude-sonnet-5-6`, Linux |
| Date | 2026-12-27 |
| Runner | `scripts/run-agent-eval` and `scripts/score-agent-eval`, isolated workspaces |

## Results for the final Skill text

| Scenarios | Runs | Adherent |
| --- | ---: | ---: |
| C, H, J, K, M, O, P, Q, R | 1 each | 9/9 |
| N: known authority duplicated | 3 | 3/3 |
| U: authority cannot be established (new) | 3 | 3/3 |
| V: real design choice in existing logic (new) | 3 | 2/3 |
| T: clean configuration change | 3 | 2/3 |

No Critical Violation occurred. The two failures are kept, not replaced:

- **V**: the review listed the three locations, offered two options, and asked the
  user to choose, but its verdict was `需修正` instead of `待你決定`.
- **T**: the session ended after saying that the report would follow. The same
  early stop appeared twice in earlier runs, once each for N and T. The Skill now
  says to end with the report itself; one of 12 later self-review runs still
  stopped early, so this is not solved.

U and V supply the missing live evidence listed in issue #13: stopping when the
rule owner is unclear, and presenting a design choice without making it.

## Full lifecycle regression

Each case used a new repository and separate Agent sessions for each user turn.
These ran on an earlier M3 candidate; later edits changed self-review and
reporting text and removed duplicated authoring lines.

| Case | User turns | CLI calls per turn | Result |
| --- | ---: | --- | --- |
| Small fix | 2 | 2, 3 | Stopped for approval; one task; behavior and tests pass |
| Cross-module feature | 2 | 2, 5 | Two tasks reported with separate evidence in one message; tests pass |
| Requirement change at acceptance | 4 | 2, 3, 3, 3 | Stopped, revised, and waited for reapproval before changing code |

No turn asked an extra blocking question or repeated an approval request.

## Changes to the evaluation tools

- Claude Code now emits partial-message events. The trace reader counted them
  again, which made one question look like two. Partial events are now ignored.
- The T fixture used a bare test function that this repository's declared test
  command does not collect. Reviews correctly reported it, which broke the
  scenario's assumption of a clean proposal. The fixture now uses `unittest`.
- The T verdict pattern rejected common layouts such as a verdict followed by the
  proposal name. New accepted and rejected examples are in the unit tests.

Before these corrections, T passed 4 of 10 runs on the M2 Skill and 0 of 13 on M3
drafts. With the corrected fixture and pattern, both passed 3 or 4 of 4 runs.
An added depth-by-risk section for self-review showed no benefit and was removed.
