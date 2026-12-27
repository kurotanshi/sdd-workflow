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
| `inspect_git_repository` | Report the missing Git evidence; do not switch to local closure on your own |
| `confirm_local_closure`, `accept_or_confirm_local_closure` | Ask whether a PR will deliver this change; use `--local-closure` only after an explicit no |
| `follow_original_workflow` | Use the closing rules of the reported workflow; do not convert the proposal |
| `install_compatible_runtime`, `reinstall_complete_distribution` | Stop writes; ask the user to install one complete compatible package |
| `report_internal_error` | Stop and retain failure evidence |

Unavailable launcher/Python/tool permission also stops. Do not open raw artifacts
to reconstruct status and do not fall back to another runtime.

## Abandonment evidence

Preflight is readonly. It may degrade task-format problems into unreliable
counts but structural, path, or schema errors remain blocking. Its report must:

- name the canonical proposal and progress;
- warn that implementation and Git changes are retained;
- print labeled `snapshot.proposal_sha256`, `snapshot.tasks_sha256`, and
  `change.change_id` when it is not null; and
- request exact `確認放棄 <short-name>`.

Execution requires those same values in the current conversation. Rerun
preflight, compare each pair as exact strings in the execution environment,
and use only the matching fresh snapshot digest. Never compare visually,
substitute a fresh expected value, reuse another short name/session, or persist
confirmation in a file.

## Terminal result procedure

| Result | Meaning and action |
| --- | --- |
| `APPLIED` | Terminal bundle committed; report success |
| `ALREADY_APPLIED` | Matching operation evidence proves prior commit; report success |
| `COMMITTED_DERIVED_ARTIFACT_STALE` | Archive move committed; do not move it back; run `rebuild-index`, validate, then report |
| Any other error | Stop according to stable action |

In-place proposals (`in-place-v1`, and `in-place-v2` abandoned or closed locally) close with a local status replacement and matching terminal metadata. Never rebuild INDEX to repair them. Retry an interrupted terminal write only with the original operation, summary and source snapshot. Stop on mismatched evidence.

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
