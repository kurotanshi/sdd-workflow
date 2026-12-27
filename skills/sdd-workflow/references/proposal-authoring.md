# Proposal authoring reference

Read this file completely before creating, revising, or inspecting a repository for an SDD proposal; only runtime discovery may precede it. Do not inspect evaluation harnesses or fixtures to learn the scenario. Treat a code-formatted filename in the request as a user-named target.

## New proposal

Before authoring, identify assumptions or missing information that could materially change behavior, scope, or acceptance. Existing behavior the user asks to preserve is an approval-relevant baseline, not missing implementation to invent. If local evidence exposes no named implementation, preserve current observable behavior or configuration as-is; never reinterpret `preserve` as adding behavior. Ask only when the missing choice changes the requested outcome or acceptance. Overlap with an existing command is not by itself material ambiguity when the user names a new interface and observable checks; preserve that interface and record the smallest distinction supported by evidence. If an existing authority already enforces the requested rule, duplicating it in a caller is material ambiguity.

When material ambiguity exists, briefly state the decision evidence or gap and ask exactly one most-critical question using one interrogative sentence and one question mark. Give a recommended answer and other options as declarative statements. Do not draft before the answer. Never ask about implementation, tasks, or parallel work that you can decide. Otherwise draft directly; do not force a question or emit a fixed readiness report.

### Evidence for higher-risk changes

For cross-module, high-risk, stateful, migration, deployment, or external/irreversible-side-effect changes, gather enough decision evidence before drafting. Start with user-named targets, then inspect only the relevant project guidance, architecture, configuration, affected core flow and callers, and tests needed to judge:

- requirement and artifact consistency;
- repository feasibility and the existing rule authority;
- state, failure, safety, retry/recovery, and verification boundaries;
- whether a simpler, safer, or more maintainable direction would materially change the proposal.

Use this closed discovery sequence:

1. Read user-named targets first.
2. For each still-missing applicable category, search separately by targeted filename or reference and read only decision-relevant matches. A catch-all glob cannot replace any category. Architecture searches must match `architecture*`; configuration searches must match `*config*`. Search test files for imports or references to user-named modules and relevant entry points, not only by guessed filenames. A listing is not evidence.
3. Do not draft until every applicable category has a decision-relevant match read or a scoped search found no match. Then stop. Never list the repository root, use a repository-wide glob or content search, inspect unrelated files, or search broadly to prove something absent.

A request to make an observable outcome happen establishes that the outcome is unmet; apparent calls do not override that premise. If repair mechanics leave outcome and acceptance unchanged, draft the smallest supported defect and fix instead of asking the user to identify the defect or choose the algorithm. If material ambiguity remains after that search, authority is unclear, or safety evidence is insufficient, stop and apply the one-question rule rather than choosing for the user. Small low-risk work with sufficient information skips this review: read the named target and its test, then draft, usually with one task and one or two scenarios.

Evidence gathering is read-only. During proposal intake, never run `pwd`, `ls`, `find .`, `tree`, an unscoped Glob/Grep, application code, or an experiment that relies on cleanup afterward in the project workspace. Target explicit paths or scoped patterns. If an empirical check is indispensable, isolate it in a disposable directory outside the project.

For stateful or external effects, use `## 要改什麼`, tasks, and acceptance to identify the source of truth, commit point, retry/recovery behavior, and effects that must not repeat. A full review that needs tracked output is a bounded `研究` proposal; a one-off read-only review need not enter SDD, and neither expands `自審提案` into a repository audit.

## Artifact contract

1. Choose a unique lowercase English hyphen-case short name. Reserve it with the CLI `create` command, which writes `sdd/<short-name>/` with its immutable identity and refuses every used name. Then write only `proposal.md` and `tasks.md` there. Repeating `create` after an interruption returns the same identity; on a collision, revise the named proposal or choose another name with the user. Keep existing proposals in their original layout, and leave a draft without machine metadata as it is.
2. Classify the change as exactly one of `新功能`, `修 bug`, `重構`, `維運`, `文件`, or `研究`. Research asks a bounded evidence question and follows the normal lifecycle.
3. Create `proposal.md` as Schema v2 beginning at byte zero:

   ```text
   ---
   schema_version: 2
   ---
   ```

4. Use `# <short-name>`, then exactly `## 狀態` (`draft`), `## 類型`, `## 為什麼做`, `## 要改什麼`, and `## 影響範圍`. A research draft ends at an empty `## 結論`; placeholder text is not a conclusion, and intake never performs the review.
5. In plain language state the problem and requested behavior. Put approval-relevant changed and unchanged behavior, interfaces, data contracts, and meaningful exclusions in `## 要改什麼`; one verifiable sentence is enough when risk is low. Keep likely files and presentation details in `## 影響範圍`, marking uncertain paths as estimates. A bug fix includes reproduction and regression validation when reasonable.
6. Create `tasks.md` with a heading, then one first-column top-level `- [ ] ` line per task. Do not use checkbox subtasks or other lists in the task region.
7. Make each task one independently verifiable behavior change with a specific check or observable result. Keep at most ten unchecked tasks. When a goal needs more, let the last one name the remaining work and split it later (see Revision); never ask the user to split.
8. Add `## 驗收條件` after the tasks, followed by plain-language observable scenarios.

Order cross-file tasks by dependency and prefer vertical slices that leave the system usable after each item. When two or more tasks each deliver code and tests in separate files, add a parallel plan yourself using [`parallel-execution.md`](./parallel-execution.md), unless the user wants sequential work.

## Goal confirmation

The user decides what to build and how to judge it, not how the work is divided. Keep one proposal however large the goal is, and split its tasks in stages. For outcomes that must ship separately, draft several proposals, each on its own branch, and confirm them together.

After `validate`, show in plain language and in this order: 目標、不做的事、驗收條件（逐項可觀察）、假設, and one line of 授權: you may split and reassign the work, and, with a parallel plan, use temporary branches, worktrees, and local commits; never push or merge into the target branch. End by asking whether to start; agreement approves and starts at once.

In a host's read-only plan mode, present exactly this as the plan and write nothing. Once approved, author that content unchanged, validate, approve, and start without a second confirmation; ask again only if the goal must differ.

## Decisions worth recording

Only when a trade-off with lasting impact would otherwise be lost, add `### 決策紀錄` inside `## 要改什麼`. Per decision give the choice, alternatives and reason, impact, any earlier record it replaces, and one label:

- `使用者決定`: stated by the user; never inferred from silence or general approval.
- `技術決定`: chosen by the Agent within scope.
- `待決定`: open; name who decides. Resolve it before approval if it could change behavior, scope, or acceptance.

After approval, such a change uses revision; other technical choices go to the project's existing decision location, otherwise the completion report and PR description. If `tracking.files` shows `proposal.md` as `ignored` or `untracked`, tell the user this record is not shared through Git.

## Revision

- Checked task text and order are implementation history; preserve them.
- Revise or remove an unchecked task only when superseded; append new work under a new ID.
- Acceptance changes revise scope, affected tasks, acceptance, and impact; then validate and stop for reapproval.

## Worked example

`proposal.md`:

```text
---
schema_version: 2
---
# fix-login-empty-email

## 狀態
draft

## 類型
修 bug

## 為什麼做
空白 email 送出會令後端回 500。

## 要改什麼
送出前驗證 email；錯誤時顯示「請輸入有效的 email」。保持後端 API 不變。

## 影響範圍
可能檔案：`src/pages/login.tsx`（預估）。
```

`tasks.md`:

```text
# fix-login-empty-email 任務

- [ ] 新增空白 email 不送出並顯示錯誤的回歸測試
- [ ] 實作送出前驗證並讓測試通過

## 驗收條件
- 情境：空白 email 不送出並顯示「請輸入有效的 email」
- 情境：合法 email 維持原有送出行為
```
