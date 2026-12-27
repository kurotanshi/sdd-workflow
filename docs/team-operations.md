# Team operation

Use one active operator for a proposal at a time. This is a cooperative rule:
the Skill rejects stale snapshots, but it does not provide a distributed lock.

## Parallel work

- Use a different proposal short name for each independent change.
- Use a separate Git worktree when implementation files may overlap.
- Never copy one active proposal directory between worktrees or merge
  `.sdd` machine metadata by hand.

## Handoff

For a planned handoff, invoke the Skill explicitly (`/sdd-workflow` or
`$sdd-workflow`) with `交接 <short-name>`. These two words are not automatic
selection triggers. The current
operator stops mutation and reports progress, unverified work, uncommitted
paths, blockers, the next step, and a fingerprint. No handoff file is written.

The receiving operator opens the same worktree and invokes `接手 <short-name>`.
It rebuilds the state with its own package, so the same step works after an
interruption that left no summary. A fingerprint mismatch means the summary is
stale. The receiver must not reuse an old snapshot from the handoff message,
must keep uncommitted changes, and must rerun checks whose results are not
recorded.

Confirm that the previous operator has stopped; the CLI cannot prove it. On
another machine only committed and pushed files are available. If approval
evidence is ignored by Git, the receiver stops and names the missing files.

## Parallel work by one coordinator

The single-operator rule also covers parallel work: one coordinator writes the
proposal, and workers write only product files on their own branches and
worktrees. The user confirms the goal and acceptance conditions once; the
coordinator decides the split, and may revise it with `approve --tasks-only`
without asking again. The mode applies only to a proposal whose approved scope
contains a parallel plan. The CLI refuses every managed write from a worker branch, and
rejects results outside the assigned files or for a different goal. A
coordinator who takes over rebuilds the assignments from the worker branches
with `parallel-plan`. Without a compatible worker the same proposal is
completed sequentially. For Orca, see
[`operations/orca.md`](operations/orca.md).

## Conflicts and archives

Resolve source-control conflicts before continuing proposal mutation. If two
worktrees contain different state for the same short name, stop and decide
which history is authoritative; do not combine their metadata.

New proposals stay in their directory and never touch a shared index. Keep the
acceptance record in the same pull request as the product change. After the
merge no archive commit or pull request is needed; run `status` against an
up-to-date target branch to see the derived completion. If review requires a
change, withdraw the acceptance, fix it in the same pull request, and accept the
new result. If proposal files are ignored by Git, only the original machine has
the acceptance record.

Only `legacy` proposals move when they close; `sdd/changes/` proposals close in place. Archive directories contain completed or abandoned proposal records.
`INDEX.md` is derived. If it is stale, preserve the archive directories and
let the bundled diagnostics validate and rebuild the index. Never append or merge index rows manually.

## Problem reports

Share only reviewed, de-identified evidence:

- Agent host, OS, Python version, and installed Skill path;
- proposal short name, command, stable error code/action, and whether a
  mutation reported success;
- latest validation result and relevant worktree layout.

Do not attach credentials, proprietary proposal text, complete metadata, or
full Agent transcripts by default. Maintainer test and evidence policy is
linked from [`CONTRIBUTING.md`](../CONTRIBUTING.md).
