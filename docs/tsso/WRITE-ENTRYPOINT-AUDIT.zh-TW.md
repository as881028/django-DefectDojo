# 產品寫入入口查核與驗收（2026-12-10）

基準為 Windows 本機 `feature/tsso-3.6.0` 的 `b1173b657084f363da8ddfd470497ab6f4221862`。僅本機 Docker、合成帳號與合成掃描資料；沒有公司 IdP、外部掃描、推送或部署。

## 本輪變更

- 對既有產品 membership queryset 加上同一份明確 Editor 對應的交集，套用於 products、findings 與通用產品子物件 filter；不載入整批資料，不新增每列 DB 查詢。Viewer、已納管但角色被移除者、未知讀取 permission 均不能取得這些寫入 queryset。既有讀取範圍不變。
- `finding_bulk_update_all` 已透過上述 filter 限制正常表單選取的批次資料。混合兩個產品時，僅修改 Editor 獲指派的產品，其他維持原值；這沿用既有部分成功語意，回應 302 並提示略過項目，不能僅以 HTTP 狀態判斷資料有無修改。
- `request_finding_review` 對納管使用者在 POST 時檢查 Finding 的 edit 權限。Viewer 不會新增 Note 或改變審查狀態；Editor 僅能修改所屬授權產品。未納管、staff/superuser 的原有行為保留。
- Risk Acceptance 可關聯多個 Engagement，通用 queryset 的納管寫入採拒絕，與前輪物件政策一致，不以任一產品可寫來授權共享物件。
- 沒有修改 Celery 的系統任務或全域 ORM save。沒有 actor 的系統工作不被假定為 Viewer。

`TSSO_WRITE_GUARD_ENABLED` 仍預設 False，納管名單仍預設空。角色不會授予 membership、staff 或 superuser。設定變更須重啟相關程序；本輪不保證已排隊任務的即時撤權。

## 入口矩陣

| 類別／入口 | 覆蓋與結果 | 限制 |
|---|---|---|
| Product 正式編輯 UI；v2 products、v2/v3 assets API | 前輪測試再次通過；nginx 合成 Viewer 寫入拒絕，Editor A 可寫、B 拒絕，管理員不變 | 別名主要驗 GET/PATCH，非每個 action |
| Findings 批次 UI `/finding/bulk` | 新增真實表單 POST＋DB 驗收：Viewer 兩產品皆不變；Editor 僅 A 改為 Low；停用政策與 admin 兩者可改 | 正常 severity 操作已實測；tags、群組、風險接受、外部整合各組合未全測 |
| Finding 請求審查 UI | 新增 POST＋DB 驗收：Viewer 不改狀態、不建 Note；Editor A 成功、B 拒絕；舊審查回歸測試通過 | GET 表單仍可讀；POST 權限錯誤沿用既有模板，HTTP 400，畫面顯示 403 |
| 匯入／重新匯入 REST `/api/v2/import-scan/`、`reimport-scan/` | 既有 UserHasImportPermission／物件政策已涵蓋；合成 Generic Findings Import 實際解析：Viewer 403、Editor B 403、A 200/201 並確認 Finding 寫入 | 使用 sync 去重；未驗完整 async worker 接棒及排隊後撤權 |
| Engagement import／Test reimport UI | 真實 middleware GET：Viewer 拒絕，Editor A 200，B import 拒絕 | 沒有以瀏覽器上傳檔案驗收，UI POST 解析流程未另驗 |
| Products／Findings 寫入 queryset | 新增 DB 測試，membership 與 Editor 取交集；view 保留原範圍；未知 permission 拒絕 | 不代表所有自訂 queryset 都已使用此 helper |
| Engagement、Test、Finding Group、Endpoint、Languages、App Analysis 等通用 filter 使用者 | 靜態確認會繼承 filter 限制 | 未逐一驗每個 UI/API action，不能列為完整驗收 |
| 產品通知 `edit_notifications` | 讀碼確認只修改當前使用者自己的 Notifications；保留原行為 | 是個人偏好，非產品共用內容；本輪未新增專門驗收 |
| 自訂 DojoMeta、JIRA、Location、Vulnerability、Product Type 查詢；直接 ORM 寫入 | 尚未完整納入這輪 queryset 限制 | 明確缺口；feature 保持預設關閉，不能宣稱全站 Viewer |
| `importers/services.py` framework-neutral facade、auto-create 的所有分支 | REST 既有 permission 入口已驗上述正常流程；服務 facade 未另加登入身分推斷 | 直接呼叫端須自行授權；建立新組織／產品各組合未全驗 |
| 系統 Celery：`async_dupe_delete`、`flush_auditlog`、`cleanup_alerts`、SLA 通知 | 靜態識別為系統／定時工作；不新增使用者 gate、不改任務 | 本輪未實跑這些任務；不是角色驗收成功 |
| `do_dedupe_finding_task`／`do_dedupe_batch_task`、grade 更新、使用者觸發後的背景外部整合 | 靜態確認部分任務只帶物件 ID，無可靠完整 actor 契約 | 未新增 worker 端授權；不能保證撤權／移動產品後的執行限制，外部整合完全未連線 |

## 測試與重跑

新增 `unittests/test_tsso_write_entrypoints.py` 共 9 項，使用正常登入表單路由、DRF APIClient 與真實 Postgres 模型。未 mock 授權政策、匯入 parser 或 DB 寫入。新增測試修補前確實看到 Viewer 批次改動、Editor 跨產品批次改動、審查跨產品改動與寫入 queryset 未收斂。最早匯入驗收的 title 比對另因 upstream titlecase 正規化而失敗，修正為不區分大小寫，不能將此測試資料問題算成授權缺口。

最終套件含前輪 OIDC HTTPS 模擬 IdP callback、產品 UI/API、既有 membership、bulk 與 Finding followups 回歸。OIDC 使用 Django callback test client 與本機 TLS 模擬 IdP，並非公司 Keycloak 或完整瀏覽器 OIDC end-to-end。

```powershell
$env:COMPOSE_PROJECT_NAME='defectdojo-tsso-lab'
& 'C:\Program Files\Git\bin\bash.exe' run-unittest.sh --test-case 'unittests.test_tsso_write_entrypoints unittests.test_tsso_product_write_guard unittests.test_tsso_surface unittests.test_tsso_https_callback unittests.test_product_authorized_users_api_authz unittests.test_bulk_finding_authorization unittests.test_finding_view_followups'
docker compose -p defectdojo-tsso-lab exec -T uwsgi python manage.py makemigrations --check --dry-run
docker compose -p defectdojo-tsso-lab exec -T uwsgi python manage.py spectacular --fail-on-warn
```

完整多模組名稱會讓 `.claude/skills/defectdojo-dev/run-tests.sh` 的 tee 檔名過長；因此使用同專案正式 `run-unittest.sh`（並非直接跑 manage.py test）。

驗收：55 tests OK；migration 無變更；OpenAPI fail-on-warn 通過；變更檔 Ruff 通過（Windows bind mount executable-bit 以 EXE002 排除）；git diff --check 通過。Chrome 實際確認 Viewer 產品編輯顯示 403 Forbidden；本輪新的批次／審查完整角色驗收是在 Django UI test client，未宣稱瀏覽器逐一操作。nginx 重載的暫時錯誤已恢復，既有本機 smoke UI/API 通過。

這是限定入口的角色限制擴充，不是全站 RBAC，也未開放公司帳號使用。
