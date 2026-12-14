# syntax=docker/dockerfile:1
ARG BASE=docker.io/as881028/defectdojo-django@sha256:b60cb8bed23396fde42a875115a6b8768e3a3f350424a836da48a04541b474cc
FROM ${BASE} AS libxml2-build
USER root
WORKDIR /build
ARG DEBIAN_FRONTEND=noninteractive
ARG DEB_XML_VERSION=2.12.7+dfsg+really2.9.14-2.1+deb13u3
RUN sed -i 's/^Types: deb$/Types: deb deb-src/; s|^URIs: http://|URIs: https://|' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y --no-install-recommends build-essential dpkg-dev fakeroot patch && \
    apt-get build-dep -y --no-install-recommends "libxml2=${DEB_XML_VERSION}" && \
    apt-get source "libxml2=${DEB_XML_VERSION}"
COPY canonical.tar.xz /build/canonical.tar.xz
RUN set -eux; tar -xOf canonical.tar.xz debian/patches/CVE-2026-6653.patch > /build/CVE-2026-6653.patch; \
    cd /build/libxml2-*/; \
    patch --batch --forward --fuzz=0 -p1 < /build/CVE-2026-6653.patch; \
    { printf '%s\n\n  * Backport Canonical USN-8456-1 (CVE-2026-6653).\n\n -- DefectDojo downstream build <build@localhost>  Mon, 14 Dec 2026 02:00:00 +0000\n\n' "libxml2 (${DEB_XML_VERSION}+dojo1) trixie; urgency=high"; cat debian/changelog; } > /build/changelog; \
    cp /build/changelog debian/changelog; \
    DEB_BUILD_OPTIONS="parallel=4 nocheck" dpkg-buildpackage -b -us -uc; \
    mkdir /out; cp /build/libxml2_*+dojo1_amd64.deb /out/libxml2.deb
FROM ${BASE}
USER root
RUN --mount=from=libxml2-build,source=/out,target=/tmp/debs \
    dpkg -i /tmp/debs/libxml2.deb && dpkg --verify libxml2 && \
    python -m pip install --no-cache-dir 'Django==5.2.20' && python -m pip check
LABEL org.opencontainers.image.version="3.6.0-tsso-jit-7c14fdfa-sec1"
USER 1001
