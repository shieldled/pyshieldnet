#!/bin/sh
# Copyright (c) 2025-2026 BlackShield LDA
# SPDX-License-Identifier: Apache-2.0
# Builds libsodium into $HOME/.local, where build_ffi.py looks for it: the CI jobs and,
# through cibuildwheel, each manylinux container of the release wheels. The static
# archive is built position-independent (--with-pic), as the extension links it into a
# shared object and manylinux's compiler does not default to PIE. The tarball's SHA256
# was checked against the release's minisign signature (libsodium's key
# RWQf6LRCGA9i53mlYecO4IzT51TGPpvWucNSCh1CBM0QTaLn73Y7GFO3) and the GitHub release asset.
set -eu

SODIUM_VERSION=1.0.22
SODIUM_SHA256=adbdd8f16149e81ac6078a03aca6fc03b592b89ef7b5ed83841c086191be3349
PREFIX="${HOME}/.local"

if PKG_CONFIG_PATH="${PREFIX}/lib/pkgconfig" \
        pkg-config --exact-version="${SODIUM_VERSION}" libsodium 2>/dev/null; then
    echo "libsodium ${SODIUM_VERSION} already in ${PREFIX} (cache hit)"
    exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
tarball="libsodium-${SODIUM_VERSION}.tar.gz"
curl -sSLf --retry 3 -o "${work}/${tarball}" \
    "https://download.libsodium.org/libsodium/releases/${tarball}"
echo "${SODIUM_SHA256}  ${work}/${tarball}" | sha256sum -c -
tar -xzf "${work}/${tarball}" -C "${work}"
cd "${work}/libsodium-${SODIUM_VERSION}"
./configure --prefix="${PREFIX}" --with-pic --disable-dependency-tracking >/dev/null
make -j"$(nproc)" >/dev/null
make install >/dev/null
echo "libsodium ${SODIUM_VERSION} installed in ${PREFIX}"
