# DefectDojo 3.6.0 TSSO release guide

The fork's master consolidates the custom TSSO 3.6.0 changes. It is not an
upstream DefectDojo release. Use the published Django image below; the stock
upstream Django image does not contain the fork's changes. The NGINX image was
not modified.

## Local upgrade candidate

See [3.6.300 candidate validation](UPGRADE-3.6.300.md). It is not published; the
current public image below remains unchanged.

## Current image

Repository: docker.io/as881028/defectdojo-django (Linux amd64).

| Tag | Change |
| --- | --- |
| 3.6.0-tsso-4dec4ac6 | Manual OIDC subject bindings; no first-login provisioning |
| 3.6.0-tsso-jit-7c14fdfa | Opt-in first-login provisioning using a group |
| 3.6.0-tsso-jit-7c14fdfa-sec1 | Django update and libxml2 security backport |
| 3.6.0-tsso-email-09f4ce3e | Exact email allowlist and fixed login failure codes |
| 3.6.0-tsso-debug-d971612d | Redacted token-claim diagnostics |
| 3.6.0-tsso-domain-9e0621c9 | Exact email-domain policy |
| 3.6.0-tsso-domain-e942504e | Optional email_verified flag for domain policy, on by default |
| 3.6.0-tsso-username-0a0358ce | Historical email-prefix usernames for new accounts |
| **3.6.0-tsso-nt-e371ed77** | Current: signed preferred_username (NT account), optional profile scope |

Current manifest: sha256:c4599daa3ed1890a462d7be3a11bf63efbfcbc03c5831ce6ba9ca141f630868b.
Historical tags remain unchanged. Do not use the old email-prefix image to
create accounts if you want NT usernames.

## Configure and validate

- See [SSO setup](README.zh-TW.md) and [first-login settings](AUTO-PROVISION.zh-TW.md).
- TSSO and automatic provisioning remain off until enabled. Once provisioning
  is enabled, configure exactly one of group, the exact email list, or the exact
  email domain. Keep issuer, client ID, and client secret out of public sources.
- Existing issuer/subject bindings retain their username and product access.
  New accounts do not inherit product or administrative permissions from OIDC.
  Grant product access in Dojo. Deployment-local identity mappings are not shipped.
- Apply the usual Django migrations if tsso.0001_initial was not already applied.
  The NT username change does not add a migration.
- Use DD_TSSO_REQUEST_PROFILE_SCOPE=true only when needed. Confirm the company IdP
  includes preferred_username in the signed ID token. Debug records only statuses.
- The 30-test synthetic suite passed for the published NT image. Company SSO and
  the production deployment were not tested. Older local Keycloak evidence is
  historical and does not certify the current image.

## Rebuild notes

Root Dockerfile.tsso-*-release recipes are historical overlays for the pinned
base images. The current NT overlay copies exactly dojo/tsso/backend.py,
dojo/tsso/config.py and dojo/tsso/provision.py from the chosen source revision.
Use git archive to put only those three files into source.tar and build with
Dockerfile.tsso-nt-release, specifying REVISION and VERSION. Never package
local_settings.py, .env, or deploy-time credentials.

The sec1 recipe and provenance are recorded under [sec1](sec1/README.md).
Later custom images inherit sec1. A downstream libxml2 patch is not the same as
a Debian package fix recognized by all scanners; the recorded scanner still
reported that finding. Do not treat these images as having passed a production
security gate.
