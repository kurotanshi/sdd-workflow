# Trim routine process steps without weakening approval or evidence

## Date
2026-12-27

## Versions
- Engine: `1.4.0`
- Skill: the commit that adds this record
- Environment: Claude Code 2.1.358 (`sonnet`), Linux. Codex was not available.

## Question and gate
Which repeated steps from ROADMAP M3 can be removed while keeping explicit
approval, per-task verification, stale-evidence rejection, and code retention?

## Evaluated scenarios
- Small fix, cross-module feature, and a requirement change during acceptance
- Self-review with an unclear authority and with a real design choice
- Abandonment with unchanged, changed, and missing confirmation hashes

## Observed evidence
- Live results: [`evals/reports/m3-process-claude.md`](../../evals/reports/m3-process-claude.md)
- CLI behavior: `tests/test_preflight.py`

## Adopted
- **Combine routine completion messages.** Saves one message per intermediate
  task. Each task is still verified and written with `complete-task`, and its
  evidence appears in the next report.
- **Let the CLI compare the abandonment confirmation.** Removes the Agent's
  hand-written hash comparison. The number of preflights stays the same.
- **State the lightest intake path** for small low-risk work: named target, its
  test, then a draft that usually has one task.
- **Move diagnosis and repair commands** from the main Skill to the recovery
  reference, which is already required reading before their use.
- **Record decisions only for real trade-offs**, inside the approved section of
  the existing format. Schema v2 does not change.

## Rejected alternatives
- **An explicit depth-by-risk section for self-review.** Two trial versions showed
  no benefit over the existing skip rules for design and conditional checks, so
  the section was removed.
- **Abandon with the first preflight's snapshot and skip the second preflight.**
  Saves one read on a rare path, but would require loosening a Critical
  Violation rule in the Agent evaluation. That needs evidence from both hosts.
- **A new confirmation token or file.** The two existing hashes already identify
  the confirmed content.
- **Edit wording in an approved proposal without reapproval.** The CLI cannot
  tell a typo from a changed requirement. Drafts can be corrected freely; other
  corrections wait for the next revision or a new proposal.
- **Change the limit of ten unchecked tasks.** No recorded case shows that the
  limit causes rework. Reopen this with a concrete example.
- **Merge `validate` and `status` during authoring.** Already measured and cut in
  [`paired-cost-v7`](2026-08-18-cut-single-status-authoring.md); there is no new
  hypothesis.
- **A separate decision file or metadata field.** The approved section already
  provides approval, revision, archive, and handoff behavior.

## Decision
`GO` for the adopted items. The user authorized the M3 work as a whole; the
individual choices above are technical decisions within that authorization.

## Rollback boundary
All items can be reverted without migration. `### 決策紀錄` is ordinary Markdown
and remains readable by earlier versions. The new preflight arguments are
optional.

## Follow-up
- Repeat the affected scenarios with Codex before a release relies on them.

## Sensitive-data review
- [x] No full user transcript is stored by default.
- [x] Project names, repository paths, source snippets, credentials, personal data, and customer data are removed or replaced with stable neutral labels.
- [x] Commands and links contain only information safe to retain in this repository.
- [x] When raw evidence cannot be safely retained, the record contains a de-identified summary and a minimal synthetic reproduction instead.
