import os
import types

import pytest

from pyshieldnet.client import Context
from pyshieldnet.device import DeviceEmulator, DeviceHandler, Geometry, local_ipv4

ID = bytes(range(1, 9))
PSK = bytes(range(32))
GEO = Geometry(strips=3, leds=7, bpp=4, max_payload=4096)


@pytest.fixture
def host_ip():
    ips = local_ipv4()
    if not ips:
        if os.environ.get("PYSHIELDNET_REQUIRE_NET"):
            pytest.fail("no non-loopback IPv4 (PYSHIELDNET_REQUIRE_NET set)")
        pytest.skip("no non-loopback IPv4")
    return ips[0]


@pytest.fixture
def make_emulator(host_ip):
    made = []

    def make(handler=None, **kw):
        handler = handler if handler is not None else DeviceHandler(GEO)
        kw.setdefault("source_check", False)
        emu = DeviceEmulator(handler, ID, PSK, bind=host_ip, **kw)
        emu.start()
        emu.handler = handler
        made.append(emu)
        return emu

    yield make
    for emu in reversed(made):
        emu.stop()


@pytest.fixture
def connect(host_ip):
    ctxs = []

    def conn(emu, *, psk=PSK, same_host=True, timeout_ms=5000, ctx=None):
        if ctx is None:
            ctx = Context()
            ctxs.append(ctx)
        return ctx.connect(host_ip, emu.port, ID, psk, same_host=same_host, timeout_ms=timeout_ms)

    yield conn
    for ctx in reversed(ctxs):
        ctx.close()


@pytest.fixture
def same_host_device(host_ip, make_emulator):
    emu = make_emulator()
    ctx = Context()
    dev = ctx.connect(host_ip, emu.port, ID, PSK, same_host=True, timeout_ms=5000)
    try:
        yield types.SimpleNamespace(emulator=emu, handler=emu.handler, ctx=ctx, dev=dev)
    finally:
        dev.close()
        ctx.close()
