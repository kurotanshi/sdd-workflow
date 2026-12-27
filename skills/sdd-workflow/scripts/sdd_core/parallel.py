"""Opt-in parallel plans: task identity, dependencies, and write scopes.

A plan is ordinary text inside the approved scope section, so approval and
revision already protect it and older runtimes simply work sequentially. This
module is read-only: only the coordinator writes progress, one task at a time,
through the normal ``complete-task`` transition.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .approval import approval_manifest_sha256, project_approval_manifest
from .discovery import IN_PLACE_WORKFLOW, ProposalPaths
from .git_state import GitEvidenceError, GitRepository
from .goal import PLAN_HEADING, PLAN_ROW, confirmed_goal
from .model import CanonicalProposal, CanonicalTask
from .task_identity import task_digest
from .transitions import TransitionError, load_in_place_metadata


WORKER_BRANCH_ROOT = "sdd-worker"
_TASK_ID = re.compile(r"^(T[1-9][0-9]?)[：:]\s*\S")
# Older proposals may use the same heading for ordinary prose.
_ROW_START = re.compile(r"^`?T[1-9][0-9]?\b")
_BRANCH = re.compile(r"/(?P<id>T[1-9][0-9]?)-(?P<dispatch>[0-9a-f]{12})")
_OUTSTANDING = frozenset({"delivered", "merged_not_recorded", "not_delivered"})
_QUOTED = re.compile(r"`([^`]+)`")


@dataclass(frozen=True, slots=True)
class PlannedTask:
    task_id: str
    task: CanonicalTask
    needs: tuple[str, ...]
    scope: tuple[str, ...]

    @property
    def digest(self) -> str:
        return task_digest(self.task.text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "ordinal": self.task.ordinal,
            "text": self.task.text,
            "task_digest": self.digest,
            "completed": self.task.completed,
            "depends_on": list(self.needs),
            "write_scope": list(self.scope),
        }


def _plan_lines(model: CanonicalProposal) -> list[str] | None:
    """Read the plan from the same semantic lines that approval protects.

    Markup that approval ignores therefore cannot switch a plan on or off.
    """

    items = next((item.semantic_items for item in model.sections if item.key == "changes"), ())
    lines: list[str] | None = None
    headings = 0
    inside = False
    for line in items:
        if line == PLAN_HEADING:
            headings += 1
            inside, lines = True, lines or []
        elif line.startswith("### "):
            inside = False
        elif inside and lines is not None:
            lines.append(line)
    if lines is None or not any(_ROW_START.match(line) for line in lines):
        return None
    if headings > 1:
        raise _invalid(f"{PLAN_HEADING} may appear only once")
    return lines


def has_plan(model: CanonicalProposal | None) -> bool:
    if model is None:
        return False
    try:
        return parse_plan(model) is not None
    except TransitionError:
        return True


def parse_plan(model: CanonicalProposal) -> tuple[PlannedTask, ...] | None:
    """Return the validated plan in task order, or None when not enabled.

    Approval by this runtime rejects an invalid plan and protects a valid one, so
    an approved text that does not parse is older prose, not a broken plan.
    """

    try:
        return _parse_plan(model)
    except TransitionError:
        if model.status == "draft":
            raise
        return None


def _parse_plan(model: CanonicalProposal) -> tuple[PlannedTask, ...] | None:
    lines = _plan_lines(model)
    if lines is None:
        return None
    tasks: dict[str, CanonicalTask] = {}
    for task in model.tasks:
        match = _TASK_ID.match(task.text)
        if match is None:
            # Checked history from before the plan cannot be reworded.
            if task.completed:
                continue
            raise _invalid(f"Task {task.ordinal} must start with an ID such as T1：")
        if match[1] in tasks:
            raise _invalid(f"Task ID {match[1]} is used more than once")
        tasks[match[1]] = task
    rows: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
    for line in lines:
        row = PLAN_ROW.match(line)
        if row is None:
            raise _invalid(f"Unreadable parallel plan line: {line}")
        if row["id"] in rows:
            raise _invalid(f"Task ID {row['id']} has more than one plan line")
        needs = tuple(dict.fromkeys(_QUOTED.findall(row["needs"])))
        scope = tuple(dict.fromkeys(_scope(item) for item in _QUOTED.findall(row["scope"])))
        rows[row["id"]] = (needs, scope)
    for task_id, task in tasks.items():
        if task_id not in rows and not task.completed:
            raise _invalid(f"Task {task_id} has no plan line")
    for task_id, (needs, _) in rows.items():
        for name in (task_id, *needs):
            if name not in tasks:
                raise _invalid(f"The plan names an unknown task: {name}")
    _require_acyclic({name: needs for name, (needs, _) in rows.items()})
    for task_id, (needs, _) in rows.items():
        for name in needs:
            # Keeps plain sequential execution valid for every plan.
            if tasks[name].ordinal > tasks[task_id].ordinal:
                raise _invalid(f"Task {task_id} must be listed after its prerequisite {name}")
    return tuple(
        PlannedTask(task_id, task, *rows[task_id])
        for task_id, task in tasks.items() if task_id in rows
    )


def _scope(value: str) -> str:
    path = value.removesuffix("/")
    parts = path.split("/")
    if (
        not path or value.startswith("/") or value != value.strip()
        or any(part in {"", ".", ".."} for part in parts)
        or any(character in value for character in "\\*?")
        or parts[0].casefold() in {"sdd", ".git"}
    ):
        raise _invalid(
            f"Write scope must be a project file or a directory ending in /: {value}"
        )
    return value


def _require_acyclic(needs: dict[str, tuple[str, ...]]) -> None:
    remaining = dict(needs)
    while remaining:
        free = [name for name, items in remaining.items()
                if not any(item in remaining for item in items)]
        if not free:
            raise TransitionError(
                "PARALLEL_DEPENDENCY_CYCLE", "repair_parallel_plan",
                "Tasks depend on each other in a cycle: " + ", ".join(sorted(remaining)),
            )
        for name in free:
            del remaining[name]


def _invalid(message: str) -> TransitionError:
    return TransitionError("PARALLEL_PLAN_INVALID", "repair_parallel_plan", message)


def overlaps(first: str, second: str) -> bool:
    """Conservative overlap that also holds on case-insensitive filesystems."""

    a, b = (item.removesuffix("/").casefold() + "/" for item in (first, second))
    return a.startswith(b) or b.startswith(a)


def in_scope(path: str, scope: tuple[str, ...]) -> bool:
    return any(path.startswith(item) if item.endswith("/") else path == item for item in scope)


def ready_batch(
    plan: tuple[PlannedTask, ...], assigned: frozenset[str] = frozenset()
) -> tuple[list[PlannedTask], list[dict[str, Any]]]:
    """Choose, in task order, unblocked tasks whose write scopes do not overlap.

    A task that already has a worker keeps its scope until it is completed or its
    worker branch is removed, so a later batch never assigns the same files twice.
    """

    done = {item.task_id for item in plan if item.task.completed}
    done |= {name for item in plan for name in item.needs} - {item.task_id for item in plan}
    ready: list[PlannedTask] = []
    deferred: list[dict[str, Any]] = []
    for item in plan:
        if item.task.completed:
            continue
        waiting = [name for name in item.needs if name not in done]
        if waiting:
            deferred.append({"task_id": item.task_id, "reason": "dependency", "waits_for": waiting})
            continue
        held = [
            other for other in plan
            if other.task_id in assigned and not other.task.completed
            and item.task_id not in assigned
        ]
        clash = [
            other.task_id for other in dict.fromkeys((*held, *ready))
            if any(overlaps(a, b) for a in item.scope for b in other.scope)
        ]
        if clash:
            deferred.append({"task_id": item.task_id, "reason": "scope_overlap", "waits_for": clash})
        else:
            ready.append(item)
    return ready, deferred


def require_dependencies(plan: tuple[PlannedTask, ...] | None, ordinal: int) -> None:
    item = next((item for item in plan or () if item.task.ordinal == ordinal), None)
    if item is None:
        return
    waiting = [
        other.task_id for other in plan or ()
        if other.task_id in item.needs and not other.task.completed
    ]
    if waiting:
        raise TransitionError(
            "PARALLEL_DEPENDENCY_INCOMPLETE", "complete_dependencies_first",
            f"{item.task_id} depends on unfinished tasks: {', '.join(waiting)}",
        )


def dispatch_id(
    paths: ProposalPaths, model: CanonicalProposal, item: PlannedTask, base: str
) -> str:
    """Bind one assignment to the goal, the exact task and its scope, and the base.

    Splitting other tasks differently leaves a running worker's instructions correct.
    """

    return hashlib.sha256(json.dumps(
        {
            "goal": approval_manifest_sha256(confirmed_goal(project_approval_manifest(model))),
            "proposal": paths.relative,
            "change_id": _change_id(paths),
            "task_id": item.task_id,
            "task_digest": item.digest,
            "write_scope": sorted(item.scope),
            "base": base,
        },
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


def _change_id(paths: ProposalPaths) -> str | None:
    if paths.workflow != IN_PLACE_WORKFLOW:
        return None
    return load_in_place_metadata(paths).change_id


def describe_plan(
    paths: ProposalPaths, model: CanonicalProposal, plan: tuple[PlannedTask, ...] | None,
    *, running: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Report the next safe batch, or why work must stay sequential.

    ``running`` names tasks that already have a worker. Whoever starts workers knows
    this; a newly ready task must not touch the same files as one of them.
    """

    unknown = running - {item.task_id for item in plan or () if not item.task.completed}
    if unknown:
        raise TransitionError(
            "PARALLEL_TASK_NOT_RUNNING", "correct_running_tasks",
            f"Not unfinished tasks of this plan: {', '.join(sorted(unknown))}",
        )
    reasons: list[str] = []
    if plan is None:
        reasons.append("not_enabled")
    elif model.status != "approved":
        reasons.append("not_approved")
    base = None
    branches: list[dict[str, Any]] = []
    try:
        repository = GitRepository(paths.project_root)
        base = repository.commit("HEAD")
        own = repository.relative(paths.sdd_root) + "/"
        if any(not path.startswith(own) for _, path in repository.worktree_changes()):
            reasons.append("uncommitted_changes")
        branches = _worker_branches(repository, paths, model, plan or (), base)
    except (GitEvidenceError, ValueError):
        reasons.append("git_unavailable")
    ready, deferred = ready_batch(
        plan or (),
        running | {row["task_id"] for row in branches if row["state"] in _OUTSTANDING},
    )
    ready = [item for item in ready if item.task_id not in running]
    if plan is not None and len(ready) < 2 and not running:
        reasons.append("no_parallel_batch")
    parallel = not reasons
    states = {row["state"] for row in branches}
    if states & {"delivered", "merged_not_recorded"} or not parallel and "not_delivered" in states:
        # Finished or running work comes first, whichever mode follows.
        step = "resolve_worker_results"
    elif running and not ready:
        step = "wait_for_running_tasks"
    else:
        step = "assign_ready_tasks" if parallel else "work_sequentially"
    return {
        "short_name": paths.directory.name,
        "execution": "parallel" if parallel else "sequential",
        "sequential_reasons": reasons,
        "next_step": step,
        "base_commit": base,
        "tasks": [item.to_dict() for item in plan or ()],
        "ready": [
            {
                **item.to_dict(),
                "dispatch_id": dispatch,
                "branch": worker_branch(paths, item, dispatch),
            }
            for item in ready
            for dispatch in (dispatch_id(paths, model, item, base),)
        ] if parallel and base else [],
        "deferred": deferred,
        "acceptance_conditions": list(model.acceptance_conditions),
        "worker_branches": branches,
    }


def worker_branch(paths: ProposalPaths, item: PlannedTask, dispatch: str) -> str:
    """Carry the assignment in the branch name so an interruption cannot lose it."""

    return f"{WORKER_BRANCH_ROOT}/{paths.directory.name}/{item.task_id}-{dispatch[:12]}"


def _worker_branches(
    repository: GitRepository,
    paths: ProposalPaths,
    model: CanonicalProposal,
    plan: tuple[PlannedTask, ...],
    head: str,
) -> list[dict[str, Any]]:
    """Rebuild outstanding assignments from existing worker branches."""

    output = repository.text(
        "for-each-ref", "--format=%(refname:short) %(objectname)",
        f"refs/heads/{WORKER_BRANCH_ROOT}/{paths.directory.name}/",
    )
    rows = []
    for branch, commit in (line.split(" ") for line in output.splitlines()):
        base, merged = _integration_base(repository, commit, head)
        match = _BRANCH.search(branch)
        item = next((item for item in plan if match and item.task_id == match["id"]), None)
        dispatch = dispatch_id(paths, model, item, base) if item and base else None
        if item and dispatch and not dispatch.startswith(match["dispatch"]) and not merged:
            # A worker may have committed again after its result was merged.
            shared = repository.text("merge-base", head, commit)
            older, merged = _integration_base(repository, shared, head)
            if merged and older:
                commit, base = shared, older
                dispatch = dispatch_id(paths, model, item, base)
        if item is None or dispatch is None or not dispatch.startswith(match["dispatch"]):
            state, dispatch = "stale", None
        elif item.task.completed:
            state = "recorded"
        elif merged:
            state = "merged_not_recorded"
        else:
            state = "not_delivered" if commit == base else "delivered"
        rows.append({
            "branch": branch, "commit": commit, "state": state,
            "task_id": item.task_id if item else None,
            "base_commit": base if dispatch else None, "dispatch_id": dispatch,
        })
    integrated = {row["task_id"] for row in rows if row["state"] == "merged_not_recorded"}
    for row in rows:
        if row["task_id"] in integrated and row["state"] in {"delivered", "not_delivered"}:
            row["state"] = "superseded"
    return rows


def _integration_base(
    repository: GitRepository, commit: str, head: str
) -> tuple[str | None, bool]:
    """Return the commit a branch started from and whether it is merged."""

    if commit == head:
        return commit, False
    mainline = head
    merged = _is_ancestor(repository, commit, head)
    if merged:
        merges = repository.text(
            "rev-list", "--first-parent", "--merges", "--parents", head
        ).splitlines()
        parents = next((row.split()[1:] for row in merges if commit in row.split()[2:]), None)
        if parents is None:
            # Still at its starting point, or integrated without a merge commit.
            return commit, False
        mainline = parents[0]
    found = repository.run("merge-base", mainline, commit)
    return (found.stdout.decode("ascii").strip() or None) if found.returncode == 0 else None, merged


def require_coordinator(project_root: Path) -> None:
    """Keep every proposal write out of worker worktrees."""

    try:
        branch = GitRepository(project_root).current_ref() or ""
    except GitEvidenceError:
        branch = _head_without_git(project_root)
    if branch.startswith(f"refs/heads/{WORKER_BRANCH_ROOT}/"):
        raise TransitionError(
            "PARALLEL_WORKER_WORKTREE", "use_coordinator_worktree",
            "Proposal progress is recorded only in the coordinator's worktree",
        )


def _head_without_git(project_root: Path) -> str:
    """Read the checked-out branch when Git itself cannot run."""

    for directory in (project_root, *project_root.parents):
        location = directory / ".git"
        try:
            if location.is_file():
                target = location.read_text("utf-8").removeprefix("gitdir:").strip()
                location = directory / target
            if location.is_dir():
                head = (location / "HEAD").read_text("utf-8").strip()
                return head.removeprefix("ref:").strip()
        except (OSError, UnicodeDecodeError):
            return ""
    return ""


def _is_ancestor(repository: GitRepository, older: str, newer: str) -> bool:
    code = repository.run("merge-base", "--is-ancestor", older, newer).returncode
    if code not in (0, 1):
        raise GitEvidenceError("commit ancestry is unavailable")
    return code == 0


def check_result(
    paths: ProposalPaths,
    model: CanonicalProposal,
    plan: tuple[PlannedTask, ...] | None,
    *,
    task_id: str,
    dispatch: str,
    base: str,
    result: str,
) -> dict[str, Any]:
    """Prove that a worker result belongs to the current plan and stayed in scope."""

    if plan is None or model.status != "approved":
        raise TransitionError(
            "PARALLEL_DISPATCH_STALE", "redispatch_task",
            "The proposal has no approved parallel plan",
        )
    item = next((item for item in plan if item.task_id == task_id), None)
    if item is None:
        raise TransitionError(
            "PARALLEL_DISPATCH_STALE", "redispatch_task",
            f"The approved plan has no task {task_id}",
        )
    if item.task.completed:
        raise TransitionError(
            "PARALLEL_TASK_ALREADY_COMPLETED", "discard_worker_result",
            f"{task_id} is already completed; do not integrate this result again",
        )
    require_dependencies(plan, item.task.ordinal)
    try:
        repository = GitRepository(paths.project_root)
        head, base_commit, result_commit = (
            repository.commit(name) for name in ("HEAD", base, result)
        )
        if dispatch != dispatch_id(paths, model, item, base_commit):
            raise TransitionError(
                "PARALLEL_DISPATCH_STALE", "redispatch_task",
                f"The plan, the task, or the base of {task_id} changed after it was assigned",
            )
        if not (
            _is_ancestor(repository, base_commit, head)
            and _is_ancestor(repository, base_commit, result_commit)
        ):
            raise TransitionError(
                "PARALLEL_DISPATCH_STALE", "redispatch_task",
                "The result does not continue from the assigned base commit",
            )
        merged = _is_ancestor(repository, result_commit, head)
        integrated = [
            row["branch"] for row in _worker_branches(repository, paths, model, plan, head)
            if row["task_id"] == task_id and row["state"] == "merged_not_recorded"
        ]
        if integrated and not merged:
            raise TransitionError(
                "PARALLEL_RESULT_SUPERSEDED", "verify_integrated_result",
                f"Another result of {task_id} is already merged: {', '.join(integrated)}",
            )
        # Integration merges from the common ancestor. Unless that is the
        # assigned base, the merge changes files this comparison never shows.
        if (
            repository.text("rev-list", "--merges", f"{base_commit}..{result_commit}")
            or not merged and repository.text(
                "merge-base", "--all", head, result_commit
            ) != base_commit
        ):
            raise TransitionError(
                "PARALLEL_DISPATCH_STALE", "redispatch_task",
                f"The result of {task_id} contains commits other than work on its assigned base",
            )
        prefix = repository.relative(paths.project_root)
        prefix = "" if prefix == "." else prefix + "/"
        changed = [entry.path for entry in repository.diff(base_commit, result_commit)]
        # Integration keeps every commit, so a change undone later still counts.
        touched = {
            entry.path
            for commit in repository.text(
                "rev-list", f"{base_commit}..{result_commit}"
            ).splitlines()
            for entry in repository.diff(f"{commit}^1", commit)
        }
    except (GitEvidenceError, ValueError) as error:
        raise TransitionError(
            "PARALLEL_RESULT_UNAVAILABLE", "recheck_worker_result",
            f"Git cannot supply the worker result: {error}",
        ) from error
    if not changed:
        raise TransitionError(
            "PARALLEL_RESULT_UNAVAILABLE", "recheck_worker_result",
            f"The result of {task_id} contains no committed change",
        )
    outside = [
        path for path in sorted(touched)
        if not path.startswith(prefix) or not in_scope(path[len(prefix):], item.scope)
    ]
    if outside:
        raise TransitionError(
            "PARALLEL_SCOPE_VIOLATION", "redispatch_task",
            f"{task_id} changed files outside its write scope: {', '.join(outside)}",
        )
    return {
        **item.to_dict(),
        "base_commit": base_commit,
        "result_commit": result_commit,
        "changed_paths": changed,
        "merged": merged,
        "next_step": "verify_and_complete" if merged else "integrate",
    }
