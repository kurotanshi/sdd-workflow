"""One read-only view over legacy, nested, and in-place change records.

`status`, `list`, `validate --all`, and `doctor` share this scan so that one
damaged directory is always named and never hides readable neighbours.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .active_metadata import TERMINAL_FIELDS, ActiveMetadata, ActiveMetadataError
from .approval import ApprovalManifestError
from .archive_model import ArchiveScan, load_archive_records
from .delivery import evaluate_delivery
from .discovery import (
    IN_PLACE_WORKFLOW,
    LEGACY_WORKFLOW,
    SHORT_NAME_PATTERN,
    ProposalPathError,
    ProposalPaths,
    detect_workflow,
    fixed_root,
    list_proposal_paths,
    resolve_proposal_paths,
)
from .managed_state import ManagedStateError
from .parser_v1 import parse_with_schema, select_schema_from_document
from .scanner import scan_tasks
from .snapshot import SnapshotManifest, build_snapshot
from .terminal_transitions import fixed_record
from .transitions import TransitionError, load_in_place_metadata


ACTIVE = "active"
HISTORY = "history"
_TERMINAL_STATUS = re.compile(r"^## 狀態\s*\n\s*(completed|abandoned)\s*$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class ChangeDiagnostic:
    code: str
    action: str
    path: str
    message: str
    severity: str = "error"
    scopes: frozenset[str] = frozenset({ACTIVE, HISTORY})

    @property
    def sort_key(self) -> tuple[str, str]:
        return (self.path, self.code)


@dataclass(frozen=True, slots=True)
class ChangeRecord:
    path: str
    short_name: str
    workflow: str
    state: str
    change_id: str | None = None
    schema_version: int | None = None
    summary: str | None = None
    summary_source: str | None = None
    closed_on: str | None = None
    source: str = LEGACY_WORKFLOW
    paths: ProposalPaths | None = None
    metadata: ActiveMetadata | None = field(default=None, repr=False)
    delivery: dict[str, Any] | None = None

    @property
    def closed(self) -> bool:
        return self.state in {"completed", "abandoned"}

    def identity(self) -> dict[str, Any]:
        return {
            "path": self.path, "workflow": self.workflow,
            "change_id": self.change_id, "state": self.state,
        }

    def history_row(self) -> dict[str, Any]:
        return {
            "short_name": self.short_name, "status": self.state, "summary": self.summary,
            "summary_source": self.summary_source, "path": self.path,
            "closed_on": self.closed_on, "source": self.source, "workflow": self.workflow,
            "change_id": self.change_id, "schema_version": self.schema_version,
        }


@dataclass(frozen=True, slots=True)
class ChangeScan:
    records: tuple[ChangeRecord, ...]
    diagnostics: tuple[ChangeDiagnostic, ...]
    archive: ArchiveScan
    in_place_only: bool

    def scoped(self, scope: str) -> tuple[ChangeDiagnostic, ...]:
        return tuple(item for item in self.diagnostics if scope in item.scopes)


def describe_change(
    paths: ProposalPaths, *, snapshot: SnapshotManifest | None = None, status: str | None = None
) -> ChangeRecord:
    """Project one complete directory; raises typed errors on contradictory evidence."""

    schema = select_schema_from_document(paths.proposal.read_text(encoding="utf-8")).version
    if schema is not None and (status is None or snapshot is None):
        proposal, tasks = paths.proposal.read_bytes(), paths.tasks.read_bytes()
        snapshot = build_snapshot(proposal, tasks)
        model = parse_with_schema(
            short_name=paths.directory.name,
            proposal_text=proposal.decode("utf-8"),
            task_scan=scan_tasks(tasks.decode("utf-8")),
        ).model
        status = model.status if model is not None else None
    common: dict[str, Any] = {
        "path": paths.relative, "short_name": paths.directory.name,
        "workflow": paths.workflow, "schema_version": schema, "paths": paths,
    }
    metadata = None
    if paths.workflow == IN_PLACE_WORKFLOW:
        metadata = load_in_place_metadata(paths)
        common.update(change_id=metadata.change_id, metadata=metadata)
    if schema is None and not _has_terminal(_read_metadata(paths.directory)[1]):
        # Never decode task content under rules this engine does not know.
        return ChangeRecord(state="unknown", source=paths.workflow, **common)
    terminal = fixed_record(paths)
    if terminal is not None:
        return ChangeRecord(
            state=terminal.terminal_status, summary=terminal.summary,
            summary_source="metadata", closed_on=terminal.archive_date,
            source=paths.workflow, **common,
        )
    if metadata is not None and status == "approved" and metadata.approval_state != "active":
        raise TransitionError(
            "ERROR_METADATA_STATE_MISMATCH", "inspect_machine_metadata",
            f"Approved status has no active approval evidence: {paths.directory}",
        )
    if metadata is not None and metadata.acceptance is not None:
        if status != "approved":
            raise TransitionError(
                "ERROR_METADATA_STATE_MISMATCH", "inspect_machine_metadata",
                f"Acceptance requires approved status: {paths.directory}",
            )
        delivery = evaluate_delivery(paths, metadata, snapshot)
        integrated = delivery["delivery"]["state"] == "integrated"
        return ChangeRecord(
            state="completed" if integrated else "accepted",
            summary=metadata.acceptance["summary"], summary_source="acceptance",
            closed_on=delivery["delivery"]["integrated_on"],
            source=paths.workflow, delivery=delivery, **common,
        )
    return ChangeRecord(state=status or "unknown", source=paths.workflow, **common)


def scan_changes(project_root: Path) -> ChangeScan:
    # Root-level safety errors still raise; everything below is isolated.
    sdd = _require_scan_root(project_root)
    root = sdd.parent
    records: list[ChangeRecord] = []
    diagnostics: list[ChangeDiagnostic] = []
    in_place = False
    try:
        parent = fixed_root(sdd)
    except ProposalPathError as error:
        parent = None
        diagnostics.append(_diagnostic(error, "sdd/changes"))
    children = sorted(sdd.iterdir(), key=lambda item: item.name)
    if parent is not None:
        children = [item for item in children if item != parent]
        children.extend(sorted(parent.iterdir(), key=lambda item: item.name))
    elif (sdd / "changes").is_dir() and not (sdd / "changes").is_symlink():
        hidden = [
            item.relative_to(root).as_posix() for item in sorted((sdd / "changes").iterdir())
            if item.is_dir() and not item.is_symlink() and _artifact_evidence(item)
            and SHORT_NAME_PATTERN.fullmatch(item.name)
        ]
        if hidden:
            diagnostics.append(ChangeDiagnostic(
                "AMBIGUOUS_STATE", "inspect_project_path", "sdd/changes",
                "sdd/changes is both a proposal and a container: " + ", ".join(hidden),
            ))
    for child in children:
        relative = child.relative_to(root).as_posix()
        if child == sdd / "archive" or not SHORT_NAME_PATTERN.fullmatch(child.name):
            continue
        if relative == "sdd/changes" and child.is_symlink():
            continue
        if child.is_symlink():
            diagnostics.append(ChangeDiagnostic(
                "ERROR_SYMLINK_UNSUPPORTED", "inspect_project_path", relative,
                f"Symlinks are unsupported for proposal paths: {child}",
            ))
            continue
        if not child.is_dir() or not _artifact_evidence(child):
            continue
        nested = child.parent != sdd
        in_place = in_place or nested or _claims_in_place(child)
        try:
            paths = resolve_proposal_paths(root, child.name)
        except ProposalPathError as error:
            diagnostics.append(
                _missing_artifact(child, relative, nested=nested)
                if error.code == "ERROR_ARTIFACT_MISSING" else _diagnostic(error, relative)
            )
            continue
        try:
            record = describe_change(paths)
        except UnicodeDecodeError:
            diagnostics.append(ChangeDiagnostic(
                "ERROR_ARTIFACT_ENCODING", "fix_artifact_format", relative,
                "Proposal artifacts must be valid UTF-8",
            ))
            continue
        except (
            TransitionError, ActiveMetadataError, ApprovalManifestError, ManagedStateError
        ) as error:
            diagnostics.append(_diagnostic(error, relative))
            continue
        records.append(record)
    diagnostics.extend(_duplicate_identities(records))

    archive_root = sdd / "archive"
    in_place_only = in_place and not os.path.lexists(archive_root)
    archive = ArchiveScan((), ()) if in_place_only else load_archive_records(archive_root)
    records.extend(
        ChangeRecord(
            path=f"sdd/archive/{item.directory_name}", short_name=item.short_name,
            workflow=LEGACY_WORKFLOW, state=item.terminal_status, summary=item.summary,
            summary_source="metadata" if item.source == "managed" else "index_or_recovery",
            closed_on=item.archive_date, source=item.source,
            schema_version=_archived_schema(archive_root / item.directory_name),
        )
        for item in archive.records
    )
    return ChangeScan(
        tuple(records), tuple(sorted(diagnostics, key=lambda item: item.sort_key)),
        archive, in_place_only,
    )


def _require_scan_root(project_root: Path) -> Path:
    root = Path(project_root).resolve(strict=True)
    sdd = root / "sdd"
    if sdd.is_symlink() or not sdd.is_dir():
        list_proposal_paths(root)  # raises the established typed error
    return sdd


def _artifact_evidence(directory: Path) -> bool:
    """A plain empty directory is not a proposal; any workflow artifact is."""

    return any(os.path.lexists(directory / name) for name in ("proposal.md", "tasks.md")) or any(
        os.path.lexists(directory / ".sdd" / name)
        for name in ("metadata.json", "approval-manifest.json")
    )


def _read_metadata(directory: Path) -> tuple[bool, dict[str, Any] | None]:
    path = directory / ".sdd/metadata.json"
    if not os.path.lexists(path):
        return False, None
    if path.is_symlink() or path.parent.is_symlink():
        return True, None
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return True, None
    return True, value if isinstance(value, dict) else None


def _has_terminal(value: dict[str, Any] | None) -> bool:
    return value is not None and any(name in value for name in TERMINAL_FIELDS.values())


def _claims_in_place(directory: Path) -> bool:
    try:
        return detect_workflow(directory, nested=False) == IN_PLACE_WORKFLOW
    except ProposalPathError:
        return False


def _missing_artifact(directory: Path, relative: str, *, nested: bool) -> ChangeDiagnostic:
    missing = [
        name for name in ("proposal.md", "tasks.md") if not (directory / name).is_file()
    ]
    present, value = _read_metadata(directory)
    status = None
    if "proposal.md" not in missing:
        try:
            status = _TERMINAL_STATUS.search((directory / "proposal.md").read_text("utf-8"))
        except (OSError, UnicodeDecodeError):
            status = None
    unreadable = present and value is None
    terminal = status is not None or _has_terminal(value)
    accepted = value is not None and value.get("acceptance") is not None
    path = f"{relative}/{missing[0]}"
    message = f"Required proposal artifact was not found: {', '.join(missing)}"
    if (
        value is not None and not terminal and not nested
        and value.get("metadata_version") == 2 and value.get("approval") is None
    ):
        return ChangeDiagnostic(
            "PROPOSAL_AUTHORING_INCOMPLETE", "finish_proposal_authoring", path,
            f"Reserved change {value.get('change_id')} still needs: {', '.join(missing)}",
            "warning", frozenset({ACTIVE}),
        )
    managed = present or os.path.lexists(directory / ".sdd/approval-manifest.json")
    if not managed and not terminal:
        return ChangeDiagnostic(
            "ERROR_ARTIFACT_MISSING", "create_or_select_proposal", path, message,
            "warning", frozenset({ACTIVE}),
        )
    scopes = {HISTORY} if terminal else {ACTIVE}
    if unreadable or accepted:
        scopes = {ACTIVE, HISTORY}
    return ChangeDiagnostic(
        "ERROR_ARTIFACT_MISSING", "inspect_machine_metadata", path, message,
        "error", frozenset(scopes),
    )


def _duplicate_identities(records: list[ChangeRecord]) -> list[ChangeDiagnostic]:
    claimed: dict[str, list[str]] = {}
    for record in records:
        if record.change_id is not None:
            claimed.setdefault(record.change_id, []).append(record.path)
    return [
        ChangeDiagnostic(
            "CHANGE_ID_CONFLICT", "inspect_machine_metadata", path,
            f"Change ID {change_id} is claimed by: {', '.join(paths)}",
        )
        for change_id, paths in claimed.items() if len(paths) > 1 for path in paths
    ]


def _archived_schema(directory: Path) -> int | None:
    try:
        return select_schema_from_document((directory / "proposal.md").read_text("utf-8")).version
    except (OSError, UnicodeDecodeError):
        return None


def _diagnostic(error: Any, relative: str) -> ChangeDiagnostic:
    return ChangeDiagnostic(error.code, error.action, relative, error.message)
