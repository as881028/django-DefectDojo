# DefectDojo 3.6.0 TSSO JIT security rebuild
Base: as881028/defectdojo-django@sha256:b60cb8bed23396fde42a875115a6b8768e3a3f350424a836da48a04541b474cc.
CVE-2026-6653: rebuild the original Debian library with Canonical USN-8456-1's source patch. No Ubuntu binary packages or repository added to runtime.
Patch archive: https://launchpadlibrarian.net/865991247/libxml2_2.9.14+dfsg-1.3ubuntu3.8.debian.tar.xz
Archive SHA256: f0f8de7efd6370a8fe39a5c88e9a2ee9350ee2882ccc8aaf8ae8f30fbde34ff4
New system library SHA256: 2672651fa7b1ceb06d58df6cd6f39e091452a57984187909a8fb1f939e545e6b
CVE-2026-132092: upgrade to Django 5.2.20.
Run docker build --platform linux/amd64 -t as881028/defectdojo-django:3.6.0-tsso-jit-7c14fdfa-sec1 . from this folder after verifying the archive hash. Debian source version is intentionally pinned; if superseded in APT, recover the exact source using Debian Snapshot.
Validation: pip check, Django check (pre-existing dojo.W003 on default test configuration), TSSO migration drift check, 19 synthetic TSSO tests, xmlsec1 loader and transform smoke checks. This is not a company Keycloak or production deployment test.
Trivy 0.77.0 (DB refreshed 2026-12-14): Django critical cleared. The one remaining Critical row is CVE-2026-6653 for +dojo1: Debian trixie records no official fixed version, so the downstream backport is not recognized. No scanner suppressions applied. See critical-after.json.

This folder intentionally omits local scanner JSON and the vendor source archive.
Use the pinned archive URL and SHA256 above, save it as canonical.tar.xz in a
temporary build directory alongside this Dockerfile, and keep it out of Git.
The scanner output reported the one downstream libxml2 Critical without ignores;
the raw report is not required to build.
