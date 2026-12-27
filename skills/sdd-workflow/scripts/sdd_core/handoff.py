"""Read-only evidence for taking over one proposal from another session or Agent.

Everything is rebuilt from project files and Git, so an interrupted session
needs no written summary. A summary can carry the fingerprint; a different
current fingerprint proves only that it is stale, not who changed what.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .active_metadata import ActiveMetadata, ActiveMetadataError, parse_active_metadata
from .approval import (
    approval_manifest_sha256,
    project_approval_manifest,
    serialize_approval_manifest,
)
from .discovery import IN_PLACE_WORKFLOW, ProposalPaths
from .git_state import ARTIFACT_NAMES, GitEvidenceError, GitRepository
from .managed_state import ManagedStateError, compare_attested_state
from .model import CanonicalProposal
from .snapshot import SnapshotManifest, build_snapshot
from .task_identity import task_digest
from .terminal_transitions import fixed_record
from .transitions import (
    TransitionError,
    approve_operation_id,
    complete_task_operation_id,
    replace_status,
    replace_task_uncompletion,
)


_REPORTED_PATHS = 20
_CONFLICT_CODES = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})


def inspect_operation(
    paths: ProposalPaths, model: CanonicalProposal, snapshot: SnapshotManifest
) -> dict[str, Any] | None:
    """Classify the last managed write as committed or staged.

    A staged write is reported only when its stored identity can be recomputed
    from current bytes, or when the retry path itself revalidates the record.
    """

    path = paths.directory / ".sdd/metadata.json"
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        return None
    raw = path.read_bytes()
    closing = _staged_closure(paths, model, raw)
    if closing is not None:
        return closing
    try:
        metadata = parse_active_metadata(raw)
    except ActiveMetadataError:
        return None
    operation: dict[str, Any] = {
        "kind": metadata.operation_kind,
        "operation_id": metadata.operation_id,
        "state": "committed",
        "task_ordinal": None,
        "resume": None,
    }
    digest = snapshot.snapshot_digest
    if metadata.operation_kind == "approve" and model.status == "draft":
        manifest = approval_manifest_sha256(
            serialize_approval_manifest(project_approval_manifest(model))
        )
        if approve_operation_id(digest, manifest) == metadata.operation_id:
            return _staged(operation, "approve", ["--expected-snapshot", digest])
    revision = metadata.revision
    if (
        metadata.operation_kind == "begin-revision"
        and isinstance(revision, dict) and revision.get("phase") == "pending"
        and _source_digest(paths, model, "approved") == revision.get("source_snapshot")
    ):
        return _staged(
            operation, "begin-revision",
            ["--expected-snapshot", str(revision.get("source_snapshot"))],
        )
    if metadata.operation_kind == "complete-task":
        for task in model.tasks:
            identity = task_digest(task.text)
            if not task.completed:
                if complete_task_operation_id(digest, task.ordinal, identity) == metadata.operation_id:
                    return _staged(
                        {**operation, "task_ordinal": task.ordinal}, "complete-task",
                        [str(task.ordinal), "--expected-task-digest", identity,
                         "--expected-snapshot", digest],
                    )
            elif _committed_task(paths, task.source_line, task.ordinal, identity, metadata):
                return {**operation, "task_ordinal": task.ordinal}
    if metadata.attestation is None:
        return {**operation, "state": "unverified"}
    try:
        drift = compare_attested_state(metadata.attestation, model, metadata)
    except ManagedStateError:
        drift = (None,)
    return {**operation, "state": "unverified"} if drift else operation


def _staged(operation: dict[str, Any], command: str, arguments: list[str]) -> dict[str, Any]:
    return {
        **operation, "state": "staged",
        "resume": {"command": command, "arguments": arguments},
    }


def _committed_task(
    paths: ProposalPaths, line: int, ordinal: int, identity: str, metadata: ActiveMetadata
) -> bool:
    try:
        before = replace_task_uncompletion(paths.tasks.read_bytes(), line, identity)
    except TransitionError:
        return False
    source = build_snapshot(paths.proposal.read_bytes(), before).snapshot_digest
    return complete_task_operation_id(source, ordinal, identity) == metadata.operation_id


def _source_digest(paths: ProposalPaths, model: CanonicalProposal, source_status: Any) -> str | None:
    """Snapshot the proposal had before an interrupted status replacement."""

    proposal = paths.proposal.read_bytes()
    try:
        if model.status != source_status:
            proposal = replace_status(proposal, str(model.status), str(source_status))
    except TransitionError:
        return None
    return build_snapshot(proposal, paths.tasks.read_bytes()).snapshot_digest


def _staged_closure(
    paths: ProposalPaths, model: CanonicalProposal, raw: bytes
) -> dict[str, Any] | None:
    if paths.in_place:
        try:
            record = fixed_record(paths, allow_staged=True)
        except (TransitionError, ActiveMetadataError, ManagedStateError):
            return None
        if record is None or model.status == record.terminal_status:
            return None
        command, summary = record.command, record.summary
        source, operation_id = record.before_snapshot.snapshot_digest, None
    else:
        try:
            value = json.loads(raw)
            terminal = value["terminal"]
            command = terminal["operation"]["kind"]
            operation_id = terminal["operation"]["operation_id"]
            summary = terminal["summary"]
            source = terminal["source_snapshot"]["snapshot_digest"]
        except (KeyError, TypeError, ValueError):
            return None
        if (
            command not in {"archive", "abandon"} or not isinstance(summary, str)
            or _source_digest(paths, model, terminal.get("source_status")) != source
        ):
            return None
    arguments = ["--expected-snapshot", str(source), "--summary", summary]
    if paths.workflow == IN_PLACE_WORKFLOW and command == "archive":
        arguments.append("--local-closure")
    return _staged(
        {"kind": command, "operation_id": operation_id, "task_ordinal": None}, command, arguments
    )


def inspect_worktree(paths: ProposalPaths) -> dict[str, Any]:
    """Local position and uncommitted product work, without touching either."""

    unknown: dict[str, Any] = {
        "git": "unavailable", "path": str(paths.project_root), "branch": None, "head": None,
        "unpushed_commits": None, "staged": [], "unstaged": [], "untracked": [],
        "conflicted": [], "change_count": 0, "absent_and_ignored": [], "entries": [],
    }
    try:
        repository = GitRepository(paths.project_root)
        prefix = repository.relative(paths.directory)
        own = {f"{prefix}/{name}" for name in ARTIFACT_NAMES}
        changes = repository.worktree_changes()
        product = [(code, item) for code, item in changes if item not in own]
        absent = [
            name for name in ARTIFACT_NAMES if not os.path.lexists(paths.directory / name)
        ]
        ignored = [
            f"{prefix}/{name}" for name in absent
            if repository.run(
                "check-ignore", "--no-index", "-q", "--", str(paths.directory / name)
            ).returncode == 0
        ]
        proposal_tracked = bool(repository.raw(
            "--literal-pathspecs", "ls-files", "-z", "--", str(paths.proposal)
        ))
        head = repository.run("rev-parse", "--verify", "--quiet", "HEAD")
        ahead = repository.run("rev-list", "--count", "@{upstream}..HEAD")
        branch = repository.current_ref()
        return {
            "git": "available", "path": str(repository.top),
            "branch": branch.removeprefix("refs/heads/") if branch else None,
            "head": head.stdout.decode().strip() or None,
            "unpushed_commits": int(ahead.stdout) if ahead.returncode == 0 else None,
            "staged": _some(item for code, item in product
                            if code[0] not in " ?" and code not in _CONFLICT_CODES),
            "unstaged": _some(item for code, item in product
                              if code[1] not in " ?" and code not in _CONFLICT_CODES),
            "untracked": _some(item for code, item in product if code == "??"),
            "conflicted": _some(item for code, item in changes if code in _CONFLICT_CODES),
            "change_count": len(product),
            "absent_and_ignored": ignored if proposal_tracked else [],
            "entries": _content_entries(repository, changes),
        }
    except (GitEvidenceError, ValueError, OSError):
        return unknown


def _some(items: Any) -> list[str]:
    return sorted(items)[:_REPORTED_PATHS]


def _content_entries(
    repository: GitRepository, changes: tuple[tuple[str, str], ...]
) -> list[list[str]]:
    staged: dict[str, str] = {}
    names = [str(repository.top / item) for code, item in changes if code != "??"]
    for start in range(0, len(names), 200):
        listing = repository.raw(
            "--literal-pathspecs", "ls-files", "-s", "-z", "--", *names[start:start + 200]
        ).decode("utf-8")
        for row in filter(None, listing.split("\0")):
            identity, item = row.split("\t", 1)
            staged[item] = staged.get(item, "") + identity + ";"
    return [
        [code, item, staged.get(item, ""), _file_digest(repository.top / item)]
        for code, item in sorted(changes)
    ]


def _file_digest(path: Path) -> str:
    if path.is_symlink():
        return "link:" + os.readlink(path)
    if not path.is_file():
        return "absent" if not path.exists() else "directory"
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(paths: ProposalPaths, worktree: dict[str, Any]) -> str:
    """Identity of the exact proposal bytes, Git position, and local edits."""

    payload = {
        "handoff_version": 1,
        "proposal": paths.relative,
        "artifacts": {name: _file_digest(paths.directory / name) for name in ARTIFACT_NAMES},
        "git": worktree["git"], "branch": worktree["branch"], "head": worktree["head"],
        "entries": worktree["entries"],
    }
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()


def portability(tracking: dict[str, Any], worktree: dict[str, Any]) -> dict[str, Any]:
    """What another machine would miss. Local refs only; nothing is fetched."""

    if worktree["git"] != "available" or tracking["mode"] == "unknown":
        return {"other_machine": "unknown", "reasons": ["git_unavailable"]}
    reasons = [
        name for name, present in (
            ("product_changes_uncommitted", worktree["change_count"]),
            ("proposal_files_not_in_git", tracking["not_in_git"]),
            ("proposal_files_uncommitted", tracking["uncommitted"]),
            ("commits_not_pushed", worktree["unpushed_commits"]),
            ("no_upstream", worktree["unpushed_commits"] is None),
        ) if present
    ]
    return {"other_machine": "incomplete" if reasons else "matches_last_fetch",
            "reasons": reasons}


def other_worktrees(project_root: Path, short_name: str) -> list[dict[str, Any]]:
    """Linked worktrees that hold the named proposal, for a wrong-directory start."""

    try:
        repository = GitRepository(project_root)
        prefix = project_root.resolve().relative_to(repository.top)
        listing = repository.raw("worktree", "list", "--porcelain", "-z").decode("utf-8")
    except (GitEvidenceError, ValueError):
        return []
    found = []
    for block in listing.split("\0\0"):
        fields = dict(
            (line.split(" ", 1) + [""])[:2] for line in block.split("\0") if line
        )
        top = Path(fields.get("worktree", ""))
        if not fields.get("worktree") or top.resolve() == repository.top:
            continue
        for relative in (f"sdd/{short_name}", f"sdd/changes/{short_name}"):
            if os.path.lexists(top / prefix / relative / "proposal.md"):
                found.append({
                    "path": str(top),
                    "branch": fields.get("branch", "").removeprefix("refs/heads/") or None,
                    "proposal": relative,
                })
    return found


def next_step(
    state: str, *, operation: dict[str, Any] | None, blocked: bool, plan_changed: bool,
    pending_tasks: bool, candidate_changed: bool,
) -> str:
    if plan_changed:
        return "revise_and_reapprove"
    if blocked:
        return "stop"
    if operation is not None and operation["state"] == "staged":
        return "resume_operation"
    if state in {"completed", "abandoned"}:
        return "none"
    if state == "accepted":
        return "rework_acceptance" if candidate_changed else "await_integration"
    if state == "draft":
        return "request_approval"
    return "continue_task" if pending_tasks else "request_acceptance"
