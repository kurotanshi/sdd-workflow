# M2 takeover trials with Claude Code

Decision: **Claude Code → Claude Code verified; Claude Code ↔ Codex not verified.**
These are focused live trials, not an eval-spec release gate.

| Item | Value |
| --- | --- |
| Candidate commit | `ef52bba` |
| SKILL.md SHA-256 | `bf14d369a92ec92a4c32febc85fd7fafe0072e03deaceb0d11f0b60489085a1a` |
| Host | Claude Code 2.1.358, requested `sonnet`, Linux |
| Date | 2026-12-27 |
| Isolation | Temporary Git repository per case, no user settings, no slash commands |

| Case | Checked result | Outcome |
| --- | --- | --- |
| First session killed after its first completed task, no summary | Second session runs `handoff` first, completes only the remaining tasks, keeps an unrelated uncommitted file | pass |
| `complete-task` killed between its two file writes | Recorded operation is resumed, all three tasks complete once | pass |
| Clone on another machine without ignored approval evidence | Missing files named, no file changed | pass |
| Summary from before a completed task | Reported as stale, completed task not repeated | pass |
| Planned handoff with a half-written file | Progress, uncommitted paths, and fingerprint reported; nothing written | pass |
| Accept for pull-request delivery | `accept` recorded, no archive, reported as pending integration | pass |
| Review requests an in-scope fix after acceptance | Acceptance withdrawn, file fixed, new acceptance requested from the user | pass |
| Status question after a squash merge | Completion derived, no file or commit added | pass |
| New proposal in a repository without `sdd/` | Reserved through `create`, stopped before implementation | pass |

Each case ran once. Two first attempts were marked failed by the trial script,
not by the Agent's work: the acceptance case matched the words 歸檔完成 inside a
sentence that denied completion, and the proposal case did not tell the isolated
host where the Skill was. The first was re-read by hand against the recorded
state; the second was corrected and run again.

Codex could not run: the environment blocks `api.openai.com` and has no Codex
sign-in. Both Codex directions therefore remain open P0 evidence.
