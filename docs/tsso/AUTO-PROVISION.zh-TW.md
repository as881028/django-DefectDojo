# TSSO 首次登入自動建帳

預設關閉。既有的 `TSSO_SUBJECT_USERS` 手動綁定不受影響，不會透過 email 自動連結既有帳號。

1. 換映像後先跑正常的 Django migrations。若先前已套用 `tsso.0001_initial`，本版沒有新增 migration。
2. 保留既有 TSSO issuer、client、secret 設定。預設要求公司 IdP 在簽章驗證的 ID token 提供 `email` 和布林值 `email_verified: true`。只請求 `email` scope 不保證 IdP 會把它們放進 ID token。不要記錄或貼出 token。
3. 啟用 email 白名單模式：

   ```env
   DD_TSSO_AUTO_PROVISION=true
   DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=alice@example.com,bob@example.com
   ```

   移除 `DD_TSSO_AUTO_PROVISION_GROUP`，或把它留空。白名單是不分大小寫的完整信箱，逗號分隔，不支援萬用字元或整個網域。若想維持舊群組模式，則只設 `DD_TSSO_AUTO_PROVISION_GROUP`，不要設白名單。自動建帳啟用但兩者皆未設、或兩者同時設定，服務會拒絕以該設定啟動，以免誤放行。
4. 用一個測試帳號核對：白名單且已驗證可首次登入；不在名單、未驗證或試圖以同 email 連結別人的帳號均不可登入。自動建立的帳號沒有可用本機密碼、管理權限或產品權限；分別用 Dojo 的產品授權設定。確認沒有額外組織級授權影響可見性。

身分仍由 issuer + subject 綁定。白名單模式下，登入時也會檢查已綁定帳號的 email 必須與驗證過的 ID token email 相符；email 變更請由管理員核對，不會自動改綁。既有手動綁定不受白名單限制。部署更新至所有副本後，移除白名單會拒絕該自動建帳帳號的後續請求；也可以在 Dojo 停用帳號。關掉自動建帳會停用自動登入綁定，但不刪帳號或資料。

本機驗證：`python -m tests_tsso.run`。完整測試：以隔離的 PostgreSQL 執行 `unittests.test_tsso_https_callback`，再用公司測試 IdP 驗證實際 claims。

## 登入失敗原因碼與 email 驗證開關

- `DD_TSSO_REQUIRE_EMAIL_VERIFIED=true` 為預設。若公司 IdP 不送 `email_verified`，且已由 SSO 管理員確認簽章 token 的 email 只能由受管目錄提供、使用者不能自行修改，才可設為 `false`。關閉只略過驗證旗標，仍要求 ID token 有合法 email、白名單完全符合，以及正常的 OIDC 驗證；不允許 email 綁定舊帳號。
- 從 Dojo Django/uwsgi 日誌找 `TSSO login denied:`。常見代碼：`TSSO_EMAIL_UNVERIFIED`、`TSSO_EMAIL_INVALID`、`TSSO_EMAIL_NOT_ALLOWED`、`TSSO_GROUPS_MISSING`、`TSSO_GROUP_NOT_ALLOWED`、`TSSO_ACCOUNT_CONFLICT`、`TSSO_EMAIL_CHANGED`、`TSSO_TOKEN_INVALID`、`TSSO_STATE_EXPIRED`。日誌中的原因碼不附帶帳號、email、token 或原始 claims；瀏覽器仍顯示一般登入失敗，避免揭露白名單與帳號資訊。

## TSSO 診斷模式

在處理登入請求的 Dojo Django/uwsgi 設定 `DD_TSSO_DEBUG=true` 並重啟該服務，用測試帳號登入一次，再查應用程式日誌裡的 `TSSO_DEBUG_CLAIMS`。例如 Docker Compose：

```sh
docker compose logs --since=10m uwsgi | grep -E 'TSSO_DEBUG_CLAIMS|TSSO login denied'
```

摘要只取簽章、issuer、audience 和 nonce 驗證通過的 ID token，不額外查詢 UserInfo，也不印 raw token、信箱、帳號、群組名稱或任意 claims。會顯示 `groups`、`email`、`email_verified` 是否缺漏、型別對不對，以及有無符合目前設定的群組或白名單。符合欄位為 null 表示沒設定該檢查。沒有診斷列時，先確認部署的日誌層級看得到 INFO，再看原本的登入失敗原因碼。排查完改回 `DD_TSSO_DEBUG=false`；不要開 Django 全站 DEBUG。


## Domain-only mode (3.6.0 TSSO domain image)

Set these on the Django/uWSGI workload, then restart it:

~~~env
DD_TSSO_AUTO_PROVISION=true
DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN=example.com
DD_TSSO_REQUIRE_EMAIL_VERIFIED=true
~~~

Remove both DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST and DD_TSSO_AUTO_PROVISION_GROUP.
Existing settings for the issuer, client ID, and client secret stay the same.
The signed and validated ID token must contain email. By default it must also carry
boolean email_verified=true. To accept a missing or false email_verified claim, set
DD_TSSO_REQUIRE_EMAIL_VERIFIED=false only if the trusted IdP's email claim comes exclusively
from the company-managed directory and users cannot edit it. The configured host
still requires an exact, case-insensitive match, without wildcards or implicit
subdomains. There is no automatic linking by email or granting of product permissions.
Previously mapped TSSO accounts must also match, and their local email must equal the
signed email. Local-password authentication is unchanged. If a previous deployment
allowed unverified email, revoke existing TSSO sessions during the switch so they
reauthenticate under the new policy.

The backend reports TSSO_EMAIL_DOMAIN_NOT_ALLOWED on a domain mismatch.
DD_TSSO_DEBUG=true can show the boolean email_domain_matches without logging the
address or domain. No new database migration is required.

New TSSO accounts use the signed ID token's preferred_username (NT account),
lowercased, with only a-z, 0-9, dot, underscore and hyphen, 1-64 characters.
Missing or malformed names are refused with TSSO_USERNAME_INVALID, with no email
fallback. Existing issuer/subject bindings are unchanged. A username or email
collision with another account returns TSSO_ACCOUNT_CONFLICT; neither claim links
accounts. Debug mode includes only preferred_username=present/missing/invalid.

If the IdP requires the OIDC profile scope, set DD_TSSO_REQUEST_PROFILE_SCOPE=true
and restart Django/uWSGI. Off by default. Requesting the scope does not guarantee
the claim: the company IdP must include preferred_username in the signed ID token.
