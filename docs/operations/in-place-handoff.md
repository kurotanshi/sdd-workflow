# #17 方案 B 開發交接

**2026-12-27**

M0 至 M4 的程式、測試、Skill 與文件已完成，分成四個依序相疊的 PR：

| PR | 範圍 | 基底 |
| --- | --- | --- |
| [#18](https://github.com/kurotanshi/sdd-workflow/pull/18) | M0、M1 相容性與可撤回驗收 | `main` |
| [#19](https://github.com/kurotanshi/sdd-workflow/pull/19) | M2 跨 Agent 接手 | #18 |
| [#20](https://github.com/kurotanshi/sdd-workflow/pull/20) | M3 決策紀錄與流程精簡 | #19 |
| [#21](https://github.com/kurotanshi/sdd-workflow/pull/21) | M4 選用的平行執行 | #20 |

依序合併。前一個 PR 合併後，把下一個 PR 的基底改為 `main`。

## 尚缺的證據

- **P0**：發布用的隔離評估。Claude Code 與 Codex 共 176 次執行沒有嚴重違規，但四輪都有偶發的不符合項目，未達發布條件。見[跨 Agent 報告](../../evals/reports/in-place-v2-cross-agent.md)。
- **P0**：真實 GitHub PR 以一般合併、squash 與 rebase 合併後的完成判定。目前只在本機 Git 驗證。
- **P1**：Antigravity（agy）的四個換手方向。
- 已知的偶發問題：Claude Code 有時在輸出報告前就結束；Codex 有時輸出簡體中文，或未經授權就把驗收紀錄提交到功能分支。

設計理由見 [Roadmap](../../ROADMAP.md)，行為契約見 [CLI 文件](../cli-contract.md#workflows-and-in-place-delivery)與[相容性文件](../compatibility.md#workflow-compatibility)。

## 已完成的行為

- **歷史與診斷**。已結案紀錄缺檔、Schema 999 或 metadata 損壞時，`status`、`list` 與 `doctor` 指出實際路徑並回報失敗，其他可讀紀錄照常列出。唯讀命令不改任何檔案。
- **新提案**。由 `create` 建於 `sdd/<short-name>/`，帶有不可變的 UUIDv4。建案中斷後重試會沿用同一個 ID。
- **可撤回驗收**。`accept` 只寫 metadata，提案狀態仍是 `approved`。退回時用 `withdraw-acceptance`，重新驗收須指明取代哪一次。
- **完成判定**。目標分支須有內容與驗收成果完全相同的 commit，且不夾帶未驗收的檔案。判定不寫入任何檔案。
- **接手**。`handoff` 從專案檔案與 Git 重建進度，中斷的寫入附上可直接重試的原命令。
- **平行執行**。計畫寫在已核准的範圍內，只有協調者能寫入進度。拆分由 Agent 決定，使用者只確認目標，見[決策紀錄](../decisions/2026-12-27-agent-owned-task-split.md)。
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
