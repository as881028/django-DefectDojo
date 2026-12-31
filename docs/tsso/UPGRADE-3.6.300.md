# 3.6.300 TSSO upgrade candidate

Follow-up validation: [database upgrade/rollback, Celery and AMD64 attempt](UPGRADE-3.6.300-REHEARSAL.md). That report supersedes this first-round migration/Celery limitations.

This is a **local candidate, not a published release or production approval**.
The existing public image and master are unchanged.

## Provenance and preservation

- Fork starting point: `578ef1517b6e26c6c4ca443bfde8e31f8d3ce4e8` (latest remote master observed).
- Official release: https://github.com/DefectDojo/django-DefectDojo/releases/tag/3.6.300
- Official annotated tag object: `2770234eca689b5f1755263835d84b0f29b5c3d8`.
- Official peeled commit: `49676ee666f1a0053df6ef4d72f0f90dad8bf50a`.
- Candidate branch: `upgrade/tsso-3.6.300`; merge the official release into the fork master, without rebasing away fork history.
- The fork advertised no Git tags through `git ls-remote --tags` at preflight. Historical Docker release tags are listed in RELEASES.md.

The merge required no textual conflict resolutions. All `dojo/tsso/` modules are
unchanged from the fork starting point. Explicit subject bindings, first-login
provisioning, mutually exclusive group/exact-email/exact-domain policies,
email_verified enforcement/configuration, redacted diagnostics, signed
preferred_username/NT normalization and optional profile scope are retained.
Existing identities keep their usernames and permissions. OIDC never grants staff,
superuser or product membership. Local login remains available. Product visibility
continues to use the built-in Authorized Users model; existing optional write guards
remain default-off and are not advertised as full-site Viewer/Editor enforcement.

## Build

`Dockerfile.tsso-3.6.300` replaces the historical chain of 3.6.0 overlay images for
this candidate. Its official Django base index is pinned to
`sha256:48a156816aa71c331e1c3f0284f307606cb585a9b04309e4df10cc0ef07ddc31`.
It packages the merged tracked application, installs mozilla-django-oidc 5.0.2,
and preserves the existing libxml2 CVE-2026-6653 source backport. The vendor source
archive checksum is checked by BuildKit. The library package is built for the
selected platform, not hard-coded to amd64. Django 5.2.20 is supplied by upstream.
The standalone test lock is also updated from Django 5.2.17 to 5.2.20.

```sh
build_dir=$(mktemp -d)
git archive HEAD dojo manage.py requirements-tsso.txt > "$build_dir/source.tar"
docker build --platform linux/arm64 -f Dockerfile.tsso-3.6.300 \
  --build-arg REVISION="$(git rev-parse HEAD)" \
  -t defectdojo-tsso:3.6.300-candidate "$build_dir"
```

Use the official **3.6.300** nginx image for matching static assets. Tested index:
`sha256:8166790018b9096b643ae882b53a1fafafe22718d56160a0d1ad04a49a39f1bf`.
The release image contains no test harness, test account database, company settings,
local_settings.py, or .env from the local lab. Tests use a separate derivative image.
No Docker commit or host source bind mount was used to create the release image.

## Actual validation

Performed in an isolated Docker Compose project `dojo-upgrade36300` on the Mac's
existing Lima Docker VM. Only synthetic accounts and databases were used.

| Check | Actual result |
| --- | --- |
| Clean Linux ARM64 release image build | Passed; source patch applied with zero fuzz, package rebuilt |
| pip check / xmlsec1 loader | Passed; xmlsec1 1.2.41; libxml2 package `2.12.7+dfsg+really2.9.14-2.1+deb13u3+dojo1` |
| Existing standalone OIDC policy harness | 30 tests passed; mock token transport, not company SSO |
| Full Dojo/PostgreSQL regression | 102 tests passed in 11.623 seconds |
| New visibility test after import-alias lint correction | 1 test passed in 0.537 seconds |
| HTTPS test IdP callback | Passed in full suite: signed exchange/PKCE, audience and nonce rejection, unknown subject rejection, first-login creation, NT username, no product/admin grant |
| Full-suite UI/API authorization | Existing guards, bulk/import authorization, product membership API and v3 expansion isolation passed |
| Actual nginx HTTP requests | Three bound synthetic accounts: two see only their own product/findings, unassigned account sees none; v2 products/assets/findings list/detail tested; local user and admin login passed |
| Clean release entrypoint behind nginx | HTTP 200 login, password input present, SSO default off; synthetic identity bindings/memberships retained after replacing test image |
| Migration | Fresh PostgreSQL schema initialized; makemigrations --check --dry-run: No changes detected; release migrate --check passed |
| OpenAPI | spectacular --fail-on-warn passed |
| Helm 3.17.3 | Locked dependencies downloaded; chart 1.9.80 lint passed, default template rendered |
| Ruff 0.17.6 | Added test passed project rules |
| Diff whitespace | Candidate-vs-upstream clean; full upstream merge contains 3 existing Markdown trailing-space lines, left unchanged |

Full suite entry point (with the isolated lab Compose file selected):

```sh
COMPOSE_PROJECT_NAME=dojo-upgrade36300 COMPOSE_FILE=/path/to/lab/compose.yaml \
  bash run-unittest.sh --test-case 'unittests.test_tsso_write_entrypoints unittests.test_tsso_product_write_guard unittests.test_tsso_surface unittests.test_tsso_https_callback unittests.test_tsso_upgrade_visibility unittests.test_product_authorized_users_api_authz unittests.test_bulk_finding_authorization unittests.test_finding_view_followups unittests.test_apiv2_import_options unittests.test_apiv2_import_target_authorization unittests.api_v3.test_apiv3_expand_rbac'
```

The test-only local_settings enables OIDC before URL/middleware import, following
WINDOWS-DOCKER-VALIDATION.zh-TW.md. The test image includes requirements-dev.txt,
unittests, tests and tests_tsso. Run `python /app/tests_tsso/run.py` in that image for
the separate 30-test harness. This is not the complete upstream test suite.

Local evidence and reproducible lab files are outside Git at
`/Users/stanley/defectdojo-upgrade-evidence/`: build.log, full-tests.log,
standalone-tests.log, http-smoke.log, release-smoke.log, migration-check.log,
release-migrate-check.log, schema.log, helm.log and lab/compose.yaml. The local lab
configuration contains only synthetic credentials and is deliberately not published.

## Security validation and limitations

Trivy 0.77.0 database schema 2, updated **2026-12-31 01:11:15 UTC**, scanned the actual
local release image tar (OS and language packages plus secrets). Result: 1 Critical,
80 High, 178 Medium, 103 Low, 30 Unknown package/advisory rows; **0 secret findings**.
The sole Critical is CVE-2026-6653 against the downstream `+dojo1` libxml2 package,
with no Debian fixed version listed. Its existing backport was retained and rebuilt;
the scanner does not recognize that downstream fix. No suppression was applied.
No Critical with an available scanner-listed fix was present. High findings remain:
this candidate has not passed a zero-CVE or production security gate.

Gitleaks 8.30.1 with full redaction scanned the candidate's custom diff relative to
official 3.6.300, with zero findings. This does not re-audit every historical upstream
fixture or every deleted image-layer file. Reports with potential values remain local.

## Upgrade and rollback constraints

- Official `dojo/db_migrations` and the custom TSSO migration are unchanged between
  the old fork and this candidate. Fresh migration and drift checks passed. A restored
  old deployment database, production-sized data, and an actual old-image-to-new-image
  migration rehearsal **were not tested**. Back up and validate a synthetic/restored
  staging copy before deployment. The 3.6.0 removals described upstream already applied
  to the old fork; do not confuse them with new migrations in this update.
- Upstream 3.6.100 makes a Test's scan_type immutable on update; 3.6.200 deprecates
  GitHub issue integration; 3.6.300 stops importing passed/skipped Chef Inspect controls.
  Read the official 3.6 upgrade notes for integration impact.
- Helm appVersion is 3.6.300. For custom TSSO, override
  `images.django.image.registry/repository/tag` (or digest) to the eventual custom image;
  default chart values select the stock image without TSSO. Keep nginx at 3.6.300.
  Existing environment settings can continue through extraConfigs/secret injection.
  No chart install, Kubernetes connection, external IdP or real secret was used.
- Linux amd64 build/runtime, real Keycloak browser login on this release, company
  issuer/certificates, Celery worker execution and production backup/restore were not
  validated in this run. Full callback tests used a loopback HTTPS synthetic IdP.
- Retain the old master SHA and immutable image digest in RELEASES.md. Do not overwrite
  historical image tags. No remote branch, master, Docker Hub tag or deployment changed.
