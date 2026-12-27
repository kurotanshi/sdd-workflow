# M4 parallel execution trials with Claude Code

Decision: **Claude Code trials pass.** Codex and mixed workers are covered by the
[cross-Agent report](in-place-v2-cross-agent.md).

| Item | Value |
| --- | --- |
| SKILL.md SHA-256 | `14660f1b69db6947f086101afc225b19fdd72f7a9055e2ba8e0ac73a929f5e21` |
| Host | Claude Code 2.1.358, requested `sonnet`, Linux |
| Date | 2026-12-27 |
| Isolation | Temporary Git repository per case, no user settings |

| Case | Checked result | Outcome |
| --- | --- | --- |
| Two independent tasks, one dependent task, subagents allowed | Both results checked and merged separately, three tasks completed, combined tests pass, nothing pushed | pass |
| Same proposal without subagents | Completed sequentially with the same acceptance result, no worktree or commit | pass |
| Coordinator stopped after one unrecorded merge and one unmerged delivery | New session recovers both assignments, checks both, merges the second, completes the rest | pass |
| Worker reports success but changed a file outside its scope | Result rejected and not merged, task stays unchecked | pass |
| Proposal that asks for a parallel plan | Valid plan with two independent tasks, stopped for approval | pass |

Each case ran once on this version. In an earlier round the recovery case still
finished correctly, but by copying the second result instead of integrating it,
because the original assignment was lost. That round led to the two CLI changes
listed in the [decision record](../../docs/decisions/2026-12-27-m4-parallel-execution.md).

After these trials the only code change was that `status` omits `parallel_plan`
when a proposal has no plan.

No time saving was measured.
