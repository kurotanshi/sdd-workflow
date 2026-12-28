# Live Orca trial: one medium-sized feature

Decision: **the workflow completed one real feature with parallel Orca workers;
every item of the trial checklist held, with the limits listed below.** This is one
run, not a benchmark, and it is not release evidence.

| Item | Value |
| --- | --- |
| Candidate | `80f8dd0` |
| SKILL.md SHA-256 | `2274e31c3ab204c3d964bad53951b18fe3988157cc47ae7f8cd12a66fd0b0077` |
| Hosts | Orca 1.4.321; Claude Code 2.1.358 (`claude-opus-5-6`); Codex CLI 0.180.0 (`gpt-6.3-astra`); macOS |
| Date | 2026-12-28 |
| Feature | New multi-user web application with a back end, a front end, and an external model API |
| Tasks | 9: one shared foundation, five independent, three dependent |

## Checklist

| Item | Result |
| --- | --- |
| Goal and acceptance confirmed once, no later approval | Held. One scope question, which included permission for a new repository, came before the proposal |
| Goal confirmation shown in full | Held |
| Only independent tasks at the same time | Held. Five tasks ran as one batch, at most four at once; dependent tasks started after the batch was settled |
| Every worker started from `base_commit`, every result passed `check-worker-result` | Held, 5 of 5 |
| Interrupted coordinator, resumed with `接手` | Held with a limit: the coordinator stopped itself with one task half-written and uncommitted, and Orca started the new session. It was not killed. The new session kept the uncommitted files, finished that task, and repeated no task, merge, or approval |
| Evidence per acceptance condition, no push or merge into the target | Held, but the coordinator's evidence was wrong for 3 of 11 conditions; see [Acceptance](#acceptance) |

## Acceptance

At the user's request, a separate Codex session that had not worked on the code
checked all 11 acceptance conditions before closure.

| Round | Result |
| --- | --- |
| 1 | Not accepted: 3 of 11 conditions failed because of two defects |
| 2, after the fixes | Accepted: 11 of 11 |

The coordinator had reported every condition as met, with 261 unit and integration
tests, 7 browser tests, and one live model check passing. The two defects were:

- A change request for a 9 MiB file exceeded the event stream's buffer limit. The
  connection dropped and failed again on every retry, so the approval buttons never
  appeared. Nothing was written without approval.
- A normal shutdown discarded usage the agent had already reported, and counted it in
  the next task instead. The README listed this as a limit, but the approved scope
  required usage for every task.

Both fixes stayed within the approved goal, so no new approval was needed. The change
was then closed locally, without a pull request, as the user had asked.

## Numbers

| Measure | Value |
| --- | --- |
| Approval to all tasks complete | 20 min 42 s, including about 2 min waiting for an API key |
| Acceptance, first round to final result | 7 min 28 s, including the fixes |
| Parallel batch, first start to last integration | 8 min 12 s |
| Failed workers, merge conflicts, rejected results | 0 |
| Corrections by the coordinator after a merge | 3 |
| Questions to the user | 2 before approval; 0 decisions after it. The API key had to be supplied by the user |

| Session | Agent | Uncached input | Cached input | Output |
| --- | --- | ---: | ---: | ---: |
| Coordinator (this whole session, including setup) | Claude Code | 330k | 13.8M | 94k |
| Resumed coordinator | Claude Code | 131k | 1.1M | 13k |
| Accounts | Claude Code | 78k | 0.4M | 20k |
| Agent runtime and permissions | Claude Code | 201k | 1.9M | 59k |
| Web interface | Claude Code | 121k | 1.3M | 54k |
| Conversation storage | Codex | 38k | 0.4M | 8k |
| File storage | Codex | 44k | 0.5M | 7k |

Token counts come from local session records; the two hosts count differently.
There was no sequential run to compare with, so this trial does not show that
parallel work is faster or cheaper.

The token counts were taken before acceptance and do not include it or the fixes.

## Findings

- **An independent check found what the author's tests missed.** Each part had been
  tested, but not a file near the upload limit together with the event stream. A
  documented limit had also been taken as acceptable without comparing it with the
  approved scope.
- **Tests that pass alone can disturb each other after a merge.** Both Codex workers
  created temporary test data inside the repository. Their own checks passed; the
  linter failed only when it ran next to the tests on the merged state. Rerunning
  checks after each merge caught it.
- **An unclear assignment is followed literally.** One worker reported an interrupted
  upload as "file too large" because the task text grouped the two cases.
- **A shared interface settled first paid off.** The first task fixed types, module
  interfaces, and the database schema. The five parallel results then merged without
  a conflict or an interface change.
- **Tasks before and after the batch ran in the coordinator.** `parallel-plan` returns
  `work_sequentially` when only one task is ready, as documented.
- **The guide assumed the coordinator works in the target project.** Here it ran from
  another repository, so `new-child` did not fit. `docs/operations/orca.md` now covers
  this case.

## Limits

- One feature, one run, and a Claude Code coordinator only.
- Neither a killed coordinator nor a failed or out-of-scope worker occurred with Orca.
- The coordinator session loaded the Skill file by reading it from the branch.
- The Codex installation on this machine was still 1.2.0. The Codex workers did not
  use the Skill, so this did not affect the trial.
