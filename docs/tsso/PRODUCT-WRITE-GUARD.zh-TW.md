# 納管產品寫入護欄驗收（2026-12-10）

## 結果與版本

此輪修補 Windows 完整驗證發現的產品 REST API 寫入缺口。分支 `feature/tsso-3.6.0`，父提交 `8d8706d6485799e84d0cdf9232858662529b73f7`，公開 3.6.0 的本機衍生版本。僅 Windows 本機修改／提交，沒有 push、PR 或部署，也沒有公司帳號、IdP、私有原始碼或密鑰。

使用既有 `user_has_permission` / `_user_authorized_for` 的產品歸屬判定，加上一層可選的寫入限制；沒有取用 Pro 實作或另造會員資料表。

## 政策

預設：`TSSO_WRITE_GUARD_ENABLED = False`、`TSSO_WRITE_GUARD_USERS = frozenset()`。

明確納管的非 staff/superuser 帳號：

- 讀取仍遵守既有 Product／Product Type Authorized Users 名單；角色設定不會新增可讀產品。
- 寫入須同時有原會員範圍及該產品的 `Editor`；`Viewer` 或未設定角色均不能寫。
- 納管名單與角色表分離。移除最後一個角色，帳號仍被納管，不會退回舊的可寫行為。
- Editor 不授予刪除、成員管理、staff、superuser 或組織管理權限。
- 新產品建立、跨組織移動、組織層及沒有唯一產品歸屬的共用物件寫入，對納管帳號拒絕。
- 不明／缺少的 permission 不再被納管帳號當成預設 view 通過。
- 未啟用、未納管、既有 staff/superuser 走原行為。

此為本機設定中的明確 `(user_pk, product_pk) -> Viewer/Editor` 對應，不做 IdP groups 同步。沒有移除手動會員、沒有變更既有 Django 權限。

設定由 Django worker 啟動時載入。修改角色／納管設定後需重啟全部相關 worker；新設定載入後，下次物件授權檢查生效。已進入背景佇列的工作沒有因此自動撤銷，不能宣稱即時撤權。

## 測試證據

修補前新增回歸：9 tests，6 failures。直接重現 Viewer PATCH 得到 200、Viewer 可進入編輯頁、Editor 可寫未指派的其他產品、移除角色後仍可寫，以及跨組織移動；建立產品那一項原 payload 因重複名稱得到 400，之後已改成唯一合成名稱，不能把該項初版 400 當成授權拒絕證據。

修補後最終：`Ran 25 tests in 5.811s — OK`。

```powershell
$env:COMPOSE_PROJECT_NAME='defectdojo-tsso-lab'
& 'C:\Program Files\Git\bin\bash.exe' .claude/skills/defectdojo-dev/run-tests.sh 'unittests.test_tsso_product_write_guard unittests.test_tsso_surface unittests.test_tsso_https_callback unittests.test_product_authorized_users_api_authz'
```

使用完整 Dojo、PostgreSQL、正式 middleware、token-auth API 與 UI form；上一輪 HTTPS 合成 IdP/OIDC callback、本機登入、CSRF、PoC 角色測試一併重跑。既有產品成員管理 API 的 5 項測試也通過。

nginx 真實 HTTP（非 Django test client）驗收：

| 操作 | 結果 |
|---|---|
| Viewer GET v2 products / v2 assets / v3 assets | 全部 200 |
| Viewer PATCH 同三個入口 | 全部 403，未寫入 |
| Editor PATCH 指派產品 | 全部 200 |
| Editor PATCH 另一個有原 membership 但無 Editor 角色的產品 | 全部 403 |
| Viewer 讀取無 membership 的產品 | 404 |
| 管理員寫入其他產品 | 200 |
| Viewer／Editor 原本 login | 302，登入成功 |
| Viewer 正式 `/asset/1/edit` GET／POST | HTTP 400，原站 permission-denied 頁面，顯示 403 Forbidden |
| Editor 同編輯頁 GET／POST | 200／302，API 回讀確認 description 寫入 |

Chrome 另實測納管 Viewer 直接開啟正式編輯 URL，畫面顯示「you don't have permission」與 `403 Forbidden`；產品清單仍只顯示唯一授權的合成產品。

Lint 所有修改 Python 檔通過（僅忽略 Windows bind mount 造成的 EXE002）；`git diff --check` 通過。`makemigrations --check --dry-run`：No changes detected。`spectacular --fail-on-warn`：exit 0。開發環境預設 key 與 components/node_modules 缺少的既有警告仍存在，未視為正式部署設定。

完整本機紀錄：`lab-write-baseline.log`、`lab-write-final.log`、`lab-write-live.log`、`lab-write-migrations.log`、`lab-write-schema.log`。原始 debug 紀錄只有合成資料，仍不提交原始 token／state 紀錄。

## 涵蓋與未涵蓋

| 入口／路徑 | 狀態 |
|---|---|
| v2 products 標準 GET／PUT／PATCH／DELETE、POST 建立 gate | 已整合測試 |
| v2 assets、v3 assets 的 GET／PATCH | 已整合與 nginx 實測 |
| 正式產品編輯 UI GET／POST；Editor 跨產品、跨組織移動 | 已整合測試；正常寫入與 Viewer 拒絕也經 nginx 驗證 |
| 原 Authorized Users membership 修改 | 保留既有 staff-only gate，回歸通過 |
| 單一產品後代 Engagement／Test／Finding／Finding_Group／Endpoint／Languages／App_Analysis，若使用共用物件檢查 | 共用檢查會繼承限制，但本輪未逐一對所有入口整合驗收 |
| Product Type、Risk Acceptance、Location 等組織／共用物件的非讀取物件檢查 | 納管帳號 fail closed；不代表所有呼叫端已經過此檢查 |
| `generate_report` 自訂 action | 原設計以讀取 scope 允許；不新增寫入權限，未跑報告背景任務 |
| `clear_dupe_delete_hold` 自訂 action | 原 superuser-only gate 保留，未逐一整合驗證 |
| `edit_notifications`、`request_finding_review` 等在 URL_PERMISSIONS 標記為 view 的寫入入口 | 未修補；不能當成全站 Viewer 保護 |
| queryset-only／bulk／自訂 action，尤其直接 `update()` 或 `get_authorized_products('edit')` | 未全面套用；此輪沒有修改 queryset filter registry |
| Celery 匯入、掃描、批次修改與已排入佇列工作 | 未全面驗證 actor 權限重檢；不是資料庫層的寫入防火牆 |

因此本輪交付的是正式產品 UI/API 的可測寫入限制，仍不是全站 RBAC 或 production-ready。未啟用任何公司設定，也未進行對外測試。
