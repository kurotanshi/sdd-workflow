# Maintainer compatibility

Status: internal package and format support

The project communicates three version concepts outside the implementation:

| Public concept | Current support | Meaning |
| --- | --- | --- |
| Skill release | `v1.4.0` | Version of the installable Skill package |
| Proposal artifact schema | implicit/explicit `1`, explicit `2` | Format accepted for `proposal.md` and `tasks.md` |
| JSON output | `1` | Machine envelope emitted by the bundled CLI |

Discovery, handshake, snapshot, approval, attestation, archive, and manifest
versions may remain in machine data. They are internal compatibility details,
not independently released products or promises that users must compose.
Engine version is diagnostic package metadata and does not override proposal
schema or JSON output support.

Output version `1` permits the additive `after_state` and `next_task` command-data
fields on successful `approve` and `complete-task` results. Older consumers may
ignore them. They do not change mutation syntax, authority, error actions, or
snapshot/task-digest validation; newer consumers use the returned evidence as
the exact input to the next existing mutation.

## Environment support

| Axis | Supported | Conditional |
| --- | --- | --- |
| OS | macOS and Linux/Ubuntu | Windows is best effort through the Python entrypoint |
| Python | CPython 3.11 and current CI generations | A newer Python remains supported only while the suite passes |
| Agent host | Claude Code and Codex loading one complete Skill package | Other hosts require direct evidence that they load the complete directory |
| Proposal schema | implicit/explicit v1 and explicit v2 | readable legacy proposals may be read-only |

Model identity is an evaluation variable, not a runtime compatibility axis.
Agent host/model combinations are recorded in eval evidence and rerun when the
host changes materially.

## Complete-package rule

`SKILL.md`, bundled scripts, references, runtime identity, and host metadata
form one installable package. Partial copies, mixed releases, `PATH` fallback,
or selecting one of multiple distinct package candidates are unsupported.

Discovery failures stop before project mutation:

- `RUNTIME_NOT_FOUND`: reinstall or select the intended complete package;
- `RUNTIME_AMBIGUOUS`: remove the ambiguity instead of picking newest/first;
- `RUNTIME_HANDSHAKE_FAILED`: repair that exact package;
- `RUNTIME_INCOMPATIBLE` or `RUNTIME_SKILL_VERSION_SKEW`: replace the complete
  package rather than individual files.

See [`install-methods.md`](./install-methods.md) for user-facing package paths.

Every managed write, including `create`, `rebuild-index`, and legacy proposals,
checks the installed package first and changes nothing when it is inconsistent.
Read-only commands, including `--dry-run` and repair preflight, keep working.

## Artifact handling

Read compatibility does not imply mutation compatibility. Unknown proposal
schema or machine metadata fails closed for the affected operation. Never
delete schema frontmatter or `.sdd` metadata to force an older interpretation.

Readable legacy proposals remain available to `status`, `list`, `validate`,
`abandon-preflight`, and `doctor`, including their existing format warnings.
They are not mutation-compatible: `approve`, `begin-revision`,
`complete-task`, `archive`, and `abandon` fail without writing, using
`ERROR_LEGACY_MUTATION_UNSUPPORTED` and action
`upgrade_or_recreate_proposal`. A successful read result is never evidence that
a requested lifecycle transition completed.

## Registered reconstruction compatibility

Explicit reconstruction is narrower than read compatibility and is never a
normal parser fallback. The first supported matrix is:

| Artifact | Reconstructable | Fail closed |
| --- | --- | --- |
| Markdown | v0.2.0–v0.2.3 unversioned v1-shaped proposals; registered top-level checkbox marker/spacing deviations | Unknown/future schema, unknown sections, ambiguous identity/status |
| Checkbox | Column-zero `-`, `*`, `+`, or ordered marker; state blank/`x`/`X`; non-empty task text | Indented, empty text, unknown state, or ordinary list item in the task region |
| JSON | Metadata v1 and recovery v1 fields proven by repository history | Unknown version/field, invalid JSON, or possible managed terminal authority |

Missing type, scope, acceptance, or archive summary is not derived. The
preflight lists the required explicit input and produces no candidate until it
is supplied; supplied values cannot override existing authority. A currently
readable historical artifact, current Schema v2 artifact, or valid managed
archive returns no-op and retains exact bytes.

Active reconstruction produces Schema v2 `draft` and requires reapproval.
Archive reconstruction preserves terminal state/location and creates only
recovery evidence. Completed historical proposals are records, not reopened
work: their original project tests are never rerun as part of recovery.

An upgrade replaces one complete Skill package. Existing project proposals
remain in place and are inspected with the new package before mutation. If a
downgrade is required, use a package that explicitly supports every artifact
present; otherwise finish or abandon the proposal with a compatible package
first.

The old multi-axis version/deprecation, migration, and rollback documents are
retained only as v1.0 release evidence. They are indexed in
[`public-surface-inventory.md`](./public-surface-inventory.md) and do not define
current public policy.

## Problem reports

Include the Skill release, proposal schema when known, JSON output version,
Agent host, OS, Python version, installed path, command, stable error
code/action, and reviewed diagnostic output. Do not attach proprietary
proposal content, machine metadata, or full transcripts by default.

## Workflow compatibility

Markdown schema v2 and JSON output v1 are unchanged. The workflow is a separate
axis, recorded in machine metadata.

| Existing data | Read | Continue | Upgrade | Refused writes |
| --- | --- | --- | --- | --- |
| `legacy` active (schema v1/v2, metadata absent or v1) | yes | yes, with the original archive move | never automatic | readable legacy formats keep `ERROR_LEGACY_MUTATION_UNSUPPORTED` |
| `legacy` archive and INDEX | yes, byte-preserving | closed | none | all lifecycle changes |
| `in-place-v1` under `sdd/changes/` | yes | yes, closes in place | never automatic | `create` of the same short name |
| `in-place-v2` with `metadata_version: 2` | yes | yes | not applicable | version 1.3.0 and 1.4.0 commands; see below |
| Unknown schema, metadata, workflow, or acceptance version | path and typed error | no | install a supporting package | all |

A draft without machine metadata is always `legacy`. A legacy proposal named
`changes` stays accessible; if that directory also contains proposals, commands
report `AMBIGUOUS_STATE` instead of choosing.

### Older installed versions

Installing a new package does not change an older CLI already installed for
another Agent. `tests/test_release_interop.py` runs the published v1.3.0 and
v1.4.0 packages against eleven `in-place-v2` states and eight write commands:
every write is refused and every byte and directory entry stays the same.
Reading is not equally safe:

- both versions may list an accepted or completed `in-place-v2` proposal as
  active, and may report a draft's `status` as successful;
- both versions do not see `sdd/changes/` at all and may report that no
  proposal exists.

A listing or a successful `status` from an older version is therefore not proof
that it may continue the work. The refusal covers CLI writes; it cannot stop an
Agent from editing files by hand.

### Upgrade order

1. Stop SDD writes in every Agent that uses the project.
2. Replace the complete package for each Agent, then start a new session.
3. In each Agent run the package-local `discover-runtime.py` and `doctor`.
   Compare the reported package path, version, and capabilities. The CLI proves
   its own package only; which Skill text the host loaded stays `unknown`.
4. Run `list --state active` and `list --state history` and compare both results
   between Agents before resuming. Projects that cannot upgrade every Agent
   should not create new proposals until they can.

Before a downgrade, run both lists with the current version and record the
`in-place-v1` and `in-place-v2` entries. The older version cannot continue them:
finish or abandon them first, or keep one compatible package available. Never
delete metadata to make an older version accept a proposal.

Keep `.sdd/` checked out in every worktree, including sparse ones. Without
`.sdd/metadata.json` an older version sees an ordinary draft and can approve it
under its own rules, which drops the `change_id`. The current version refuses to
change a proposal whose metadata Git tracks but the worktree lacks.

### Tools that scan directories or INDEX

New proposals never enter `sdd/archive/` or `INDEX.md`. Replace directory or
INDEX scans with the two lists, and treat a nonzero exit as incomplete data:

```sh
python3 "$SKILL_DIR/scripts/sdd.py" --root . --json list --state active > active.json
python3 "$SKILL_DIR/scripts/sdd.py" --root . --json list --state history > history.json
python3 - <<'PY'
import json
for name in ("active", "history"):
    result = json.load(open(f"{name}.json", encoding="utf-8"))
    for row in result["data"]["candidates"]:
        change = row.get("change", row)
        print(name, row["short_name"], change["workflow"], change["path"], row.get("summary_source"))
    for error in result["errors"]:
        print("incomplete:", error["code"], error.get("path"))
PY
```

A CI job that verifies integration needs the target branch history back to the
merge base, for example `fetch-depth: 0`. Shallow history reports `pending`,
not failure.
