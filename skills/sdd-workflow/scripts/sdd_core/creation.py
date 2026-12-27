"""Atomic reservation of a new in-place proposal with an immutable identity."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .active_metadata import (
    IN_PLACE_METADATA_VERSION,
    UNAPPROVED,
    ActiveMetadata,
    create_operation_id,
    serialize_active_metadata,
)
from .atomic_write import atomic_replace_bytes
from .discovery import (
    IN_PLACE_WORKFLOW,
    ProposalPaths,
    detect_workflow,
    fixed_root,
    hidden_proposals,
    validate_short_name,
)
from .transitions import TransitionError, load_in_place_metadata


RESERVED_NAMES = frozenset({"archive", "changes"})


@dataclass(frozen=True, slots=True)
class CreationResult:
    directory: Path
    change_id: str
    operation_id: str
    applied: bool
    missing_artifacts: tuple[str, ...]


def create_change(
    project_root: Path, short_name: str, *, now_utc: datetime | None = None
) -> CreationResult:
    """Reserve sdd/<short-name>/ once; an interrupted reservation keeps its ID."""

    validate_short_name(short_name)
    if short_name in RESERVED_NAMES:
        raise TransitionError(
            "ERROR_RESERVED_SHORT_NAME", "choose_short_name",
            f"Short name is reserved for a workflow container: {short_name}",
        )
    root = project_root.resolve(strict=True)
    sdd = root / "sdd"
    if sdd.is_symlink() or (sdd.exists() and not sdd.is_dir()):
        raise TransitionError(
            "ERROR_SYMLINK_UNSUPPORTED", "inspect_project_path", f"Unsafe proposal root: {sdd}"
        )
    target = sdd / short_name
    conflicts = _name_conflicts(sdd, short_name)
    if conflicts:
        raise _collision(short_name, conflicts, root)
    if target.is_symlink() or target.exists():
        return _resume(root, sdd, target)

    change_id = str(uuid.uuid4())
    operation_id = create_operation_id(change_id, short_name)
    moment = datetime.now(timezone.utc) if now_utc is None else now_utc
    metadata = ActiveMetadata(
        approval_state=UNAPPROVED,
        approval_model_version=0,
        manifest_sha256="",
        operation_kind="create",
        operation_id=operation_id,
        metadata_version=IN_PLACE_METADATA_VERSION,
        change_id=change_id,
        origin={
            "short_name": short_name,
            "created_at": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "operation_id": operation_id,
        },
    )
    sdd.mkdir(mode=0o755, exist_ok=True)
    # The directory becomes visible only together with its identity, so an
    # interrupted create can never look like an unversioned legacy draft.
    staging = Path(tempfile.mkdtemp(prefix=f".create-{short_name}.", suffix=".tmp", dir=sdd))
    try:
        (staging / ".sdd").mkdir(mode=0o700)
        atomic_replace_bytes(
            staging / ".sdd/metadata.json", serialize_active_metadata(metadata)
        )
        os.chmod(staging, 0o755)
        try:
            os.rename(staging, target)
        except OSError as error:
            raise _collision(short_name, [target], root) from error
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return CreationResult(target, change_id, operation_id, True, ("proposal.md", "tasks.md"))


def _resume(root: Path, sdd: Path, target: Path) -> CreationResult:
    if (
        target.is_symlink()
        or not target.is_dir()
        or detect_workflow(target, nested=False) != IN_PLACE_WORKFLOW
    ):
        raise _collision(target.name, [target], root)
    metadata = load_in_place_metadata(
        ProposalPaths(root, sdd, target, target / "proposal.md", target / "tasks.md",
                      IN_PLACE_WORKFLOW)
    )
    missing = tuple(
        name for name in ("proposal.md", "tasks.md") if not os.path.lexists(target / name)
    )
    if not missing or metadata.approval_state != UNAPPROVED or metadata.terminal is not None:
        raise _collision(target.name, [target], root)
    return CreationResult(
        target, metadata.change_id or "", metadata.origin["operation_id"], False, missing
    )


def _name_conflicts(sdd: Path, short_name: str) -> list[Path]:
    conflicts: list[Path] = []
    if not sdd.is_dir():
        return conflicts
    nested = sdd / "changes" / short_name
    if short_name in hidden_proposals(sdd) or (
        fixed_root(sdd) is not None and os.path.lexists(nested)
    ):
        conflicts.append(nested)
    archive = sdd / "archive"
    if archive.is_dir():
        pattern = re.compile(rf"^\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(short_name)}(-abandoned)?$")
        conflicts.extend(sorted(item for item in archive.iterdir() if pattern.fullmatch(item.name)))
    return conflicts


def _collision(short_name: str, conflicts: list[Path], root: Path) -> TransitionError:
    paths = [item.relative_to(root).as_posix() for item in conflicts]
    return TransitionError(
        "ERROR_PROPOSAL_PATH_COLLISION",
        "choose_short_name",
        f"Short name {short_name!r} is already in use: {', '.join(paths)}",
        data={"conflicts": paths},
    )


def require_unique_identity(paths: ProposalPaths, change_id: str) -> None:
    """Refuse mutation while several directories claim the same change ID."""

    claimed: list[str] = []
    for parent in (paths.sdd_root, paths.sdd_root / "changes", paths.sdd_root / "archive"):
        if not parent.is_dir() or parent.is_symlink():
            continue
        for directory in sorted(parent.iterdir()):
            metadata = directory / ".sdd/metadata.json"
            if directory.is_symlink() or metadata.is_symlink() or not metadata.is_file():
                continue
            try:
                value = json.loads(metadata.read_bytes())
            except (OSError, ValueError):
                continue
            if isinstance(value, dict) and value.get("change_id") == change_id:
                claimed.append(directory.relative_to(paths.project_root).as_posix())
    if claimed != [paths.relative]:
        raise TransitionError(
            "CHANGE_ID_CONFLICT",
            "inspect_machine_metadata",
            f"Change ID {change_id} is claimed by: {', '.join(claimed)}",
            data={"conflicts": claimed},
        )
