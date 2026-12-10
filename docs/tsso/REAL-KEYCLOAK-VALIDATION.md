# Real Keycloak and product-isolation acceptance (2026-12-10)

This record supersedes earlier mock-only OIDC limitations for the local lab. It does not establish compatibility with a company IdP or certify whole-site RBAC.

## Environment

- Upstream 3.6.0: `8b772b7e26b58e00b81bcdde641138492dc2e885`.
- Windows Docker Desktop; full nginx, uWSGI, PostgreSQL, Valkey and Celery stack.
- Official `quay.io/keycloak/keycloak:26.4.7`, digest `sha256:9409c59bdfb65dbffa20b11e6f18b8abb9281d480c7ca402f51ed3d5977e6007`.
- Application: `http://127.0.0.1:8080`; Keycloak: `https://localhost:9443`, realm `dojo-lab`.
- Published ports bind loopback only. This is a local development setup, not a deployment.
- Authorization Code + PKCE S256, confidential client, exact callback `http://127.0.0.1:8080/tsso/callback/`.
- Backchannel TLS verifies a local CA; issuer remains the browser-facing HTTPS issuer. No TLS verification bypass.
- The seven-day lab certificate, random client secret, realm data, local settings and logs are ignored local files, not repository deliverables. Certificate renewal is required after expiration. The test CA is trusted in the Windows current-user store; remove that lab trust when retiring the environment.

## Actual browser OIDC acceptance

The primary Login button redirects to the real Keycloak login form. These were real browser interactions with the running application and Keycloak, not mocked callback results.

| Case | Observed result |
|---|---|
| Wrong Keycloak password | Invalid username or password; no application login |
| Bound Viewer | Dashboard login succeeded; session backend `dojo.tsso.backend.TSSOBackend`; staff/superuser remained false |
| Bound Editor | Dashboard login succeeded; same OIDC backend; staff/superuser remained false |
| Bound user without product membership | Login succeeded; Asset List empty; direct product access displayed 403 Forbidden |
| Valid Keycloak identity without subject binding | Returned to application login; subsequent dashboard request still required login |
| Local admin fallback | Use a local account logged in successfully; other-product edit form remained available |

Before the final scope refinement, browser acceptance also confirmed Viewer product edit denial, Editor product A form submission with an Asset updated successfully message, and Editor product B edit denial. That fixture intentionally gave Editor membership in both products to distinguish read membership from write roles.

## Final requested scope: each user sees only assigned products

The user narrowed the goal to product visibility. No additional Viewer/Editor, group synchronization or whole-site RBAC was implemented. Previously tested code remains opt-in and has not been reverted.

The final local fixture uses built-in Product Authorized Users only: synthetic-viewer belongs to product A; synthetic-editor belongs to product B; synthetic-oidc-unassigned has no product or organization membership. All three are ordinary, non-staff, non-superuser accounts. Their historical usernames do not imply additional authorization.

Live nginx HTTP acceptance checks:

| Surface | Expected result |
|---|---|
| `/api/v2/products/`, `/api/v2/assets/`, `/api/v3/assets` lists | A account gets only A; B account gets only B; unassigned gets an empty list |
| Corresponding product detail routes | Own product 200; other/unassigned product 404 |
| `/api/v2/findings/` list and detail | Only findings belonging to the assigned product; other details 404 |
| `/asset`, `/finding/open` UI lists | Only the assigned product and its findings; unassigned lists contain neither fixture |
| `/asset/{id}`, `/finding/{id}` UI detail | Own object 200; other/unassigned object denied |

The upstream UI denial template displays 403 Forbidden while returning HTTP 400; assertions check both the denial status and content. This pre-existing status inconsistency was not changed.

These API checks use application Token authentication for the same bound accounts, not Keycloak bearer tokens. The final HTTP UI checks use the preserved local login path for those accounts. Real OIDC browser authentication was verified separately above. A Chrome extension UI prevented an additional browser rerun after fixture refinement; no browser-security or extension restriction was bypassed.

## Regression and evidence

The existing full Docker regression passed: **57 tests, 17.009 seconds, OK**. This includes real HTTPS mock-IdP callback failure cases (audience, nonce and unknown subject), preserved local login, existing membership authorization, bulk findings, review requests and import/reimport policy checks. Mock claim-failure cases are not represented as real Keycloak claim failures.

```powershell
$env:COMPOSE_PROJECT_NAME='defectdojo-tsso-lab'
& 'C:\Program Files\Git\bin\bash.exe' run-unittest.sh --test-case 'unittests.test_tsso_write_entrypoints unittests.test_tsso_product_write_guard unittests.test_tsso_surface unittests.test_tsso_https_callback unittests.test_product_authorized_users_api_authz unittests.test_bulk_finding_authorization unittests.test_finding_view_followups'
```

Local evidence files: `lab-keycloak-regression.log`, `lab-keycloak-api.log`, `lab-isolation.log`; local fixture/HTTP acceptance script: `.tsso-keycloak-local/isolation.py`. These files stay on the test computer and are not uploaded. The earlier live write smoke passed all three product API routes and original local UI/admin checks before the fixture was narrowed.

For manual acceptance, open the application and click Login. Use the locally supplied synthetic Keycloak credentials. If Keycloak remembers another user, choose Restart login. Use a local account expands the original login form. Application logout does not currently perform Keycloak single logout; the local acceptance configuration requests `prompt=login`.

## Limits

Company issuer, client registration, subject bindings and production TLS remain unconfigured. No company identity service was contacted. No automatic external-group role synchronization exists. Product visibility uses built-in Authorized Users; staff and superusers retain upstream cross-product access. Existing opt-in write controls remain bounded by the entrypoint matrix in `WRITE-ENTRYPOINT-AUDIT.zh-TW.md`, including unresolved custom query and background-task cases. Do not describe this as whole-site Viewer/Editor RBAC or production-ready SSO.
