import shutil
import os
import subprocess
import sys

import pytest

import pyshieldnet._native as native
from pyshieldnet import client


def test_version():
    assert client.version() == "1.0.2"


@pytest.mark.skipif(shutil.which("nm") is None, reason="nm not available")
def test_no_internal_symbols_exported():
    out = subprocess.run(
        f"nm -D --defined-only '{native.__file__}' | awk '$2 ~ /^[TDBRVW]$/ {{print $3}}'",
        shell=True, check=True, capture_output=True, text=True,
    ).stdout.split()
    assert out == ["PyInit__native"]


STATIC = native.lib.PYSHIELDNET_SODIUM_STATIC == 1


@pytest.mark.skipif(shutil.which("readelf") is None, reason="readelf not available")
def test_libsodium_linkage_matches_mode():
    out = subprocess.run(
        ["readelf", "-d", native.__file__], check=True, capture_output=True, text=True
    ).stdout.splitlines()
    needed = [l for l in out if "(NEEDED)" in l]
    rpath = [l for l in out if "(RUNPATH)" in l or "(RPATH)" in l]
    if STATIC:
        assert not [l for l in needed if "libsodium" in l]
        assert not rpath
    else:
        assert [l for l in needed if "libsodium.so." in l]


@pytest.mark.skipif(not STATIC, reason="static mode only")
@pytest.mark.skipif(not os.path.exists("/proc/self/maps"), reason="no /proc/self/maps")
def test_no_libsodium_mapped_in_static_mode():
    out = subprocess.run(
        [sys.executable, "-I", "-c",
         "import re, pyshieldnet._native, pyshieldnet.kdf; "
         "print(any(re.search(r'/libsodium[^/]*\\.so', l.split(maxsplit=5)[-1]) "
         "for l in open('/proc/self/maps') if len(l.split()) >= 6))"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    assert out == "False"
