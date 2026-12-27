"""Non-interactive read-only command adapter."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Sequence, TextIO

from .diagnostics import Diagnostic, Severity
from .discovery import (
    ProjectDiscoveryError,
    ProposalPathError,
    ProposalPaths,
    IN_PLACE_WORKFLOW,
    LEGACY_WORKFLOW,
    discover_project_root,
    resolve_proposal_paths,
)
from .model import CanonicalProposal, ParseOutcome
from .parser_v1 import (
    SUPPORTED_SCHEMA_VERSIONS,
    parse_with_schema,
    select_schema_from_document,
)
from .parser_v2 import VALID_V2_CHANGE_TYPES
from .scanner import scan_tasks
from .snapshot import SnapshotManifest, build_snapshot
from .active_metadata import UNAPPROVED, ActiveMetadataError, parse_active_metadata
from .approval import (
    ApprovalManifestError,
    approval_manifest_sha256,
    compare_approval_manifests,
    parse_approval_manifest,
    project_approval_manifest,
)
from .change_record import ACTIVE, HISTORY, ChangeRecord, describe_change, scan_changes
from .creation import create_change, require_unique_identity
from .delivery import accept_change, withdraw_acceptance
from .git_state import GitEvidenceError, GitRepository, inspect_tracking, metadata_not_checked_out
from .handoff import (
    archived_change,
    fingerprint,
    inspect_operation,
    inspect_worktree,
    next_step,
    other_worktrees,
    portability,
    approval_elsewhere,
    progress_elsewhere,
    upstream_progress,
)
from .parallel import (
    check_result,
    describe_plan,
    has_plan,
    parse_plan,
    register_worker,
    require_coordinator,
    require_dependencies,
    require_same_goal,
    revision_scope,
)
from .transitions import (
    TransitionError,
    approval_started,
    approve_proposal,
    begin_revision,
    complete_task,
    load_in_place_metadata,
)
from .managed_state import ManagedStateError, compare_attested_state
from .task_identity import task_digest
from .archive_model import load_archive_records
from .archive_index import rebuild_archive_index, validate_archive_index
from .archive_recovery import (
    RepairPreflight,
    execute_archive_repair,
    preflight_archive_repair,
    recovery_action_for_archive_diagnostic,
    validate_repairable_target,
)
from .active_recovery import execute_proposal_repair, preflight_proposal_repair
from .recovery_projection import RecoveryProjection, RecoverySupplement
from .recovery_protocol import restore_staged_recovery
from .doctor import (
    collect_environment_evidence,
    diagnose_project,
    diagnose_runtime_package,
)
from .summary_input import SummaryInputError
from .summary_input import read_summary
from .terminal_transitions import (
    commit_terminal_transition,
    find_committed_terminal_retry,
    resume_staged_terminal_transition,
    validate_abandon,
    staged_summary,
    validate_archive, fixed_record, validate_attested_approval,
)
from .version import ENGINE_VERSION
from .runtime_identity import (
    CAPABILITIES,
    CLI_OUTPUT_VERSION,
    WORKFLOW_CAPABILITIES,
    runtime_handshake,
)


OUTPUT_VERSION = CLI_OUTPUT_VERSION


_ACTION_BY_CODE = {
    "ERROR_PROJECT_ROOT_NOT_FOUND": "select_project_root",
    "ERROR_INVALID_SHORT_NAME": "choose_short_name",
    "ERROR_PROPOSAL_NOT_FOUND": "create_or_select_proposal",
    "ERROR_ARTIFACT_MISSING": "create_or_select_proposal",
    "ERROR_PATH_OUTSIDE_SDD": "inspect_project_path",
    "ERROR_SYMLINK_UNSUPPORTED": "inspect_project_path",
    "ERROR_UNSUPPORTED_SCHEMA_VERSION": "use_supported_engine",
    "ERROR_LEGACY_MUTATION_UNSUPPORTED": "upgrade_or_recreate_proposal",
    "ERROR_INVALID_TASK_CHECKBOX": "repair_proposal_format",
    "ERROR_REQUIRED_SECTION_MISSING": "repair_proposal_format",
    "ERROR_ARTIFACT_ENCODING": "fix_artifact_format",
    "ERROR_USAGE": "fix_command_arguments",
    "ERROR_INTERNAL": "report_internal_error",
    "ERROR_COMMAND_NOT_READY": "upgrade_engine",
    "ERROR_INVALID_SOURCE_STATE": "refresh_status",
    "ERROR_SNAPSHOT_MISMATCH": "refresh_status",
    "ERROR_STATUS_FIELD_AMBIGUOUS": "fix_artifact_format",
    "ERROR_MACHINE_METADATA_INVALID": "inspect_machine_metadata",
    "ERROR_METADATA_STATE_MISMATCH": "inspect_machine_metadata",
}


@dataclass(frozen=True, slots=True)
class CliIssue:
    code: str
    action: str
    message: str
    severity: str
    path: str | None = None
    line: int | None = None
    column: int | None = None

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "code": self.code,
            "action": self.action,
            "message": self.message,
            "severity": self.severity,
        }
        if self.path is not None:
            value["path"] = self.path
        if self.line is not None:
            value["line"] = self.line
        if self.column is not None:
            value["column"] = self.column
        return value

    @property
    def sort_key(self) -> tuple[str, int, int, str]:
        return (
            self.path or "",
            self.line or 0,
            self.column or 0,
            self.code,
        )


@dataclass(frozen=True, slots=True)
class CommandResult:
    command: str
    data: dict[str, Any]
    warnings: tuple[CliIssue, ...] = ()
    errors: tuple[CliIssue, ...] = ()
    exit_code: int = 0

    def __post_init__(self) -> None:
        if tuple(sorted(self.warnings, key=lambda item: item.sort_key)) != self.warnings:
            raise ValueError("CLI warnings must use deterministic order")
        if tuple(sorted(self.errors, key=lambda item: item.sort_key)) != self.errors:
            raise ValueError("CLI errors must use deterministic order")

    @property
    def ok(self) -> bool:
        return not self.errors and self.exit_code == 0

    def envelope(self) -> dict[str, Any]:
        return {
            "output_version": OUTPUT_VERSION,
            "command": self.command,
            "ok": self.ok,
            "warnings": [item.to_dict() for item in self.warnings],
            "errors": [item.to_dict() for item in self.errors],
            "data": self.data,
        }


class UsageError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ParsedProposal:
    outcome: ParseOutcome
    snapshot: SnapshotManifest | None


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="sdd.py", add_help=True)
    parser.add_argument("--root")
    parser.add_argument("--json", action="store_true", dest="json_mode")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--handshake", action="store_true")
    commands = parser.add_subparsers(dest="command")

    validate = commands.add_parser("validate")
    validate_target = validate.add_mutually_exclusive_group(required=True)
    validate_target.add_argument("short_name", nargs="?")
    validate_target.add_argument("--all", action="store_true", dest="validate_all")

    list_parser = commands.add_parser("list")
    list_parser.add_argument("--state", choices=("active", "history"), required=True)

    status = commands.add_parser("status")
    status.add_argument("short_name")

    preflight = commands.add_parser("abandon-preflight")
    preflight.add_argument("short_name")
    preflight.add_argument("--confirmed-proposal-sha256")
    preflight.add_argument("--confirmed-tasks-sha256")
    preflight.add_argument("--confirmed-change-id")
    approve = commands.add_parser("approve")
    approve.add_argument("short_name")
    approve.add_argument("--expected-snapshot", required=True)
    approval = approve.add_mutually_exclusive_group()
    approval.add_argument("--establish-manifest", action="store_true")
    approval.add_argument("--tasks-only", action="store_true")
    revision = commands.add_parser("begin-revision")
    revision.add_argument("short_name")
    revision.add_argument("--expected-snapshot", required=True)
    completion = commands.add_parser("complete-task")
    completion.add_argument("short_name")
    completion.add_argument("task_number", type=int)
    completion.add_argument("--expected-task-digest", required=True)
    completion.add_argument("--expected-snapshot", required=True)
    rebuild = commands.add_parser("rebuild-index")
    rebuild.add_argument("--directory")
    rebuild.add_argument("--summary")
    commands.add_parser("validate-index")
    commands.add_parser("doctor")
    repair = commands.add_parser("repair-archive-record")
    repair.add_argument("directory_name")
    repair.add_argument("--terminal-status", choices=("completed", "abandoned"))
    repair.add_argument("--summary")
    repair.add_argument("--expected-proposal-sha256")
    repair.add_argument("--expected-tasks-sha256")
    repair.add_argument("--expected-metadata-sha256")
    repair.add_argument("--expected-candidate-proposal-sha256")
    repair.add_argument("--expected-candidate-tasks-sha256")
    repair.add_argument("--expected-candidate-metadata-sha256")
    repair.add_argument("--recovery-timestamp")
    repair.add_argument(
        "--type",
        "--change-type",
        dest="recovery_change_type",
        choices=tuple(sorted(VALID_V2_CHANGE_TYPES)),
    )
    repair.add_argument("--scope", dest="recovery_scope")
    repair.add_argument(
        "--acceptance",
        action="append",
        default=[],
        dest="recovery_acceptance_conditions",
    )
    repair.add_argument("--recovery-summary")
    repair.add_argument("--restore-operation")
    proposal_repair = commands.add_parser("repair-proposal-format")
    proposal_repair.add_argument("short_name")
    proposal_repair.add_argument(
        "--type",
        "--change-type",
        dest="change_type",
        choices=tuple(sorted(VALID_V2_CHANGE_TYPES)),
    )
    proposal_repair.add_argument("--scope")
    proposal_repair.add_argument(
        "--acceptance",
        action="append",
        default=[],
        dest="acceptance_conditions",
    )
    proposal_repair.add_argument("--apply", action="store_true")
    proposal_repair.add_argument("--expected-proposal-sha256")
    proposal_repair.add_argument("--expected-tasks-sha256")
    proposal_repair.add_argument("--expected-candidate-proposal-sha256")
    proposal_repair.add_argument("--expected-candidate-tasks-sha256")
    proposal_repair.add_argument("--restore-operation")
    for terminal_command in ("archive", "abandon"):
        terminal = commands.add_parser(terminal_command)
        terminal.add_argument("short_name")
        terminal.add_argument("--expected-snapshot", required=True)
        summary = terminal.add_mutually_exclusive_group(required=True)
        summary.add_argument("--summary")
        summary.add_argument("--summary-file")
        summary.add_argument("--staged-summary", action="store_true")
        terminal.add_argument("--dry-run", action="store_true")
        if terminal_command == "archive":
            terminal.add_argument("--local-closure", action="store_true")
        else:
            terminal.add_argument("--confirmed-change-id")
    create = commands.add_parser("create")
    create.add_argument("short_name")
    accept = commands.add_parser("accept")
    accept.add_argument("short_name")
    accept.add_argument("--expected-snapshot", required=True)
    accept.add_argument("--summary", required=True)
    accept.add_argument("--target")
    accept.add_argument("--supersedes")
    withdraw = commands.add_parser("withdraw-acceptance")
    withdraw.add_argument("short_name")
    withdraw.add_argument("--expected-acceptance", required=True)
    withdraw.add_argument("--reason", required=True)
    plan = commands.add_parser("parallel-plan")
    plan.add_argument("short_name")
    plan.add_argument("--worker-skill-sha256")
    plan.add_argument("--reassign", metavar="TASK_ID")
    register = commands.add_parser("register-worker")
    register.add_argument("short_name")
    register.add_argument("task_id")
    register.add_argument("--dispatch-id", required=True)
    register.add_argument("--base", required=True)
    register.add_argument("--branch", required=True)
    result = commands.add_parser("check-worker-result")
    result.add_argument("short_name")
    result.add_argument("task_id")
    result.add_argument("--dispatch-id", required=True)
    result.add_argument("--base", required=True)
    result.add_argument("--result", required=True)
    handoff = commands.add_parser("handoff")
    handoff.add_argument("short_name")
    handoff.add_argument("--expected-fingerprint")
    handoff.add_argument("--use-this-worktree", action="store_true")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    cwd: str | Path | None = None,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    output = sys.stdout if stdout is None else stdout
    error_output = sys.stderr if stderr is None else stderr
    json_requested = "--json" in arguments
    try:
        namespace = build_parser().parse_args(arguments)
        selectors = sum(
            (
                bool(namespace.version),
                bool(namespace.handshake),
                namespace.command is not None,
            )
        )
        if selectors != 1:
            raise UsageError(
                "exactly one command, --version, or --handshake is required"
            )
        result = execute(namespace, cwd=cwd)
    except UsageError as error:
        result = _error_result(
            "usage",
            "ERROR_USAGE",
            "fix_command_arguments",
            str(error),
            exit_code=2,
        )
    except (ProjectDiscoveryError, ProposalPathError) as error:
        result = _error_result(
            _command_hint(arguments),
            error.code,
            error.action,
            error.message,
            exit_code=1,
        )
    except UnicodeDecodeError:
        result = _error_result(
            _command_hint(arguments),
            "ERROR_ARTIFACT_ENCODING",
            "fix_artifact_format",
            "Proposal artifacts must be valid UTF-8",
            exit_code=1,
        )
    except (
        TransitionError,
        ActiveMetadataError,
        ApprovalManifestError,
        ManagedStateError,
        SummaryInputError,
    ) as error:
        result = _error_result(
            _command_hint(arguments),
            error.code,
            error.action,
            error.message,
            exit_code=1,
            data=getattr(error, "data", None),
        )
    except Exception:
        result = _error_result(
            _command_hint(arguments),
            "ERROR_INTERNAL",
            "report_internal_error",
            "Unexpected internal error",
            exit_code=70,
        )

    if json_requested:
        json.dump(
            result.envelope(),
            output,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        output.write("\n")
    else:
        _write_human(result, stdout=output, stderr=error_output)
    return result.exit_code


def execute(namespace: argparse.Namespace, *, cwd: str | Path | None) -> CommandResult:
    if namespace.handshake:
        return CommandResult(
            command="handshake",
            data=runtime_handshake(),
        )
    if namespace.version:
        return CommandResult(
            command="version",
            data={
                "engine_version": ENGINE_VERSION,
                "minimum_schema_version": min(SUPPORTED_SCHEMA_VERSIONS),
                "maximum_schema_version": max(SUPPORTED_SCHEMA_VERSIONS),
            },
        )

    if namespace.command == "create" and namespace.root is not None:
        # A first proposal may create sdd/, but only under an explicit root.
        first = (Path.cwd() if cwd is None else Path(cwd)) / namespace.root
        if first.is_dir() and not (first / "sdd").exists():
            _require_runtime_support()
            require_coordinator(first.resolve())
            return _creation_result(first.resolve(), namespace.short_name)
    try:
        root = discover_project_root(explicit_root=namespace.root, cwd=cwd)
    except ProjectDiscoveryError as error:
        start = (Path.cwd() if cwd is None else Path(cwd)) / (namespace.root or ".")
        if namespace.command != "handoff" or not start.is_dir():
            raise
        # A linked worktree may lack sdd/ while another one holds the proposal.
        return _handoff_not_found(namespace.short_name, error, start.resolve())
    if _writes(namespace):
        _require_runtime_support()
        require_coordinator(root.path)
    if namespace.command == "create":
        return _creation_result(root.path, namespace.short_name)
    if namespace.command in _PROPOSAL_MUTATIONS:
        _guard_mutation(root.path, namespace)
    if namespace.command == "status":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        return _status_result(paths, parsed)
    if namespace.command == "handoff":
        return _handoff_result(root.path, namespace)
    if namespace.command == "validate" and not namespace.validate_all:
        parsed = _parse_one(root.path, namespace.short_name)
        outcome = parsed.outcome
        result = _validation_result(namespace.short_name, outcome)
        return CommandResult(
            command="validate",
            data={
                "results": [
                    {
                        "short_name": namespace.short_name,
                        "valid": result.ok,
                        "adapter": outcome.adapter,
                    }
                ]
            },
            warnings=result.warnings,
            errors=result.errors,
            exit_code=result.exit_code,
        )
    if namespace.command == "validate" and namespace.validate_all:
        scan = scan_changes(root.path)
        results: list[dict[str, Any]] = []
        warnings, errors = _scan_issues(scan.scoped(ACTIVE))
        for record in scan.records:
            if record.closed or record.paths is None:
                continue
            paths = record.paths
            outcome = _parse_paths(paths).outcome
            item_result = _validation_result(paths.directory.name, outcome)
            results.append(
                {
                    "short_name": paths.directory.name,
                    "valid": item_result.ok,
                    "adapter": outcome.adapter,
                }
            )
            warnings.extend(item_result.warnings)
            errors.extend(item_result.errors)
        return CommandResult(
            command="validate",
            data={"results": results},
            warnings=tuple(sorted(warnings, key=lambda item: item.sort_key)),
            errors=tuple(sorted(errors, key=lambda item: item.sort_key)),
            exit_code=1 if errors else 0,
        )
    if namespace.command == "list" and namespace.state == "history":
        scan = scan_changes(root.path)
        rows = [record.history_row() for record in scan.records if record.closed]
        rows.sort(key=lambda row: (row["closed_on"] or "", row["path"]), reverse=True)
        warnings, errors = _scan_issues(scan.scoped(HISTORY))
        for record in scan.records:
            # An unreadable schema is neither resumable work nor absent history.
            if record.paths is not None and record.schema_version is None:
                errors.extend(
                    _outcome_result(
                        "list", record.short_name, _parse_paths(record.paths).outcome
                    ).errors
                )
        errors.extend(
            CliIssue(item.code, "inspect_archive_state", item.message, "error", path=item.path)
            for item in scan.archive.diagnostics
            if scan.archive.records or os.path.lexists(root.path / "sdd/archive")
        )
        return CommandResult(
            command="list", data={"state": "history", "candidates": rows},
            warnings=tuple(sorted(warnings, key=lambda issue: issue.sort_key)),
            errors=tuple(sorted(errors, key=lambda issue: issue.sort_key)),
            exit_code=1 if errors else 0,
        )
    if namespace.command == "list":
        scan = scan_changes(root.path)
        data_candidates: list[dict[str, Any]] = []
        warnings, errors = _scan_issues(scan.scoped(ACTIVE))
        for record in scan.records:
            if record.closed or record.paths is None:
                continue
            outcome = _parse_paths(record.paths).outcome
            item_result = _outcome_result("list", record.short_name, outcome)
            data_candidates.append({**item_result.data, "change": record.identity()})
            warnings.extend(item_result.warnings)
            errors.extend(item_result.errors)
        return CommandResult(
            command="list",
            data={"state": "active", "candidates": data_candidates},
            warnings=tuple(sorted(warnings, key=lambda item: item.sort_key)),
            errors=tuple(sorted(errors, key=lambda item: item.sort_key)),
            exit_code=1 if errors else 0,
        )
    if namespace.command == "abandon-preflight":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        return _preflight_result(paths, _parse_paths(paths), _confirmed(namespace))
    if namespace.command == "repair-proposal-format":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        supplement = RecoverySupplement(
            change_type=namespace.change_type,
            scope=namespace.scope,
            acceptance_conditions=tuple(namespace.acceptance_conditions),
        )
        confirmations = (
            namespace.expected_proposal_sha256,
            namespace.expected_tasks_sha256,
            namespace.expected_candidate_proposal_sha256,
            namespace.expected_candidate_tasks_sha256,
        )
        if namespace.restore_operation is not None:
            if namespace.apply or any(confirmations):
                raise UsageError(
                    "--restore-operation cannot be combined with --apply or digest confirmations"
                )
            restored = restore_staged_recovery(
                paths.directory, namespace.restore_operation
            )
            return CommandResult(
                command="repair-proposal-format",
                data={
                    "mode": "restore",
                    "short_name": namespace.short_name,
                    **restored.redacted_dict(),
                },
            )
        if not namespace.apply:
            if any(confirmations):
                raise UsageError("digest confirmations require --apply")
            projection = preflight_proposal_repair(paths, supplement=supplement)
            return _recovery_projection_result(
                "repair-proposal-format", namespace.short_name, projection
            )
        if not all(confirmations):
            raise UsageError(
                "--apply requires source and candidate proposal/tasks SHA-256 confirmations"
            )
        result = execute_proposal_repair(
            paths,
            supplement=supplement,
            expected_source_digests={
                "proposal.md": namespace.expected_proposal_sha256,
                "tasks.md": namespace.expected_tasks_sha256,
            },
            expected_candidate_digests={
                "proposal.md": namespace.expected_candidate_proposal_sha256,
                "tasks.md": namespace.expected_candidate_tasks_sha256,
            },
        )
        data: dict[str, Any] = {
            "mode": "applied",
            "short_name": namespace.short_name,
            "outcome": result.outcome,
            "projection": result.projection.redacted_dict(),
        }
        if result.protocol is not None:
            data.update(result.protocol.redacted_dict())
            data["committed"] = result.protocol.state == "committed"
        else:
            data["committed"] = False
        return CommandResult(command="repair-proposal-format", data=data)
    if namespace.command in _PARALLEL_COMMANDS:
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        require_coordinator(root.path)
        return _parallel_result(paths, namespace)
    if namespace.command == "approve":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        base = _mutation_outcome_result("approve", namespace.short_name, parsed.outcome)
        if not base.ok or parsed.outcome.model is None:
            return base
        if parsed.outcome.model.status == "draft":
            # An approval that already started, perhaps under an earlier release,
            # finishes with the meaning it started with.
            if not approval_started(paths, parsed.outcome.model):
                parse_plan(parsed.outcome.model)
            if namespace.tasks_only and parsed.snapshot.snapshot_digest == (
                namespace.expected_snapshot
            ):
                require_same_goal(paths, parsed.outcome.model)
        transition = approve_proposal(
            paths,
            parsed.outcome.model,
            parsed.snapshot,
            namespace.expected_snapshot,
            establish_manifest=namespace.establish_manifest,
        )
        return _mutation_result_with_status(
            "approve",
            paths,
            {
                "short_name": namespace.short_name,
                "applied": transition.applied,
                "result": transition.result,
                "operation_id": transition.operation_id,
                "established_manifest": namespace.establish_manifest,
                "tasks_only": namespace.tasks_only,
                "before_snapshot": transition.before_snapshot.to_dict(),
                "after_snapshot": transition.after_snapshot.to_dict(),
            },
        )
    if namespace.command == "begin-revision":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        base = _mutation_outcome_result(
            "begin-revision", namespace.short_name, parsed.outcome
        )
        if not base.ok or parsed.outcome.model is None:
            return base
        transition = begin_revision(
            paths,
            parsed.outcome.model,
            parsed.snapshot,
            namespace.expected_snapshot,
        )
        return CommandResult(
            command="begin-revision",
            data={
                "short_name": namespace.short_name,
                "applied": transition.applied,
                "operation_id": transition.operation_id,
                "before_snapshot": transition.before_snapshot.to_dict(),
                "after_snapshot": transition.after_snapshot.to_dict(),
                "differences": [item.to_dict() for item in transition.differences],
            },
        )
    if namespace.command == "complete-task":
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        base = _mutation_outcome_result(
            "complete-task", namespace.short_name, parsed.outcome
        )
        if not base.ok or parsed.outcome.model is None:
            return base
        transition = complete_task(
            paths,
            parsed.outcome.model,
            parsed.snapshot,
            namespace.expected_snapshot,
            namespace.task_number,
            namespace.expected_task_digest,
            before_write=lambda: require_dependencies(
                parse_plan(parsed.outcome.model), namespace.task_number
            ),
        )
        return _mutation_result_with_status(
            "complete-task",
            paths,
            {
                "short_name": namespace.short_name,
                "task_number": namespace.task_number,
                "applied": transition.applied,
                "result": transition.result,
                "operation_id": transition.operation_id,
                "before_snapshot": transition.before_snapshot.to_dict(),
                "after_snapshot": transition.after_snapshot.to_dict(),
            },
        )
    if namespace.command == "rebuild-index":
        archive_root = root.path / "sdd/archive"
        if (namespace.directory is None) != (namespace.summary is None):
            raise UsageError("--directory and --summary are required together")
        provided_summaries: dict[str, str] | None = None
        if namespace.directory is not None:
            validate_repairable_target(archive_root, namespace.directory)
            provided_value = read_summary(inline=namespace.summary, file_path=None)
            base = load_archive_records(archive_root)
            if namespace.directory in {
                record.directory_name for record in base.records
            }:
                raise TransitionError(
                    "ERROR_RECOVERY_SUMMARY_UNEXPECTED",
                    "inspect_archive_state",
                    "Archive directory already has an authoritative summary",
                )
            provided_summaries = {namespace.directory: provided_value}
        scan = load_archive_records(archive_root, provided_summaries)
        if scan.diagnostics:
            issues = tuple(
                CliIssue(
                    item.code,
                    recovery_action_for_archive_diagnostic(archive_root, item),
                    item.message,
                    "error",
                    path=item.path,
                )
                for item in scan.diagnostics
            )
            return CommandResult(
                command="rebuild-index",
                data={
                    "record_count": len(scan.records),
                    "diagnostics": [item.to_dict() for item in scan.diagnostics],
                },
                errors=tuple(sorted(issues, key=lambda item: item.sort_key)),
                exit_code=1,
            )
        rendered, changed, digest = rebuild_archive_index(archive_root, scan.records)
        data = {
            "record_count": len(scan.records),
            "changed": changed,
            "index_sha256": digest,
            "index_bytes": len(rendered),
        }
        if provided_summaries is not None:
            data["provided_summary_directory"] = namespace.directory
        return CommandResult(command="rebuild-index", data=data)
    if namespace.command == "validate-index":
        archive_root = root.path / "sdd/archive"
        scan = load_archive_records(archive_root)
        if scan.diagnostics:
            issues = tuple(
                CliIssue(
                    item.code,
                    recovery_action_for_archive_diagnostic(archive_root, item),
                    item.message,
                    "error",
                    path=item.path,
                )
                for item in scan.diagnostics
            )
            return CommandResult(
                command="validate-index",
                data={"diagnostics": [item.to_dict() for item in scan.diagnostics]},
                errors=tuple(sorted(issues, key=lambda item: item.sort_key)),
                exit_code=1,
            )
        differences = validate_archive_index(archive_root, scan.records)
        if differences:
            return _error_result(
                "validate-index",
                "ERROR_INDEX_STALE",
                "rebuild_index",
                "Derived archive INDEX differs from canonical records",
                exit_code=1,
                data={"differences": [item.to_dict() for item in differences]},
            )
        return CommandResult(
            command="validate-index",
            data={"record_count": len(scan.records), "valid": True},
        )
    if namespace.command == "doctor":
        findings = tuple(
            sorted(
                (*diagnose_project(root.path), *diagnose_runtime_package()),
                key=lambda item: item.sort_key,
            )
        )
        issues = tuple(
            CliIssue(
                item.code, item.action, item.message, "error", path=item.path
            )
            for item in findings
        )
        return CommandResult(
            command="doctor",
            data={
                "healthy": not findings,
                "findings": [item.to_dict() for item in findings],
                "environment": collect_environment_evidence(root.path, findings),
            },
            errors=tuple(sorted(issues, key=lambda item: item.sort_key)),
            exit_code=1 if findings else 0,
        )
    if namespace.command == "repair-archive-record":
        archive_root = root.path / "sdd/archive"
        if namespace.restore_operation is not None:
            conflicting = (
                namespace.terminal_status,
                namespace.summary,
                namespace.expected_proposal_sha256,
                namespace.expected_tasks_sha256,
                namespace.expected_metadata_sha256,
                namespace.expected_candidate_proposal_sha256,
                namespace.expected_candidate_tasks_sha256,
                namespace.expected_candidate_metadata_sha256,
                namespace.recovery_timestamp,
            )
            if any(value is not None for value in conflicting):
                raise UsageError(
                    "--restore-operation cannot be combined with repair confirmations"
                )
            target, _ = validate_repairable_target(
                archive_root, namespace.directory_name, allow_managed=True
            )
            restored = restore_staged_recovery(
                target, namespace.restore_operation
            )
            scan = load_archive_records(archive_root)
            index_rebuilt = False
            index_sha256 = None
            if not scan.diagnostics:
                _, _, index_sha256 = rebuild_archive_index(
                    archive_root, scan.records
                )
                index_rebuilt = True
            return CommandResult(
                command="repair-archive-record",
                data={
                    "mode": "restore",
                    "directory": namespace.directory_name,
                    **restored.redacted_dict(),
                    "index_rebuilt": index_rebuilt,
                    "index_sha256": index_sha256,
                    "diagnostics": [
                        item.to_dict() for item in scan.diagnostics
                    ],
                },
            )
        execute_inputs = (
            namespace.terminal_status,
            namespace.summary,
            namespace.expected_proposal_sha256,
            namespace.expected_tasks_sha256,
        )
        provided = [value is not None for value in execute_inputs]
        if not any(provided):
            if any(
                value is not None
                for value in (
                    namespace.expected_metadata_sha256,
                    namespace.expected_candidate_proposal_sha256,
                    namespace.expected_candidate_tasks_sha256,
                    namespace.expected_candidate_metadata_sha256,
                    namespace.recovery_timestamp,
                )
            ):
                raise UsageError("digest confirmations require repair execution inputs")
            preflight = preflight_archive_repair(
                archive_root,
                namespace.directory_name,
                supplement=RecoverySupplement(
                    change_type=namespace.recovery_change_type,
                    scope=namespace.recovery_scope,
                    acceptance_conditions=tuple(
                        namespace.recovery_acceptance_conditions
                    ),
                    summary=namespace.recovery_summary,
                ),
            )
            issues = tuple(
                sorted(
                    (
                        CliIssue(
                            item.code,
                            item.action,
                            item.message,
                            "error",
                        )
                        for item in preflight.projection.issues
                    ),
                    key=lambda item: item.sort_key,
                )
            )
            return CommandResult(
                command="repair-archive-record",
                data={
                    "mode": "preflight",
                    **_repair_preflight_data(archive_root, preflight),
                },
                errors=issues,
                exit_code=1 if issues else 0,
            )
        if not all(provided):
            raise UsageError(
                "repair execution requires --terminal-status, --summary, "
                "--expected-proposal-sha256, and --expected-tasks-sha256 together"
            )
        reconstruction_confirmations = (
            namespace.expected_candidate_proposal_sha256,
            namespace.expected_candidate_tasks_sha256,
            namespace.expected_candidate_metadata_sha256,
            namespace.recovery_timestamp,
        )
        if any(value is not None for value in reconstruction_confirmations) and not all(
            value is not None for value in reconstruction_confirmations
        ):
            raise UsageError(
                "archive reconstruction requires all candidate digests and "
                "--recovery-timestamp together"
            )
        summary = read_summary(inline=namespace.summary, file_path=None)
        expected_candidates = None
        if all(value is not None for value in reconstruction_confirmations):
            expected_candidates = {
                "proposal.md": namespace.expected_candidate_proposal_sha256,
                "tasks.md": namespace.expected_candidate_tasks_sha256,
                ".sdd/metadata.json": namespace.expected_candidate_metadata_sha256,
            }
        result = execute_archive_repair(
            archive_root,
            namespace.directory_name,
            terminal_status=namespace.terminal_status,
            summary=summary,
            expected_proposal_sha256=namespace.expected_proposal_sha256,
            expected_tasks_sha256=namespace.expected_tasks_sha256,
            expected_metadata_sha256=namespace.expected_metadata_sha256,
            expected_candidate_digests=expected_candidates,
            recovery_timestamp=namespace.recovery_timestamp,
            supplement=RecoverySupplement(
                change_type=namespace.recovery_change_type,
                scope=namespace.recovery_scope,
                acceptance_conditions=tuple(
                    namespace.recovery_acceptance_conditions
                ),
                summary=summary,
            ),
        )
        data = {
            "mode": "applied",
            **_repair_preflight_data(archive_root, result.preflight),
            "repaired": list(result.repaired),
            "operation_id": result.operation_id,
            "index_rebuilt": result.index_rebuilt,
            "index_sha256": result.index_sha256,
            "diagnostics": [item.to_dict() for item in result.diagnostics],
            "outcome": result.outcome,
            "committed": result.committed,
        }
        if result.diagnostics:
            issues = tuple(
                CliIssue(
                    item.code,
                    "inspect_archive_state",
                    item.message,
                    "error",
                    path=item.path,
                )
                for item in result.diagnostics
            )
            return CommandResult(
                command="repair-archive-record",
                data=data,
                errors=tuple(sorted(issues, key=lambda item: item.sort_key)),
                exit_code=1,
            )
        return CommandResult(command="repair-archive-record", data=data)
    if namespace.command == "accept":
        summary = read_summary(inline=namespace.summary, file_path=None)
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        base = _mutation_outcome_result("accept", namespace.short_name, parsed.outcome)
        if not base.ok or parsed.outcome.model is None:
            return base
        accepted = accept_change(
            paths, parsed.outcome.model, parsed.snapshot, namespace.expected_snapshot,
            summary, target=namespace.target, supersedes=namespace.supersedes,
        )
        return _acceptance_result("accept", paths, accepted)
    if namespace.command == "withdraw-acceptance":
        reason = read_summary(inline=namespace.reason, file_path=None)
        paths = resolve_proposal_paths(root.path, namespace.short_name)
        parsed = _parse_paths(paths)
        base = _mutation_outcome_result(
            "withdraw-acceptance", namespace.short_name, parsed.outcome
        )
        if not base.ok or parsed.outcome.model is None:
            return base
        if paths.workflow != IN_PLACE_WORKFLOW:
            raise TransitionError(
                "ERROR_WORKFLOW_UNSUPPORTED", "follow_original_workflow",
                f"Acceptance withdrawal does not apply to {paths.workflow} proposals",
            )
        withdrawn = withdraw_acceptance(
            paths, parsed.outcome.model, load_in_place_metadata(paths),
            namespace.expected_acceptance, reason,
        )
        return _acceptance_result("withdraw-acceptance", paths, withdrawn)
    if namespace.command in {"archive", "abandon"}:
        return _terminal_result(root.path, namespace)
    return _error_result(
        namespace.command,
        "ERROR_COMMAND_NOT_READY",
        "upgrade_engine",
        f"Command path is not implemented yet: {namespace.command}",
        exit_code=1,
    )


_PROPOSAL_MUTATIONS = frozenset({
    "approve", "begin-revision", "complete-task", "repair-proposal-format",
    "accept", "withdraw-acceptance", "archive", "abandon",
})
_ARCHIVE_MUTATIONS = frozenset({"rebuild-index", "repair-archive-record"})
_PARALLEL_COMMANDS = frozenset({"parallel-plan", "register-worker", "check-worker-result"})


def _writes(namespace: argparse.Namespace) -> bool:
    """Whether this invocation may change files, not only its command name."""

    if namespace.command == "repair-proposal-format":
        return bool(namespace.apply or namespace.restore_operation)
    if namespace.command == "repair-archive-record":
        return bool(
            namespace.restore_operation or namespace.terminal_status
            or namespace.expected_proposal_sha256
        )
    return (
        namespace.command in _PROPOSAL_MUTATIONS | _ARCHIVE_MUTATIONS | {"create", "register-worker"}
        and not getattr(namespace, "dry_run", False)
    )


def _guard_mutation(project_root: Path, namespace: argparse.Namespace) -> None:
    """Checks shared by every proposal mutation, before any command-specific one."""

    terminal = namespace.command in {"archive", "abandon"}
    try:
        paths = resolve_proposal_paths(project_root, namespace.short_name)
    except ProposalPathError:
        # A committed legacy move has no source directory; its retry path decides.
        if terminal:
            return
        raise
    local_closure = getattr(namespace, "local_closure", False)
    if paths.workflow != IN_PLACE_WORKFLOW:
        if metadata_not_checked_out(paths):
            # Without it the proposal only looks older than it is.
            raise TransitionError(
                "ERROR_MACHINE_METADATA_INVALID", "inspect_machine_metadata",
                "Git tracks this proposal's metadata but the worktree lacks it; "
                f"restore it first: {paths.relative}/.sdd/metadata.json",
            )
        if getattr(namespace, "confirmed_change_id", None) is not None:
            raise TransitionError(
                "ABANDON_CONFIRMATION_STALE", "request_new_confirmation",
                f"{namespace.short_name} has no change_id; a different proposal was confirmed",
            )
        if local_closure:
            raise UsageError(f"--local-closure applies only to {IN_PLACE_WORKFLOW} proposals")
        if not terminal and fixed_record(paths):
            raise _closed_error()
        return
    metadata = load_in_place_metadata(paths)
    require_unique_identity(paths, metadata.change_id or "")
    if namespace.command == "abandon" and namespace.confirmed_change_id != metadata.change_id:
        raise TransitionError(
            "ABANDON_CONFIRMATION_STALE", "request_new_confirmation",
            "Pass the change_id the user confirmed as --confirmed-change-id; "
            f"it does not name the current proposal {namespace.short_name}",
        )
    if namespace.command == "archive" and not local_closure:
        raise TransitionError(
            "ERROR_LOCAL_CLOSURE_UNCONFIRMED", "accept_or_confirm_local_closure",
            "Use accept for pull-request delivery; --local-closure requires explicit "
            "user confirmation that no pull request will deliver this change",
        )
    # Exact terminal retries stay available to archive and abandon.
    if not terminal and fixed_record(paths):
        raise _closed_error()


def _terminal_summary(project_root: Path, namespace: argparse.Namespace) -> str | None:
    if namespace.staged_summary:
        try:
            paths = resolve_proposal_paths(project_root, namespace.short_name)
        except ProposalPathError as error:
            if error.code != "ERROR_PROPOSAL_NOT_FOUND":
                raise
            # The directory may already have moved; its archive record then decides.
            return None
        return staged_summary(paths)
    return read_summary(inline=namespace.summary, file_path=namespace.summary_file)


def _closed_error() -> TransitionError:
    return TransitionError(
        "ERROR_INVALID_SOURCE_STATE", "inspect_machine_metadata",
        "A closed fixed proposal cannot be modified",
    )


def _runtime_support(workflow: str) -> dict[str, Any]:
    """Compare package-local evidence; the host-loaded Skill stays unknown."""

    required = WORKFLOW_CAPABILITIES[workflow]
    findings = diagnose_runtime_package()
    return {
        "package": "inconsistent" if findings else "consistent",
        "loaded_skill": "unknown",
        "required_capabilities": list(required),
        "supported": not findings and set(required) <= set(CAPABILITIES),
    }


def _require_runtime_support() -> None:
    """Apply the same package rules as discovery before any workflow write."""

    findings = diagnose_runtime_package()
    if findings:
        raise TransitionError(findings[0].code, findings[0].action, findings[0].message)


def _validation_result(short_name: str, outcome: ParseOutcome) -> CommandResult:
    result = _outcome_result("validate", short_name, outcome)
    if result.ok and outcome.model is not None and outcome.model.status == "draft":
        try:
            parse_plan(outcome.model)
        except TransitionError as error:
            return replace(result, exit_code=1, errors=(
                CliIssue(error.code, error.action, error.message, "error",
                         path=f"{short_name}/proposal.md"),
            ))
    return result


def _scan_issues(diagnostics: Any) -> tuple[list[CliIssue], list[CliIssue]]:
    issues = [
        CliIssue(item.code, item.action, item.message, item.severity, path=item.path)
        for item in diagnostics
    ]
    return (
        [item for item in issues if item.severity != "error"],
        [item for item in issues if item.severity == "error"],
    )


def _creation_result(project_root: Path, short_name: str) -> CommandResult:
    result = create_change(project_root, short_name)
    return CommandResult(
        command="create",
        data={
            "short_name": short_name,
            "result": "APPLIED" if result.applied else "ALREADY_APPLIED",
            "applied": result.applied,
            "change_id": result.change_id,
            "operation_id": result.operation_id,
            "workflow": IN_PLACE_WORKFLOW,
            "path": result.directory.relative_to(project_root).as_posix(),
            "missing_artifacts": list(result.missing_artifacts),
        },
        warnings=_retention_warning(project_root, result.directory),
    )


def _retention_warning(project_root: Path, directory: Path) -> tuple[CliIssue, ...]:
    """Removing a linked worktree silently deletes the ignored files in it."""

    try:
        repository = GitRepository(project_root)
        lost = repository.linked() and repository.ignores(directory / "proposal.md")
    except GitEvidenceError:
        return ()
    return (CliIssue(
        "PROPOSAL_LOST_WITH_WORKTREE", "keep_proposal_outside_worktree",
        "Git ignores this proposal and this is an extra worktree: "
        "removing the worktree deletes the proposal without a warning",
        "warning",
    ),) if lost else ()


def _acceptance_result(command: str, paths: ProposalPaths, result: Any) -> CommandResult:
    status = _status_result(paths, _parse_paths(paths))
    record = result.record
    return CommandResult(
        command=command,
        data={
            "short_name": paths.directory.name,
            "result": "APPLIED" if result.applied else "ALREADY_APPLIED",
            "applied": result.applied,
            "acceptance_id": result.acceptance_id,
            "target_ref": record["target_ref"],
            "base_commit": record["base_commit"],
            "head_commit": record["head_commit"],
            "after_state": status.data,
        },
        warnings=status.warnings, errors=status.errors, exit_code=status.exit_code,
    )


def _change_data(record: ChangeRecord) -> dict[str, Any]:
    assert record.paths is not None
    value = {
        **record.identity(),
        "tracking": inspect_tracking(record.paths),
        "runtime": _runtime_support(record.workflow),
    }
    metadata = record.metadata
    if metadata is not None:
        history = metadata.acceptance_history
        value["last_withdrawn_acceptance"] = (
            {
                "acceptance_id": history[-1].get("acceptance_id"),
                "reason": history[-1].get("withdrawn", {}).get("reason"),
            } if history else None
        )
        if metadata.acceptance is not None and record.delivery is not None:
            value["acceptance"] = {
                "acceptance_id": metadata.acceptance["acceptance_id"],
                "summary": metadata.acceptance["summary"],
                "accepted_at": metadata.acceptance["accepted_at"],
                "head_commit": metadata.acceptance["head_commit"],
                "candidate": record.delivery["candidate"],
            }
            value["delivery"] = record.delivery["delivery"]
    return value


def _parse_one(project_root: Path, short_name: str) -> ParsedProposal:
    paths = resolve_proposal_paths(project_root, short_name)
    return _parse_paths(paths)


def _parse_paths(paths: ProposalPaths) -> ParsedProposal:
    proposal_bytes = paths.proposal.read_bytes()
    proposal_text = proposal_bytes.decode("utf-8", errors="strict")
    short_name = paths.directory.name
    prefix = paths.directory.relative_to(paths.project_root).as_posix()
    selection = select_schema_from_document(
        proposal_text,
        path=f"{prefix}/proposal.md",
    )
    if not selection.supported:
        return ParsedProposal(
            outcome=parse_with_schema(
                short_name=short_name,
                proposal_text=proposal_text,
                task_scan=None,
                proposal_path=f"{prefix}/proposal.md",
            ),
            snapshot=None,
        )
    tasks_bytes = paths.tasks.read_bytes()
    tasks_text = tasks_bytes.decode("utf-8", errors="strict")
    task_scan = scan_tasks(tasks_text, path=f"{prefix}/tasks.md")
    outcome = parse_with_schema(
        short_name=short_name,
        proposal_text=proposal_text,
        task_scan=task_scan,
        proposal_path=f"{prefix}/proposal.md",
    )
    return ParsedProposal(
        outcome=outcome,
        snapshot=build_snapshot(proposal_bytes, tasks_bytes),
    )


def _outcome_result(
    command: str,
    short_name: str,
    outcome: ParseOutcome,
    *,
    snapshot: SnapshotManifest | None = None,
) -> CommandResult:
    warnings: list[CliIssue] = []
    errors: list[CliIssue] = []
    for diagnostic in outcome.diagnostics:
        issue = _issue_from_diagnostic(diagnostic)
        (errors if diagnostic.severity is Severity.ERROR else warnings).append(issue)

    data: dict[str, Any] = {
        "short_name": short_name,
        "adapter": outcome.adapter,
        "readable": outcome.readable,
        "mutation_safe": outcome.mutation_safe,
        "task_counts_reliable": outcome.task_counts_reliable,
        "abandonment_readable": outcome.abandonment_readable,
    }
    if outcome.model is not None:
        data.update(
            {
                "status": outcome.model.status,
                "change_type": outcome.model.change_type,
                "tasks": [
                    {
                        "ordinal": task.ordinal,
                        "text": task.text,
                        "source_text": task.source_text,
                        "canonical_text": task.text,
                        "task_digest": task_digest(task.text),
                        "completed": task.completed,
                        "source_line": task.source_line,
                    }
                    for task in outcome.model.tasks
                ],
                "task_count": len(outcome.model.tasks),
                "completed_count": sum(task.completed for task in outcome.model.tasks),
                "acceptance_conditions": list(outcome.model.acceptance_conditions),
            }
        )
        if outcome.model.change_type == "研究":
            for extension in outcome.model.extensions:
                if extension.namespace == "sdd.research.conclusion":
                    data["research_conclusion"] = list(extension.value["items"])
                    break
    if snapshot is not None:
        data["snapshot"] = snapshot.to_dict()
    return CommandResult(
        command=command,
        data=data,
        warnings=tuple(warnings),
        errors=tuple(errors),
        exit_code=1 if errors else 0,
    )


def _mutation_outcome_result(
    command: str,
    short_name: str,
    outcome: ParseOutcome,
) -> CommandResult:
    base = _outcome_result(command, short_name, outcome)
    if not base.ok or outcome.mutation_safe:
        return base
    code = outcome.mutation_block_code or "ERROR_INVALID_SOURCE_STATE"
    issue = CliIssue(
        code=code,
        action=(
            "repair_proposal_format"
            if command == "archive" and code == "ERROR_LEGACY_MUTATION_UNSUPPORTED"
            else _ACTION_BY_CODE[code]
        ),
        message=(
            "Proposal artifact is readable but does not support managed mutation"
            if outcome.mutation_block_code is not None
            else "Proposal is not in a mutation-safe source state"
        ),
        severity="error",
    )
    return CommandResult(
        command=command,
        data=base.data,
        warnings=base.warnings,
        errors=(issue,),
        exit_code=1,
    )


def _status_result(paths: ProposalPaths, parsed: ParsedProposal) -> CommandResult:
    """Project status and fail closed when an active approval is observably invalid."""

    base = _outcome_result(
        "status",
        paths.directory.name,
        parsed.outcome,
        snapshot=parsed.snapshot,
    )
    model = parsed.outcome.model
    record = describe_change(paths)
    base.data["change"] = _change_data(record)
    if has_plan(model):
        base.data["parallel_plan"] = True
    changed = revision_scope(paths, model) if model is not None else None
    if changed is not None:
        base.data["revision_scope"] = changed
    if paths.in_place:
        base.data.update(workflow=paths.workflow, path=paths.relative)
        if record.closed:
            base.data.update(summary=record.summary, closed_on=record.closed_on)
    if record.state == "accepted" and record.delivery is not None:
        if record.delivery["candidate"]["state"] == "changed":
            base = replace(base, warnings=(*base.warnings, CliIssue(
                "ACCEPTANCE_CANDIDATE_CHANGED", "withdraw_acceptance",
                "Product or proposal content differs from the accepted baseline; "
                "earlier acceptance and review evidence do not cover it",
                "warning",
            )))
    if not base.ok or model is None or model.status != "approved":
        return base

    machine = paths.directory / ".sdd"
    manifest_path = machine / "approval-manifest.json"
    metadata_path = machine / "metadata.json"
    present = (manifest_path.is_file(), metadata_path.is_file())
    # An existing legacy approved proposal can still be inspected before the
    # caller explicitly establishes its first managed approval baseline.
    if present == (False, False):
        return base
    if (
        present[0] != present[1]
        or machine.is_symlink()
        or manifest_path.is_symlink()
        or metadata_path.is_symlink()
    ):
        raise TransitionError(
            "ERROR_APPROVAL_MANIFEST_REQUIRED",
            "establish_approval_manifest",
            "Approved proposal has no valid machine approval baseline",
        )

    manifest_bytes = manifest_path.read_bytes()
    manifest = parse_approval_manifest(manifest_bytes)
    metadata = parse_active_metadata(metadata_path.read_bytes())
    if approval_manifest_sha256(manifest_bytes) != metadata.manifest_sha256:
        raise TransitionError(
            "ERROR_APPROVAL_MANIFEST_IDENTITY_MISMATCH",
            "inspect_machine_metadata",
            "Approval Manifest bytes do not match active metadata identity",
        )
    if metadata.approval_state != "active" or metadata.revision is not None:
        raise TransitionError(
            "ERROR_METADATA_STATE_MISMATCH",
            "inspect_machine_metadata",
            "Approved status requires active approval metadata without a revision marker",
        )

    if metadata.attestation is not None:
        drift = compare_attested_state(metadata.attestation, model, metadata)
        if drift:
            issue = CliIssue(
                code="OUT_OF_BAND_DRIFT",
                action="inspect_managed_state_drift",
                message=(
                    "Current managed fields differ from the last attested state; "
                    "the editor or cause is unknown"
                ),
                severity="error",
            )
            return CommandResult(
                command="status",
                data={
                    **base.data,
                    "differences": [item.to_dict() for item in drift],
                },
                warnings=base.warnings,
                errors=(issue,),
                exit_code=1,
            )

    current_manifest = project_approval_manifest(
        model,
        approval_model_version=manifest.approval_model_version,
    )
    differences = compare_approval_manifests(manifest, current_manifest)
    if not differences:
        return base
    issue = CliIssue(
        code="ERROR_APPROVED_PLAN_CHANGED",
        action="begin_revision",
        message="Current approval-relevant content differs from the Approval Manifest",
        severity="error",
    )
    return CommandResult(
        command="status",
        data={
            **base.data,
            "differences": [item.to_dict() for item in differences],
        },
        warnings=base.warnings,
        errors=(issue,),
        exit_code=1,
    )


# A proven staged write explains these observations; its exact retry resolves them.
_STAGED_WRITE_CODES = frozenset({
    "AMBIGUOUS_STATE", "ERROR_METADATA_STATE_MISMATCH", "OUT_OF_BAND_DRIFT",
})


def _parallel_result(paths: ProposalPaths, namespace: argparse.Namespace) -> CommandResult:
    """Plans, worker registration, and result checks; progress still uses complete-task."""

    parsed = _parse_paths(paths)
    status = _status_result(paths, parsed)
    model = parsed.outcome.model
    if not status.ok or model is None:
        return replace(status, command=namespace.command)
    plan = parse_plan(model)
    if plan is not None and model.status == "approved":
        validate_attested_approval(paths, model)
    if namespace.command == "register-worker":
        return CommandResult(command=namespace.command, data=register_worker(
            paths, model, plan, task_id=namespace.task_id, dispatch=namespace.dispatch_id,
            base=namespace.base, branch=namespace.branch,
        ))
    if namespace.command == "check-worker-result":
        data = check_result(
            paths, model, plan, task_id=namespace.task_id, dispatch=namespace.dispatch_id,
            base=namespace.base, result=namespace.result,
        )
        return CommandResult(command=namespace.command, data=data)
    handshake = runtime_handshake()
    if namespace.worker_skill_sha256 not in {None, handshake["skill_sha256"]}:
        raise TransitionError(
            "PARALLEL_WORKER_INCOMPATIBLE", "exclude_worker",
            "The worker uses a different Skill package",
        )
    return CommandResult(command=namespace.command, data={
        **describe_plan(paths, model, plan, reassign=namespace.reassign),
        "required_worker_skill_sha256": handshake["skill_sha256"],
    })


def _handoff_not_found(
    short_name: str, error: ProposalPathError | ProjectDiscoveryError, project_root: Path
) -> CommandResult:
    """Look for a closure that already moved, then for other worktrees."""

    data: dict[str, Any] = {
        "short_name": short_name, "next_step": "stop",
        "other_worktrees": other_worktrees(project_root, short_name),
    }
    if error.code == "ERROR_PROPOSAL_NOT_FOUND":
        record, archived, stale = archived_change(project_root, short_name)
        data["archived_paths"] = archived
        if record is not None:
            data.update(
                path=archived[0], workflow="legacy", state=record.terminal_status,
                summary=record.summary, closed_on=record.archive_date,
                next_step="rebuild_index" if stale else "none",
            )
            return CommandResult(command="handoff", data=data, warnings=(CliIssue(
                "ERROR_INDEX_STALE", "rebuild_index",
                "The closure is committed but the derived INDEX is stale", "warning",
            ),) if stale else ())
    return _error_result(
        "handoff", error.code, error.action, error.message, exit_code=1, data=data
    )


def _handoff_write_blocker(
    paths: ProposalPaths, outcome: ParseOutcome, state: str, operation: dict[str, Any] | None
) -> CliIssue | None:
    """Name what the next managed write would refuse, before suggesting it."""

    if operation is not None and operation["state"] == "staged":
        return None
    if state in {"completed", "abandoned"}:
        return None
    if outcome.mutation_block_code is not None:
        code = outcome.mutation_block_code
        return CliIssue(
            code, _ACTION_BY_CODE[code],
            "This proposal is readable but does not support managed changes", "error",
        )
    invalid = _validation_result(paths.directory.name, outcome).errors
    if invalid and not (outcome.model is not None and approval_started(paths, outcome.model)):
        return invalid[0]
    if outcome.model is not None and outcome.model.status in {"completed", "abandoned"}:
        return CliIssue(
            "AMBIGUOUS_STATE", "inspect_archive_state",
            "A terminal status remains in the active location without matching evidence", "error",
        )
    machine = paths.directory / ".sdd"
    if state == "approved" and not any(
        (machine / name).is_file() for name in ("approval-manifest.json", "metadata.json")
    ):
        return CliIssue(
            "ERROR_APPROVAL_MANIFEST_REQUIRED", "establish_approval_manifest",
            "Approved proposal has no machine approval baseline", "error",
        )
    return None


def _handoff_result(project_root: Path, namespace: argparse.Namespace) -> CommandResult:
    """Rebuild takeover evidence; never writes and never trusts a prior summary."""

    short_name, expected_fingerprint = namespace.short_name, namespace.expected_fingerprint
    try:
        paths = resolve_proposal_paths(project_root, short_name)
    except ProposalPathError as error:
        return _handoff_not_found(short_name, error, project_root)
    elsewhere = other_worktrees(project_root, short_name)
    parsed = _parse_paths(paths)
    model = parsed.outcome.model
    try:
        status = _status_result(paths, parsed)
        data, warnings, errors = status.data, list(status.warnings), list(status.errors)
    except (
        TransitionError, ActiveMetadataError, ApprovalManifestError, ManagedStateError
    ) as error:
        data = _outcome_result(
            "handoff", short_name, parsed.outcome, snapshot=parsed.snapshot
        ).data
        warnings, errors = [], [CliIssue(error.code, error.action, error.message, "error")]
    operation = inspect_operation(paths, model, parsed.snapshot) if model is not None else None
    if operation is not None and operation["state"] == "staged":
        errors = [item for item in errors if item.code not in _STAGED_WRITE_CODES]
        warnings.append(CliIssue(
            "OPERATION_STAGED", "resume_operation",
            f"An interrupted {operation['kind']} was recorded but not committed", "warning",
        ))
    source_status = operation.pop("source_status", None) if operation is not None else None
    worktree = inspect_worktree(paths)
    tracking = inspect_tracking(paths)
    blockers = [
        CliIssue(item.code, item.action, item.message, "error")
        for item in diagnose_runtime_package()
    ]
    try:
        require_coordinator(project_root)
    except TransitionError as error:
        blockers.append(CliIssue(error.code, error.action, error.message, "error"))
    if worktree["conflicted"]:
        blockers.append(CliIssue(
            "GIT_CONFLICT_UNRESOLVED", "resolve_git_conflict",
            "Unmerged paths: " + ", ".join(worktree["conflicted"]), "error",
        ))
    if worktree["git"] == "unreadable":
        blockers.append(CliIssue(
            "GIT_EVIDENCE_UNREADABLE", "inspect_git_repository",
            "Git is present but could not report conflicts or local changes", "error",
        ))
    if upstream_progress(paths, worktree):
        blockers.append(CliIssue(
            "HANDOFF_UPSTREAM_PROGRESS", "review_upstream_progress",
            "The last fetched upstream has proposal progress that is missing here", "error",
        ))
    lost = {f"{paths.relative}/{name}" for name in tracking["missing_locally"]}
    lost.update(worktree["absent_in_head"])
    missing = sorted(lost | set(worktree["absent_and_ignored"]))
    if missing and (lost or (model and model.status == "approved")):
        blockers.append(CliIssue(
            "HANDOFF_EVIDENCE_MISSING", "transfer_proposal_evidence",
            "Proposal evidence is not available in this worktree: " + ", ".join(missing), "error",
        ))
    change_id = (data.get("change") or {}).get("change_id")
    if paths.workflow == IN_PLACE_WORKFLOW:
        try:
            # An interrupted write has no readable status but keeps its identity.
            change_id = load_in_place_metadata(paths).change_id
            require_unique_identity(paths, change_id or "")
        except (TransitionError, ActiveMetadataError) as error:
            if error.code not in {item.code for item in errors}:
                blockers.append(CliIssue(error.code, error.action, error.message, "error"))
    state = str(
        source_status or (data.get("change") or {}).get("state") or data.get("status") or "unknown"
    )
    if state not in {"completed", "abandoned"} and model is not None:
        ahead = progress_elsewhere(paths, elsewhere, change_id)
        if ahead:
            blockers.append(CliIssue(
                "HANDOFF_PROGRESS_ELSEWHERE", "select_proposal_worktree",
                "Another worktree completed tasks that are open here: " + ", ".join(ahead),
                "error",
            ))
        diverged = approval_elsewhere(paths, elsewhere, change_id)
        for item in elsewhere:
            item.update(next((
                {"approval": other} for other in diverged if other["path"] == item["path"]
            ), {}))
        if diverged:
            issue = CliIssue(
                "HANDOFF_APPROVAL_DIVERGED", "select_proposal_worktree",
                "The same change has another approved scope or an open revision in: "
                + ", ".join(f"{item['path']} ({item['branch']})" for item in diverged),
                "warning" if namespace.use_this_worktree else "error",
            )
            (warnings if namespace.use_this_worktree else blockers).append(issue)
    if not blockers and not errors:
        blocked = _handoff_write_blocker(paths, parsed.outcome, state, operation)
        blockers.extend([blocked] if blocked is not None else [])
    errors = [*blockers, *errors]
    current = fingerprint(paths, worktree)
    summary_state = "not_provided"
    if expected_fingerprint is not None:
        summary_state = "current" if expected_fingerprint == current else "stale"
        if summary_state == "stale":
            warnings.append(CliIssue(
                "HANDOFF_SUMMARY_STALE", "use_current_evidence",
                "The project changed after that summary; use this result instead", "warning",
            ))
        elif worktree["git"] != "available":
            summary_state = "proposal_only"
            warnings.append(CliIssue(
                "HANDOFF_PRODUCT_UNVERIFIED", "review_product_changes",
                "Only the proposal still matches that summary; without Git, later product "
                "changes cannot be detected", "warning",
            ))
    tasks = data.get("tasks") or []
    change = data.get("change") or {}
    pending = [item for item in tasks if not item["completed"]]
    handshake = runtime_handshake()
    return CommandResult(
        command="handoff",
        data={
            "short_name": short_name,
            "path": paths.relative,
            "workflow": paths.workflow,
            "state": state,
            "parallel_plan": has_plan(model),
            "change": change or None,
            "snapshot": parsed.snapshot.to_dict() if parsed.snapshot is not None else None,
            "completed_count": len(tasks) - len(pending),
            "task_count": len(tasks),
            "next_task": pending[0] if pending else None,
            "last_operation": operation,
            "next_step": next_step(
                state, operation=operation, blocked=bool(errors),
                plan_changed={item.code for item in errors} == {"ERROR_APPROVED_PLAN_CHANGED"},
                pending_tasks=bool(pending),
                tasks_only=data.get("revision_scope") == "tasks",
                candidate_changed=any(
                    item.code == "ACCEPTANCE_CANDIDATE_CHANGED" for item in warnings
                ),
            ),
            "worktree": {
                key: value for key, value in worktree.items()
                if key not in {"entries", "absent_in_head"}
            },
            "other_worktrees": elsewhere,
            "portability": portability(tracking, worktree),
            "missing_evidence": missing,
            "runtime": {
                key: handshake[key] for key in ("engine_version", "skill_sha256", "capabilities")
            },
            "verification": "not_recorded",
            "writer_activity": "not_verified",
            "fingerprint": current,
            "summary_state": summary_state,
        },
        warnings=tuple(sorted(warnings, key=lambda issue: issue.sort_key)),
        errors=tuple(sorted(errors, key=lambda issue: issue.sort_key)),
        exit_code=1 if errors else 0,
    )


def _mutation_result_with_status(
    command: str,
    paths: ProposalPaths,
    data: dict[str, Any],
) -> CommandResult:
    status = _status_result(paths, _parse_paths(paths))
    next_task = next(
        (task for task in status.data.get("tasks", []) if not task["completed"]),
        None,
    )
    return CommandResult(
        command=command,
        data={**data, "after_state": status.data, "next_task": next_task},
        warnings=status.warnings,
        errors=status.errors,
        exit_code=status.exit_code,
    )


def _issue_from_diagnostic(diagnostic: Diagnostic) -> CliIssue:
    action = _ACTION_BY_CODE.get(diagnostic.code, "fix_artifact_format")
    return CliIssue(
        code=diagnostic.code,
        action=action,
        message=diagnostic.message,
        severity=diagnostic.severity.value,
        path=diagnostic.path,
        line=diagnostic.line,
        column=diagnostic.column,
    )


def _confirmed(namespace: argparse.Namespace) -> dict[str, str | None] | None:
    values = {
        "proposal_sha256": namespace.confirmed_proposal_sha256,
        "tasks_sha256": namespace.confirmed_tasks_sha256,
        "change_id": namespace.confirmed_change_id,
    }
    return values if any(item is not None for item in values.values()) else None


def _abandonment_blocker(record: ChangeRecord) -> CliIssue | None:
    """A decision the user cannot make by confirming abandonment."""

    if record.state == "accepted":
        return CliIssue(
            "ERROR_ACCEPTANCE_ACTIVE", "withdraw_acceptance",
            "Withdraw the current acceptance before abandoning this change", "error",
        )
    if record.closed:
        return CliIssue(
            "ERROR_INVALID_SOURCE_STATE", "create_or_select_proposal",
            f"This change is already {record.state}; it cannot be abandoned", "error",
        )
    return None


def _preflight_result(
    paths: ProposalPaths, parsed: ParsedProposal, confirmed: dict[str, str | None] | None
) -> CommandResult:
    short_name = paths.directory.name
    record = describe_change(paths)
    base = _outcome_result(
        "abandon-preflight",
        short_name,
        parsed.outcome,
        snapshot=parsed.snapshot,
    )
    degraded_codes = {
        "ERROR_INVALID_TASK_CHECKBOX",
        "ERROR_INVALID_TASK_LIST_ITEM",
    }
    warnings = list(base.warnings)
    errors: list[CliIssue] = []
    for issue in base.errors:
        if issue.code in degraded_codes:
            warnings.append(
                CliIssue(
                    code=issue.code,
                    action=issue.action,
                    message=issue.message,
                    severity="warning",
                    path=issue.path,
                    line=issue.line,
                    column=issue.column,
                )
            )
        else:
            errors.append(issue)
    data = dict(base.data)
    data["working_tree_reverted"] = False
    data["completed_tasks"] = [
        task["text"] for task in data.get("tasks", []) if task["completed"]
    ]
    data["change"] = record.identity()
    blocker = _abandonment_blocker(record)
    if blocker is not None:
        errors.append(blocker)
    # A blocked proposal has nothing to confirm, so it never looks merely stale.
    if confirmed is not None and not errors and parsed.snapshot is not None:
        matches = confirmed == {
            "proposal_sha256": parsed.snapshot.proposal_sha256,
            "tasks_sha256": parsed.snapshot.tasks_sha256,
            "change_id": record.change_id,
        }
        data["confirmation"] = "matched" if matches else "stale"
        if not matches:
            errors.append(CliIssue(
                "ABANDON_CONFIRMATION_STALE", "request_new_confirmation",
                "The proposal differs from the one the user was asked to confirm",
                "error",
            ))
    return CommandResult(
        command="abandon-preflight",
        data=data,
        warnings=tuple(sorted(warnings, key=lambda item: item.sort_key)),
        errors=tuple(sorted(errors, key=lambda item: item.sort_key)),
        exit_code=1 if errors else 0,
    )


def _error_result(
    command: str,
    code: str,
    action: str,
    message: str,
    *,
    exit_code: int,
    data: dict[str, Any] | None = None,
) -> CommandResult:
    return CommandResult(
        command=command,
        data={} if data is None else data,
        errors=(CliIssue(code, action, message, "error"),),
        exit_code=exit_code,
    )


def _terminal_result(project_root: Path, namespace: argparse.Namespace) -> CommandResult:
    command, short_name = namespace.command, namespace.short_name
    summary = _terminal_summary(project_root, namespace)
    retry = find_committed_terminal_retry(
        project_root, short_name, command, namespace.expected_snapshot, summary
    )
    if retry is not None:
        return _terminal_commit_result(command, short_name, retry)
    paths = resolve_proposal_paths(project_root, short_name)
    parsed = _parse_paths(paths)
    model = parsed.outcome.model
    # Only a moved closure may omit its summary, and that case returned above.
    summary = summary or ""
    if model is not None:
        staged = resume_staged_terminal_transition(
            paths, model, parsed.snapshot, command, namespace.expected_snapshot, summary,
            dry_run=namespace.dry_run,
        )
        if staged is not None:
            return _terminal_commit_result(command, short_name, staged)
    base = _mutation_outcome_result(command, short_name, parsed.outcome)
    if not base.ok or model is None:
        return base
    validate = validate_archive if command == "archive" else validate_abandon
    validation = validate(paths, model, parsed.snapshot, namespace.expected_snapshot, summary)
    if namespace.dry_run:
        return CommandResult(
            command=command,
            data={
                "short_name": short_name,
                "dry_run": True,
                "would_change": True,
                "before_snapshot": validation.before_snapshot.to_dict(),
                "after_snapshot": None,
                "predicted_changes": list(validation.predicted_changes()),
                "destination": validation.destination.as_posix(),
            },
        )
    return _terminal_commit_result(
        command, short_name, commit_terminal_transition(paths, model, validation)
    )


def _terminal_commit_result(command: str, short_name: str, result: Any) -> CommandResult:
    data = {
        "short_name": short_name,
        "result": result.outcome,
        "applied": result.applied,
        "committed": True,
        "operation_id": result.operation_id,
        "before_snapshot": result.validation.before_snapshot.to_dict(),
        "after_snapshot": result.after_snapshot.to_dict(),
        "destination": result.destination.as_posix(),
        "index_diagnostics": list(result.index_diagnostics),
    }
    if result.index_stale:
        return _error_result(
            command,
            "COMMITTED_DERIVED_ARTIFACT_STALE",
            "rebuild_index",
            "Terminal directory move committed but derived INDEX is stale",
            exit_code=1,
            data=data,
        )
    return CommandResult(command=command, data=data)


def _repair_preflight_data(archive_root: Path, preflight: RepairPreflight) -> dict[str, Any]:
    return {
        "directory": preflight.directory_name,
        "destination": (archive_root / preflight.directory_name).as_posix(),
        "short_name": preflight.short_name,
        "archive_date": preflight.archive_date,
        "expected_terminal_status": preflight.expected_terminal_status,
        "current_status": preflight.current_status,
        "missing": list(preflight.missing),
        "evidence": {
            "proposal_sha256": preflight.proposal_sha256,
            "tasks_sha256": preflight.tasks_sha256,
        },
        "projection": preflight.projection.redacted_dict(),
        "reconstruction_required": preflight.reconstruction_required,
        "recovery_timestamp": preflight.recovery_timestamp,
    }


def _recovery_projection_result(
    command: str,
    short_name: str,
    projection: RecoveryProjection,
) -> CommandResult:
    issues = tuple(
        sorted(
            (
                CliIssue(
                    item.code,
                    item.action,
                    item.message,
                    "error",
                )
                for item in projection.issues
            ),
            key=lambda item: item.sort_key,
        )
    )
    return CommandResult(
        command=command,
        data={
            "mode": "preflight",
            "short_name": short_name,
            "projection": projection.redacted_dict(),
        },
        errors=issues,
        exit_code=1 if issues else 0,
    )


def _command_hint(arguments: Sequence[str]) -> str:
    for argument in arguments:
        if argument in {
            "validate", "list", "status", "abandon-preflight", "approve", "begin-revision",
            "complete-task"
            , "rebuild-index", "validate-index", "doctor"
            , "archive", "abandon", "repair-archive-record", "repair-proposal-format"
            , "create", "accept", "withdraw-acceptance", "handoff",
            *_PARALLEL_COMMANDS,
        }:
            return argument
    if "--version" in arguments:
        return "version"
    if "--handshake" in arguments:
        return "handshake"
    return "usage"


def _write_human(result: CommandResult, *, stdout: TextIO, stderr: TextIO) -> None:
    if result.command == "version" and result.ok:
        stdout.write(
            f"sdd-workflow {result.data['engine_version']} "
            f"(schema {result.data['minimum_schema_version']}.."
            f"{result.data['maximum_schema_version']})\n"
        )
    elif result.command == "handshake" and result.ok:
        stdout.write(
            f"sdd-workflow handshake {result.data['handshake_version']} "
            f"engine={result.data['engine_version']} "
            f"capabilities={len(result.data['capabilities'])}\n"
        )
    elif result.command == "status" and result.data:
        reliability = "reliable" if result.data.get("task_counts_reliable") else "unreliable"
        snapshot = result.data.get("snapshot", {})
        stdout.write(
            f"{result.data['short_name']}: adapter={result.data.get('adapter')} "
            f"status={result.data.get('status')} type={result.data.get('change_type')} "
            f"tasks={result.data.get('completed_count', 0)}/"
            f"{result.data.get('task_count', 0)} counts={reliability} "
            f"snapshot={snapshot.get('snapshot_digest')}\n"
        )
    elif result.command == "validate" and result.data:
        for item in result.data["results"]:
            stdout.write(f"{item['short_name']}: {'valid' if item['valid'] else 'invalid'}\n")
    elif result.command == "list" and result.data:
        for item in result.data["candidates"]:
            if result.data["state"] == "history":
                stdout.write(f"{item['closed_on']} {item['status']} {item['path']} {item['summary']}\n")
            else:
                stdout.write(f"{item['short_name']}\n")
    elif result.command == "abandon-preflight" and result.data:
        reliability = "reliable" if result.data.get("task_counts_reliable") else "unreliable"
        stdout.write(f"{result.data['short_name']}: abandonment preflight\n")
        stdout.write(f"status: {result.data.get('status')}\n")
        stdout.write(
            f"tasks: {result.data.get('completed_count', 0)}/"
            f"{result.data.get('task_count', 0)} ({reliability})\n"
        )
        for task in result.data.get("completed_tasks", []):
            stdout.write(f"completed: {task}\n")
        stdout.write("working-tree code and git changes will not be reverted\n")
        snapshot = result.data.get("snapshot")
        if snapshot is not None:
            stdout.write(f"proposal.md sha256: {snapshot['proposal_sha256']}\n")
            stdout.write(f"tasks.md sha256: {snapshot['tasks_sha256']}\n")
            stdout.write(f"snapshot digest: {snapshot['snapshot_digest']}\n")
        change_id = (result.data.get("change") or {}).get("change_id")
        if change_id is not None:
            stdout.write(f"change id: {change_id}\n")
        if result.data.get("confirmation") != "matched" and all(
            issue.code == "ABANDON_CONFIRMATION_STALE" for issue in result.errors
        ):
            stdout.write(f"reply exactly: 確認放棄 {result.data['short_name']}\n")
    elif result.command == "approve" and result.data:
        stdout.write(
            f"{result.data['short_name']}: approved "
            f"snapshot={result.data['after_snapshot']['snapshot_digest']}\n"
        )
    elif result.command == "begin-revision" and result.data:
        outcome = "opened" if result.data["applied"] else "already open"
        stdout.write(
            f"{result.data['short_name']}: revision {outcome} "
            f"differences={len(result.data['differences'])} "
            f"snapshot={result.data['after_snapshot']['snapshot_digest']}\n"
        )
    elif result.command == "complete-task" and result.data:
        stdout.write(
            f"{result.data['short_name']}: task {result.data['task_number']} completed "
            f"snapshot={result.data['after_snapshot']['snapshot_digest']}\n"
        )
    elif result.command == "rebuild-index" and result.data:
        stdout.write(
            f"archive INDEX: records={result.data['record_count']} "
            f"changed={str(result.data.get('changed', False)).lower()}\n"
        )
    elif result.command == "validate-index" and result.data:
        stdout.write(
            f"archive INDEX: {'valid' if result.data.get('valid') else 'invalid'}\n"
        )
    elif result.command == "doctor" and result.data:
        stdout.write(
            f"doctor: {'healthy' if result.data.get('healthy') else 'findings present'}\n"
        )
    elif result.command == "repair-proposal-format" and result.data:
        projection = result.data.get("projection", {})
        label = result.data.get("outcome", projection.get("disposition", "unknown"))
        stdout.write(f"{result.data.get('short_name')}: recovery {label}\n")
    elif result.command == "repair-archive-record" and result.data:
        projection = result.data.get("projection", {})
        label = result.data.get("outcome", projection.get("disposition", "preflight"))
        stdout.write(f"{result.data.get('directory')}: archive recovery {label}\n")
    elif result.command in {"archive", "abandon"} and result.data:
        if result.data.get("dry_run"):
            stdout.write(
                f"{result.data['short_name']}: {result.command} dry-run "
                f"destination={result.data['destination']}\n"
            )
        elif result.data.get("committed"):
            stdout.write(
                f"{result.data['short_name']}: {result.command} committed "
                f"destination={result.data['destination']}\n"
            )

    elif result.command == "parallel-plan" and result.ok:
        batch = ",".join(item["task_id"] for item in result.data["ready"])
        reasons = ",".join(result.data["sequential_reasons"])
        stdout.write(
            f"{result.data['short_name']}: {result.data['execution']} "
            f"ready={batch or '-'} reasons={reasons or '-'}\n"
        )
    elif result.command == "register-worker" and result.ok:
        stdout.write(
            f"{result.data['short_name']}: {result.data['task_id']} "
            f"registered on {result.data['branch']}\n"
        )
    elif result.command == "check-worker-result" and result.ok:
        stdout.write(
            f"{result.data['task_id']}: in scope files={len(result.data['changed_paths'])} "
            f"next={result.data['next_step']}\n"
        )
    elif result.command == "handoff" and "fingerprint" in result.data:
        stdout.write(
            f"{result.data['short_name']}: {result.data['state']} "
            f"tasks={result.data['completed_count']}/{result.data['task_count']} "
            f"next={result.data['next_step']} "
            f"uncommitted={result.data['worktree']['change_count']} "
            f"fingerprint={result.data['fingerprint']}\n"
        )
    elif result.command == "create" and result.data:
        stdout.write(f"{result.data['short_name']}: reserved {result.data['path']} "
                     f"id={result.data['change_id']}\n")
    elif result.command in {"accept", "withdraw-acceptance"} and result.data.get("acceptance_id"):
        stdout.write(f"{result.data['short_name']}: {result.command} {result.data['result']} "
                     f"acceptance={result.data['acceptance_id']}\n")

    for issue in (*result.warnings, *result.errors):
        location = ""
        if issue.path is not None:
            location = f" {issue.path}"
            if issue.line is not None:
                location += f":{issue.line}"
                if issue.column is not None:
                    location += f":{issue.column}"
        stderr.write(f"{issue.code}:{location} {issue.message}\n")

    if result.command not in {"version", "handshake"}:
        guidance = _human_guidance(result)
        stream = stderr if result.errors else stdout
        stream.write(f"current state: {guidance['current_state']}\n")
        stream.write(f"next action: {guidance['next_action']}\n")
        stream.write(f"blocked reason: {guidance['blocked_reason']}\n")
        stream.write(f"required user action: {guidance['required_user_action']}\n")
        stream.write(f"authoritative path: {guidance['authoritative_path']}\n")


def _human_guidance(result: CommandResult) -> dict[str, str]:
    data = result.data
    action = result.errors[0].action if result.errors else None
    current_state = _human_current_state(result)
    next_action = _human_next_action(result, action)
    blocked_reason = (
        "; ".join(f"{issue.code}: {issue.message}" for issue in result.errors)
        if result.errors
        else "none"
    )
    return {
        "current_state": current_state,
        "next_action": next_action,
        "blocked_reason": blocked_reason,
        "required_user_action": _human_required_user_action(result, action),
        "authoritative_path": _human_authoritative_path(result, data),
    }


def _human_current_state(result: CommandResult) -> str:
    data = result.data
    if result.command in {"archive", "abandon"} and data.get("committed"):
        return "completed" if result.command == "archive" else "abandoned"
    if result.command == "status" and data.get("status"):
        change = data.get("change") or {}
        return str(change.get("state") or data["status"])
    if result.errors:
        return "blocked"
    if result.command == "handoff":
        return str(data.get("state", "unknown"))
    if result.command == "parallel-plan":
        return f"{data['execution']} execution"
    if result.command == "register-worker":
        return "worker registered"
    if result.command == "check-worker-result":
        return "worker result matches its assignment"
    if result.command == "validate":
        return "valid"
    if result.command == "list":
        noun = "closed" if data.get("state") == "history" else "active"
        return f"{len(data.get('candidates', []))} {noun} proposal(s)"
    if result.command == "abandon-preflight":
        return "abandonment preflight complete"
    if result.command == "approve":
        return "approved"
    if result.command == "begin-revision":
        return "draft"
    if result.command == "create":
        return "reserved"
    if result.command == "accept":
        return "accepted"
    if result.command == "withdraw-acceptance":
        return "approved"
    if result.command == "complete-task":
        return "approved"
    if result.command in {"archive", "abandon"} and data.get("dry_run"):
        return f"{result.command} planned"
    if result.command == "doctor":
        return "healthy" if data.get("healthy") else "findings present"
    if result.command == "validate-index":
        return "index valid" if data.get("valid") else "index invalid"
    if result.command == "rebuild-index":
        return "index rebuilt"
    if result.command == "repair-proposal-format":
        if data.get("mode") == "applied":
            return "draft"
        if data.get("mode") == "restore":
            return "restored"
        return "recovery preflight complete"
    if result.command == "repair-archive-record":
        if data.get("mode") == "restore":
            return "restored"
        return "archive recovery complete"
    return "command complete"


def _human_next_action(result: CommandResult, action: str | None) -> str:
    data = result.data
    if action is not None:
        return action.replace("_", " ")
    if result.command in {"handoff", "check-worker-result"}:
        return str(data.get("next_step", "stop")).replace("_", " ")
    if result.command == "parallel-plan":
        return str(data["next_step"]).replace("_", " ")
    if result.command == "create":
        return "write " + " and ".join(data.get("missing_artifacts", [])) + ", then validate"
    if result.command == "accept":
        return "include the acceptance record in the same pull request before final review"
    if result.command == "withdraw-acceptance":
        return "rework in approved scope, or begin a revision when scope changed"
    if result.command == "status":
        state = (data.get("change") or {}).get("state")
        if state in {"completed", "abandoned"}:
            return "none"
        if state == "accepted":
            if any(item.code == "ACCEPTANCE_CANDIDATE_CHANGED" for item in result.warnings):
                return "withdraw acceptance and accept the changed result again"
            return "merge the reviewed pull request; completion is derived afterwards"
        tasks = data.get("tasks", [])
        next_task = next(
            (
                task.get("ordinal")
                for task in tasks
                if isinstance(task, dict) and not task.get("completed")
            ),
            None,
        )
        if data.get("revision_scope") == "tasks":
            return "approve the new task split with --tasks-only"
        if data.get("status") == "draft":
            return "approve after explicit user authorization"
        if next_task is not None:
            return f"complete task {next_task}"
        return "archive after acceptance"
    if result.command == "validate":
        return "run status"
    if result.command == "list":
        return "select one proposal"
    if result.command == "abandon-preflight":
        if data.get("confirmation") == "matched":
            return "abandon with this snapshot"
        return f"wait for exact confirmation: 確認放棄 {data.get('short_name')}"
    if result.command == "approve":
        return "implement the first incomplete task"
    if result.command == "begin-revision":
        return "edit and validate revised proposal scope"
    if result.command == "complete-task":
        return "run status and verify canonical progress"
    if result.command in {"archive", "abandon"} and data.get("dry_run"):
        return f"review dry-run before {result.command}"
    if result.command == "validate-index":
        return "continue workflow"
    if result.command == "rebuild-index":
        return "validate archive index"
    if result.command == "doctor":
        return "continue workflow" if data.get("healthy") else "inspect findings"
    if result.command == "repair-proposal-format":
        projection = data.get("projection", {})
        if data.get("mode") == "applied":
            return "request explicit approval before implementation"
        if projection.get("disposition") == "ready":
            return "confirm source and candidate digests"
        return "continue workflow"
    if result.command == "repair-archive-record":
        if data.get("mode") == "preflight":
            return "confirm recovery evidence"
        return "validate archive index"
    return "none"


def _human_required_user_action(
    result: CommandResult,
    action: str | None,
) -> str:
    if action is not None:
        user_actions = {
            "select_project_root": "select the project root",
            "choose_short_name": "provide a valid proposal short name",
            "create_or_select_proposal": "create or select a proposal",
            "refresh_status": "confirm intent again after a fresh status check",
            "begin_revision": "authorize managed revision and reapproval",
            "begin_revision_and_reapprove": "authorize managed revision and reapproval",
            "establish_approval_manifest": "reconfirm the canonical approved plan",
            "fix_command_arguments": "correct the command arguments",
            "rebuild_index": "none",
        }
        return user_actions.get(action, f"follow the {action.replace('_', ' ')} remediation")
    data = result.data
    if result.command == "status":
        if data.get("status") == "draft":
            return "explicitly approve before implementation"
        if (data.get("change") or {}).get("state") in {"accepted", "completed", "abandoned"}:
            return "none"
        if data.get("task_count") == data.get("completed_count"):
            return "accept completed work before archive"
    if result.command == "abandon-preflight":
        if data.get("confirmation") == "matched":
            return "none"
        return f"reply exactly: 確認放棄 {data.get('short_name')}"
    if result.command == "begin-revision":
        return "review revised scope and explicitly approve it"
    if result.command in {"repair-proposal-format", "repair-archive-record"}:
        if result.data.get("mode") == "preflight":
            return "explicitly confirm the reported recovery digests"
    return "none"


def _human_authoritative_path(
    result: CommandResult,
    data: dict[str, Any],
) -> str:
    if data.get("destination"):
        return str(data["destination"])
    if data.get("path"):
        return str(data["path"])
    if data.get("short_name"):
        return f"sdd/{data['short_name']}"
    for issue in (*result.errors, *result.warnings):
        if issue.path is not None:
            return issue.path
    if result.command in {"rebuild-index", "validate-index"}:
        return "sdd/archive/INDEX.md"
    return "unknown"
