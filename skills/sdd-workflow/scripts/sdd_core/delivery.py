"""Revocable acceptance and read-only integration evidence for in-place proposals.

Acceptance binds an approved, fully completed proposal to a committed product
baseline. Completion through a pull request is derived from the target branch
and is never written back. Ancestry, branch names, file lists and patch
similarity are not treated as proof; exact accepted content is.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import cache
from hashlib import sha256
from typing import Any

from .active_metadata import ActiveMetadata, parse_active_metadata, serialize_active_metadata
from .approval import approval_manifest_sha256
from .atomic_write import atomic_replace_bytes
from .discovery import IN_PLACE_WORKFLOW, ProposalPaths
from .git_state import ARTIFACT_NAMES, GitEvidenceError, GitRepository, TreeEntry
from .managed_state import compare_attested_state, create_attestation
from .model import CanonicalProposal
from .snapshot import SnapshotManifest, build_snapshot
from .terminal_transitions import require_archivable
from .transitions import TransitionError


ACCEPTANCE_VERSION = 1
_OID = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_ACCEPTANCE_FIELDS = frozenset({
    "acceptance_version", "acceptance_id", "source_snapshot", "summary", "accepted_at",
    "target_ref", "base_commit", "head_commit", "changes", "record_tracked", "supersedes",
})
_REPORTED_PATHS = 20


@dataclass(slots=True)
class _Unresolved:
    """An unaccepted change an integrating commit made to one path."""

    path: str
    before: TreeEntry
    after: TreeEntry


@dataclass(frozen=True, slots=True)
class AcceptanceResult:
    acceptance_id: str
    applied: bool
    record: dict[str, Any]


def accept_change(
    paths: ProposalPaths,
    model: CanonicalProposal,
    snapshot: SnapshotManifest,
    expected_snapshot: str,
    summary: str,
    *,
    target: str | None = None,
    supersedes: str | None = None,
    now_utc: datetime | None = None,
) -> AcceptanceResult:
    _require_in_place(paths)
    metadata = require_archivable(paths, model, snapshot, expected_snapshot)
    try:
        repository = GitRepository(paths.project_root)
        head = repository.commit("HEAD")
    except GitEvidenceError as error:
        raise _git_required(str(error)) from error

    if metadata.acceptance is not None:
        current = validate_acceptance(metadata.acceptance)
        same_request = (
            current["source_snapshot"] == snapshot.to_dict()
            and current["summary"] == summary
            and current["supersedes"] == supersedes
            and (target is None or _resolve_target(repository, target) == current["target_ref"])
        )
        if same_request and _candidate(repository, paths, current)["state"] == "unchanged":
            return AcceptanceResult(current["acceptance_id"], False, current)
        raise TransitionError(
            "ERROR_ACCEPTANCE_ACTIVE", "withdraw_acceptance",
            "Another acceptance is active; withdraw it before accepting changed results",
            data={"acceptance_id": current["acceptance_id"]},
        )
    # The proposal snapshot does not change across accept/withdraw. Requiring the
    # withdrawn ID stops a delayed retry from silently restoring old acceptance.
    previous = (
        metadata.acceptance_history[-1].get("acceptance_id")
        if metadata.acceptance_history else None
    )
    if supersedes != previous:
        raise TransitionError(
            "ERROR_ACCEPTANCE_SUPERSEDES_MISMATCH", "refresh_status",
            "Acceptance must name the latest withdrawn acceptance it supersedes",
            data={"expected_supersedes": previous},
        )

    target_ref = _resolve_target(repository, target)
    if target_ref == repository.current_ref():
        raise TransitionError(
            "ERROR_DELIVERY_TARGET_INVALID", "select_delivery_target",
            f"The delivery target is the branch being accepted: {target_ref}",
        )
    dirty = _dirty_product_paths(repository, paths)
    if dirty:
        raise TransitionError(
            "ERROR_ACCEPTANCE_BASELINE_DIRTY", "commit_product_changes",
            "Accepted product results must be committed so they can be verified later",
            data={"paths": dirty[:_REPORTED_PATHS], "path_count": len(dirty)},
        )
    try:
        base = repository.text("merge-base", repository.commit(target_ref), head)
        changes = _product_changes(repository, paths, base, head)
        record_tracked = _record_tracked(repository, paths)
        ignored = not record_tracked and repository.run(
            "check-ignore", "--no-index", "-q", "--", str(paths.directory / ".sdd/metadata.json")
        ).returncode == 0
    except GitEvidenceError as error:
        raise _git_required("The delivery target shares no verifiable history") from error
    if not changes and ignored:
        raise TransitionError(
            "ERROR_ACCEPTANCE_BASELINE_EMPTY", "confirm_local_closure",
            "No product change or shareable acceptance record exists to integrate",
        )

    core = {
        "acceptance_version": ACCEPTANCE_VERSION,
        "source_snapshot": snapshot.to_dict(),
        "summary": summary,
        "target_ref": target_ref,
        "base_commit": base,
        "head_commit": head,
        "changes": [item.to_dict() for item in changes],
        "record_tracked": record_tracked,
        "supersedes": supersedes,
    }
    acceptance_id = _acceptance_id(core)
    record = {**core, "acceptance_id": acceptance_id, "accepted_at": _timestamp(now_utc)}
    _write(paths, model, metadata.successor("accept", acceptance_id, acceptance=record))
    return AcceptanceResult(acceptance_id, True, record)


def withdraw_acceptance(
    paths: ProposalPaths,
    model: CanonicalProposal,
    metadata: ActiveMetadata,
    expected_acceptance: str,
    reason: str,
    *,
    now_utc: datetime | None = None,
) -> AcceptanceResult:
    _require_in_place(paths)
    if metadata.acceptance is None:
        last = metadata.acceptance_history[-1] if metadata.acceptance_history else {}
        withdrawn = last.get("withdrawn")
        if (
            last.get("acceptance_id") == expected_acceptance
            and isinstance(withdrawn, dict)
            and withdrawn.get("reason") == reason
        ):
            return AcceptanceResult(expected_acceptance, False, last)
        raise TransitionError(
            "ERROR_ACCEPTANCE_NOT_ACTIVE", "refresh_status", "No active acceptance to withdraw"
        )
    record = validate_acceptance(metadata.acceptance)
    if record["acceptance_id"] != expected_acceptance:
        raise TransitionError(
            "ERROR_ACCEPTANCE_MISMATCH", "refresh_status",
            "Expected acceptance does not match the active acceptance",
        )
    # Local edits cannot undo integration, so the accepted snapshot is judged here.
    if evaluate_delivery(paths, metadata)["delivery"]["state"] == "integrated":
        raise TransitionError(
            "ERROR_INVALID_SOURCE_STATE", "create_or_select_proposal",
            "Integrated results are completed history; use a new proposal for later changes",
        )
    if metadata.attestation is None:
        raise TransitionError(
            "ERROR_MANAGED_STATE_ATTESTATION_REQUIRED", "inspect_machine_metadata",
            "Accepted proposal has no managed-state attestation",
        )
    # Plan prose may have changed; status, tasks, and metadata may not, because
    # rewriting the attestation would otherwise legitimize an out-of-band edit.
    drift = compare_attested_state(metadata.attestation, model, metadata)
    if drift:
        raise TransitionError(
            "OUT_OF_BAND_DRIFT", "inspect_managed_state_drift",
            "Managed fields differ from attestation; editor and cause are unknown",
            data={"differences": [item.to_dict() for item in drift]},
        )
    withdrawn_record = {
        **record, "withdrawn": {"reason": reason, "withdrawn_at": _timestamp(now_utc)}
    }
    operation_id = hashlib.sha256(
        f"withdraw-acceptance\0{expected_acceptance}\0{reason}".encode("utf-8")
    ).hexdigest()
    _write(paths, model, metadata.successor(
        "withdraw-acceptance", operation_id, acceptance=None,
        acceptance_history=(*metadata.acceptance_history, withdrawn_record),
    ))
    return AcceptanceResult(expected_acceptance, True, withdrawn_record)


def evaluate_delivery(
    paths: ProposalPaths, metadata: ActiveMetadata, snapshot: SnapshotManifest | None = None
) -> dict[str, Any]:
    """Judge candidate drift and integration independently, without any write.

    Without a snapshot only the accepted evidence is judged, not local edits.
    """

    record = validate_acceptance(metadata.acceptance)
    delivery: dict[str, Any] = {
        "state": "pending", "target_ref": record["target_ref"], "integrated_commit": None,
        "integrated_on": None, "current_product": "unknown", "record_on_target": None,
        "missing_on_target": [], "reasons": [], "remote_freshness": "not_verified",
    }
    candidate: dict[str, Any] = {"state": "unknown", "changed_paths": [], "changed_count": 0}
    snapshot_matches = snapshot is None or snapshot.to_dict() == record["source_snapshot"]
    try:
        repository = GitRepository(paths.project_root)
    except GitEvidenceError:
        delivery["reasons"].append("git_unavailable")
        return {"candidate": candidate, "delivery": delivery}
    try:
        candidate = _candidate(repository, paths, record)
    except GitEvidenceError:
        pass
    if not snapshot_matches:
        candidate = {**candidate, "state": "changed", "proposal_changed": True}
    try:
        _evaluate_target(repository, paths, metadata, record, delivery)
    except GitEvidenceError:
        delivery["reasons"].append("target_history_unavailable")
    if not snapshot_matches:
        delivery["reasons"].append("proposal_snapshot_changed")
    delivery["reasons"] = sorted(set(delivery["reasons"]))
    if delivery["integrated_commit"] is not None:
        # A later edit, here or on the target, cannot undo history. The caller
        # reports the contradiction and never offers the acceptance again.
        delivery["state"] = "integrated"
    else:
        delivery["integrated_commit"] = delivery["integrated_on"] = None
    return {"candidate": candidate, "delivery": delivery}


def _evaluate_target(
    repository: GitRepository,
    paths: ProposalPaths,
    metadata: ActiveMetadata,
    record: dict[str, Any],
    delivery: dict[str, Any],
) -> None:
    reasons = delivery["reasons"]
    try:
        tip = repository.commit(record["target_ref"])
    except GitEvidenceError:
        reasons.append("target_ref_unavailable")
        return
    try:
        base = repository.commit(record["base_commit"])
    except GitEvidenceError:
        reasons.append("base_commit_unavailable")
        return
    accepted = {item["path"]: TreeEntry(**item) for item in record["changes"]}
    # A local-only proposal is judged by exact product content alone. Dropping a
    # record from Git after acceptance must not lower what was accepted.
    record_required = (
        record["record_tracked"] or not accepted or _record_tracked(repository, paths)
    )

    @cache
    def record_state(commit: str) -> dict[str, str]:
        return _record_state(repository, paths, commit, metadata, record)

    @cache
    def parts(commit: str) -> frozenset[str]:
        """Accepted paths and record files that hold their accepted content."""

        found = {
            path for path, item in repository.entries(commit, accepted).items()
            if item == accepted[path]
        }
        if record_required:
            found |= {
                repository.relative(paths.directory / name)
                for name, state in record_state(commit).items() if state == "match"
            }
        return frozenset(found)

    # Product and record must hold in one target tree: found apart, the product
    # may already have been reverted before the proposal was copied.
    product_seen = record_seen = unaccepted = False
    integrated = None
    record_paths = [repository.relative(paths.directory / name) for name in ARTIFACT_NAMES]
    watched = [*accepted, *record_paths] if record_required else [*accepted]
    # An integrating commit is one that brings any accepted part to the target.
    # Unaccepted files it also changes stay unresolved until the target has them
    # as they were just before that commit.
    brought: dict[str, set[str]] = {}
    for commit in repository.first_parent_commits(base, tip, watched):
        if parts(commit) - parts(repository.commit(f"{commit}^1")):
            extra = {
                item.path for item in _product_changes(repository, paths, f"{commit}^1", commit)
                if item.path not in accepted
            }
            if extra:
                brought[commit] = extra
    watched += [path for extra in brought.values() for path in extra]
    unresolved: list[_Unresolved] = []
    for commit in repository.first_parent_commits(base, tip, watched):
        extra = brought.get(commit, set())
        earlier = repository.entries(f"{commit}^1", extra) if extra else {}
        paths_now = extra | {item.path for item in unresolved}
        now = repository.entries(commit, paths_now) if paths_now else {}
        for path in extra:
            # Continuing an unresolved change keeps its starting point; changing
            # what someone else wrote in between starts a new one.
            continued = [
                item for item in unresolved if item.path == path and item.after == earlier[path]
            ]
            for item in continued:
                item.after = now[path]
            if not continued:
                unresolved.append(_Unresolved(path, earlier[path], now[path]))
        unresolved = [item for item in unresolved if now[item.path] != item.before]
        recorded = record_required and _record_problem(record_state(commit)) is None
        record_seen = record_seen or recorded
        if not (accepted.keys() <= parts(commit) if accepted else recorded):
            continue
        if unresolved:
            unaccepted = True
            continue
        product_seen = True
        if recorded or not record_required:
            integrated = commit
            break
    if record_required:
        delivery["record_on_target"] = record_seen
        at_tip = _record_problem(record_state(tip))
        missing = [
            f"{paths.relative}/{name}"
            for name, state in record_state(tip).items() if state == "missing"
        ]
        if integrated is None and len(missing) < len(ARTIFACT_NAMES):
            delivery["missing_on_target"] = missing
        if not record_seen:
            reasons.append(
                at_tip if at_tip == "approval_evidence_missing_on_target"
                else "acceptance_record_missing_on_target"
            )
        elif at_tip == "acceptance_record_conflict":
            # Later removal does not undo the historical fact; contradiction does.
            reasons.append(at_tip)
    if integrated is None:
        if product_seen and record_seen and not unaccepted:
            reasons.append("product_and_record_not_integrated_together")
        elif unaccepted or not product_seen:
            reasons.append(
                "unaccepted_changes_in_integration" if unaccepted else "accepted_product_not_found"
            )
        return
    delivery["integrated_commit"] = integrated
    delivery["integrated_on"] = repository.text("show", "-s", "--format=%cs", integrated)
    delivery["current_product"] = (
        "present" if repository.entries(tip, accepted) == accepted else "changed"
    )


def _record_tracked(repository: GitRepository, paths: ProposalPaths) -> bool:
    return bool(repository.raw(
        "--literal-pathspecs", "ls-files", "-z", "--", str(paths.directory / ".sdd/metadata.json")
    ))


def _record_state(
    repository: GitRepository,
    paths: ProposalPaths,
    commit: str,
    metadata: ActiveMetadata,
    record: dict[str, Any],
) -> dict[str, str]:
    """Compare each proposal file of one target commit with the acceptance."""

    snapshot = record["source_snapshot"]
    expected = {
        "proposal.md": lambda raw: sha256(raw).hexdigest() == snapshot["proposal_sha256"],
        "tasks.md": lambda raw: sha256(raw).hexdigest() == snapshot["tasks_sha256"],
        ".sdd/approval-manifest.json":
            lambda raw: approval_manifest_sha256(raw) == metadata.manifest_sha256,
    }
    states = {}
    for name in ARTIFACT_NAMES:
        raw = repository.blob(commit, repository.relative(paths.directory / name))
        if raw is None:
            states[name] = "missing"
        elif name in expected:
            states[name] = "match" if expected[name](raw) else "conflict"
        else:
            states[name] = _metadata_state(raw, metadata, record)
    return states


def _metadata_state(raw: bytes, metadata: ActiveMetadata, record: dict[str, Any]) -> str:
    try:
        stored = parse_active_metadata(raw)
    except ValueError:
        return "conflict"
    if stored.change_id == metadata.change_id:
        if stored.acceptance == record:
            return "match"
        if stored.acceptance is None and all(
            item["acceptance_id"] != record["acceptance_id"] for item in stored.acceptance_history
        ):
            # An earlier version of the same record, for example after a full revert.
            return "older"
    return "conflict"


def _record_problem(states: dict[str, str]) -> str | None:
    """Name what one target commit lacks to prove the acceptance by itself."""

    if states[".sdd/metadata.json"] in {"missing", "older"}:
        return "acceptance_record_missing_on_target"
    if "conflict" in states.values():
        return "acceptance_record_conflict"
    return "approval_evidence_missing_on_target" if "missing" in states.values() else None


def validate_acceptance(value: object) -> dict[str, Any]:
    invalid = TransitionError(
        "ERROR_ACCEPTANCE_INVALID", "inspect_machine_metadata",
        "Acceptance evidence is malformed or does not match its identity",
    )
    if not isinstance(value, dict) or set(value) != _ACCEPTANCE_FIELDS:
        raise invalid
    if value["acceptance_version"] != ACCEPTANCE_VERSION:
        raise TransitionError(
            "ERROR_UNSUPPORTED_ACCEPTANCE_VERSION", "use_supported_engine",
            f"Unsupported acceptance version: {value['acceptance_version']!r}",
        )
    changes = value["changes"]
    if (
        not all(isinstance(value[key], str) and _OID.fullmatch(value[key])
                for key in ("base_commit", "head_commit"))
        or not isinstance(value["target_ref"], str)
        or not value["target_ref"].startswith(("refs/heads/", "refs/remotes/"))
        or not isinstance(changes, list)
        or not all(isinstance(item, dict) and set(item) == {"path", "mode", "oid"}
                   and isinstance(item["path"], str) for item in changes)
        or not isinstance(value["record_tracked"], bool)
        or not all(isinstance(value[key], str) for key in ("summary", "accepted_at"))
        or value["acceptance_id"] != _acceptance_id(
            {key: item for key, item in value.items() if key not in {"acceptance_id", "accepted_at"}}
        )
    ):
        raise invalid
    return value


def _acceptance_id(core: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(
        {"kind": "accept", **core}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()


def _candidate(
    repository: GitRepository, paths: ProposalPaths, record: dict[str, Any]
) -> dict[str, Any]:
    head = repository.commit("HEAD")
    changed = {
        item.path for item in _product_changes(repository, paths, record["head_commit"], head)
    } | set(_dirty_product_paths(repository, paths))
    ordered = sorted(changed)
    return {
        "state": "changed" if ordered else "unchanged",
        "changed_paths": ordered[:_REPORTED_PATHS],
        "changed_count": len(ordered),
    }


def _product_changes(
    repository: GitRepository, paths: ProposalPaths, before: str, after: str
) -> tuple[TreeEntry, ...]:
    """Everything except this proposal's four managed artifacts is product."""

    prefix = repository.relative(paths.directory)
    managed = {f"{prefix}/{name}" for name in ARTIFACT_NAMES}
    return tuple(item for item in repository.diff(before, after) if item.path not in managed)


def _dirty_product_paths(repository: GitRepository, paths: ProposalPaths) -> list[str]:
    own = repository.relative(paths.directory)
    managed = {f"{own}/{name}" for name in ARTIFACT_NAMES}
    root = repository.relative(paths.sdd_root) + "/"
    return sorted(
        path for code, path in repository.worktree_changes()
        if path not in managed
        # Another proposal's untracked draft is not part of this delivery.
        and not (code == "??" and path.startswith(root) and not path.startswith(own + "/"))
    )


def _resolve_target(repository: GitRepository, target: str | None) -> str:
    try:
        name = target or repository.text("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    except GitEvidenceError as error:
        raise TransitionError(
            "ERROR_DELIVERY_TARGET_REQUIRED", "select_delivery_target",
            "No default remote branch is recorded; name the target branch explicitly",
        ) from error
    try:
        full = repository.text(
            "rev-parse", "--verify", "--symbolic-full-name", "--end-of-options", name
        ).splitlines()[-1]
        repository.commit(full)
    except (GitEvidenceError, IndexError) as error:
        full = ""
        cause: Exception | None = error
    else:
        cause = None
    if not full.startswith(("refs/heads/", "refs/remotes/")):
        raise TransitionError(
            "ERROR_DELIVERY_TARGET_INVALID", "select_delivery_target",
            f"Delivery target is not an available branch: {name}",
        ) from cause
    return full


def _write(paths: ProposalPaths, model: CanonicalProposal, metadata: ActiveMetadata) -> None:
    metadata = replace(metadata, attestation=create_attestation(model, metadata))
    atomic_replace_bytes(
        paths.directory / ".sdd/metadata.json", serialize_active_metadata(metadata)
    )


def _timestamp(moment: datetime | None) -> str:
    value = datetime.now(timezone.utc) if moment is None else moment
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_in_place(paths: ProposalPaths) -> None:
    if paths.workflow != IN_PLACE_WORKFLOW:
        raise TransitionError(
            "ERROR_WORKFLOW_UNSUPPORTED", "follow_original_workflow",
            f"Revocable acceptance applies only to {IN_PLACE_WORKFLOW} proposals, "
            f"found: {paths.workflow}",
        )


def _git_required(message: str) -> TransitionError:
    return TransitionError("ERROR_GIT_EVIDENCE_REQUIRED", "inspect_git_repository", message)
