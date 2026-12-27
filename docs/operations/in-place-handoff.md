# #17 方案 B 開發交接

**2026-12-27 · 分支 `feature/in-place-completion` · 基底 `0139222854e545fc2bbe48cec9c5f44ba5128981`**

接手範圍是 [#17](https://github.com/kurotanshi/sdd-workflow/issues/17) 的 M0 相容性與 M1 可撤回驗收與整合後結案。**第一件事是重現並修正歷史查詢漏報缺檔的問題。** 保留已完成的修改，先確認下列工作樹，再進入第一個任務。

## 1. 確認拿到完整工作樹

需要 Git、CPython 3.11 以上及 repo 存取權。新環境直接取得開發分支，無須另外套用交接包的 patch。根目錄 `sdd/` 為本機資料，Git 不包含個人歸檔。此文件僅記錄開發進度，提案核准與發布授權另行確認。

```sh
git clone --branch feature/in-place-completion https://github.com/kurotanshi/sdd-workflow.git sdd-handoff
cd sdd-handoff
```

已在開發分支的操作者可直接從 repo 根目錄核對工作樹及[原地結案測試](../../tests/test_in_place.py)。

```sh
git status --short --branch
git rev-parse HEAD
git diff --stat 0139222854e545fc2bbe48cec9c5f44ba5128981...HEAD
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest tests.test_in_place
```

預期 7 項測試通過。若基底、修改或結果不符，先核對差異，保留其他人已做的工作。以 repo 內的 [Skill](../../skills/sdd-workflow/SKILL.md) 與 bundled CLI 為準，個人已安裝版本未同步更新。

## 2. 第一個任務：查詢應指出損壞的原地結案紀錄

在 repo 根目錄執行以下最小重現。測試只刪除臨時 fixture 的檔案，結束會自動清理。

```sh
PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
from tests.test_in_place import InPlaceTests, invoke
case = InPlaceTests()
case.setUp()
try:
    case.cli(*case.finish())
    (case.path / "tasks.md").unlink()
    for args in (["status", case.path.name], ["list", "--state", "history"], ["doctor"]):
        code, result = invoke(case.root, args)
        print(args, code, result["errors"], result["data"].get("candidates"))
finally:
    case.doCleanups()
PY
```

| 命令 | 已重現的結果 | 修正後的驗收條件 |
| --- | --- | --- |
| `status valid-simple` | 回報 `ERROR_ARTIFACT_MISSING` | 保留準確的缺檔診斷 |
| `list --state history` | 成功回傳空清單 | 回傳非零狀態，指出損壞紀錄，其他有效歷史仍可辨識 |
| `doctor` | 只回報舊 `sdd/archive` 不存在 | 指出實際缺檔路徑，不要求純新版專案建立舊 INDEX |

先在新增的測試模組加入失敗案例。追查 [discovery.py](../../skills/sdd-workflow/scripts/sdd_core/discovery.py) 的 `list_proposal_paths` 如何跳過缺檔目錄，再對照 [cli.py](../../skills/sdd-workflow/scripts/sdd_core/cli.py) 的 history 分支和 [doctor.py](../../skills/sdd-workflow/scripts/sdd_core/doctor.py) 對舊歸檔的判斷。以已存在的終態證據辨識損壞紀錄，避免把一般空目錄判成提案。另測缺少 proposal.md、混合版本及查詢前後檔案完全不變。

## 3. 目前分支的初版行為（尚未套用新版計畫）

- **目前初版**。新提案固定於 `sdd/changes/<short-name>/`，明確驗收並同意結案後由 CLI 原地完成。放棄仍須確認。兩者都不搬目錄、不寫共用 INDEX。受版控的結案證據應納入功能 PR，合併後零額外歸檔 commit 與 PR。
- 舊提案 `sdd/<short-name>/` 維持原本搬移流程。保留舊目錄、歷史摘要及不支援舊格式寫入時的拒絕規則。新舊同名時不可猜測寫入位置。
- [terminal_transitions.py](../../skills/sdd-workflow/scripts/sdd_core/terminal_transitions.py) 的 `fixed_record` 與 `_resume_fixed` 核對終態證據、來源 snapshot 及重試。先寫 metadata，再以狀態替換完成結案。保留 `--dry-run` 唯讀及失敗重試的保護。
- `list --state active` 排除有效終態，`list --state history` 合併新舊歷史。**completed 只代表提案結案**。目前沒有自動證明遠端 PR 已合併或 CD 已上線的能力。

## 4. 後續開發順序

1. **M0 先修診斷與讀取**。除第一個任務外，加入 Schema 999 的回歸測試，修正 `doctor` 靜默通過。以 `ChangeRecord` 統一讀取，核對套件能力與逐檔 Git 追蹤狀態。舊版歷史及巢狀初版資料均不得自動搬移。參閱 [相容性文件](../compatibility.md)。
2. **M0 再驗證平面路徑**。目標是 `sdd/<short-name>/` 搭配 `metadata_version: 2`、UUIDv4 與既有 Markdown Schema v2。用 v1.3.0、v1.4.0 實測 [Roadmap 的拒寫矩陣](../../ROADMAP.md)。舊版可能列出已完成項目或對草稿回報成功。確認所有不相容寫入被拒絕及檔案逐位元組不變，未通過則停止推出新格式。
3. **M1 改造終態時機**。PR 最終審查前只保存可撤回的 Accepted。退回時在原 PR 依 D2 重驗，變更範圍才重新核准。D3 證明已驗收版本整合後，唯讀推導 Completed。離線保留待確認，無 PR 時可明確本機結案。保留舊版終態，禁止手動重開。測試 CI 失敗、追加 push、合併衝突、PR 關閉及僅複製提案。取得授權後才操作真實 PR。
4. **M2 交接**。Claude Code ↔ Codex 兩個方向為 P0。agy 與兩者的四個方向列 P1，不阻擋核心交付。先確認舊 Agent 停止寫入，再驗證無摘要、過期摘要、未提交修改、跨檔中斷、CLI 回應遺失及跨機缺件。各方向記錄實機證據，CLI 互讀不足以宣告平台支援。
5. **後續里程碑**。M3 決策紀錄與流程精簡、M4 多 Agent 協作見 [Roadmap 與流程圖](../../ROADMAP.md)。現行逐項驗證仍有效。成本實驗按需執行。背景見 [#13](https://github.com/kurotanshi/sdd-workflow/issues/13) 與 [#16 評議](https://github.com/kurotanshi/sdd-workflow/issues/16)。

## 5. 交付前驗證

交接基準為 macOS 全套 361 項測試通過，其中 7 項涵蓋原地結案。一般合併、squash、rebase 是暫存 Git repo 的本機測試。套件、文件一致性、觸發與 macOS 安裝檢查已通過。**真實 PR、Linux 安裝及本次變更的 Codex／Claude Code 隔離評估仍待驗證。**

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/package_validation.py
python3 tests/docs_consistency.py
sh tests/trigger-contract.sh
python3 tests/install_smoke.py --expect-platform macos
git diff --check
git status --short
```

Linux 將平台參數改為 `linux`。修改 Skill 主文時同步核對 [runtime-identity.json](../../skills/sdd-workflow/runtime-identity.json) 的 `skill_sha256`。新增測試模組時同步 [測試分類](../testing.md) 與 [conformance manifest](../../conformance/runtime-manifest-v1.json)。涉及 Agent 行為時依 [eval 指南](../agent-eval.md) 選測受影響情境。交接回報列出變更、實測證據、未驗證項目與下一步，保留未解決的決策。
