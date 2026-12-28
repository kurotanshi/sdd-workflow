# sdd-workflow

> 版本 v1.5.0 ｜ [English](./README.en.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Supported Agents](https://img.shields.io/badge/Agents-Claude%20Code%20%7C%20Codex-orange.svg)](#安裝)

給 Claude Code、Codex 等 coding agent 使用的 **SDD（Spec-Driven Development，規格驅動開發）Skill**。

它的目標是讓 AI Agent 在執行大多數變更任務時，先把預期成果變成**可審查、可驗收的規格**，再依序實作與驗證。新功能、修 bug、重構、維運與文件調整都能使用同一套框架，降低 Agent 改錯範圍、漏掉驗收，或在需求已改變後仍繼續實作的風險。

> [!NOTE]
> SDD 不只適用於大型專案。小修改可以使用精簡的 proposal，複雜工作則寫出更完整的任務與驗收條件；兩者都保留「先確認、再實作、逐項驗證」的核心邊界。範圍、核准、進度與修訂狀態會保存在專案內，讓流程可以跨 session 恢復。這個 repository 的產品是完整的 Skill package，不是 protocol、SDK 或 developer kit。

---

## 設計重點

- **你只決定目標與成果**：你確認目標、不做的事與驗收條件，再檢查最終成果。怎麼拆分、先後順序與是否平行由 Agent 決定。
- **確認後才實作**：Agent 先列出目標與驗收條件，唯有取得你明確同意（如 `開始實作`）的 proposal 才能進入實作。
- **逐條驗證**：一次只整合並驗證一條 task，平行實作時也一樣，避免一次產生大量難以核對的變更。
- **工程品質查證**：開始 task 前整理最小必要 context；版本相依決策查對官方文件；完成前只套用專案明確宣告且相關的品質標準。
- **需求變更即時凍結**：目標或驗收條件改變時停止改碼、修訂 proposal，取得重新核准後再繼續。只調整拆法則不打擾你。
- **狀態權威與可恢復性**：讓跨 session、交接、失敗重試與歸檔都能從專案中的權威狀態恢復。
- **Fail Closed 安全機制**：狀態不一致或證據不足時 fail closed，不猜測、不靜默修復。

---

## 安裝

bundled state-management CLI 需要 CPython 3.11 以上；macOS 與 Linux 為支援平台，Windows 為 best effort。日常使用仍透過 Agent 對話完成，不需要自行操作 Python CLI。必須安裝完整的 `skills/sdd-workflow/` 目錄，不能只複製 `SKILL.md`。

### Codex

```text
$skill-installer install skills/sdd-workflow from the GitHub repo kurotanshi/sdd-workflow into ~/.agents/skills
```

安裝位置是 `~/.agents/skills/sdd-workflow/`。若下一個 turn 未載入，請重新啟動 Codex。

### Claude Code

```text
Install skills/sdd-workflow from https://github.com/kurotanshi/sdd-workflow into ~/.claude/skills/sdd-workflow
```

安裝位置是 `~/.claude/skills/sdd-workflow/`。若未載入，請開新 session。其他安裝、更新與移除方式見 [`docs/install-methods.md`](./docs/install-methods.md)。

## 第一次 workflow

1. 用 `提案` 說明想完成的結果。小修改也適用：
   - **Codex**：
     ```text
     $sdd-workflow 提案 修正健康檢查 API 在資料庫離線時回傳 500 的問題
     ```
   - **Claude Code**：
     ```text
     /sdd-workflow 提案 修正健康檢查 API 在資料庫離線時回傳 500 的問題
     ```
   Agent 會建立 `sdd/<短名稱>/proposal.md` 與 `tasks.md`，寫出預期成果與驗收條件，驗證後停下，不修改產品程式碼。跨模組或高風險工作會在成案前唯讀檢查與決策相關的文件、目前變更、核心 flow、caller、設定與測試，判斷指定技術方向是否符合目標，以及是否有會改變 proposal 的更簡單、安全或易維護方案；小型低風險工作仍直接建立精簡草案，不另產審查報告。完整 repository／architecture／security review 若要由 SDD 追蹤歸檔，使用有界的 `研究` proposal；一次性唯讀 review 不必進入 SDD，`自審提案` 也仍只審既有 proposal。

2. （可選）在核准前執行 `$sdd-workflow 自審提案`（Codex）或 `/sdd-workflow 自審提案`（Claude Code）。Agent 會檢查前提、正確性、SDD 流程、設計取向與適用的風險條件；草案可修正明確缺口，已核准提案只回報。自審永遠不會核准或實作。

3. Agent 會列出目標、不做的事、驗收條件、假設與授權範圍，請你確認。回覆 `開始實作` 或明確同意，Agent 就核准目前版本，自行拆分、實作並驗證，中途不再詢問「開始實作」。只說 `實作` 不會自動核准 draft。在 plan mode 中，同樣的內容會以 plan 呈現，核可後直接開始。有兩項以上可獨立進行的工作時，Agent 會自行分派給多個 Agent 平行處理，再逐項整合與驗證。使用 Orca 時請見[操作說明](docs/operations/orca.md)。

4. 需求改變時直接說明新需求。Agent 會停止改碼、修訂 proposal，等待新的 `開始實作`。

5. 全部完成後，Agent 依每個驗收條件列出結果與證據，你只需判斷成果是否合乎預期。在功能 PR 最終審查前明確驗收，或回覆 `歸檔 <短名稱>`。提案有納入 Git 時，驗收紀錄要放進同一張 PR：你授權 commit 時由 Agent 提交，否則由你提交。PR 由你合併。審查要求修改時可撤回驗收，修正後再驗收一次。PR 合併後，Agent 從目標分支判定提案已完成，不需要另開歸檔 PR。沒有 PR 時，由你明確確認後在本機結案。更新前建立的提案維持原本的歸檔方式。驗收、合併與部署是三件事，完成其中一項不代表其他也完成。更新時請一併更新每個 Agent 的套件，見[相容性說明](docs/compatibility.md#upgrade-order)。

> [!TIP]
> 可重跑完整案例（示範更新前的歸檔方式）：`python3 examples/sample-web-api/run-walkthrough.py`

## 工作方式與安全邊界

| 階段 | 你的動作 | Agent 的邊界 |
| :--- | :--- | :--- |
| **提案** | `提案` | 釐清目標與驗收條件，寫 proposal 與 tasks，請你確認後才開始，不改產品碼 |
| **自審** | `自審提案` | 以具體證據檢查既有 proposal；不核准、不實作，已核准內容不改寫 |
| **核准／實作** | `開始實作` / `實作` | 只對已核准 proposal 實作；拆分與分派由 Agent 決定，逐項整合驗證 |
| **修訂** | 說明需求變更 | 停止改碼，更新 proposal，等待重新核准；只改拆法不需重新核准 |
| **換手** | `/sdd-workflow 交接 <短名稱>`<br>`/sdd-workflow 接手 <短名稱>` | 從專案資料重建進度，保留未提交修改；證據不足時停止寫入 |
| **平行** | 不需動作；要逐項進行時請說明 | 有多項獨立工作時自行分派，使用暫時分支與本機 commit，不 push、不合併到目標分支 |
| **驗收／歸檔** | 明確驗收，或 `歸檔 <短名稱>` | task 全數完成且你驗收後才寫入驗收紀錄；不代你合併，也不另開歸檔 PR。審查要求修改時先撤回驗收 |
| **放棄** | `放棄` / `取消提案`，再 `確認放棄 <短名稱>` | 先顯示唯讀 preflight；不復原程式碼或 Git |

- 可用 `$sdd-workflow` 或 `/sdd-workflow` 明確啟動流程。Skill 不會因一般的「分析」或「取消」自動擴張觸發範圍。
- 單獨說「取消」只會先詢問你是要復原程式碼／Git，還是放棄 SDD proposal。Source-control rollback 是另一項操作，不會連帶修改 proposal state。
- bundled CLI 是 proposal 狀態、task 進度、驗收紀錄、snapshot、metadata、archive 與 `INDEX.md` 的權威。不要手動改 status、checkbox、`.sdd` metadata、archive 目錄或 `INDEX.md`。遇到錯誤時依穩定的 `code` 與 `action` 處理；不要用猜測或重跑掩蓋不一致。

## SDD 工作流程

```mermaid
flowchart TD
    A["提案：目標與驗收條件"] --> B{"你確認目標？"}
    A -. "可選" .-> S["自審提案"] -.-> B
    B -- "要調整" --> A
    B -- "開始實作" --> C["Agent 拆分，逐條或平行實作"]
    C --> D["逐條整合與驗證"]
    D -- "還有 task" --> C
    D -- "需求改變" --> R["停止改碼，修訂提案"]
    R -- "重新確認" --> B
    D -- "全部完成" --> E{"你驗收成果？"}
    E -- "需求改變" --> R
    E -- "範圍內修正" --> F["修正並重新驗證"] --> E
    E -- "同意，有 PR" --> P["驗收紀錄放進同一張 PR，最終審查"]
    P -- "要求修改，先撤回驗收" --> F
    P -- "你合併 PR" --> M["從目標分支唯讀判定"] --> Z(["已完成"])
    E -- "同意，沒有 PR" --> L["你確認後在本機結案"] --> Z
```

合併後若無法證明目標分支含有已驗收的內容，提案會維持「已驗收，整合待確認」。驗收後需求改變或要放棄，都要先撤回驗收。中斷或更換 Agent 時用 `接手` 續作。更新前建立的提案，驗收後仍以 `歸檔` 結案。

## 任務大小與流程

SDD 的規格份量應與任務相稱，但這個 Skill 不會因任務很小就略過安全邊界：

- **小型修改**：proposal 可以很短，通常只有一條 task 與直接可觀察的驗收條件。
- **一般功能或修正**：把不同成果拆成數條可獨立驗證的 task。同時未完成的 task 最多 10 條，更多的工作由 Agent 分批拆分，不需要你處理。大目標也維持一份 proposal；只有必須分開交付的成果才會分成多份，並一次請你確認。
- **跨模組或高風險工作**：明確記錄影響範圍、回歸驗證、修訂與恢復考量。

跨檔案或跨模組工作會依相依順序安排 task，並優先切成每條完成後仍可運作、可獨立驗證的垂直成果；不以固定檔案數限制拆分，也不因此新增另一份 planning artifact。

實作時，版本相依的 framework、library、SDK 或工具決策會先核對專案實際版本與官方文件；`complete-task` 前只採用 project instructions、contributor guidance 或 CI 文件明確宣告且與變更相關的 Definition of Done。沒有宣告不會自行發明檢查，衝突宣告會先停下回報。

不論規模，流程都是 `提案 → 明確核准 → 實作與逐條驗證 → 使用者驗收 → 結案`。這套流程提高結果的可核對性，但不保證 Agent 永遠不犯錯；驗收條件與實際測試仍是判斷完成與否的依據。

### 適合使用

只要任務會產生可驗收的專案變更，通常都適合放進 SDD 框架，例如：

- 新增功能、API、CLI、設定或自動化。
- 修正可重現的 bug 並加入回歸驗證。
- 在保持既有行為下重構程式或調整架構。
- 更新依賴、CI、維運設定、文件或公開說明。
- 針對明確問題進行有界研究，並把觀察結果寫成結論。
- 任何需要跨 session、Agent 交接、需求修訂或可追溯核准的工作。

### 通常不需要

- 不會修改專案的唯讀問答、程式碼解釋或狀態查詢。
- 尚未形成具體問題與可驗收結論的開放式探索。
- Git／程式碼 rollback、緊急復原或部署操作；這些不屬於 SDD proposal state。
- 沒有指向 SDD 提案的一般「取消」。

## v1.5.0

你只需確認一次目標與驗收條件，拆分與派工由 Agent 決定，互不相依的任務可以平行進行。提案全程留在 `sdd/<short-name>/`；PR 合併後，由目標分支的內容判定完成，不需要另開歸檔 PR。也新增可撤回的驗收，以及跨 Agent 的 `交接` 與 `接手`。既有提案不需轉換，沿用原本的歸檔方式；proposal schema v1/v2 與 JSON output version 均不變。舊版 CLI 不能寫入新格式提案，請先更新所有 Agent 的套件，再建立新提案，見[相容性說明](docs/compatibility.md#upgrade-order)。

從舊版更新時請替換完整 package，不要混合不同版本的檔案。

## 文件

- 安裝、更新與移除：[`docs/install-methods.md`](./docs/install-methods.md)
- 團隊交接與 worktree：[`docs/team-operations.md`](./docs/team-operations.md)
- 診斷與恢復：[`docs/troubleshooting.md`](./docs/troubleshooting.md)
- 版本紀錄：[`CHANGELOG.md`](./CHANGELOG.md)
- 貢獻與測試：[`CONTRIBUTING.md`](./CONTRIBUTING.md)

Skill 的正本只有一份：repo 裡的 [`skills/sdd-workflow/`](./skills/sdd-workflow/)。安裝到各工具目錄（如 `~/.claude/skills/`、`~/.agents/skills/`）的是複製出去的副本，更新時會被整份覆蓋。要修改 Skill，請改 repo 正本後重新安裝；不要直接編輯安裝副本，以免改動在下次更新時遺失，或讓不同工具的行為分歧。

---

## 致謝

本專案受到 @kaochenlong 在 2026 AI 年會分享的 [SimpleSDD](https://gist.github.com/kaochenlong/27ade9a6218244c2584777fa276d1214) 啟發。

---

## Contributors

<a href="https://github.com/kurotanshi/sdd-workflow/graphs/contributors"><img src="https://contrib.rocks/image?repo=kurotanshi/sdd-workflow" alt="Contributors" /></a>

---

## License

MIT（見 [LICENSE](./LICENSE)）
