# 2026-12-10 交接：DefectDojo 3.6.0、OIDC 與產品可見範圍

> Historical local-lab handoff. For the consolidated fork and current image, use [docs/tsso/RELEASES.md](docs/tsso/RELEASES.md).

## 先讀這段

使用者最新目標是「不同人只能看到各自被授權的產品及旗下弱點」。沿用內建 Authorized Users 即可；不要再擴充 Viewer/Editor、群組同步或全站 RBAC，也不要自行回退已驗證的選用寫入護欄。

這是使用者明確指定的 3.6.0 衍生分支，不是 upstream 的 dev 重構專案。只操作 `as881028/django-DefectDojo` 的 `feature/tsso-3.6.0`。不要依 AGENTS.md 中歷史 upstream PR stack 指示去推 upstream、force push、建立 PR 或部署。

## 已交付版本

- 公開 fork：https://github.com/as881028/django-DefectDojo
- 分支：`feature/tsso-3.6.0`
- 已核實的程式發布提交：`4dec4ac696f4d4ee81b71c49479c447ea18a93f0`
- 程式 tree：`27d79337bb253b38acd246f6a030d9e0e6c8597d`
- 官方 tag 3.6.0：`8b772b7e26b58e00b81bcdde641138492dc2e885`
- Windows 本機程式提交：`a42893801d7cb37f57c64507aaa3ad03b6af9f68`，與上述遠端 tree 完全一致。
- 本機 Git push 認證失敗，改用已授權 GitHub connector 建立整合提交並以 expected SHA、非強推更新分支；已回讀確認遠端 HEAD。後續交接文件是額外文件提交，不應把它誤認為 Docker image 的程式 revision。
- 原本 Windows 本機歷史與遠端整合提交不同，不要盲目 reset 或 force push。公司電腦直接 clone 遠端分支最簡單。

```bash
git clone --branch feature/tsso-3.6.0 https://github.com/as881028/django-DefectDojo.git
cd django-DefectDojo
git log -3 --oneline
```

## 今天完成的程式

1. `dojo/tsso/`：選用的 mozilla-django-oidc 5.0.2 OIDC 接法、issuer/subject 明確綁定既有帳號。未知 subject 拒絕，不依 email 自動合併帳號，不從外部 groups 授予 staff/superuser。
2. `requirements-tsso.txt`：OIDC 額外依賴。原官方 image 不含此依賴，交付 image 已內建。
3. `dojo/templates/dojo/login.html`：OIDC 啟用時主 Login 按鈕直接走 SSO；Use a local account 保留原本帳號密碼入口；未啟用維持原登入。
4. 共用產品寫入檢查：`dojo/tsso/write_policy.py`、authorization/query registrations、產品表單與 Finding review。只對明確納管帳號啟用，預設關閉。這是先前已驗證的有限範圍功能，不代表全站 Viewer/Editor。
5. 讀取仍由內建 Product / Product Type Authorized Users 決定。組織層授權可能擴大產品範圍；要做各人各產品，別同時給普通帳號廣泛的組織 membership。staff/superuser 保留原版跨產品權限。

## 真正測了什麼

本機已啟動完整 nginx/uWSGI/PostgreSQL/Valkey/Celery，以及真正的 Keycloak 26.4.7。全程只用合成資料，沒有公司 IdP、公司密鑰或真實身分。

- 瀏覽器從 Dojo Login 跳到 HTTPS Keycloak，兩個已綁定普通帳號實際登入成功；Django session backend 是 `dojo.tsso.backend.TSSOBackend`，staff/superuser 仍 false。
- Keycloak 錯密碼拒絕；Keycloak 有效但 Dojo 未綁定 subject 的帳號被拒絕，無法開 Dashboard。
- 已綁定但未分配產品的帳號能登入，產品清單空白，直接開產品被拒絕。
- 本機 admin 備援登入正常。
- 先前 Viewer/Editor 寫入驗收：Viewer 正式產品表單拒絕；Editor 儲存 A 成功、B 拒絕；API 同樣驗證。這輪後來依最新需求改成 A/B 各自 membership，沒有繼續擴充角色。
- 最終正式 nginx HTTP UI/API 讀取驗收：兩普通帳號各自只得到 A/B 產品及該產品全部弱點；未分配帳號兩者都為空；跨產品直接 detail 被拒絕。
- API：v2 products、v2 assets、v3 assets 列表與 detail；v2 findings 列表與 detail。API 使用 Dojo Token authentication，不是 Keycloak bearer token。
- UI：`/asset`、`/finding/open`、產品與弱點 detail；最終三帳號以正常 HTTP 本機登入驗收。真正 OIDC 瀏覽器登入另已完成；最後 fixture 調整後的額外瀏覽器重跑被 Chrome 擴充視窗阻擋，未繞過。
- 舊 UI 權限拒絕畫面寫 403 Forbidden，但 HTTP 回 400；這個既有狀態碼差異未修改。API 越權讀取為 404。
- Docker 回歸 **57 tests / 17.009s / OK**；Ruff、git diff --check 通過。較早 migration check 無變更、OpenAPI fail-on-warn 通過。
- audience/nonce 等失敗條件由 HTTPS mock IdP 測試覆蓋；不要把這部分寫成真 Keycloak claim 故障測試。

詳細證據：`docs/tsso/REAL-KEYCLOAK-VALIDATION.md`。歷史紀錄見 `WINDOWS-DOCKER-VALIDATION.zh-TW.md`、`PRODUCT-WRITE-GUARD.zh-TW.md`、`WRITE-ENTRYPOINT-AUDIT.zh-TW.md`；其中「未發布／僅 mock」是當時狀態，以最新紀錄為準。

## 重跑回歸

先準備隔離 Docker 與合成 DB，讀 `.claude/skills/defectdojo-dev/SKILL.md`，不要連公司正式資料庫。Windows 原工作區是 `<checkout>\defectdojo-tsso-lab`。本機 override、local_settings、Keycloak realm/CA/secret、測試 log 都未上傳，新的電腦不會自動擁有它們。

```bash
COMPOSE_PROJECT_NAME=defectdojo-tsso-lab bash run-unittest.sh --test-case 'unittests.test_tsso_write_entrypoints unittests.test_tsso_product_write_guard unittests.test_tsso_surface unittests.test_tsso_https_callback unittests.test_product_authorized_users_api_authz unittests.test_bulk_finding_authorization unittests.test_finding_view_followups'
```

上述 HTTPS callback 測試需要在測試專用設定中啟用 OIDC，因 URL/middleware 清單在 import 時形成；參考 Windows 驗收文件。這不是隨便 clone 後無設定即可跑通的保證。

## Docker image 狀態與重建

已從 Git archive 加官方基底建置乾淨 Linux amd64 image，沒有 docker commit 測試容器，也沒有 bind mount 原始碼來冒充打包成功。

- 本機 tag：`defectdojo-tsso-release:3.6.0-tsso-4dec4ac6`
- 目標已由使用者確認：公開 `as881028/defectdojo-django:3.6.0-tsso-4dec4ac6`
- 本機 image ID：`sha256:f2c86f41cc51aad664e1a7fadcd306786ab0c1073f2c2be5e2daaa8daa8ccd6e`
- image revision label：`4dec4ac696f4d4ee81b71c49479c447ea18a93f0`
- 官方 Django 基底 digest：`sha256:58dffbbc1bd9985b090a2366dfedd331fddf0128f7730fb4190ceaff2cd3b71d`
- 正式 entrypoint 成功啟動；搭配官方 `defectdojo/defectdojo-nginx:3.6.0`，`/login` HTTP 200、原本密碼欄位存在、OIDC 預設關閉。`pip check` 通過。
- 官方 nginx digest：`sha256:26e6f63cdfcaa9602e0045cbb88cd101b8dcc56ce3d6a218910912d9d60527c0`。本版沒有新增靜態資產，因此不需要客製 nginx。
- image 內沒有 local_settings.py、Keycloak realm、測試帳號資料庫或本機密鑰；保留官方必要的內建 fixtures，不包含我們的合成帳號資料。
- **Docker Hub 已發布並核實公開可見**：使用者完成官方 Docker 登入後，push 成功；`docker buildx imagetools inspect` 回讀相同 manifest digest：`sha256:e34015c68401ab679d534690b07340b7f4ef058ca5c00975e9695cbc511c1555`。先前 access denied 已解除。

重建範例（Linux shell；只封裝已交付 revision 的程式）：

```bash
build_dir=$(mktemp -d)
git archive --format=tar --output="$build_dir/source.tar" 4dec4ac696f4d4ee81b71c49479c447ea18a93f0 dojo requirements-tsso.txt manage.py
docker build --platform linux/amd64 -f Dockerfile.tsso-release -t as881028/defectdojo-django:3.6.0-tsso-4dec4ac6 "$build_dir"
# 正常登入由使用者完成；不要把 token 貼到聊天或寫入 Git。
docker login --username as881028
docker push as881028/defectdojo-django:3.6.0-tsso-4dec4ac6
docker buildx imagetools inspect as881028/defectdojo-django:3.6.0-tsso-4dec4ac6
```

重建的 image ID 可能因套件層 metadata 改變；發布後必須另核實 registry manifest digest，不能拿本機 image ID 當作遠端 digest。不要使用 latest，也不要在登入仍失敗時反覆重試。

## 明天接手順序

1. 先確認遠端分支、程式 revision 與此文件，保留本機未提交工作；不強推、不部署 Kubernetes、不開 PR。
2. Docker Hub 已完成。可直接 pull 下列已核實版本；若要更新程式，另建新 tag，勿覆蓋這個交付 tag。
3. 公司 OIDC 尚未接通。向內部管理者取得 issuer、client ID、允許 callback URI、secret 的安全注入方式與穩定 subject 對應；不要假設公司一定直接使用 Keycloak OIDC。
4. OIDC 與寫入護欄均預設關閉；先在隔離測試開啟 OIDC，綁定普通帳號，以 Authorized Users 分派產品，再做雙向 UI/API 列表及 detail 隔離。保持本機備援登入。
5. 不把外部 groups/email 當管理員授權。公司程式、設定、secret、真實身分不得帶進公開 repo/image 或雲端。
6. 不宣稱全站 RBAC：自訂 query、背景任務、排隊後撤權仍有未覆蓋項；本次目標只是產品與旗下弱點的授權可見範圍。
7. 本機 Dojo logout 尚未實作 Keycloak single logout；測試用 prompt=login 強制顯示登入。正式需求需另確認，不能當已完成。

本機試用入口曾為 `http://127.0.0.1:8080`；按 Login 到 Keycloak。合成帳號密碼與 realm secret 刻意不寫入這份公開交接文件。新環境請建立自己的合成帳號及短效密鑰，不複用公司或私人憑證。

## Docker Hub 發布完成補記

公開映像：https://hub.docker.com/r/as881028/defectdojo-django

```bash
docker pull as881028/defectdojo-django:3.6.0-tsso-4dec4ac6
# 固定本次已驗證的 registry manifest：
docker pull as881028/defectdojo-django@sha256:e34015c68401ab679d534690b07340b7f4ef058ca5c00975e9695cbc511c1555
```

平台 linux/amd64；映像不包含本機 Keycloak realm 或合成帳號。下載映像不會自動取得 SSO 帳號，必須另外設定 IdP 與帳號綁定。此次只發布映像，沒有部署。
