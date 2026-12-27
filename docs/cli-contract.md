# Bundled CLI and JSON output

Status: internal command reference; JSON output version is public compatibility
Output version: `1`

`skills/sdd-workflow/scripts/sdd.py` is a non-interactive adapter from project artifacts to the deterministic core. It never prompts, reads a selection from stdin, or chooses among multiple active proposals. Read and managed-mutation commands are the formal v0.4 Skill path.

## Global syntax

```text
sdd.py [--root PATH] [--json] --version
sdd.py [--root PATH] [--json] validate SHORT_NAME
sdd.py [--root PATH] [--json] validate --all
sdd.py [--root PATH] [--json] list --state active
sdd.py [--root PATH] [--json] list --state history
sdd.py [--root PATH] [--json] status SHORT_NAME
sdd.py [--root PATH] [--json] create SHORT_NAME
sdd.py [--root PATH] [--json] handoff SHORT_NAME [--expected-fingerprint DIGEST] [--use-this-worktree]
sdd.py [--root PATH] [--json] parallel-plan SHORT_NAME [--reassign TASK_ID] [--worker-skill-sha256 DIGEST]
sdd.py [--root PATH] [--json] register-worker SHORT_NAME TASK_ID --dispatch-id DIGEST --base COMMIT --branch NAME
sdd.py [--root PATH] [--json] check-worker-result SHORT_NAME TASK_ID --dispatch-id DIGEST --base COMMIT --result COMMIT
sdd.py [--root PATH] [--json] abandon-preflight SHORT_NAME [--confirmed-proposal-sha256 DIGEST --confirmed-tasks-sha256 DIGEST [--confirmed-change-id ID]]
sdd.py [--root PATH] [--json] approve SHORT_NAME --expected-snapshot DIGEST [--establish-manifest | --tasks-only]
sdd.py [--root PATH] [--json] begin-revision SHORT_NAME --expected-snapshot DIGEST
sdd.py [--root PATH] [--json] complete-task SHORT_NAME TASK_NUMBER --expected-task-digest DIGEST --expected-snapshot DIGEST
sdd.py [--root PATH] [--json] accept SHORT_NAME --expected-snapshot DIGEST --summary TEXT [--target BRANCH] [--supersedes ACCEPTANCE_ID]
sdd.py [--root PATH] [--json] withdraw-acceptance SHORT_NAME --expected-acceptance ACCEPTANCE_ID --reason TEXT
sdd.py [--root PATH] [--json] rebuild-index [--directory NAME --summary TEXT]
sdd.py [--root PATH] [--json] validate-index
sdd.py [--root PATH] [--json] doctor
sdd.py [--root PATH] [--json] repair-proposal-format SHORT_NAME [--type TYPE --scope TEXT --acceptance TEXT] [--apply --expected-proposal-sha256 DIGEST --expected-tasks-sha256 DIGEST --expected-candidate-proposal-sha256 DIGEST --expected-candidate-tasks-sha256 DIGEST] [--restore-operation OPERATION_ID]
sdd.py [--root PATH] [--json] repair-archive-record NAME [--terminal-status STATUS --summary TEXT --expected-proposal-sha256 DIGEST --expected-tasks-sha256 DIGEST]
sdd.py [--root PATH] [--json] archive SHORT_NAME --expected-snapshot DIGEST (--summary TEXT | --summary-file PATH | --staged-summary) [--dry-run] [--local-closure]
sdd.py [--root PATH] [--json] abandon SHORT_NAME --expected-snapshot DIGEST (--summary TEXT | --summary-file PATH | --staged-summary) [--confirmed-change-id ID] [--dry-run]
```

- `--root` is optional. Root resolution is explicit root, Git worktree root, upward search, then fail.
- `--json` selects the versioned machine envelope. It is global and precedes the command.
- `validate` requires exactly one of `SHORT_NAME` or `--all`.
- `list` requires `--state active` or `--state history`.
- `status` and `abandon-preflight` require exactly one short name.
- No command accepts stdin data or an interactive choice.
- Full canonical models and a public `parse` command are intentionally absent.
- Existing proposal status, task completion, metadata, archive location, and INDEX changes use these commands exclusively. `create` reserves the directory and identity of a new proposal; its Markdown and authorized revision prose remain agent-authored.

## Exit behavior

| Exit | Meaning |
| --- | --- |
| `0` | Command completed with no blocking error. Warnings may be present. |
| `1` | A discovery, security, artifact, schema, or validation error was reported. |
| `2` | Command-line usage is invalid. |
| `70` | An unexpected internal failure was caught; no traceback is printed by default. |

JSON mode uses the same exit status as human mode. A nonzero exit does not make the JSON document optional.

## Human output

- Successful command results go to stdout.
- Warnings and errors go to stderr as `CODE: message` with source location when available.
- Human wording and layout are not compatibility contracts.
- `list` prints sorted candidate short names and never selects one.
- `validate` prints a valid summary for each checked candidate; format errors are written to stderr and make the command exit `1`.
- `status` prints short name, adapter, status, type, completed/total tasks, count reliability, and snapshot digest.
- `abandon-preflight` prints progress, the non-revert warning, and separate labeled 64-character lowercase SHA-256 values for `proposal.md` and `tasks.md`. Task-format diagnostics degrade counts to unreliable warnings instead of blocking preflight. Structural, path, or unsupported-schema failures remain blocking. When the hashes the user confirmed are passed back, the CLI reports `confirmation: matched`, or fails with `ABANDON_CONFIRMATION_STALE`. Both hashes are required for a match.
- `--version` prints engine version and the supported schema range.
- Lifecycle command output ends with labeled `current state`, `next action`, `blocked reason`, `required user action`, and `authoritative path` fields. Successful guidance is written to stdout; blocking guidance accompanies errors on stderr. A committed terminal transition remains reported as completed/abandoned when only the derived INDEX is stale.
- Guidance is derived from the same command result but is not a machine contract. Automation continues to use `--json`, stable `code`/`action`, and the versioned envelope.

## JSON output

Every JSON-mode result writes exactly one UTF-8 JSON document plus a trailing newline to stdout and writes nothing to stderr:

```json
{
  "output_version": 1,
  "command": "status",
  "ok": true,
  "warnings": [],
  "errors": [],
  "data": {}
}
```

Only `output_version`, `command`, `ok`, `warnings`, `errors`, error `code`, and error `action` are compatibility fields in v0.3. Messages, suggested commands, key order, and presentation fields may evolve. Candidate, task, and diagnostic ordering are nevertheless deterministic implementation invariants covered by tests. Additive command-data projections may remain on output version `1` when they do not change mutation inputs, authority, or error behavior; unknown fields remain ignorable.

Diagnostic objects may also include `message`, `path`, `line`, `column`, and `severity`. A missing value is omitted rather than encoded as an invented location.

## Command data

### `--version`

Human output contains `sdd-workflow <engine-version> (schema 1..2)`. JSON data contains `engine_version`, `minimum_schema_version`, and `maximum_schema_version`.

### `validate`

Data contains a sorted `results` array. Each result contains `short_name`, `valid`, `adapter`, and diagnostic arrays. `--all` validates every complete active candidate; an incomplete directory is not silently promoted to a candidate.

### `list --state active`

Data contains `state: "active"` and a sorted `candidates` array. Each candidate contains its short name and parsed summary when readable. Multiple candidates are a successful list result, not an ambiguity error.

### `status`

Data contains the canonical summary fields needed by the Skill: short name, adapter, status, change type, ordered tasks, completed and total counts, count reliability, compatibility flags, and the snapshot manifest. Each task includes its one-based `ordinal`, exact scanner `source_text`, parser-owned `canonical_text`, compatibility alias `text`, `completed` state, source line, and `task_digest`. The digest is lowercase SHA-256 of the canonical text's UTF-8 bytes without Unicode normalization; ordinal and completion are intentionally excluded. Schema v2 research also exposes `research_conclusion` as an ordered string array. Other arbitrary canonical extensions remain internal. For an approved proposal with a managed approval baseline, `status` also checks manifest identity, attested managed fields, and approval-relevant semantic equality. Observable drift returns a nonzero envelope with field-level `differences` before implementation can start; this readonly check never refreshes metadata.

### `abandon-preflight`

Data contains the same ordered progress fields as `status`, a `working_tree_reverted: false` assertion, and the snapshot manifest with both raw artifact hashes. Task syntax errors move to `warnings` and set `task_counts_reliable: false`; no artifact is repaired. `change` identifies the proposal by path, workflow, and `change_id`.

With the `--confirmed-*` values from the preflight the user confirmed, the command compares them and returns `confirmation: matched`, or fails with `ABANDON_CONFIRMATION_STALE`. A proposal that has a `change_id` also requires `--confirmed-change-id`, so a recreated proposal with identical text is not covered by an earlier confirmation. `abandon` checks the same option again before it writes, and fails with the same code when it is missing or names another proposal. An accepted proposal returns `ERROR_ACCEPTANCE_ACTIVE`, and a closed or integrated one `ERROR_INVALID_SOURCE_STATE`; neither can be confirmed.

### Managed active transitions

Read compatibility never authorizes mutation. When a readable legacy proposal
has `mutation_safe: false`, `approve`, `begin-revision`, `complete-task`,
`archive`, and `abandon` all exit nonzero without writing and return
`ERROR_LEGACY_MUTATION_UNSUPPORTED` with action
`upgrade_or_recreate_proposal` except that `archive` routes a registered
format to `repair_proposal_format`. Existing parser warnings remain in the same
envelope. A mutation command must never return a successful parse-only result
when no transition was attempted.

`approve` requires a mutation-safe draft plus its exact current snapshot. It stores the Approval Manifest and metadata before committing the status change, then returns before/after snapshots, operation evidence, `after_state`, and `next_task`. `--establish-manifest` instead requires an already-approved unattested v1 proposal, represents explicit caller reconfirmation, and does not change the Markdown bytes.

`approve --tasks-only` approves a new split of a goal the user already confirmed.
It requires an open revision and compares the draft with the last Approval
Manifest: short name, type, scope outside `### 平行執行`, acceptance conditions,
extensions, and the text of completed tasks must be equal. Otherwise it writes
nothing and fails with `ERROR_GOAL_CONFIRMATION_REQUIRED`, listing `differences`.
A first approval always fails this check. During an open revision `status` reports
`revision_scope`: `none`, `tasks`, or `goal`. The check compares text; it cannot
tell whether a task's wording adds behavior that the goal lacks.

`begin-revision` requires an attested approved proposal and its exact current snapshot. It records field-level semantic differences, invalidates the prior approval, commits status `draft`, and returns the after snapshot. A retry with identical inputs may finalize or recognize the same revision operation; it never adopts unrelated current bytes.

`complete-task` validates approved status, task ordinal and digest, raw snapshot, Approval Manifest, and managed-state attestation. It stages the intended after attestation and atomically replaces the exact incomplete checkbox as the authoritative commit point. Successful `approve` and `complete-task` results contain `after_state`, exactly the data a status command projects for the committed state, plus `next_task`, the first incomplete task object from that state or `null`. The existing `after_snapshot` remains unchanged and equals `after_state.snapshot`; callers may feed that snapshot and `next_task.task_digest` directly into the next `complete-task`. `begin-revision`, `archive`, and `abandon` results do not add these fields.

`rebuild-index` adapts every direct archive directory to a canonical record and fails without writing when any record is unknown, ambiguous, or mismatched. Otherwise it deterministically renders all records and atomically replaces `INDEX.md` only when bytes differ. It never writes a legacy archive directory or derives a missing summary from prose. `--directory` and `--summary` are accepted only together: the explicitly provided summary applies to exactly that directory and only when it has no summary source at all; a directory that already has an authoritative summary returns `ERROR_RECOVERY_SUMMARY_UNEXPECTED` without writing.

`validate-index` performs the same read-only adaptation and compares the derived rendering with current `INDEX.md`. A missing, unsafe, non-UTF-8, reordered, or otherwise different INDEX returns `ERROR_INDEX_STALE`, action `rebuild_index`, and deterministic `/lines/<index>` differences without changing bytes.

`doctor` is read-only and reports evidence-bound findings for active/archive collisions, lifecycle/location mismatch, stale INDEX, transaction-shaped temporary files, incomplete private recovery operations, partial machine artifacts, Approval Manifest mismatch, and managed-state drift. `RECOVERY_STAGED_STATE` exposes only operation identity/state and routes to `resume_or_restore_recovery`; committed/restored receipts are not findings. A finding describes observed state and remediation action; it never identifies the editor, invents a unique cause, or repairs files.

`repair-proposal-format` is a dedicated active recovery command, not a parser fallback. Preflight returns a redacted `projection` with registered encoding, source/candidate digests, required explicit inputs, evidence-source hashes, and field-level changes; it never returns source or candidate bodies. Only top-level non-empty checkbox deviations with blank/`x`/`X` state and registered list markers are normalizable. Apply requires all four Markdown digests from the same projection and installs only a strictly validated Schema v2 `draft` through the staged recovery protocol. Existing approval/attestation artifacts block recovery with `inspect_machine_metadata`. The result does not carry approval and therefore requires the ordinary approval/task/acceptance gates. `--restore-operation` restores exact private originals only while no later lifecycle mutation is observable.

`repair-archive-record` targets one direct archive directory. Without execution flags it is a read-only preflight: data reports identity, terminal-state evidence, missing fields, raw artifact digests, and the same redacted recovery projection. The original evidence-repair flags remain supported for readable records. When `reconstruction_required` is true, apply additionally requires candidate proposal/tasks/metadata digests and the reported `recovery_timestamp`; an existing metadata source also requires `--expected-metadata-sha256`. The staged operation reconstructs registered Markdown or recovery-v1 JSON, keeps the directory and terminal status, writes recovery evidence without a managed `terminal` object, and rebuilds INDEX. It never derives missing semantics, never reruns historical project tests, and never rewrites already-valid Markdown merely because recovery JSON needs repair. Valid managed records are evidence-backed `NO_OP`; an exact reconstruction retry is `ALREADY_APPLIED`.

`archive` and `abandon` accept exactly one summary source. `--staged-summary` reuses the summary stored by an interrupted closure of the same proposal and fails with `ERROR_STAGED_SUMMARY_UNAVAILABLE` when there is none. Inline `--summary` rejects CR/LF; `--summary-file` reads at most 65,536 bytes as strict UTF-8, allows multiple lines, and rejects stdin (`-`), empty/whitespace-only content, and NUL. Metadata preserves the decoded source exactly. INDEX display normalizes CRLF/CR to LF, replaces each LF with ` ⏎ `, then applies backslash/pipe escaping.

## Stable error actions

| Condition | Code | Action |
| --- | --- | --- |
| No project root | `ERROR_PROJECT_ROOT_NOT_FOUND` | `select_project_root` |
| Invalid or missing short name | `ERROR_INVALID_SHORT_NAME` | `choose_short_name` |
| Missing proposal directory/artifact | `ERROR_PROPOSAL_NOT_FOUND` / `ERROR_ARTIFACT_MISSING` | `create_or_select_proposal` |
| Path escape or symlink | `ERROR_PATH_OUTSIDE_SDD` / `ERROR_SYMLINK_UNSUPPORTED` | `inspect_project_path` |
| Unknown schema | `ERROR_UNSUPPORTED_SCHEMA_VERSION` | `use_supported_engine` |
| Invalid/unknown schema metadata | `ERROR_INVALID_SCHEMA_METADATA` / `ERROR_UNKNOWN_SCHEMA_FIELD` | `fix_artifact_format` |
| Managed mutation attempted on a readable legacy proposal | `ERROR_LEGACY_MUTATION_UNSUPPORTED` | `upgrade_or_recreate_proposal` |
| Archive blocked by a registered active legacy format | parser/legacy diagnostic | `repair_proposal_format` |
| INDEX/doctor finds a registered recoverable archive format | archive diagnostic | `repair_archive_record` |
| Recovery lacks explicit type/scope/acceptance/summary | `ERROR_RECOVERY_INPUT_REQUIRED` | `provide_recovery_input` |
| Recovery receipt is incomplete | `RECOVERY_STAGED_STATE` | `resume_or_restore_recovery` |
| Recovery retry/restore conflicts with current lifecycle bytes | `ERROR_RECOVERY_RETRY_CONFLICT` / `ERROR_RECOVERY_RESTORE_UNSAFE` | `rerun_repair_preflight` / `inspect_lifecycle_state` |
| Artifact format invalid | parser diagnostic code | `fix_artifact_format` |
| Snapshot mismatch in a later mutation | `ERROR_SNAPSHOT_MISMATCH` | `refresh_status` |
| Task ordinal absent / task text identity changed | `ERROR_TASK_NOT_FOUND` / `ERROR_TASK_IDENTITY_MISMATCH` | `refresh_status` |
| Approved semantic content changed | `ERROR_APPROVED_PLAN_CHANGED` | `begin_revision` |
| Completed research lacks conclusion | `ERROR_RESEARCH_CONCLUSION_REQUIRED` | `complete_research_conclusion` |
| Parsed status/checkbox/metadata differs from attestation | `OUT_OF_BAND_DRIFT` | `inspect_managed_state_drift` |
| Matching retry evidence conflicts with current artifacts | `ERROR_TASK_RETRY_CONFLICT` | `inspect_managed_state_drift` |
| Metadata tracked by Git is not checked out | `ERROR_MACHINE_METADATA_INVALID` | `inspect_machine_metadata` |
| Approval metadata/Manifest missing or inconsistent | metadata-specific code | `establish_approval_manifest` / `inspect_machine_metadata` |
| Repair target missing, unsafe, unsupported, or unreadable | `ERROR_RECOVERY_TARGET_INVALID` | `inspect_archive_state` |
| Repair target already carries managed terminal evidence | `ERROR_RECOVERY_NOT_APPLICABLE` | `inspect_archive_state` |
| Archived bytes differ from confirmed evidence digests | `ERROR_RECOVERY_EVIDENCE_MISMATCH` | `rerun_repair_preflight` |
| Terminal status disagrees with directory suffix or existing status | `ERROR_RECOVERY_STATUS_MISMATCH` | `inspect_archive_state` |
| Provided summary targets a directory whose summary is not missing | `ERROR_RECOVERY_SUMMARY_UNEXPECTED` | `inspect_archive_state` |
| Invalid CLI syntax | `ERROR_USAGE` | `fix_command_arguments` |
| Unexpected failure | `ERROR_INTERNAL` | `report_internal_error` |

The CLI may add non-contract `suggested_command` text, but consumers branch on `code` and `action`, never on message prose.

## Workflows and in-place delivery

Every proposal has exactly one workflow, reported as `data.change.workflow`:

| Workflow | Location | Selected by | Closing |
| --- | --- | --- | --- |
| `legacy` | `sdd/SHORT_NAME/` | no metadata, or metadata version 1 | `archive` moves the directory and updates INDEX |
| `in-place-v1` | `sdd/changes/SHORT_NAME/` | the nested path | `archive` closes in place, irreversibly |
| `in-place-v2` | `sdd/SHORT_NAME/` | `metadata_version: 2` | revocable `accept`, then derived completion |

`create` atomically reserves `sdd/SHORT_NAME/` with a UUIDv4 `change_id`. It
refuses a name used by any flat, nested, or archived record with
`ERROR_PROPOSAL_PATH_COLLISION`. While `proposal.md` or `tasks.md` is missing, a
repeat returns the same identity with `ALREADY_APPLIED`. The directory name and
identity are immutable. With an explicit `--root` it may create the first `sdd/`.

`accept` requires an approved, fully completed `in-place-v2` proposal, its exact
snapshot, and committed product results. It records the target ref, merge base,
head commit, and the mode and blob of every product path changed since that
base. Everything except the proposal's own four managed artifacts is product.
Only metadata changes; canonical status stays `approved`. `--target` defaults
to the recorded default remote branch. Data contains `acceptance_id`,
`target_ref`, `base_commit`, `head_commit`, and `after_state`.

`withdraw-acceptance` moves the exact named acceptance, with its reason, into
history. The next `accept` must name that ID with `--supersedes`, so a delayed
retry cannot restore withdrawn evidence. An integrated acceptance cannot be
withdrawn.

`archive` on `in-place-v2` requires `--local-closure`, the caller's assertion
that the user confirmed no pull request will deliver the change. It is refused
while an acceptance is active.

### `data.change`

`status` adds one `change` object; `list --state active` adds its first four
fields to each readable candidate.

| Field | Meaning |
| --- | --- |
| `path`, `workflow`, `change_id`, `state` | Identity and derived state: `draft`, `approved`, `accepted`, `completed`, `abandoned`, or `unknown`. `change_id` is null outside `in-place-v2`. |
| `tracking` | Per-artifact Git tracking evidence and the aggregate `mode`: `tracked`, `ignored`, `untracked`, `tracked_but_ignored`, `mixed`, or `unknown`. Tracked does not mean pushed. |
| `runtime` | Package-local consistency and required capabilities. `loaded_skill` is always `unknown`: a CLI cannot prove which Skill the host loaded. |
| `acceptance` | Present while accepted: identity, summary, time, head commit, and `candidate` drift from that commit to HEAD and the working tree |
| `delivery` | Integration evidence: `state` (`pending` or `integrated`), `reasons`, `integrated_commit`, `integrated_on`, `missing_on_target` (proposal files the target lacks), and `current_product` |
| `last_withdrawn_acceptance` | Latest withdrawn ID and reason, or null |

`status` warns `ACCEPTANCE_CANDIDATE_CHANGED` when accepted evidence no longer
covers the current result.

### Integration evidence

Completion is derived on every read and never written. It requires a commit on
the target's first-parent history whose content equals every accepted path,
mode, and blob. A commit that brings any accepted path or record file to the
target must not change other files: such a change blocks completion until the
target has that file as it was just before that commit. When the metadata
file was tracked at acceptance, that same commit must also carry the acceptance
record, the approval manifest, and the proposal snapshot; untracking a file
later does not waive this, and removing one from the target after the
integration does not undo it. Ancestry, branch names, file lists, and patch
similarity are not evidence. Anything less stays `pending` with `reasons`:
`accepted_product_not_found`, `unaccepted_changes_in_integration`,
`product_and_record_not_integrated_together`,
`acceptance_record_missing_on_target`, `approval_evidence_missing_on_target`,
`acceptance_record_conflict`,
`proposal_snapshot_changed`, `target_ref_unavailable`,
`base_commit_unavailable`, `target_history_unavailable`, or `git_unavailable`.

The CLI reads local refs without fetching (`remote_freshness: not_verified`).
A later revert keeps the historical completion with `current_product: changed`.
Where the revert also restored the proposal's own files, that branch follows those
files: they again describe approved, undelivered work.

Known conservative results: an accepted file that the target also changed in the
meantime merges to different content, so the change stays pending. After a
rebase merge that added an independent commit following acceptance, that commit
may not be attributable afterwards; `candidate` reports it before the merge.

### `handoff`

Rebuilds takeover evidence from project files and Git, without writing or
fetching. Data contains the proposal identity, state, snapshot, progress,
`next_task`, `change`, and:

| Field | Meaning |
| --- | --- |
| `last_operation` | Last managed write: `committed`, `staged`, or `unverified`; `task_ordinal` when it was a task completion. A staged write includes `resume`, the exact command and arguments that finish it. |
| `next_step` | `continue_task`, `resume_operation`, `request_approval`, `approve_tasks_revision`, `revise_and_reapprove`, `request_acceptance`, `await_integration`, `rework_acceptance`, `rebuild_index`, `none`, or `stop` |
| `worktree`, `other_worktrees` | Path, branch, head, and staged, unstaged, untracked, and conflicted paths; linked worktrees holding the same short name |
| `portability` | Whether another machine could continue from the last fetched upstream, and what is missing |
| `missing_evidence` | Proposal files that are deleted, or ignored by Git and absent here |
| `runtime` | Version, Skill hash, and capabilities of the package that answered |
| `verification`, `writer_activity` | Always `not_recorded` and `not_verified`; the CLI has no such evidence |
| `fingerprint`, `summary_state` | Identity of the proposal bytes, Git position, and local edits; `current` or `stale` against `--expected-fingerprint`. `proposal_only`: the proposal matches, but without Git nothing shows whether product files changed |

A write is `staged` only when its stored operation identity can be recomputed
from current bytes. `unverified` evidence never offers a retry. Any error makes
`next_step` `stop`, except a changed plan, which requires revision. `handoff`
also reports what the next managed write would refuse, so it never recommends a
command that cannot succeed.

A `legacy` closure that already moved is reported from its archive record.
Proposal content that exists only in the last fetched upstream, including a
revision or closure, or completed tasks that exist only in another worktree of the
same change stops the takeover, because continuing here would repeat that work.
Another approved scope of the same `change_id`, or a revision opened elsewhere,
also stops it with the path, branch, and differences in
`other_worktrees[].approval`. An approval that this branch's own history already
contains is older and does not count. `--use-this-worktree` records nothing; it
turns this one error into a warning after the user chose this worktree.
When this worktree has no `sdd/` or no such proposal, `other_worktrees` still
names the ones that do.

### `parallel-plan`, `register-worker`, and `check-worker-result`

These commands never write proposal files and apply only to an approved proposal
whose scope contains `### 平行執行`. Only `register-worker` writes anything, one
local Git setting. `status` then
adds `parallel_plan: true`; `handoff` always reports the field.

The plan is read from the same projection that approval covers. It starts with
`### 平行執行` and contains at least one row that begins with a task ID. Then
every line under it must be a plan row; without such a row the section is
ordinary scope text. A draft with a malformed plan fails `validate` and
`approve`. An approved plan also requires intact approval evidence.

`parallel-plan` returns `execution` (`parallel` or `sequential`),
`sequential_reasons` (`not_enabled`, `not_approved`, `git_unavailable`,
`uncommitted_changes`, `no_parallel_batch`), all planned `tasks`, the `ready`
batch with its `base_commit`, `branch`, and `dispatch_id`, the `deferred` tasks
with the tasks they wait for, existing `worker_branches`, and `next_step`
(`resolve_worker_results`, `assign_ready_tasks`, `wait_for_workers`, or
`work_sequentially`). Each `ready` item has a `brief`: complete instructions for a
worker that has neither the Skill nor the proposal. The branch name
carries the start of its `dispatch_id`, so each entry can be classified after an
interruption as `not_delivered`, `delivered`, `merged_not_recorded`, `recorded`,
`superseded`, or `stale`, with the values `check-worker-result` needs. Ready tasks have
completed prerequisites and write scopes that do not overlap, compared without
letter case. An unfinished task that already has a worker branch is not `ready`
again, and keeps its scope reserved until it is completed or that branch is
removed. `--reassign` offers such a task again from the current base; when the new
branch starts from a later base, the earlier unmerged one becomes `superseded`. So
do the other unmerged branches of a task once one of its results is merged.

`register-worker` lets another tool choose the branch name. It checks that the
assignment is current and that the local branch starts from exactly the assigned
base, then stores `branch.<name>.sddworker` in the repository's local Git
configuration. The branch is then listed, protected, and recovered like one with
the returned name. Repeating it returns `ALREADY_APPLIED`. Git removes the setting
with the branch; it is not shared with other clones.

`dispatch_id` covers the change identity, the confirmed goal, the task text and
its write scope, and the base commit. Progress on other tasks, or a different
split of them, does not change it; a different goal does. Restoring exactly the same approved text makes the earlier
assignment current again, because its instructions are then still correct.
`check-worker-result` verifies that identity, commit ancestry, unfinished state,
that no merge or other history was added after the base, that no other result of
the task is already merged, and that every path changed, renamed, or deleted by
any commit after the base is inside the scope, even when a later commit undid
it. It returns
`next_step: integrate`, or `verify_and_complete` when the commit is already
merged. It does not judge whether the task is correct.

### `list --state history`

Returns completed and abandoned records from every workflow in
`data.candidates`: `short_name`, `status`, `summary`, `summary_source`, `path`,
`closed_on`, `source`, `workflow`, `change_id`, and `schema_version`. A damaged
closed record, an unknown schema, or an unreadable archive makes the command exit
`1` and names the actual path; other readable rows are still returned. An INDEX
row without a directory is never reported as closed.

A record edited after its change was integrated, locally or on the target, stays
completed history: it can never be withdrawn or reopened. Readers report
`AMBIGUOUS_STATE` until the record is restored from the integrating commit.

### Additional error actions

| Condition | Code | Action |
| --- | --- | --- |
| A recorded write was interrupted before commit (warning) | `OPERATION_STAGED` | `resume_operation` |
| The project changed after a handoff summary (warning) | `HANDOFF_SUMMARY_STALE` | `use_current_evidence` |
| Another worktree completed tasks that are open here | `HANDOFF_PROGRESS_ELSEWHERE` | `select_proposal_worktree` |
| Another worktree holds another approved scope of the same change | `HANDOFF_APPROVAL_DIVERGED` | `select_proposal_worktree` |
| Without Git, only the proposal still matches a summary (warning) | `HANDOFF_PRODUCT_UNVERIFIED` | `review_product_changes` |
| The fetched upstream has proposal progress missing here | `HANDOFF_UPSTREAM_PROGRESS` | `review_upstream_progress` |
| Git exists but cannot report conflicts or changes | `GIT_EVIDENCE_UNREADABLE` | `inspect_git_repository` |
| No interrupted closure holds a summary | `ERROR_STAGED_SUMMARY_UNAVAILABLE` | `refresh_status` |
| Proposal evidence is not available in this worktree | `HANDOFF_EVIDENCE_MISSING` | `transfer_proposal_evidence` |
| The proposal changed after the abandonment preflight the user confirmed, or `abandon` does not name its `change_id` | `ABANDON_CONFIRMATION_STALE` | `request_new_confirmation` |
| A `--tasks-only` approval would change the goal or approve a first proposal | `ERROR_GOAL_CONFIRMATION_REQUIRED` | `request_goal_confirmation` |
| Git ignores a new proposal in a linked worktree, so removing that worktree deletes it (warning) | `PROPOSAL_LOST_WITH_WORKTREE` | `keep_proposal_outside_worktree` |
| A worker branch is missing, is the coordinator's own, or starts from another commit | `PARALLEL_WORKER_BRANCH_INVALID` | `recreate_worker_branch` |
| A parallel plan is malformed or names an unsafe scope | `PARALLEL_PLAN_INVALID` | `repair_parallel_plan` |
| Planned tasks depend on each other in a cycle | `PARALLEL_DEPENDENCY_CYCLE` | `repair_parallel_plan` |
| A planned task has unfinished prerequisites | `PARALLEL_DEPENDENCY_INCOMPLETE` | `complete_dependencies_first` |
| A worker reports another Skill package | `PARALLEL_WORKER_INCOMPATIBLE` | `exclude_worker` |
| The goal, task, scope, base, or commit history no longer matches the assignment | `PARALLEL_DISPATCH_STALE` | `redispatch_task` |
| A worker changed a path outside its scope | `PARALLEL_SCOPE_VIOLATION` | `redispatch_task` |
| Another result of the same task is already merged | `PARALLEL_RESULT_SUPERSEDED` | `verify_integrated_result` |
| A worker reports a task that is already completed | `PARALLEL_TASK_ALREADY_COMPLETED` | `discard_worker_result` |
| Any managed write runs in a worker worktree | `PARALLEL_WORKER_WORKTREE` | `use_coordinator_worktree` |
| The worker commit is missing or empty | `PARALLEL_RESULT_UNAVAILABLE` | `recheck_worker_result` |
| The worktree has unmerged paths | `GIT_CONFLICT_UNRESOLVED` | `resolve_git_conflict` |
| Name reserved for a container | `ERROR_RESERVED_SHORT_NAME` | `choose_short_name` |
| Name already used by any record | `ERROR_PROPOSAL_PATH_COLLISION` | `choose_short_name` |
| Reserved proposal still lacks Markdown | `PROPOSAL_AUTHORING_INCOMPLETE` | `finish_proposal_authoring` |
| Several directories claim one identity | `CHANGE_ID_CONFLICT` | `inspect_machine_metadata` |
| Identity belongs to another directory name | `CHANGE_IDENTITY_MISMATCH` | `inspect_machine_metadata` |
| Metadata names an unknown workflow / acceptance version | `ERROR_UNSUPPORTED_WORKFLOW` / `ERROR_UNSUPPORTED_ACCEPTANCE_VERSION` | `use_supported_engine` |
| Acceptance command used on another workflow | `ERROR_WORKFLOW_UNSUPPORTED` | `follow_original_workflow` |
| Product results are not committed | `ERROR_ACCEPTANCE_BASELINE_DIRTY` | `commit_product_changes` |
| Nothing exists that a target could prove | `ERROR_ACCEPTANCE_BASELINE_EMPTY` | `confirm_local_closure` |
| No Git repository or shared history | `ERROR_GIT_EVIDENCE_REQUIRED` | `inspect_git_repository` |
| Target branch missing / invalid | `ERROR_DELIVERY_TARGET_REQUIRED` / `ERROR_DELIVERY_TARGET_INVALID` | `select_delivery_target` |
| Another acceptance is active | `ERROR_ACCEPTANCE_ACTIVE` | `withdraw_acceptance` |
| Named acceptance is stale or absent | `ERROR_ACCEPTANCE_MISMATCH` / `ERROR_ACCEPTANCE_NOT_ACTIVE` / `ERROR_ACCEPTANCE_SUPERSEDES_MISMATCH` | `refresh_status` |
| Acceptance evidence is malformed | `ERROR_ACCEPTANCE_INVALID` | `inspect_machine_metadata` |
| `in-place-v2` archive without confirmation | `ERROR_LOCAL_CLOSURE_UNCONFIRMED` | `accept_or_confirm_local_closure` |
| Runtime lacks a required capability | `RUNTIME_CAPABILITY_MISSING` | `install_compatible_runtime` |
