# DefectDojo 3.6.0：本機 OIDC 與限定範圍 RBAC PoC

狀態：本機可重現 PoC，**未部署；未驗證公司 TSSO；不是全站 RBAC**。
Keycloak / OpenID Connect 是使用者指定的優先假設，尚未以公司設定證實。
只使用公開原始碼、公開套件與合成身分；未讀公司碼、秘密或內部 IdP。

## 基底與重現

- 上游：https://github.com/DefectDojo/django-DefectDojo
- 檢查日期：2026-12-10 UTC；GitHub `releases/latest` → `3.6.0`。
- release API metadata：`release-evidence.json`（draft / prerelease 應均為 false）。
- tag：`3.6.0`，annotated tag object：`ea3f86da9e610041827f0ce25bc18df05ecf0cb4`。
- peeled commit：`8b772b7e26b58e00b81bcdde641138492dc2e885`。
- 本機分支：`feature/tsso-3.6.0`。
- 本機路徑：`/workspace/scratch/7313f53b4e74/defectdojo-tsso`。
- 依明確使用者要求從發布 tag 建分支；不是 repo 一般貢獻流程的 `dev`。
- 未建立遠端 fork、未 push、未開 PR。`origin` 僅指向公開來源。

```bash
git clone --depth 1 --branch 3.6.0 https://github.com/DefectDojo/django-DefectDojo.git defectdojo-tsso
cd defectdojo-tsso
git rev-parse '3.6.0^{commit}'
git switch -c feature/tsso-3.6.0
git fetch --depth 1 origin tag 2.40.0 tag 2.50.0
# 此工作區新增內容可用 git diff 3.6.0 HEAD 檢閱；本機提交在 git log -1。
python -m venv .venv-tsso
.venv-tsso/bin/pip install -r tests_tsso/requirements-lock.txt
.venv-tsso/bin/python tests_tsso/run.py
```

測試 lock 是獨立 harness 的環境紀錄，不替代 app 的 requirements.txt。
正式 app 安裝應使用原 requirements.txt，再安裝 requirements-tsso.txt；本次未完成完整依賴整合。

## 公開舊版可移植性

| 面向 | 2.40.0 / 2.50.0 公開版 | 3.6.0 OSS / 本次處理 |
|---|---|---|
| 基底 SHA | 2.40.0: `7c70d96e8aa3955a950e5c0f0a8289b1b671d17d`; 2.50.0: `1d49f34841a52055b1af43d0bdfd1195c2c94514` | 以上確切 tag 已 fetch |
| Backend | 兩版有 `social_core.backends.keycloak.KeycloakOAuth2`；2.50.0 另外有 `OpenIdConnectAuth` | 原版僅 ModelBackend。本次加可選 TSSOBackend，保留 ModelBackend |
| URL | `dojo/user/urls.py` include social_django.urls；`/login/keycloak/`, `/complete/keycloak/`；2.50.0 OIDC 對應 provider `oidc`。SAML 獨立 `/saml2/` | 新增 `/tsso/authenticate/`, `/tsso/callback/`，關閉時不註冊 |
| 依賴 | 2.40.0: Django 5.1.2, social-auth-app-django 5.4.2, social-auth-core 4.5.4, djangosaml2 1.9.3；2.50.0: Django 5.1.11, 5.4.3, 4.7.0, 1.11.1 | Django 5.2.17；選 mozilla-django-oidc 5.0.2（PyPI 宣告支援 Django 5.2），另見 MPL 授權 |
| 身分 | pipeline 有 associate_by_email、可設定 create_user、social_uid；可能存 access token | 不搬 email 自動綁定；用已驗證 issuer + sub 對應明確既有 user PK，不新建帳號、不存 token |
| 舊權限副作用 | modify_permissions 為空；Azure 群組同步可建 Maintainer 群組會員；GitLab project 同步可建 Owner 會員並刪失效 membership | 不搬這些自動權限副作用、不推論公司群組 |
| RBAC | Reader/API_Importer/Writer/Maintainer/Owner；Product、Product Type 會員及群組、繼承與 global roles | 3.6.0 OSS 用 Product / Product Type authorized_users；View/Edit 都可能由同一名單授權，staff/superuser 有跨範圍能力 |
| 資料模型 | Product_Member、Product_Type_Member、群組關聯、Role | 0268 migration 將舊 RBAC 轉為 unmanaged shells、回填 authorized_users；不能只複製舊 pipeline 或重新 managed=True |

原碼定位：
- `git show 2.50.0:dojo/settings/settings.dist.py`：backend 503–514、pipeline 530–544、Keycloak 629–635。
- `git show 2.50.0:dojo/pipeline.py`：social_uid/create_user/update_azure_groups/update_product_access。
- `git show 2.50.0:dojo/authorization/authorization.py` 與 `roles_permissions.py`：舊角色及物件權限遞迴。
- 現版 `dojo/authorization/authorization.py`、`query_registrations.py`、`dojo/db_migrations/0268_release_authorization_to_pro.py`。
- 公開官方說明：https://docs.defectdojo.com/admin/user_management/os__authorized_users/

## 本次實作的安全邊界

OIDC 預設關閉；`/login` 新增可選 TSSO 連結，原密碼表單保留。
Authorization Code + S256 PKCE，state 最長 5 分鐘及一次性 callback、nonce、RS256 簽章、固定 issuer、audience、azp、exp/iat/sub 必填。
依賴 client 的預設 audience/issuer 驗證不足，因此本次 backend 明確使用 PyJWT 驗證。
只取驗證過的 ID token sub，不信任 email、preferred_username、groups、admin/staff claims 或 header；不呼叫 UserInfo。
只允許預先綁定、active、非 staff / superuser 帳號；現有管理員仍走本機登入。
不修改原有密碼、Django groups、permissions、產品授權；不存 access/id token。
網路錯誤、簽章或 claim 錯誤拒絕且不記錄 token/response body；TLS 驗證開啟、timeout 10 秒。
SSO session 最長 900 秒；停用帳號、移除綁定、變為 staff/superuser 後，下一請求拒絕此 SSO session。
綁定屬啟動設定，更新須重啟所有 workers 才一致生效。IdP 端撤銷不會即時登出既有 session；尚無 back-channel logout/session refresh。

新增 RBAC **僅**保護 `/tsso-rbac/products/<id>/` 的產品描述操作：
- Viewer：GET HTML / JSON；拒絕 POST/PATCH。
- Editor：GET 與 POST 表單、PATCH JSON 修改 description；有 CSRF。
- 一般帳號同時需要明確手動 `(user PK, product PK)` 角色和原版產品範圍；未指派拒絕。
- 範圍沿用 `authorized_product_id_set`（含 Product Type 名單繼承）；角色本身不自動繼承。
- 既有本機 staff/superuser 保留此操作面的管理能力，從不由 IdP claims 授予。
- 角色移除在 workers 重載後下一請求生效；不刪除任何手動 authorized_users。

**其他既有頁面、API v2/v3、匯入匯出、Findings 等尚未套用 Viewer/Editor。**
本 PoC 的 Viewer 若同時在原版 authorized_users，仍可能經原版入口修改資料；因此不能用來提供全站唯讀帳號。
這是隔離的操作面驗證，不是完整舊 RBAC 移植，也未恢復 Reader/Writer/Owner 全部能力。

群組→角色同步未實作且不可啟用：現有名單沒有 SSO/手動來源可安全區分。
後續需要獨立 grant model（issuer、subject、group、resource、role、source、effective timestamps）、唯一約束、migration、同步交易與撤銷策略，再覆蓋所有授權入口。
登入、grant 同步、全站授權必須分開驗收；不可把 group 直接寫成 staff/admin。

## 設定範例：僅合成值

以下不是公司設定，也不會連到實際 IdP：

```bash
DD_TSSO_ENABLED=true
DD_TSSO_ISSUER=https://idp.example.invalid/realms/synthetic
DD_TSSO_CLIENT_ID=synthetic-client
# 真實 client secret 只放在使用者授權的本機/部署秘密儲存，不提交。
DD_TSSO_CLIENT_SECRET=synthetic-only
```

在本機 `dojo/settings/local_settings.py`（不得帶入真實資料到雲端）設定：

```python
TSSO_SUBJECT_USERS = {"synthetic-subject": 123}  # existing non-admin user PK, integer
TSSO_RBAC_POC_ENABLED = False  # 原則上保持關閉；隔離操作面測試才打開
TSSO_PRODUCT_ROLES = {(123, 456): "Viewer"}  # 或 Editor，僅該產品描述操作面
```

Keycloak client 必須是 confidential client，僅 authorization code flow，啟用 S256，精確 callback URI（含 URL_PREFIX），禁用 wildcard redirect。
未確認 issuer/realm/protocol 前不要連公司 IdP。除本機合成測試外維持關閉。

## 驗證與限制

`lint-results.txt` 記錄 Ruff 0.17.6 全部變更 Python 檔案檢查通過；`git diff --check` 通過。
`test-results.txt` 記錄 18 個獨立 harness 測試通過（含多組負面 subtests）：
真 RS256 合成簽章，mock token/JWKS transport，真 Django HTTP client/session/auth/CSRF。
涵蓋登入、錯誤拒絕、重放、到期 state、PKCE、禁止提權、保留手動 Django 群組/權限、既有本機帳號/管理員 POST 登入、綁定撤銷、停用帳號。
RBAC 走真 HTML/JSON handler，但 Product/queryset 是本地 mock，測試讀寫/跨 ID/缺角色/範圍失敗/CSRF/預設關閉。
**這不是實際 Keycloak interoperability、瀏覽器 E2E，也不是 Dojo 全 ORM/API 整合測試。**

另有 `unittests/test_tsso_surface.py` 使用真 Dojo Product/Type/authorized_users，已新增但**未執行**。
嘗試官方 skill runner：`bash .claude/skills/defectdojo-dev/run-tests.sh unittests.test_tsso_surface`。
阻擋原因：環境沒有 Docker，證據見 `full-app-test-attempt.txt`。
完整 app `/login` template、路由/middleware/URL_PREFIX、PostgreSQL、既有 API v2/v3、OpenAPI/migration gates、完整依賴版本共存尚未驗證。

後續在可執行 Docker 的隔離環境，依 repo defectdojo-dev skill 起 stack，執行上述整合測試及既有 `unittests.test_authorized_users_ui`、`unittests.test_product_authorized_users_api_authz`，再用瀏覽器驗證原 `/login` 與本 PoC 操作面。

## 真正仍缺的決策／輸入

1. 公司是否確為 OIDC；Keycloak 只是可能的 IdP，app 也可能接 SAML/閘道。
2. 舊版 tag，以及經授權的**去敏感設定**或在公司本機可讀的路徑；不要把私有程式／秘密傳到這個雲端工作區。
3. issuer/realm、公用 client 設定與 callback 規則；秘密另行在授權環境配置。
4. 綁定既有帳號方式、外部穩定 subject；是否允許未來自動建帳。
5. 真實產品範圍、角色政策、群組 allowlist、手動/SSO grant 共存與撤銷時點。
6. 若需要全站 RBAC，確認涵蓋 UI/API/import/export/background jobs 的範圍並完成來源模型與遷移，而不是只啟用本 PoC。
7. 只有將來要 remote 時才需要 GitHub/GitLab namespace 與可見性；目前不需要。

## Windows 產品寫入護欄

正式產品 UI/API 的可選 Viewer/Editor 寫入限制與整合驗收，見 [PRODUCT-WRITE-GUARD.zh-TW.md](PRODUCT-WRITE-GUARD.zh-TW.md)。此限制預設關閉，未涵蓋全站批次與背景寫入。

## 寫入入口查核

本機後續批次、審查與匯入驗收及未覆蓋清單見 [WRITE-ENTRYPOINT-AUDIT.zh-TW.md](WRITE-ENTRYPOINT-AUDIT.zh-TW.md)。

OIDC 啟用時，主要 Login 按鈕直接開始 SSO；帳號密碼登入保留在 Use a local account 區塊。未啟用時維持原登入。
