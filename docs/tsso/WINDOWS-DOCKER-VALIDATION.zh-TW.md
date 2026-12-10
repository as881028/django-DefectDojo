# Windows Docker 完整應用程式驗證（2026-12-10）

## 版本與範圍

- Windows 工作區：`C:\Users\User\defectdojo-tsso-lab`
- 分支：`feature/tsso-3.6.0`
- 本輪基底：已發布 PoC `c5d45b6037c6f674e2281a6fd2580b8a5c0bd8bd`。
- 官方 3.6.0 基底：`8b772b7e26b58e00b81bcdde641138492dc2e885`。
- 本機 Docker Desktop 已由 4.20.0 更新；Docker Engine 29.10.1 / Compose 5.8.1 / WSL 3.0.5。
- 原故障：缺少 WSL/VirtualMachinePlatform；安裝後需重開機。舊 Docker 另出現 `unexpected WSL version format`，更新後引擎回應正常。
- 不含另一個雲端工作區尚未發布的 `ebb4199d9f4619042b6416d18f5967ed667ab347` 寫入護欄。不得把本報告視為該提交的驗證。
- 未推送、未建立 PR、未部署；只用公開程式碼與合成資料。

## 已實跑

完整 nginx + Django + PostgreSQL + Valkey + Celery worker/beat；資料庫遷移及初始 fixtures 完成。
只有 nginx 發布 `127.0.0.1:8080`、`127.0.0.1:8443`，資料庫與 broker 無主機公開連接埠。
測試映像以官方 `docker.io/defectdojo/defectdojo-django:3.6.0` 為基底，加入 requirements-dev.txt、requirements-tsso.txt，並掛載本分支原始碼。

透過專案 wrapper 執行：

```powershell
$env:COMPOSE_PROJECT_NAME='defectdojo-tsso-lab'
& 'C:\Program Files\Git\bin\bash.exe' .claude/skills/defectdojo-dev/run-tests.sh 'unittests.test_tsso_surface unittests.test_tsso_https_callback'
```

最終結果：`Ran 8 tests in 2.623s — OK`。完整原始紀錄留在工作區 `lab-integration-final.log`；其中只有合成測試身分，勿將此模式對公司 IdP 啟用 debug logging。

測試使用真正 Dojo models、middleware 與 PostgreSQL，沒有替換 ORM。OIDC 測試 IdP 是獨立 loopback HTTPS HTTPServer；requests 實際執行 authorization redirect、token POST、JWKS GET。臨時憑證、RSA key、codes 在測試內產生並清理，TLS 憑證驗證保持開啟，驗證 S256 PKCE。Django callback 由 test client 發送，並非瀏覽器穿過 nginx 的 OIDC 端對端驗收，也不是正式 Keycloak 產品相容性驗收。

覆蓋：

- OIDC callback 成功綁定既有合成帳號。
- 錯誤 audience、nonce、未知 subject 拒絕。
- IdP 的 admin 群組／superuser claims 不提高帳號權限，原產品 membership 保留。
- 真正本機 login view：一般使用者及管理員可登入。
- 產品描述 PoC：Viewer 可讀不可 POST/PATCH，Editor 可寫，未指派預設拒絕，跨產品拒絕，CSRF 必須有效。
- 舊 API 的產品隔離仍生效。

瀏覽器實測：Chrome 開啟 3.6.0 登入頁，使用合成 admin 登入 Dashboard；登出後以 synthetic-viewer 登入，產品 1 顯示 Viewer 與 before，無儲存表單。產品 2 被拒絕。瀏覽器未走 OIDC IdP 登入全流程。

## 已證實的缺口（不是成功條件）

`test_original_v2_api_remains_outside_poc_guard_documented_gap` 明確重現：有原 Authorized Users membership 的 PoC Viewer，仍可 PATCH `/api/v2/products/<id>/`（200，資料真的變更）。此測試記錄基準行為，不能以整個 suite 綠燈宣稱全站唯讀安全。

此輪未擴大全站 RBAC；下一步須帶入並驗證尚未發布的共用寫入護欄，再補全部適用 UI/API、bulk/background 等入口的覆蓋。禁止在此狀態向公司啟用 Viewer 作為全站限制。

## 可重跑的本機設定

本機 `Dockerfile.tsso-lab`、`docker-compose.override.yml` 與 `dojo/settings/local_settings.py` 已保留但不提交；沒有公司設定或密鑰。前兩者用於此隔離環境建置與 localhost 綁定。測試必須在 Django 啟動前啟用 OIDC 設定，因原 LoginRequiredMiddleware 在 import 時編譯豁免清單。

local_settings.py 的測試部分如下（只在管理命令 test 時啟用）：

```python
import sys
from dojo.tsso.config import configure
if 'test' in sys.argv:
    configure(globals(), {
        'DD_TSSO_ENABLED': 'true',
        'DD_TSSO_ISSUER': 'https://localhost:9443',
        'DD_TSSO_CLIENT_ID': 'synthetic-client',
        'DD_TSSO_CLIENT_SECRET': 'synthetic-secret',
    })
```

各測試會改用臨時 HTTPS IdP 的實際 port 與短效 CA。一般瀏覽器服務不啟用假 IdP。合成 Viewer 產品角色只是本機 PoC 設定，不是公司角色對應。

Docker 操作（不刪資料）：

```powershell
docker compose -p defectdojo-tsso-lab up -d --no-build
docker compose -p defectdojo-tsso-lab ps
docker compose -p defectdojo-tsso-lab stop
```

遷移檢查：`makemigrations --check --dry-run` 回報 No changes detected。靜態檔檢查警告 bind mount 下 components/node_modules 不存在；nginx 官方映像仍正常供應實測登入頁所需靜態檔。預設開發加密 key 的警告存在，此環境只含合成資料。

API schema 檢查：spectacular --fail-on-warn 結束代碼 0。Lint：ruff check --ignore EXE002 兩個測試檔通過；EXE002 只因 Windows bind mount 將檔案呈現為 executable 而略過。
