# #17 方案 B 開發交接

**2026-12-27 · 分支 `feature/in-place-completion` · PR [#18](https://github.com/kurotanshi/sdd-workflow/pull/18)**

M0 與 M1 的程式、測試、Skill 與文件已完成。**合併前還缺兩項證據：真實 GitHub PR 合併後的完成判定，以及 Codex 的隔離評估。** 設計理由見 [Roadmap](../../ROADMAP.md)，行為契約見 [CLI 文件](../cli-contract.md#workflows-and-in-place-delivery)與[相容性文件](../compatibility.md#workflow-compatibility)。

## 已完成的行為

- **歷史與診斷**。已結案紀錄缺檔、Schema 999 或 metadata 損壞時，`status`、`list` 與 `doctor` 指出實際路徑並回報失敗，其他可讀紀錄照常列出。唯讀命令不改任何檔案。
- **新提案**。由 `create` 建於 `sdd/<short-name>/`，帶有不可變的 UUIDv4。建案中斷後重試會沿用同一個 ID。
- **可撤回驗收**。`accept` 只寫 metadata，提案狀態仍是 `approved`。退回時用 `withdraw-acceptance`，重新驗收須指明取代哪一次。
- **完成判定**。目標分支須有內容與驗收成果完全相同的 commit，且不夾帶未驗收的檔案。判定不寫入任何檔案。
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

Linux 本機結果為 407 項測試通過，其餘檢查皆通過。macOS 由 CI 驗證。測試需要 `v1.3.0` 與 `v1.4.0` 兩個 tag，缺少時 CI 會失敗，本機則略過。
