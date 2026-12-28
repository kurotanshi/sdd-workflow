"""Read-only Git evidence. Never writes the index, refs, or the object store."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .discovery import ProposalPaths


ARTIFACT_NAMES = (
    "proposal.md",
    "tasks.md",
    ".sdd/approval-manifest.json",
    ".sdd/metadata.json",
)
_PATH_BATCH = 200


class GitEvidenceError(RuntimeError):
    """Git could not supply the requested evidence; callers report unknown."""


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    mode: str | None
    oid: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "mode": self.mode, "oid": self.oid}


class GitRepository:
    def __init__(self, project_root: Path) -> None:
        self._cwd = project_root
        self.top = Path(self.text("rev-parse", "--show-toplevel")).resolve()
        self._cwd = self.top

    def run(self, *arguments: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"}
        }
        # No index refresh, no lazy network fetch, no replacement objects.
        environment.update(
            GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
            GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C",
        )
        try:
            return subprocess.run(
                ["git", "-c", "core.fsmonitor=false", *arguments],
                cwd=self._cwd, input=data, env=environment, check=False,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                **({"stdin": subprocess.DEVNULL} if data is None else {}),
            )
        except OSError as error:
            raise GitEvidenceError("git could not be executed") from error

    def raw(self, *arguments: str) -> bytes:
        result = self.run(*arguments)
        if result.returncode != 0:
            raise GitEvidenceError(f"git {arguments[0]} could not supply evidence")
        return result.stdout

    def text(self, *arguments: str) -> str:
        return _decode(self.raw(*arguments)).strip()

    def relative(self, path: Path) -> str:
        return path.relative_to(self.top).as_posix()

    def commit(self, name: str) -> str:
        return self.text("rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")

    def linked(self) -> bool:
        """Whether this is an extra worktree, which a tool may remove."""

        own, common = self.text(
            "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"
        ).splitlines()
        return own != common

    def ignores(self, path: Path) -> bool:
        return self.run("check-ignore", "--no-index", "-q", "--", str(path)).returncode == 0

    def current_ref(self) -> str | None:
        result = self.run("symbolic-ref", "--quiet", "HEAD")
        return _decode(result.stdout).strip() if result.returncode == 0 else None

    def diff(self, before: str, after: str) -> tuple[TreeEntry, ...]:
        fields = self.raw(
            "diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames",
            # Project settings may hide submodule changes from display, never from evidence.
            "--ignore-submodules=none", before, after
        ).split(b"\0")
        entries = []
        for header, path in zip(fields[0::2], fields[1::2]):
            _, mode, _, oid, status = _decode(header).lstrip(":").split(" ")
            deleted = status == "D"
            entries.append(
                TreeEntry(_decode(path), None if deleted else mode, None if deleted else oid)
            )
        return tuple(sorted(entries, key=lambda item: item.path))

    def entries(self, commit: str, paths: Iterable[str]) -> dict[str, TreeEntry]:
        wanted = sorted(set(paths))
        found: dict[str, TreeEntry] = {}
        for start in range(0, len(wanted), _PATH_BATCH):
            output = self.raw(
                "--literal-pathspecs", "ls-tree", "-r", "-z", "--full-tree", commit,
                "--", *wanted[start:start + _PATH_BATCH],
            )
            for record in output.split(b"\0"):
                if record:
                    header, path = record.split(b"\t", 1)
                    mode, _, oid = _decode(header).split(" ")
                    found[_decode(path)] = TreeEntry(_decode(path), mode, oid)
        return {path: found.get(path, TreeEntry(path, None, None)) for path in wanted}

    def blob(self, commit: str, path: str) -> bytes | None:
        result = self.run("cat-file", "blob", f"{commit}:{path}")
        return result.stdout if result.returncode == 0 else None

    def first_parent_commits(
        self, base: str, target: str, paths: Iterable[str]
    ) -> tuple[str, ...]:
        """Oldest-first mainline commits after base that touch any given path."""

        lines = "\n".join([target, f"^{base}", "--", *sorted(set(paths))]) + "\n"
        result = self.run(
            "--literal-pathspecs", "rev-list", "--first-parent", "--reverse", "--stdin",
            data=lines.encode("utf-8"),
        )
        if result.returncode != 0:
            raise GitEvidenceError("target history is unavailable")
        return tuple(_decode(result.stdout).split())

    def had_together(self, commit: str, blobs: dict[str, str | None]) -> bool:
        """Whether one version in the history of a commit held all these objects."""

        log = self.raw(
            "--literal-pathspecs", "rev-list", "--full-history", commit,
            "--", *[str(self.top / path) for path in blobs],
        )
        return any(
            {path: item.oid for path, item in self.entries(found, blobs).items()} == blobs
            for found in _decode(log).split()
        )

    def branch_was_at(self, commit: str) -> bool:
        """Whether the current branch itself once pointed to a commit, per its reflog."""

        branch = self.current_ref()
        if branch is None:
            return False
        log = self.run("log", "--walk-reflogs", "--format=%H", branch, "--")
        return log.returncode == 0 and commit.encode("ascii") in log.stdout.split()

    def worktree_changes(
        self, pathspecs: Iterable[str] = (), *, errors: str = "strict"
    ) -> tuple[tuple[str, str], ...]:
        output = self.raw(
            "--literal-pathspecs", "status", "--porcelain=v1", "-z", "--no-renames",
            "--untracked-files=all", "--ignore-submodules=none",
            "--", *[str(self.top / item) for item in pathspecs],
        )
        return tuple(
            (_decode(record[:2]), _decode(record[3:], errors))
            for record in output.split(b"\0") if record
        )


def _decode(value: bytes, errors: str = "strict") -> str:
    try:
        return value.decode("utf-8", errors=errors)
    except UnicodeDecodeError as error:
        raise GitEvidenceError("Git paths must be valid UTF-8") from error


def inspect_tracking(paths: ProposalPaths) -> dict[str, Any]:
    """Report per-file tracking separately from local edits and remote evidence."""

    present = [name for name in ARTIFACT_NAMES if (paths.directory / name).is_file()]
    unknown: dict[str, Any] = {
        "mode": "unknown", "files": {name: "unknown" for name in present},
        "uncommitted": [], "not_in_git": [], "missing_locally": [], "remote": "unknown",
    }
    try:
        repository = GitRepository(paths.project_root)
        prefix = repository.relative(paths.directory)
        names = {f"{prefix}/{name}": name for name in ARTIFACT_NAMES}
        tracked = {
            names[item]
            for item in _decode(repository.raw(
                "--literal-pathspecs", "ls-files", "-z", "--",
                *[str(repository.top / item) for item in names],
            )).split("\0") if item in names
        }
        result = repository.run(
            "check-ignore", "--no-index", "-z", "--stdin",
            data=b"".join(os.fsencode(repository.top / item) + b"\0" for item in names),
        )
        if result.returncode not in (0, 1):
            return unknown
        absolute = {str(repository.top / item): name for item, name in names.items()}
        ignored = {
            absolute[item] for item in _decode(result.stdout).split("\0") if item in absolute
        }
        changed = {names[item] for _, item in repository.worktree_changes(names) if item in names}
        files = {}
        for name in present:
            if name in tracked:
                files[name] = "tracked_but_ignored" if name in ignored else "tracked"
            else:
                files[name] = "ignored" if name in ignored else "untracked"
        modes = set(files.values())
        return {
            "mode": modes.pop() if len(modes) == 1 else "mixed" if modes else "unknown",
            "files": files,
            "uncommitted": sorted(changed & tracked),
            "not_in_git": sorted(set(present) - tracked),
            "missing_locally": sorted(tracked - set(present)),
            "remote": _remote_evidence(repository, names, tracked, changed),
        }
    except (GitEvidenceError, ValueError):
        return unknown


def metadata_not_checked_out(paths: ProposalPaths) -> bool:
    """Whether metadata is absent here only because it was deleted or left out."""

    metadata = paths.directory / ".sdd/metadata.json"
    if os.path.lexists(metadata):
        return False
    try:
        # The proposal may live in its own repository, and a deletion may be staged.
        repository = GitRepository(paths.directory)
        return bool(repository.raw(
            "--literal-pathspecs", "ls-files", "-z", "--", str(metadata.resolve())
        )) or repository.blob("HEAD", repository.relative(metadata.resolve())) is not None
    except (GitEvidenceError, ValueError):
        return False


def _remote_evidence(
    repository: GitRepository, names: dict[str, str], tracked: set[str], changed: set[str]
) -> str:
    """Compare against the last fetched upstream; this is not a live remote query."""

    if not tracked:
        return "not_shared"
    try:
        upstream = repository.commit("@{upstream}")
        head = repository.commit("HEAD")
        wanted = [path for path, name in names.items() if name in tracked]
        same = repository.entries(upstream, wanted) == repository.entries(head, wanted)
    except GitEvidenceError:
        return "unknown"
    return "matches_last_fetch" if same and not changed & tracked else "differs_from_last_fetch"
