"""Read-only evidence for taking over one proposal from another session or Agent.

Everything is rebuilt from project files and Git, so an interrupted session
needs no written summary. A summary can carry the fingerprint; a different
current fingerprint proves only that it is stale, not who changed what.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from .active_metadata import (
    UNAPPROVED,
    ActiveMetadata,
    ActiveMetadataError,
    parse_active_metadata,
)
from .approval import (
    ApprovalManifestError,
    approval_manifest_sha256,
    compare_approval_manifests,
    parse_approval_manifest,
    project_approval_manifest,
    serialize_approval_manifest,
)
from .archive_index import validate_archive_index
from .archive_model import ArchiveRecord, load_archive_records
from .discovery import IN_PLACE_WORKFLOW, ProposalPaths
from .git_state import ARTIFACT_NAMES, GitEvidenceError, GitRepository
from .managed_state import (
    ManagedStateError,
    compare_attested_state,
    unauthorized_revision_drift,
)
from .model import CanonicalProposal
from .parallel import is_worker_branch
from .scanner import scan_tasks
from .snapshot import SnapshotManifest, build_snapshot
from .task_identity import task_digest
from .terminal_transitions import fixed_record, verify_staged_closure
from .transitions import (
    TransitionError,
    approve_operation_id,
    complete_task_operation_id,
    pending_revision_proven,
    replace_task_uncompletion,
)


_REPORTED_PATHS = 20
_CONFLICT_CODES = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})


def inspect_operation(
    paths: ProposalPaths, model: CanonicalProposal, snapshot: SnapshotManifest
) -> dict[str, Any] | None:
    """Classify the last managed write as committed or staged.

    A staged write is reported only when its stored identity can be recomputed
    from current bytes; the retry path proves the same evidence again.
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
        if (
            approve_operation_id(digest, manifest) == metadata.operation_id
            and metadata.manifest_sha256 == manifest
            and not _drift(metadata, replace(model, status="approved"))
        ):
            return _staged(operation, "approve", ["--expected-snapshot", digest])
    revision = metadata.revision
    if (
        metadata.operation_kind == "begin-revision"
        and isinstance(revision, dict) and revision.get("phase") == "pending"
        and pending_revision_proven(paths, model, metadata)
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
    if metadata.operation_kind == "create":
        # Parsing already proved the identity against its creation evidence.
        return operation
    unproven = metadata.terminal is not None and not paths.in_place
    if unproven or _drift(metadata, model):
        return {**operation, "state": "unverified"}
    return operation


def _drift(metadata: ActiveMetadata, model: CanonicalProposal) -> bool:
    """Whether managed facts differ from the attested ones, or cannot be proven."""

    revision = metadata.revision
    compare = (
        unauthorized_revision_drift
        if isinstance(revision, dict) and revision.get("phase") == "open"
        else compare_attested_state
    )
    try:
        return metadata.attestation is None or bool(compare(metadata.attestation, model, metadata))
    except ManagedStateError:
        return True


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


def _staged_closure(
    paths: ProposalPaths, model: CanonicalProposal, raw: bytes
) -> dict[str, Any] | None:
    try:
        if paths.in_place:
            record = fixed_record(paths, allow_staged=True)
        else:
            value = json.loads(raw)
            closing = isinstance(value, dict) and isinstance(value.get("terminal"), dict)
            record = verify_staged_closure(paths, model, value) if closing else None
    except (
        TransitionError, ActiveMetadataError, ApprovalManifestError, ManagedStateError, ValueError
    ):
        return None
    if record is None or (paths.in_place and model.status == record.terminal_status):
        return None
    single_line = not set("\r\n") & set(record.summary)
    arguments = [
        "--expected-snapshot", record.before_snapshot.snapshot_digest,
        # One token, so a summary that looks like an option stays a value.
        f"--summary={record.summary}" if single_line else "--staged-summary",
    ]
    if paths.workflow == IN_PLACE_WORKFLOW and record.command == "archive":
        arguments.append("--local-closure")
    if paths.workflow == IN_PLACE_WORKFLOW and record.command == "abandon":
        arguments += ["--confirmed-change-id", str(json.loads(raw)["change_id"])]
    return _staged(
        {
            "kind": record.command, "operation_id": json.loads(raw)["last_operation"]["operation_id"],
            "task_ordinal": None, "source_status": record.source_status,
        },
        record.command, arguments,
    )


def archived_change(
    project_root: Path, short_name: str
) -> tuple[ArchiveRecord | None, list[str], bool]:
    """Find a closure whose directory already moved, and whether INDEX is stale."""

    root = project_root / "sdd/archive"
    if root.is_symlink() or not root.is_dir():
        return None, [], False
    scan = load_archive_records(root)
    found = [item for item in scan.records if item.short_name == short_name]
    stale = not scan.diagnostics and bool(validate_archive_index(root, scan.records))
    names = [f"sdd/archive/{item.directory_name}" for item in found]
    return (found[0] if len(found) == 1 else None), names, stale


def inspect_worktree(paths: ProposalPaths) -> dict[str, Any]:
    """Local position and uncommitted product work, without touching either."""

    unknown: dict[str, Any] = {
        "git": "unavailable", "path": str(paths.project_root), "branch": None, "head": None,
        "unpushed_commits": None, "staged": [], "unstaged": [], "untracked": [],
        "conflicted": [], "change_count": 0, "absent_and_ignored": [], "absent_in_head": [],
        "upstream_only_commits": None, "entries": [],
    }
    try:
        repository = GitRepository(paths.project_root)
    except GitEvidenceError:
        return unknown
    try:
        prefix = repository.relative(paths.directory)
        own = {f"{prefix}/{name}" for name in ARTIFACT_NAMES}
        # Odd file names must never hide a conflict elsewhere in the project.
        changes = repository.worktree_changes(errors="surrogateescape")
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
        behind = repository.run("rev-list", "--count", "HEAD..@{upstream}")
        committed = repository.entries("HEAD", [f"{prefix}/{name}" for name in absent]) if (
            absent and head.returncode == 0
        ) else {}
        branch = repository.current_ref()
        return {
            "git": "available", "path": str(repository.top),
            "branch": branch.removeprefix("refs/heads/") if branch else None,
            "head": head.stdout.decode().strip() or None,
            "unpushed_commits": int(ahead.stdout) if ahead.returncode == 0 else None,
            "upstream_only_commits": int(behind.stdout) if behind.returncode == 0 else None,
            "staged": _some(item for code, item in product
                            if code[0] not in " ?" and code not in _CONFLICT_CODES),
            "unstaged": _some(item for code, item in product
                              if code[1] not in " ?" and code not in _CONFLICT_CODES),
            "untracked": _some(item for code, item in product if code == "??"),
            "conflicted": _some(item for code, item in changes if code in _CONFLICT_CODES),
            "change_count": len(product),
            "absent_and_ignored": ignored if proposal_tracked else [],
            "absent_in_head": sorted(name for name, item in committed.items() if item.oid),
            "entries": _content_entries(repository, changes),
        }
    except (GitEvidenceError, ValueError, OSError):
        return {**unknown, "git": "unreadable"}


def _some(items: Any) -> list[str]:
    return [
        item.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")
        for item in sorted(items)[:_REPORTED_PATHS]
    ]


def _content_entries(
    repository: GitRepository, changes: tuple[tuple[str, str], ...]
) -> list[list[str]]:
    staged: dict[str, str] = {}
    names = [str(repository.top / item) for code, item in changes if code != "??"]
    for start in range(0, len(names), 200):
        listing = repository.raw(
            "--literal-pathspecs", "ls-files", "-s", "-z", "--", *names[start:start + 200]
        ).decode("utf-8", "surrogateescape")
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
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        executable = os.fstat(stream.fileno()).st_mode & 0o100
    return digest + ":x" if executable else digest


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
    ).encode("utf-8", "surrogateescape")).hexdigest()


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
            ("upstream_commits_not_merged", worktree["upstream_only_commits"]),
            ("no_upstream", worktree["unpushed_commits"] is None),
        ) if present
    ]
    return {"other_machine": "incomplete" if reasons else "matches_last_fetch",
            "reasons": reasons}


def _progress(tasks: str, *, completed: bool = True) -> Counter[str]:
    return Counter(
        task_digest(item.text) for item in scan_tasks(tasks).tasks if item.completed is completed
    )


def upstream_progress(paths: ProposalPaths, worktree: dict[str, Any]) -> bool:
    """Whether the last fetched upstream holds proposal work missing here."""

    if not worktree["upstream_only_commits"]:
        return False
    try:
        repository = GitRepository(paths.project_root)
        proposal = repository.relative(paths.proposal)
        names = [f"{repository.relative(paths.directory)}/{name}" for name in ARTIFACT_NAMES]
        theirs = repository.entries("@{upstream}", names)
        archived = bool(
            _archives(repository, paths, "@{upstream}") - _archives(repository, paths, "HEAD")
        )
        if not worktree["unpushed_commits"]:
            return archived or theirs != repository.entries("HEAD", names)
        # Diverged history may only have been rebased or amended here. A version of
        # these files that this worktree never had is work done elsewhere, and
        # rewriting local history never legitimately drops a completed task.
        if repository.branch_was_at(repository.commit("@{upstream}")):
            tasks = repository.blob("@{upstream}", repository.relative(paths.tasks)) or b""
            done = _progress(tasks.decode("utf-8"))
            return bool(done - _progress(paths.tasks.read_text("utf-8")))
        if theirs[proposal].oid is None:
            # Archiving moves the file, so its absence is progress once it was there.
            return archived or bool(repository.text(
                "--literal-pathspecs", "rev-list", "--max-count=1", "--full-history",
                "HEAD..@{upstream}", "--", str(repository.top / proposal),
            ))
        return not repository.had_together(
            "HEAD", {path: item.oid for path, item in theirs.items()}
        )
    except (GitEvidenceError, ValueError):
        return False


def _archives(repository: GitRepository, paths: ProposalPaths, commit: str) -> set[str]:
    """Archive directories of this short name in one commit."""

    prefix = repository.relative(paths.project_root / "sdd/archive") + "/"
    names = repository.raw(
        "--literal-pathspecs", "ls-tree", "-z", "--name-only", "--full-tree", commit, "--", prefix
    ).decode("utf-8", "surrogateescape").split("\0")
    ending = re.compile(
        rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(paths.directory.name)}(-abandoned)?"
    )
    return {name for name in names if ending.fullmatch(name.removeprefix(prefix))}


def progress_elsewhere(
    paths: ProposalPaths, worktrees: list[dict[str, Any]], change_id: str | None
) -> list[str]:
    """Worktrees where this same change has completed tasks that are open here."""

    if not worktrees:
        return []
    tasks = paths.tasks.read_text("utf-8")
    here, open_here = _progress(tasks), _progress(tasks, completed=False)
    repository = GitRepository(paths.project_root)
    prefix = repository.relative(paths.project_root)
    ahead = []
    for item in worktrees:
        if is_worker_branch(repository, item["branch"]):
            continue
        directory = Path(item["path"]) / prefix / item["proposal"]
        try:
            theirs = _progress((_checked_out(directory, "tasks.md") or b"").decode("utf-8"))
            value = json.loads(_checked_out(directory, ".sdd/metadata.json") or b"{}")
        except (OSError, ValueError):
            continue
        same = isinstance(value, dict) and value.get("change_id") == change_id
        missing = theirs - here
        if change_id is None:
            # Without an identity, a shared name alone does not prove the same work.
            missing &= open_here
        if same and missing:
            ahead.append(item["path"])
    return ahead


def approval_elsewhere(
    paths: ProposalPaths, worktrees: list[dict[str, Any]], change_id: str | None
) -> list[dict[str, Any]]:
    """Worktrees where this same change has an approval this one does not follow from.

    An approval found in this branch's own history is older and needs no choice.
    """

    if not worktrees or change_id is None:
        return []
    repository = GitRepository(paths.project_root)
    prefix = repository.relative(paths.project_root)
    own = _approval(paths.directory)
    found = []
    for item in worktrees:
        if is_worker_branch(repository, item["branch"]):
            continue
        directory = Path(item["path"]) / prefix / item["proposal"]
        other = _approval(directory)
        if (
            other is None or other[0].change_id != change_id
            or other[0].approval_state == UNAPPROVED
        ):
            continue
        revising = other[0].approval_state == "invalidated"
        same = own is not None and other[1] is not None and own[1] == other[1]
        if same and not revising:
            continue
        # The approval an open revision left is older, so only its current text
        # tells whether that revision is known here.
        names = (
            (".sdd/metadata.json", "proposal.md", "tasks.md") if revising
            else (".sdd/approval-manifest.json",)
        )
        if all(
            (directory / name).is_file() and (paths.directory / name).is_file()
            and (directory / name).read_bytes() == (paths.directory / name).read_bytes()
            for name in names
        ) or _known_version(repository, paths, directory, names):
            continue
        differences = [] if same or own is None or own[1] is None or other[1] is None else [
            difference.to_dict() for difference in compare_approval_manifests(
                parse_approval_manifest(own[1]), parse_approval_manifest(other[1])
            )
        ]
        found.append({
            "path": item["path"], "branch": item["branch"],
            "approval_state": other[0].approval_state, "differences": differences,
        })
    return found


def _known_version(
    repository: GitRepository, paths: ProposalPaths, directory: Path, names: tuple[str, ...]
) -> bool:
    """Whether this branch's own history already holds that worktree's version."""

    try:
        return repository.had_together("HEAD", {
            f"{repository.relative(paths.directory)}/{name}":
                repository.text("hash-object", str(directory / name))
                if (directory / name).is_file() else _index_oid(directory, name)
            for name in names
        })
    except GitEvidenceError:
        return False


def _index_oid(directory: Path, name: str) -> str:
    """The object of a file that was never checked out here, never of a deleted one."""

    repository = GitRepository(directory)
    path = repository.relative(directory.resolve() / name)
    fields = repository.text(
        "--literal-pathspecs", "ls-files", "-t", "-s", "--", str(directory.resolve() / name)
    ).split()
    if not fields:
        return repository.text("rev-parse", "--verify", "--quiet", f"HEAD:{path}")
    if fields[0] != "S":
        raise GitEvidenceError(f"{name} is missing from the worktree")
    return fields[2]


def _checked_out(directory: Path, name: str) -> bytes | None:
    """One proposal file. A sparse checkout holds it only in the Git index."""

    try:
        return (directory / name).read_bytes()
    except FileNotFoundError:
        try:
            return GitRepository(directory).raw("cat-file", "blob", _index_oid(directory, name))
        except (GitEvidenceError, ValueError):
            return None


def _approval(directory: Path) -> tuple[ActiveMetadata, bytes | None] | None:
    try:
        stored = _checked_out(directory, ".sdd/metadata.json")
        if stored is None:
            return None
        metadata = parse_active_metadata(stored)
        raw = _checked_out(directory, ".sdd/approval-manifest.json") if (
            metadata.approval_state != UNAPPROVED
        ) else None
        if raw is not None:
            parse_approval_manifest(raw)
    except (OSError, ValueError):
        return None
    return metadata, raw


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
            if any(os.path.lexists(top / prefix / relative / name)
                   for name in ARTIFACT_NAMES):
                found.append({
                    "path": str(top),
                    "branch": fields.get("branch", "").removeprefix("refs/heads/") or None,
                    "proposal": relative,
                })
    return found


def next_step(
    state: str, *, operation: dict[str, Any] | None, blocked: bool, plan_changed: bool,
    pending_tasks: bool, candidate_changed: bool, tasks_only: bool = False,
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
        # The user already confirmed this goal; only its split is being changed.
        return "approve_tasks_revision" if tasks_only else "request_approval"
    if state != "approved":
        return "stop"
    return "continue_task" if pending_tasks else "request_acceptance"
