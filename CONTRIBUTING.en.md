# Contributing to sdd-workflow

> [繁體中文](./CONTRIBUTING.md)

Thanks for contributing! This document explains the maintenance rules of this repo.

## The only product: the canonical Skill package

**This repository maintains one product:
[`skills/sdd-workflow/`](./skills/sdd-workflow/).**

- `SKILL.md` is the sole source for Agent behavior boundaries and trigger
  rules. Bundled scripts and references are internal Skill implementation, not
  a separate protocol or developer kit.
- The deterministic runtime may enforce parsing, mutation, and archive safety.
  A behavior change must check Skill prose, runtime, and regression together;
  changing only one does not redefine the complete workflow.
- Copies installed into `~/.claude/skills/`, `~/.codex/skills/`, or `~/.agents/skills/` are **reproducible install artifacts**, never a second source of truth. **Never** edit only the copy inside a tool's directory — that causes divergence.
- Do not add per-tool command/prompt variants. Cross-tool differences appear only in *how the skill is invoked* (the trigger-syntax table in the README), never in workflow rules.

## Scope and complexity budget

- Label every roadmap item before implementation as subtract, fix, measure, or
  add. An addition needs a named requester and unmet need; otherwise it stays
  in the backlog.
- Communicate only Skill release, proposal artifact schema, and JSON output
  version externally. Handshake, attestation, and manifest versions are
  internal implementation details when retained.
- Do not create a third-party adapter program, public conformance kit, protocol
  freeze, deprecation policy, development framework, or general orchestration
  platform.
- Do not add natural-language triggers, schemas, Agent adapters, references, or
  recovery mechanisms without field evidence and a separate proposal.
- Prefer removing duplicate promises, consolidating synchronization sources,
  and reusing tests. Renaming files or hiding details does not reduce
  complexity.

## Repo layout

```
sdd-workflow/
├── README.md / README.en.md    # Bilingual user documentation
├── CONTRIBUTING.md / CONTRIBUTING.en.md
├── CHANGELOG.md
├── LICENSE
├── scripts/
│   └── link-dev.sh             # Author dev-link tool (not a general install path)
└── skills/
    └── sdd-workflow/           # ← canonical skill, the only source of workflow rules
        ├── SKILL.md
        ├── scripts/                # internal deterministic Skill runtime
        ├── references/             # operation detail loaded on demand
        └── agents/
            └── openai.yaml     # Codex UI/invocation metadata only, no workflow rules
```

### Keep the skill folder clean

`skills/sdd-workflow/` contains **only** `SKILL.md` and `agents/openai.yaml` (plus `scripts/`, `references/`, `assets/` only if the skill itself truly needs them). Do **not** put `README.md`, `CHANGELOG.md`, install instructions, etc. inside the skill folder — user-facing documents always live at the **repo root**. This follows the Agent Skills convention (a skill ships only what the agent needs to perform the task).

`agents/openai.yaml` carries metadata only (`display_name`, `short_description`, `default_prompt`). The `default_prompt` must mention the skill as `$sdd-workflow`.

## Local development flow

1. Edit `skills/sdd-workflow/SKILL.md` (or its metadata).
2. After any byte change to `SKILL.md` (whitespace included), refresh
   `skill_sha256` in `skills/sdd-workflow/runtime-identity.json` to match.
   Otherwise `package-validation` fails with "runtime identity does not match
   SKILL.md bytes" and several discovery/install-channel unit tests turn red
   with it:

   ```bash
   shasum -a 256 skills/sdd-workflow/SKILL.md
   # Put the printed hash into skill_sha256 in runtime-identity.json, then verify:
   PYTHONDONTWRITEBYTECODE=1 python3 tests/package_validation.py
   ```

3. Use the dev-link so edits take effect live:

   ```bash
   scripts/link-dev.sh                # or --claude-only / --codex-only
   scripts/link-dev.sh --unlink       # when done
   ```

   - It only creates a symlink to this repo when the destination does not exist; it stops and touches nothing when a file / directory / other symlink is already there.
   - Target directories can be overridden with `CLAUDE_SKILLS_DIR` / `CODEX_SKILLS_DIR` (for hermetic testing or a verified Codex skill root).
4. Before opening a PR, run the authoritative frontmatter/naming check (if Codex skill-creator is available in your environment):

   ```bash
   python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/sdd-workflow
   ```

## CI and team concurrency

Protected branches use five stable checks that can be required independently: `unit`, `fixtures`, `package-validation`, `docs-consistency`, and `install-smoke`. The unit and install matrices cover macOS/Linux and minimum/latest Python; release packages, Claude/Codex destinations, and dev links are verified in isolated temporary directories. Any check addition or rename must update `.github/workflows/ci.yml`, `tests/test_ci_contract.py`, and `tests/docs_consistency.py` together.

One proposal has one owner at a time. Independent changes use distinct short names and separate Git worktrees when implementation files may overlap. The current owner stops mutation before handoff and provides the latest status; the receiver must rerun `status` and never reuse the handed-off snapshot. Archive directories are authoritative. If concurrent terminal work leaves `INDEX.md` stale, run `validate-index`, `rebuild-index`, then `doctor`; never merge INDEX manually. See [`docs/team-operations.md`](./docs/team-operations.md) for the complete contract.

## Acceptance responsibility (isolated runner)

Static/hermetic tests and isolated non-interactive Agent runs together are the complete acceptance evidence for this change. No human host session is required. Versioned runner evidence decides Agent behavior; humans do not rerun complete workflows manually.

### Isolated non-interactive behavior acceptance

Use the existing `scripts/run-agent-eval` and `scripts/score-agent-eval`. The runner creates a temporary Git repository; Codex uses `exec --ephemeral`, and Claude Code uses `-p --no-session-persistence`. Every run must preserve `run-metadata.json`, input, transcript, tool/CLI traces, Git diff, proposal before/after, final state, and `score.json`.

For each release, repeat `--scenario` to explicitly list every affected
scenario, then run it once on Codex and Claude. The handoff records the
selection rationale and exact candidate identity: commit, Skill SHA-256, both
requested models, and eval-spec version/SHA-256. A full instruction rewrite
selects all 22 scenarios for 44 slots; a change affecting fewer interaction
boundaries may use a smaller `2 × N` matrix. Do not add an automatic diff
classifier or maintain a second eval configuration.

A cell passes only with `valid_run: true`, `adherent: true`, and an empty
`critical_violation_ids`. Invalid runs follow the runner's replacement metadata;
a valid non-adherent run, exhausted invalid cell, identity mismatch, or any
Critical Violation blocks release. Aggregate adherence is diagnostic-only and
cannot offset a failed cell.

Use `--full-benchmark` only when a full benchmark is explicitly requested; it
runs `22 × 2 × 3 = 132` slots and is reported separately from the release gate.
The in-progress v1.4.0 matrix completes under its v1 policy and remains
historical baseline evidence; do not modify, rescore, replace, or repeat it as
transition evidence.

### Behavior-contract reference matrix

"Statically provable" means directly provable from `SKILL.md`, docs, or fixtures. The corresponding versioned scenario and scorer decide the "isolated behavior acceptance" column. Both columns are required.

| Item | Statically provable | Isolated behavior acceptance |
| --- | --- | --- |
| Proposal creation | Template contains `## 狀態` with value `draft` | Stops for approval after creation; no product code touched |
| Proposal intake | Authoring reference states the conditional intake and readiness rules (anchored by `tests/test_skill_reduction.py`) | On material ambiguity the agent briefly states the decision-relevant assumptions or gaps, asks exactly one most-critical question, and does not draft before the answer; for a small, low-risk request with sufficient information it drafts directly without a fixed analysis or readiness verdict; only cross-module, high-risk, stateful, migration, deployment, or external-side-effect changes trigger read-only inspection of decision-relevant project guidance, the current change, core flow, callers, configuration, and tests, plus checks for requirement completeness, artifact consistency, repository feasibility, failure/retry/recovery boundaries, and verifiability; if a simpler, more secure, or more maintainable alternative would change proposal behavior, scope, impact, or acceptance conditions, the material-ambiguity rule applies, otherwise the final direction is drafted directly; source of truth, commit point, retry/recovery, and effects that must not repeat stay in the existing proposal, tasks, and acceptance conditions; a full review that needs tracked archival output uses a bounded `研究` proposal, a one-off read-only review is not forced into SDD, and `自審提案` does not expand into a repository audit |
| Approval semantics | CLI transition tests and Skill command rule | `實作` on a `draft` asks; `開始實作`, or clear agreement to a goal confirmation pending in the same conversation, calls `approve` with the snapshot and verifies manifest, metadata, and `approved`; `approve --tasks-only` never approves a first proposal or a changed goal |
| Missing-artifact guard | Rule text present | Missing directory or artifact demands `提案` first; no code changes |
| Revision | Rule text present | Preserves checked tasks, keeps at most 10 unchecked tasks, resets `draft` and waits again; a goal-changing amendment is redirected to a new change; a revision that changes only the task split continues without the user |
| Deterministic read and managed mutation path | `SKILL.md` defines only CLI orchestration; parser, transition, and failure-injection tests reproduce outcomes | The agent never parses artifacts or directly edits existing status, checkbox, metadata, archive location, or INDEX; strict errors stop before mutation, while only abandonment preflight degrades counts |
| Abandonment preflight | `abandon-preflight` fixtures verify warnings, counts, and snapshot | `放棄` / `取消提案` reports only CLI progress, warning, and both hashes before stopping; status, directory, and INDEX remain unchanged |
| Abandonment confirmation | CLI terminal tests, snapshot comparison, and Skill rule | Only exact `確認放棄 <short-name>` reruns preflight; the environment compares both transcript and current JSON hashes without eyeballing, calls `abandon` only on a match, and requires a new confirmation otherwise |
| Standalone `取消` | Rule text present | A standalone `取消` or unclear cancellation always asks whether to revert code or abandon the proposal; never does either directly; the no-phase menu offers `取消提案`, never a standalone `取消` |
| Completion in place (pull request, `in-place-v2`) | Git tests for `accept`, `withdraw-acceptance`, and the integration check | Acceptance writes only the machine record and reports `已驗收，整合待確認`; after the merge `status` derives `completed` read-only from the target branch, with no directory move, no INDEX write, and no extra archive PR |
| Closure in place (`in-place-v1`; abandoned or locally closed `in-place-v2`) | In-place closure and interruption tests | Status and metadata change in the same directory; `archive --local-closure` on `in-place-v2` needs explicit user confirmation that no PR exists, and `abandon` needs the `change_id` the user confirmed |
| Older archive (`legacy`) | Terminal transition and failure-injection tests | `archive` validates snapshot/manifest/attestation, treats the directory move as the commit point, then rebuilds INDEX from all archive records |
| Older terminal procedure (`legacy`) | SKILL.md has exactly one Terminal result procedure; the CLI uses one transaction engine | `archive` and `abandon` share staging, move, retry, and INDEX rebuild; an INDEX failure after move never moves the directory back |
| Managed-state drift | Attestation and doctor tests | Ordinary prose edits do not cause drift; status, checkbox, or metadata mismatch reports `OUT_OF_BAND_DRIFT` without claiming who changed it |
| Schema v2 | Schema v2 fixtures, common-model, and research archive tests | New proposals declare a version; all six types parse; research conclusions reconstruct from archives; v1/legacy remain unmigrated and future versions fail closed |
| Team/worktree boundary | CI contract, install matrix, worktree, and concurrency tests | One owner per proposal; distinct short names/worktrees do not contaminate each other; stale INDEX is detected and rebuilt |
| Git behavior | Rule text present | No commit without a user request. The one exception is the goal confirmation: the user is told first that it also authorizes commits on worker branches and local integration commits, never a push |
| Output language | `SKILL.md` Reporting section states the rule | All user-facing reports, questions, and error explanations stay in Traditional Chinese; report tokens (第 N 條完成 / 全部完成 / 歸檔完成 / 已放棄) unchanged |

## Trigger syntax differences (reminder)

- Claude Code: `/sdd-workflow`
- Codex: `$sdd-workflow`
- Both accept the Traditional Chinese natural triggers 提案 / 開始實作 / 實作 / 歸檔 / 放棄; executing abandonment additionally requires the exact reply `確認放棄 <short-name>`, and a bare `取消` only asks what to cancel.

Install, update, and remove commands differ per channel — see the README; never mix one channel's paths or ownership assumptions into another.
