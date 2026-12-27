# Runtime error and recovery reference

Read this file completely before handling any runtime error, abandonment,
terminal recovery, or doctor finding.

## Binding actions

| Action | Required behavior |
| --- | --- |
| `select_project_root`, `choose_short_name` | Ask the user for the missing choice |
| `create_or_select_proposal` | Stop; do not implicitly create/repair artifacts |
| `refresh_status` | Rerun readonly status, explain stale evidence, and stop for renewed intent |
| `begin_revision`, `begin_revision_and_reapprove` | Use the explicit revision flow |
| `request_goal_confirmation` | Show `differences` as a goal change and ask for new `開始實作`; never retry with plain `approve` on your own |
| `keep_proposal_outside_worktree` | Tell the user before this worktree is removed; move nothing by hand |
| `establish_approval_manifest` | Require explicit canonical-plan reconfirmation |
| `inspect_project_path`, `inspect_machine_metadata`, `inspect_managed_state_drift`, `inspect_archive_state` | Stop mutation and report observable evidence |
| `use_supported_engine`, `upgrade_or_recreate_proposal`, `fix_artifact_format` | Stop and describe the compatible remediation |
| `rebuild_index` | Run only after terminal evidence or doctor proves only derived INDEX is stale |
| `rerun_repair_preflight` | Rerun the readonly repair preflight and confirm its fresh evidence digests |
| `repair_proposal_format` | Run active reconstruction preflight; never edit Markdown directly |
| `repair_archive_record` | Run archive reconstruction preflight for the named directory |
| `provide_recovery_input` | Ask only for the listed non-derived values; never infer them |
| `resume_or_restore_recovery` | Report the operation ID and ask whether to resume the same evidence or explicitly restore |
| `inspect_recovery_state`, `inspect_lifecycle_state` | Stop automatic recovery; preserve private evidence and report the observed conflict |
| `finish_proposal_authoring` | A reserved proposal still lacks the named file; write it in the same directory, never recreate or delete the reservation |
| `withdraw_acceptance` | Accepted evidence no longer covers the result; withdraw with the reason, rework, and accept again |
| `commit_product_changes` | List the reported paths and ask for commit authorization; never accept uncommitted results |
| `select_delivery_target` | Pass the PR's target branch as `--target`; ask only when it is unknown |
| `inspect_git_repository` | Report the missing or unreadable Git evidence; do not switch to local closure or assume that no conflict exists |
| `confirm_local_closure`, `accept_or_confirm_local_closure` | Ask whether a PR will deliver this change; use `--local-closure` only after an explicit no |
| `follow_original_workflow` | Use the closing rules of the reported workflow; do not convert the proposal |
| `install_compatible_runtime`, `reinstall_complete_distribution` | Stop writes; ask the user to install one complete compatible package |
| `request_new_confirmation` | The confirmed proposal changed; report the new preflight and ask for a new `確認放棄 <short-name>` |
| `resume_operation` | Follow Takeover evidence below; run only the reported command and arguments |
| `select_proposal_worktree` | Another worktree has completed tasks that are open here. Continue there, or ask which copy is authoritative; never redo or copy the work |
| `review_upstream_progress` | The fetched upstream holds newer proposal progress. Report it and ask before updating this branch |
| `use_current_evidence` | Discard the older summary and continue from the current result |
| `transfer_proposal_evidence` | Stop writes; name the missing files and ask for them from the original worktree |
| `resolve_git_conflict` | Stop proposal writes until the user resolves or delegates the conflict |
| `repair_parallel_plan` | Correct the draft's `### 平行執行` lines or task IDs; an approved plan needs revision |
| `complete_dependencies_first`, `redispatch_task`, `recheck_worker_result`, `discard_worker_result`, `exclude_worker`, `use_coordinator_worktree` | Follow the problem table in the parallel execution reference |
| `correct_running_tasks` | Pass only unfinished task IDs of this plan to `--running` |
| `report_internal_error` | Stop and retain failure evidence |

Unavailable launcher/Python/tool permission also stops. Do not open raw artifacts
to reconstruct status and do not fall back to another runtime.

## Diagnosis and repair commands

```bash
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json doctor
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json rebuild-index [--directory <name> --summary <single-line>]
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json repair-proposal-format <short-name> [--type <type> --scope <text> --acceptance <text>]
python3 <skill-dir>/scripts/sdd.py --root <project-root> --json repair-archive-record <directory-name> [--terminal-status <status> --summary <single-line> --expected-proposal-sha256 <digest> --expected-tasks-sha256 <digest>]
```

## Abandonment evidence

Preflight is readonly. It may degrade task-format problems into unreliable
counts but structural, path, or schema errors remain blocking. Its report must:

- name the canonical proposal and progress;
- warn that implementation and Git changes are retained;
- print labeled `snapshot.proposal_sha256`, `snapshot.tasks_sha256`, and
  `change.change_id` when it is not null; and
- request exact `確認放棄 <short-name>`.

Execution requires those same values in the current conversation. Rerun
preflight with them as `--confirmed-proposal-sha256`,
`--confirmed-tasks-sha256`, and, for a reported ID, `--confirmed-change-id`;
the CLI compares them and refuses a changed or different proposal. Then pass
the same `--confirmed-change-id` to `abandon`, which refuses to write without it. A blocking
error means there is nothing to confirm yet; follow its action. Use only the snapshot digest returned with `confirmation: matched`.
Never substitute a fresh value, reuse another short name/session, or persist
confirmation in a file.

## Terminal result procedure

| Result | Meaning and action |
| --- | --- |
| `APPLIED` | Terminal bundle committed; report success |
| `ALREADY_APPLIED` | Matching operation evidence proves prior commit; report success |
| `COMMITTED_DERIVED_ARTIFACT_STALE` | Archive move committed; do not move it back; run `rebuild-index`, validate, then report |
| Any other error | Stop according to stable action |

In-place proposals (`in-place-v1`, and `in-place-v2` abandoned or closed locally) close with a local status replacement and matching terminal metadata. Never rebuild INDEX to repair them. Retry an interrupted terminal write only with the original operation, summary and source snapshot. Stop on mismatched evidence.

## Takeover evidence

`handoff` rebuilds state from project files and Git and writes nothing. It
cannot prove that the previous Agent stopped (`writer_activity: not_verified`).
If the user has not said so and nothing shows an interruption, ask once.
An approved proposal with no progress and no uncommitted task work is not a
takeover: implement it without asking. With `parallel_plan: true` that also
requires no `worker_branches` in `parallel-plan`: a worker may still be
running even when this worktree is clean. Inspect each such worktree first.

| `next_step` | Required behavior |
| --- | --- |
| `resume_operation` | Run `last_operation.resume` exactly: its command, the short name, then its arguments. The evidence proves an authorized write, so a failing `status` or an earlier confirmation from another conversation does not block it; `abandon` included. If it is refused, stop. Then rerun `handoff` |
| `continue_task` | Review uncommitted changes for `next_task`, verify, then continue |
| `request_approval` | Stop for `開始實作` |
| `approve_tasks_revision` | The confirmed goal is unchanged; only its split was being revised. Finish it, `validate`, run `approve --tasks-only`, and continue. If anything shows that the user had asked for a goal change, complete that revision and ask instead |
| `revise_and_reapprove` | Stop; use the explicit revision flow |
| `request_acceptance`, `await_integration`, `rework_acceptance` | Follow the acceptance rules |
| `stop` | Do not write; report every error and its action |
| `rebuild_index` | The closure is committed; only the derived INDEX is stale. Run `rebuild-index` |
| `none` | The record is closed |

`last_operation.state: committed` answers a lost response: do not repeat it.
`unverified` means the evidence conflicts; do not guess.
`summary_state: proposal_only` means no Git evidence covers product files:
compare them with the summary yourself before relying on it.

`HANDOFF_APPROVAL_DIVERGED` means another worktree holds a different approved
scope of the same change, or is revising it. Show the user each path, branch,
and `other_worktrees[].approval.differences`, and ask which one continues. Work
in that worktree; only after that choice may `handoff` there add
`--use-this-worktree`. Never choose by time or by progress. When the proposal is
not found, check `other_worktrees` before creating anything.

For another machine, `portability.other_machine: incomplete` lists what is not
shared. Only committed and pushed data can move; never copy `.sdd` files by
hand between diverged worktrees. When handing off, report in Traditional
Chinese: proposal and progress, verified and unverified work, uncommitted
paths, blockers, next step, worktree path and branch, and the fingerprint.

## Acceptance and integration evidence

`accept` changes only machine metadata; the canonical status stays `approved`.
If its response is lost, rerun `status`: a `data.change.acceptance` with the
same `summary` and `head_commit` means it was recorded. Repeating identical
arguments then returns `ALREADY_APPLIED`. After a withdrawal, an old request
is rejected until it names the withdrawn ID with `--supersedes`; read the
expected ID from `last_withdrawn_acceptance` and renew the user's acceptance
before passing it.

A pending integration is not an error. Explain each `delivery.reasons` value:

| Reason | Meaning |
| --- | --- |
| `accepted_product_not_found` | The target has no commit with exactly the accepted content: not merged, not fetched, or changed while merging |
| `unaccepted_changes_in_integration` | A commit that brought the product or its record to the target also changed files outside the acceptance, and those changes are still unresolved |
| `product_and_record_not_integrated_together` | The product and its acceptance record were each found, but never in one target version, for example after a revert |
| `approval_evidence_missing_on_target` | The target has the acceptance but not every proposal file that proves it, such as `.sdd/approval-manifest.json`; name the files in `missing_on_target` and let the user decide how to add them |
| `acceptance_record_missing_on_target`, `acceptance_record_conflict` | The tracked acceptance record is absent from, or contradicted on, the target |
| `proposal_snapshot_changed` | Proposal or tasks differ from the accepted snapshot |
| `target_ref_unavailable`, `base_commit_unavailable`, `target_history_unavailable`, `git_unavailable` | Local Git cannot prove it; ask before fetching or deepening history |

The CLI reads local refs only (`remote_freshness: not_verified`). Never
convert pending evidence into completion, withdrawal, or local closure
without the user's decision. A later revert keeps the historical completion
and reports `current_product: changed`.

## Archive authority

For legacy proposals, archive directories are terminal authority; INDEX is derived. Never create,
move, merge, overwrite, delete, or edit an archive directory or INDEX directly.
Use `doctor` when evidence is ambiguous or partial. It reports observations,
not actor or cause, and does not authorize repair unless its action proves the
documented recovery.

## Archive record recovery

When `rebuild-index` or a terminal result is blocked because an archive
directory lacks terminal records (missing terminal status, machine evidence,
or INDEX row), the only supported repair is `repair-archive-record`; manual
edits stay forbidden:

1. Run the readonly preflight `repair-archive-record <directory-name>`. Report
   its `missing` list and print both labeled `evidence` digests.
2. Stop for explicit user confirmation of the terminal status and a single-line
   summary. Never infer either from prose or history.
3. Execute with `--terminal-status`, `--summary`, and both
   `--expected-proposal-sha256` / `--expected-tasks-sha256` digests from the
   same preflight. Digest drift, a status that disagrees with the directory
   suffix, or an existing different terminal status fails closed without
   writing; follow the returned action.
4. When only the summary is missing, `rebuild-index --directory <name>
   --summary <text>` completes the derived INDEX the same way.

Repair fills only missing fields and never moves directories. Rerun
`validate-index` and `doctor` afterwards and report the result.

## Legacy format reconstruction

The normal parser never falls back to tolerant reconstruction. Use the
following procedure only when a stable action names the recovery command.

For active proposals:

1. Run `repair-proposal-format <short-name>` without `--apply`. Optional
   `--type`, `--scope`, and repeated `--acceptance` values may supply only
   fields listed in `projection.required_inputs`; they must not override
   existing evidence.
2. A `no-op` disposition succeeds without writing. A blocked registered
   format with required inputs stops for exactly those values. Any issue or
   unregistered format follows its action and is not guessed.
3. For `ready`, report the four source/candidate Markdown digests and stop for
   explicit confirmation. Apply only with `--apply` plus matching
   `--expected-proposal-sha256`, `--expected-tasks-sha256`,
   `--expected-candidate-proposal-sha256`, and
   `--expected-candidate-tasks-sha256`.
4. Require `committed: true`. The result is a Schema v2 draft and is not
   approved; wait for a new `開始實作` before implementation.

For archived records, first run `repair-archive-record <directory-name>` with
any required `--type`, `--scope`, repeated `--acceptance`, and
`--recovery-summary` inputs. Reconstruction apply uses the ordinary terminal
status, summary, and source Markdown digests plus all candidate digests and the
reported `recovery_timestamp`. If an original metadata file exists, also
confirm its `source_digests[".sdd/metadata.json"]` with
`--expected-metadata-sha256`. The operation stays in place, writes a
recovery-only JSON record, and rebuilds INDEX. It never creates managed
`terminal` evidence and never runs or requests the archived proposal's old
project tests.

Both apply paths store raw originals and candidates below target-local
`.sdd-recovery/<operation-id>/` with private permissions. Reports expose
digests and structured fields, not bodies. `RECOVERY_STAGED_STATE` means a
prior apply did not commit: repeat the same confirmed operation to resume, or
use `--restore-operation <operation-id>` explicitly. Restore is rejected once
current bytes prove a later lifecycle mutation. Do not delete recovery copies
or manufacture a replacement receipt.
