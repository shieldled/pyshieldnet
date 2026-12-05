import os
import signal
import threading
import time

import pytest

from pyshieldnet._native import ffi, lib
from pyshieldnet import client
from pyshieldnet.client import Context, device_id_from_instance
from pyshieldnet.errors import (
    EAdmission, EArg, EBusy, EDeadlk, EDesync, EDevice, EIO, ENoMem, ENotConnected, ENotImpl,
    ENotSup, EProto, ESessionDead, ETimeout, ETooLarge, SncError, check,
)

CODES = {
    -1: EArg, -2: ENoMem, -3: EIO, -4: ETimeout, -5: EAdmission, -6: ESessionDead,
    -7: ENotConnected, -8: EBusy, -9: ETooLarge, -10: EDesync, -11: EDevice, -12: EProto,
    -13: EDeadlk, -14: ENotSup, -15: ENotImpl,
}

ID = b"\0" * 8
PSK = b"\0" * 32


@pytest.fixture
def ctx():
    c = Context()
    yield c
    c.close()


@pytest.mark.parametrize("code", sorted(CODES))
def test_strerror_every_code(code):
    with pytest.raises(SncError) as ei:
        check(code)
    e = ei.value
    assert type(e) is CODES[code]
    assert e.code == code
    assert str(e) == ffi.string(lib.snc_strerror(code)).decode()


def test_check_unknown_negative():
    with pytest.raises(SncError) as ei:
        check(-99)
    assert type(ei.value) is SncError


def test_check_passes_nonnegative():
    assert check(0) == 0
    assert check(5) == 5


def test_check_edevice_carries_ack():
    with pytest.raises(EDevice) as ei:
        check(-11, "ack")
    assert ei.value.ack == "ack"


def test_cdef_literals_match():
    for name in ("SNC_ACK_DETAIL_MAX", "SNC_MAX_TYPED_REPLY", "SNC_DISCOVER_SERVICES_MAX"):
        assert getattr(lib, name) > 0
    assert len(ffi.new("snc_ack *").detail) == lib.SNC_ACK_DETAIL_MAX
    assert lib.CRYPTO_KEY_SIZE == 32
    assert lib.CRYPTO_NONCE_SIZE == 24
    assert len(ffi.new("snc_status *").ext) == 44


def test_status_ext_from_struct():
    st = ffi.new("snc_status *")
    st.ext = list(range(0xa0, 0xcc))
    st.brightness = 0x90
    s = client._status(st[0])
    assert s.ext[0] == 0xa0
    assert s.ext[43] == 0xcb
    assert len(s.ext) == 44
    assert s.brightness == 0x90


def test_call_after_device_close_raises(same_host_device):
    dev = same_host_device.dev
    dev.close()
    with pytest.raises(ValueError, match="device closed"):
        dev.ping()


def test_connect_rejects_bad_lengths(ctx):
    with pytest.raises(ValueError):
        ctx.connect("192.0.2.1", 9, b"\0" * 7, PSK)
    with pytest.raises(ValueError):
        ctx.connect("192.0.2.1", 9, ID, b"\0" * 31)


def test_connect_loopback_refused(ctx):
    with pytest.raises(EArg):
        ctx.connect("127.0.0.1", 9, ID, PSK, same_host=True)


def test_connect_ipv6_notsup(ctx):
    with pytest.raises(ENotSup):
        ctx.connect("::1", 9, ID, PSK)


def test_device_id_from_instance():
    assert device_id_from_instance("00112233-4455-6677-8899-aabbccddeeff") == bytes.fromhex(
        "aabbccddeeff0000")
    with pytest.raises(EArg):
        device_id_from_instance("not-a-uuid")


def test_discover_runs_without_device(ctx):
    t0 = time.monotonic()
    try:
        found = ctx.discover(200)
    except EIO:
        if os.environ.get("PYSHIELDNET_REQUIRE_NET"):
            pytest.fail("no interface could be opened (PYSHIELDNET_REQUIRE_NET set)")
        pytest.skip("no interface could be opened")
    assert isinstance(found, list)
    assert time.monotonic() - t0 < 2


def test_discover_services_runs_without_device(ctx):
    t0 = time.monotonic()
    try:
        found = ctx.discover_services(["_sled_s1._udp", "_custom-dev._udp"], 200)
    except EIO:
        if os.environ.get("PYSHIELDNET_REQUIRE_NET"):
            pytest.fail("no interface could be opened (PYSHIELDNET_REQUIRE_NET set)")
        pytest.skip("no interface could be opened")
    assert isinstance(found, list)
    assert time.monotonic() - t0 < 2


@pytest.mark.parametrize("services", [
    [],
    ["_sled_s1._udp.local"],
    ["sled_s1._udp"],
    ["_this-name-is-too-long._udp"],
    ["_bad name._udp"],
    [f"_svc{i}._udp" for i in range(lib.SNC_DISCOVER_SERVICES_MAX + 1)],
])
def test_discover_services_rejects_bad_lists(ctx, services):
    t0 = time.monotonic()
    with pytest.raises(EArg):
        ctx.discover_services(services, 2000)
    assert time.monotonic() - t0 < 1


def test_discover_services_on_closed_context():
    ctx = Context()
    ctx.close()
    with pytest.raises(ValueError, match="context closed"):
        ctx.discover_services(["_sled_s1._udp"], 100)


def test_close_waits_for_inflight_call():
    ctx = Context()
    result = {}

    def run():
        try:
            ctx.discover(1000)
        except EIO:
            result["skip"] = True
        result["done"] = True

    t = threading.Thread(target=run)
    t0 = time.monotonic()
    t.start()
    time.sleep(0.1)
    ctx.close()
    elapsed = time.monotonic() - t0
    t.join(5)
    assert not t.is_alive()
    if result.get("skip"):
        if os.environ.get("PYSHIELDNET_REQUIRE_NET"):
            pytest.fail("no interface could be opened (PYSHIELDNET_REQUIRE_NET set)")
        pytest.skip("no interface could be opened")
    assert elapsed >= 0.7


def test_context_close_idempotent():
    ctx = Context()
    ctx.close()
    ctx.close()
    with pytest.raises(ValueError):
        ctx.discover(100)


def test_connect_after_close_raises():
    ctx = Context()
    ctx.close()
    with pytest.raises(ValueError):
        ctx.connect("192.0.2.1", 9, ID, PSK)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no os.fork")
def test_fork_child_sees_closed_context(ctx):
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            try:
                ctx.discover(100)
            except ValueError:
                code = 0
        finally:
            os._exit(code)
    deadline = time.monotonic() + 10
    status = None
    while time.monotonic() < deadline:
        p, st = os.waitpid(pid, os.WNOHANG)
        if p:
            status = st
            break
        time.sleep(0.05)
    if status is None:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        pytest.fail("child hung")
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
