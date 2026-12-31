# 3.6.300 follow-up: architecture, database and Celery

This supplements UPGRADE-3.6.300.md. The application candidate remains
`40dae6f4855fc07cbbba88a669cd349756ecfbda` on `upgrade/tsso-3.6.300`.
This follow-up changes documentation only. No public branch, image or deployment
was updated; the first round's 102 + 30 passing tests were not unnecessarily rerun.

## AMD64: attempted, blocked by the current builder

The Mac's existing `lima-docker` builder reports only `linux/arm64`.
Both the actual AMD64 execution probe and candidate build failed with
`exec format error` (Python and /bin/sh respectively). No AMD64 candidate artifact
was produced, and no AMD64 runtime success is claimed. No global binfmt/QEMU
registration, privileged installer, Docker context replacement or other session's
service was changed.

```sh
docker run --rm --platform linux/amd64 --entrypoint python \
  defectdojo/defectdojo-django@sha256:48a156816aa71c331e1c3f0284f307606cb585a9b04309e4df10cc0ef07ddc31 \
  -c 'import platform; print(platform.machine())'
docker buildx build --platform linux/amd64 --load --progress plain \
  --build-arg REVISION=40dae6f4855fc07cbbba88a669cd349756ecfbda \
  -f Dockerfile.tsso-3.6.300 -t defectdojo-tsso:3.6.300-candidate-amd64 \
  /Users/stanley/defectdojo-upgrade-evidence/build
```

An AMD64-capable builder/runtime is still required before using this candidate in
an AMD64 cluster. The available ARM64 artifact was not relabelled as AMD64.

## Original-version database upgrade rehearsal: passed

An independent Compose project `dojo-rehearsal36300`, fresh PostgreSQL 18.6 volume
and isolated Valkey were used. No previous test DB or company data was reused.

The baseline was rebuilt for ARM64 from the **exact old fork master source**
`578ef1517b6e26c6c4ca443bfde8e31f8d3ce4e8`, over the pinned official 3.6.0 image
`sha256:58dffbbc1bd9985b090a2366dfedd331fddf0128f7730fb4190ceaff2cd3b71d`,
with its OIDC dependency and Django 5.2.20. This is a migration-rehearsal image,
not the exact previously published AMD64 NT image and not a new secure release.
It contains the real original migration files and complete original application.

1. Ran original 3.6.0 `manage.py migrate --noinput` against the empty database.
2. Created 3 ordinary users, a local admin, 3 issuer/subject bindings, 2 products
   with separate Authorized Users memberships and 2 findings. Credentials were
   random, synthetic, kept locally and never printed or committed.
3. Passed original nginx HTTP login plus UI/API product/finding isolation.
4. Stopped the old app, took a PostgreSQL custom-format backup, and recorded a
   deterministic snapshot including password hashes, flags, identity bindings,
   membership IDs, finding fields and applied migration names.
5. Ran candidate 3.6.300 `manage.py migrate --noinput` on that same database:
   **No migrations to apply**. This is expected: both versions have identical
   migration trees, rather than an unexecuted or simulated upgrade.
6. Started the candidate with official 3.6.300 nginx. Original passwords, API tokens,
   UI lists and v2 products/assets/findings lists/details all worked with the same
   product isolation. The unassigned account still had no product/finding access;
   the local admin retained access.
7. Restored the pre-upgrade backup into a separate `dojo_rollback` database and
   loaded it with the original 3.6.0 app. Its snapshot matched; `migrate --check`
   passed. This verifies backup restoration, not a production-volume performance
   claim or a browser-driven rollback rehearsal.

| Snapshot | Users | OIDC bindings | Products | Findings | Applied migration rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original 3.6.0 | 4 | 3 | 2 | 2 | 385 |
| Upgraded 3.6.300 | 4 | 3 | 2 | 2 | 385 |
| Backup restored, original app | 4 | 3 | 2 | 2 | 385 |

All three business/migration snapshot SHA256 values:
`751d77ed3a1d877483b87e8aaf3935b5a147edcc39cbc51b0c9537e1a7245847`.
This is a digest of the selected recorded fields, not a byte-for-byte full database
comparison; transient sessions, last-login times and background result rows differ.
The original app normalizes finding titles to `Live-Finding-*`; snapshots and the
post-upgrade check use a case-insensitive prefix and explicitly count both findings.

Identical old/new migration tree objects:
- `dojo/db_migrations`: `279f0df3a76c1bb18bbeedc30c7b2772e2778d20`
- `dojo/tsso/migrations`: `2577952a2260e7d0c540ef70a44c558592dcfdca`

## Real Celery worker: passed

Started a worker on the isolated project's Valkey, listening only to
`upgrade-rehearsal`, with `--pool=solo --concurrency=1`. Submitted the existing
`dojo.tasks.celery_status` via `apply_async(queue="upgrade-rehearsal")`.
Eager mode was asserted false. The result returned `True`; the worker logged
received/succeeded, and django_celery_results stored `SUCCESS` and `true`.
The task does not modify business data. This verifies transport, worker import,
execution and result storage; it does not validate every scheduled/import task.

## Actual artifacts

These are **local OCI digests**, not published Docker Hub manifests.

| Artifact | Digest |
| --- | --- |
| Candidate ARM64 image index, code 40dae6f | `sha256:c233feca5a778f53403de54c6d3b6858bbf6aae803fe846dd612d7b3b715d812` |
| Candidate ARM64 platform manifest | `sha256:4eeb580b17e5ac077dfe717c87f09615829198ebc16b206992fdff555f580f36` |
| Candidate config | `sha256:7cf690b5208d634eaf1ee950838734226abba16cdf968d60bcaf407cd866b75e` |
| Original-source ARM64 rehearsal image index | `sha256:dc64699079d0e8ba55f604dc198f92fe05513129f14b4e2d438a6991fb1e1bde` |

## Security: distinguish evidence from conclusions

No extra vulnerability scan or unrelated security changes were needed. The previous
Trivy 0.77.0 result remains 1 Critical / 80 High, and zero image-secret findings.

- **Confirmed build action:** the pinned Canonical archive checksum was verified,
  the libxml2 CVE-2026-6653 patch applied with zero fuzz, and the rebuilt `+dojo1`
  package and xmlsec loader were present. The patch's runtime security effectiveness
  was **not independently verified** by a dedicated security regression in this run.
- **Scanner not recognizing downstream provenance:** the sole Critical still names
  CVE-2026-6653 on `libxml2 ...+dojo1`, with no Debian fixed version. It was not
  suppressed. Do not equate successful patch application with scanner clearance.
- **High findings still pending:** 80 package/advisory rows (31 distinct IDs); 5 rows
  have scanner-listed fixes and 75 do not. The 5 fixable rows are pip-vendored
  msgpack 1.1.2 (2 advisories), urllib3 2.7.0 (2) and setuptools 70.3.0 metadata (1).
  Actual imports/vendor.txt confirmed these vendored versions. Top-level urllib3
  is already 2.8.0 and setuptools 84.2.1; updating those alone will not address the
  vendored copies. Review updating/removing runtime pip separately and rescan then.
  Exploitability/reachability of every advisory was not established. No exploit was
  attempted; this candidate is not a zero-CVE or production security approval.

## Reproduction and retained evidence

All local lab files are under
`/Users/stanley/defectdojo-upgrade-evidence/upgrade-rehearsal/`:
`Dockerfile.old`, `compose.yaml`, `upgrade.yaml`, `celery.yaml`, `seed.py`,
`snapshot.py`, `verify.py`, `celery_check.py`, `before.dump`, `data-preservation.json`,
`old-migrate.log`, `old-http.log`, `upgrade-migrate.log`, `new-http.log`,
`before.log`, `after.log`, `rollback.log`, `celery.log`, `worker.log`, `images.txt`.
The synthetic account file and lab environment are deliberately excluded from Git.
Do not run seed.py again against the populated database; create a new project/DB
for another full rehearsal. Test services were stopped; volumes and images remain.

Key commands used (run from the local lab directory):

```sh
# Old schema initialization, then seed.py through manage.py shell in the old app.
docker compose -p dojo-rehearsal36300 -f compose.yaml run --rm \
  --entrypoint python uwsgi manage.py migrate --noinput
# After stopping the old app and taking before.dump:
docker compose -p dojo-rehearsal36300 -f compose.yaml -f upgrade.yaml run --rm \
  --entrypoint python uwsgi manage.py migrate --noinput
docker compose -p dojo-rehearsal36300 -f compose.yaml -f upgrade.yaml up -d uwsgi nginx
# snapshot.py and verify.py execute via manage.py shell in the upgraded container.
docker compose -p dojo-rehearsal36300 -f compose.yaml -f upgrade.yaml -f celery.yaml up -d worker
# celery_check.py executes via manage.py shell; it waits for the real queued result.
```

Remaining gaps: AMD64 build/runtime, exact historical published-image replay,
production-sized/restored company DB, company IdP and real Keycloak browser login
on this candidate, and business-specific background jobs. No Kubernetes operation,
company credential access or public publication occurred.
