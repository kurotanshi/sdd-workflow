"""The confirmed goal: the part of an approval that only the user may change.

The last Approval Manifest already records what the user confirmed. How that goal
is split into tasks may change without asking again; everything else may not.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from .active_metadata import ActiveMetadataError, parse_active_metadata
from .approval import (
    ApprovalDifference,
    ApprovalManifest,
    ApprovalManifestError,
    approval_manifest_sha256,
    compare_approval_manifests,
    parse_approval_manifest,
    project_approval_manifest,
)
from .discovery import ProposalPaths
from .model import CanonicalProposal
from .transitions import TransitionError, approval_started


PLAN_HEADING = "### 平行執行"
_ID = r"`T[1-9][0-9]?`"
PLAN_ROW = re.compile(
    rf"^`(?P<id>T[1-9][0-9]?)`：前置 (?P<needs>無|{_ID}(?:、{_ID})*)；"
    r"範圍 (?P<scope>`[^`]+`(?:、`[^`]+`)*)$"
)


def confirmed_goal(manifest: ApprovalManifest) -> ApprovalManifest:
    """The part of an approval that only the user decides: everything but the split."""

    kept: list[str] = []
    section: list[str] = []
    for line in (*manifest.scope, "### "):
        if line.startswith("### "):
            # Prose under the same heading is approved content, not a plan.
            if not (
                section and section[0] == PLAN_HEADING and len(section) > 1
                and all(PLAN_ROW.match(item) for item in section[1:])
            ):
                kept.extend(section)
            section = []
        section.append(line)
    return replace(manifest, scope=tuple(kept), tasks=())


def revision_scope(paths: ProposalPaths, model: CanonicalProposal) -> str | None:
    """Whether an open revision changes nothing, only the task split, or the goal."""

    machine = paths.directory / ".sdd"
    metadata_path, manifest_path = machine / "metadata.json", machine / "approval-manifest.json"
    if model.status != "draft" or any(
        item.is_symlink() or not item.is_file() for item in (metadata_path, manifest_path)
    ):
        return None
    try:
        metadata = parse_active_metadata(metadata_path.read_bytes())
        approved = parse_approval_manifest(manifest_path.read_bytes())
        current = project_approval_manifest(model)
    except (ActiveMetadataError, ApprovalManifestError):
        return None
    revision = metadata.revision
    if (
        metadata.approval_state != "invalidated"
        or not isinstance(revision, dict) or revision.get("phase") != "open"
        or metadata.manifest_sha256 != approval_manifest_sha256(manifest_path.read_bytes())
    ):
        return None
    if current == approved:
        return "none"
    return "goal" if goal_differences(approved, model) else "tasks"


def goal_differences(
    approved: ApprovalManifest, model: CanonicalProposal
) -> tuple[ApprovalDifference, ...]:
    """Differences the user must confirm, including reworded completed work."""

    found = compare_approval_manifests(
        confirmed_goal(approved), confirmed_goal(project_approval_manifest(model))
    )
    reworded = tuple(
        ApprovalDifference(
            f"/tasks/{task.ordinal - 1}/text", "changed",
            next(iter(approved.tasks[task.ordinal - 1:task.ordinal]), None), task.text,
        )
        for task in model.tasks
        if task.completed and approved.tasks[task.ordinal - 1:task.ordinal] != (task.text,)
    )
    return (*found, *reworded)


def require_same_goal(paths: ProposalPaths, model: CanonicalProposal) -> None:
    """Allow approval without the user only when the last confirmed goal is unchanged."""

    if approval_started(paths, model) or revision_scope(paths, model) in {"none", "tasks"}:
        return
    manifest = paths.directory / ".sdd/approval-manifest.json"
    differences: list[dict[str, Any]] = []
    if revision_scope(paths, model) == "goal":
        differences = [
            item.to_dict()
            for item in goal_differences(parse_approval_manifest(manifest.read_bytes()), model)
        ]
    raise TransitionError(
        "ERROR_GOAL_CONFIRMATION_REQUIRED", "request_goal_confirmation",
        "Only the user can approve a first goal or a changed goal, behavior, or acceptance",
        data={"differences": differences},
    )
