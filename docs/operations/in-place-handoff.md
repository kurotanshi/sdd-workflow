# #17 方案 B 開發交接

**2026-12-28**

M0 至 M4 與 [PR #24](https://github.com/kurotanshi/sdd-workflow/pull/24) 都已合併進 `main`，並隨 v1.5.0 發布。

**目前狀態**：全部完成。[v1.5.0](https://github.com/kurotanshi/sdd-workflow/releases/tag/v1.5.0) 已於 2026-12-28 發布，驗證結果見[發布紀錄](../reports/v1.5.0-release-gate.md)。第 4 步第一輪為 [42/44](../../evals/reports/v1.5.0-agent-eval-round1.md)，兩次不符合都來自評估工具；修正後凍結新版本並全部重跑，[44/44 全數符合](../../evals/reports/v1.5.0-agent-eval-summary.md)，Skill 內容不變。

## 接手計畫（已完成）

以下保留作為紀錄。

| 步驟 | 要做的事 | 完成條件 |
| --- | --- | --- |
| 1. 試跑（已完成） | 在 Orca 用一個真實的中大型功能走完整流程 | [試跑檢查表](#試跑檢查表)全部符合，或每個落差都有紀錄 |
| 2. 修正與合併（已完成） | 試跑發現的問題修在 PR #24，重跑受影響的檢查 | CI 全綠，由使用者決定合併 |
| 3a. 合併判定（已完成） | 在會追蹤 `sdd/` 的測試 repo，各開一張 PR，分別以 merge、squash、rebase 合併 | 三種都判定 `completed`，且沒有多餘的 commit 或 PR |
| 3b. 主動交接（已完成） | Claude Code 交給 Codex，再反向一次 | 兩個方向都不重做已完成的任務，也不需重新核准 |
| 4. 發布評估（已完成） | 凍結版本後，Claude Code 與 Codex 各跑 22 個情境 | 同一版本 44 次全數符合，沒有嚴重違規 |
| 5. 發布（已完成） | 更新版本與 CHANGELOG，建立發布套件 | 由使用者核准後發布 |

第 4 步一定放在最後：Skill 一有改動，先前的評估就不能當成發布證據。它的用量大，之前曾撞到帳號的 5 小時上限；因上限中斷的執行要重跑，不算不符合。

第 3a、3b 步的結果見[測試報告](../../evals/reports/v1.5.0-integration-trials.md)。

### 需要使用者決定

- 試跑的目標與驗收條件
- 建立測試用的 GitHub repo、登入 Codex
- 推送、合併 PR、發布

其餘由 Agent 自行決定。

### 開始前

1. 由一個協調者負責，在**主要的 worktree** 工作。本 repo 的 `sdd/` 不進 Git，在 Orca 額外建立的 worktree 寫提案，會隨 worktree 一起被刪除。
2. 執行 `scripts/link-dev.sh`。若回報目標已存在，表示仍是舊的安裝版本，請使用者決定如何處理，不要自行覆寫。
3. 執行 `python3 <已安裝的 skill>/scripts/discover-runtime.py`，確認 `skill_sha256` 與本分支 `runtime-identity.json` 的值相同。
4. 讀 [Orca 操作說明](orca.md)。它已用 Orca 1.4.321 試跑過一次，指令與實際版本不符時，以 Orca 自己的說明為準，並修正文件。

### 試跑檢查表

選一個至少有兩項獨立工作、一項相依工作的功能。

已於 2026-12-28 完成一次，數據與限制見[試跑報告](../../evals/reports/orca-live-trial.md)。協調者是自行停手後換新的工作階段接手，不是被強制關閉。

- [x] 只確認一次目標與驗收條件，之後沒有再被要求核准
- [x] 目標確認有完整列出，沒有只說「接下來列出」就停下
- [x] 只有互不相依的任務同時進行，相依的任務等前一批整合後才開始
- [x] 每個子任務都從指定的 `base_commit` 開始，結果都經過 `check-worker-result`
- [x] 中途關閉協調者再用 `接手` 恢復，沒有重做或重複合併
- [x] 最後依每個驗收條件列出證據，沒有自行推送或合併

另外記下總時間、token 用量、子任務失敗與衝突次數、使用者被詢問的次數。沒有這些數字，不宣稱平行執行比較快。結果寫入 `evals/reports/`，不放專案名稱、路徑或對話全文。

### 不要做

- 不把派工、等待、重試或分支追蹤加回 Skill，見[決策紀錄](../decisions/2026-12-27-harness-boundary.md)
- 不為了讓檢查通過而略過測試或放寬評分規則
- 不同時由兩個工作階段修改同一個分支

## 其他待辦

尚未處理，不影響 v1.5.0：Antigravity（agy）遇到過期摘要與證據不足時的行為（四個方向的基本交接已通過）、Codex 截斷 description 後的選中實測，以及是否停止支援修復舊格式。

已知的偶發問題：Claude Code 有時在輸出報告前就結束；Codex 有時輸出簡體中文，或未經授權就把驗收紀錄提交到功能分支。過去四輪評估見[跨 Agent 報告](../../evals/reports/in-place-v2-cross-agent.md)。

設計理由見 [Roadmap](../../ROADMAP.md)，行為契約見 [CLI 文件](../cli-contract.md#workflows-and-in-place-delivery)與[相容性文件](../compatibility.md#workflow-compatibility)。

## 已完成的行為

- **歷史與診斷**。已結案紀錄缺檔、Schema 999 或 metadata 損壞時，`status`、`list` 與 `doctor` 指出實際路徑並回報失敗，其他可讀紀錄照常列出。唯讀命令不改任何檔案。
- **新提案**。由 `create` 建於 `sdd/<short-name>/`，帶有不可變的 UUIDv4。建案中斷後重試會沿用同一個 ID。
- **可撤回驗收**。`accept` 只寫 metadata，提案狀態仍是 `approved`。退回時用 `withdraw-acceptance`，重新驗收須指明取代哪一次。
- **完成判定**。目標分支須有內容與驗收成果完全相同的 commit，且不夾帶未驗收的檔案。判定不寫入任何檔案。
- **接手**。`handoff` 從專案檔案與 Git 重建進度，中斷的寫入附上可直接重試的原命令。
- **平行執行**。計畫寫在已核准的範圍內，進度只由協調者寫入。拆分由 Agent 決定，使用者只確認目標，見[決策紀錄](../decisions/2026-12-27-agent-owned-task-split.md)。
- **既有資料**。`legacy` 與 `sdd/changes/` 下的 `in-place-v1` 維持原規則，不自動轉換。

## 舊版拒寫證據

`tests/test_release_interop.py` 從 Git tag 取出實際的 v1.3.0 與 v1.4.0，對 11 種狀態各執行 8 個寫入命令。176 案全數拒寫，檔案與目錄逐位元組不變。

此測試曾攔下一個漏洞：舊版遇到中斷的 `terminal` 紀錄，會在檢查 metadata 版本前續寫 `proposal.md`。新格式因此改用 `closure` 欄位。日後修改 metadata 時不可改回 `terminal`。

## 舊流程基準

以 v1.4.0 與有追蹤提案文件的暫存 repo 實測，比較功能 PR 合併後的工作：

| 項目 | v1.4.0 | 新流程 |
| --- | --- | --- |
| 必要的 CLI 寫入 | 1 次 `archive` | 0 |
| 工作樹變更 | 4 個檔案搬移，另寫 INDEX | 無 |
| 額外 commit | 1 | 0 |
| 額外 PR（分支受保護時） | 1 | 0 |

## 已知限制

- 驗收後目標分支也改了同一個檔案時，合併結果與驗收內容不同，會維持待確認。
- rebase 合併時，驗收後追加的獨立 commit 在合併後可能無法辨識。合併前的 `status` 會提出警告。
- CLI 只讀本機已有的 ref，不會自行 fetch。淺層複製缺少歷史時顯示待確認。
- `.sdd/` 沒有簽出到工作目錄時，舊版 CLI 會把新提案當成一般草稿。升級所有 Agent，並保留 `.sdd/`。
- CLI 無法證明宿主實際載入哪一份 Skill，因此 `loaded_skill` 一律是 `unknown`。

## 驗證方式

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/package_validation.py
python3 tests/docs_consistency.py
sh tests/trigger-contract.sh
python3 tests/install_smoke.py --expect-platform linux
python3 tests/full_lifecycle_smoke.py
git diff --check
```

Linux 本機的單元測試與其餘檢查皆通過。macOS 由 CI 驗證。測試需要 `v1.3.0` 與 `v1.4.0` 兩個 tag，缺少時 CI 會失敗，本機則略過。
