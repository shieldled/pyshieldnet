import os
import signal
import subprocess
import sys
import sysconfig
import threading
import time

import pytest

import pyshieldnet.client
import pyshieldnet.device
from conftest import GEO, ID, PSK
from pyshieldnet._native import lib
from pyshieldnet.client import Context
from pyshieldnet.device import DeviceEmulator, DeviceHandler
from pyshieldnet.errors import SncError

NOGIL = pytest.mark.skipif(
    sysconfig.get_config_var("Py_GIL_DISABLED"),
    reason="free-threaded CPython frees an object whose last reference drops on another "
           "thread on its owning thread; the finalizer cannot run on the callback/agent thread")


def wait_for(pred, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def _closer(errors, holder):
    class H(DeviceHandler):
        def set_brightness(self, value):
            try:
                holder[0].close()
            except BaseException as e:
                errors.append(e)
            return 0
    return H(GEO)


def test_client_close_from_device_handler_raises(make_emulator, connect):
    errors, holder = [], []
    dev = connect(make_emulator(_closer(errors, holder)))
    other = Context()
    holder.append(other)
    try:
        dev.set_brightness(1)
        assert len(errors) == 1 and type(errors[0]) is RuntimeError
        dev.ping()
    finally:
        other.close()


def test_device_close_from_device_handler_raises(make_emulator, connect):
    errors, holder = [], []
    dev = connect(make_emulator(_closer(errors, holder)))
    dev2 = connect(make_emulator())
    holder.append(dev2)
    try:
        dev.set_brightness(1)
        assert len(errors) == 1 and type(errors[0]) is RuntimeError
        dev.ping()
        dev2.ping()
    finally:
        dev2.close()


def test_emulator_stop_from_client_callback_raises(make_emulator, connect):
    emu, emu2 = make_emulator(), make_emulator()
    dev = connect(emu)
    errors = []

    def cb(ev, reason):
        if ev == lib.SNC_EV_CLOSED:
            try:
                emu2.stop()
            except BaseException as e:
                errors.append(e)

    dev.set_event_cb(cb)
    dev.close()
    assert wait_for(lambda: errors)
    assert len(errors) == 1 and type(errors[0]) is RuntimeError
    connect(emu2).ping()


def test_emulator_start_from_handler_raises(make_emulator, connect, host_ip):
    errors, holder = [], []

    class H(DeviceHandler):
        def set_brightness(self, value):
            try:
                holder[0].start()
            except BaseException as e:
                errors.append(e)
            return 0

    emu2 = DeviceEmulator(DeviceHandler(GEO), ID, PSK, bind=host_ip, source_check=False)
    holder.append(emu2)
    try:
        dev = connect(make_emulator(H(GEO)))
        dev.set_brightness(1)
        assert len(errors) == 1 and type(errors[0]) is RuntimeError
        emu2.start()
        connect(emu2).ping()
    finally:
        emu2.stop()


def _recorder(monkeypatch):
    calls = []
    orig = pyshieldnet.device._finalize

    def rec(st):
        calls.append((threading.get_ident(), pyshieldnet.client._in_callback()))
        return orig(st)

    monkeypatch.setattr(pyshieldnet.device, "_finalize", rec)
    return calls


@NOGIL
def test_finalizer_from_released_event_callback_hands_off(make_emulator, connect, host_ip,
                                                          monkeypatch):
    calls = _recorder(monkeypatch)
    emu_b = DeviceEmulator(DeviceHandler(GEO), ID, PSK, bind=host_ip, source_check=False)
    emu_b.start()
    st_b = emu_b._state
    dev_a = connect(make_emulator())
    dev_a.set_event_cb(lambda ev, reason, _keep=emu_b: None)
    del emu_b
    # Device.__del__ closes on a daemon thread. Hold that close until `del dev_a` has
    # freed the Device, or the CLOSED event can run first and the Device's own
    # reference, dropped on this thread, becomes the last one.
    gate = threading.Event()
    close_device = pyshieldnet.client._close_device
    monkeypatch.setattr(pyshieldnet.client, "_close_device",
                        lambda *a: (gate.wait(10), close_device(*a)))
    del dev_a  # the CLOSED event then releases the callback, and with it emu_b
    gate.set()
    assert wait_for(lambda: calls, 10)
    assert calls[-1][1] == "event"
    assert wait_for(lambda: st_b.host is None, 15)


@NOGIL
def test_finalizer_on_client_callback_thread_hands_off(make_emulator, connect, host_ip, monkeypatch):
    calls = _recorder(monkeypatch)
    entered, release = threading.Event(), threading.Event()

    class H(DeviceHandler):
        def set_brightness(self, value):
            entered.set()
            release.wait(10)
            return 0

    emu_b = DeviceEmulator(H(GEO), ID, PSK, bind=host_ip, source_check=False)
    emu_b.start()
    dev_b = connect(emu_b)
    holder = {"emu": emu_b}
    st_b = emu_b._state
    del emu_b
    dev_a = connect(make_emulator())
    t = {"t0": None, "t1": None}

    def cb(ev, reason):
        if ev == lib.SNC_EV_CLOSED:
            t["t0"] = time.monotonic()
            holder.clear()
            t["t1"] = time.monotonic()

    dev_a.set_event_cb(cb)

    def call():
        try:
            dev_b.set_brightness(1)
        except SncError:
            pass

    th = threading.Thread(target=call, daemon=True)
    th.start()
    try:
        assert entered.wait(10)
        dev_a.close()
        assert wait_for(lambda: t["t1"] is not None, 15)
        assert t["t1"] - t["t0"] < 2
    finally:
        release.set()
    assert calls and calls[-1][1] == "event"
    th.join(15)
    assert wait_for(lambda: st_b.host is None, 15)


@NOGIL
def test_finalizer_on_other_emulator_thread_hands_off(make_emulator, connect, host_ip, monkeypatch):
    calls = _recorder(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    t = {"t0": None, "t1": None}
    holder = {}

    class HB(DeviceHandler):
        def set_brightness(self, value):
            entered.set()
            release.wait(10)
            return 0

    class HA(DeviceHandler):
        def set_brightness(self, value):
            t["t0"] = time.monotonic()
            holder.clear()
            t["t1"] = time.monotonic()
            return 0

    emu_b = DeviceEmulator(HB(GEO), ID, PSK, bind=host_ip, source_check=False)
    emu_b.start()
    dev_b = connect(emu_b)
    holder["emu"] = emu_b
    st_b = emu_b._state
    del emu_b
    dev_a = connect(make_emulator(HA(GEO)))

    def call():
        try:
            dev_b.set_brightness(1)
        except SncError:
            pass

    th = threading.Thread(target=call, daemon=True)
    th.start()
    try:
        assert entered.wait(10)
        try:
            dev_a.set_brightness(1)       # without the fix this times out after 1 s
        except SncError:
            pass
        assert wait_for(lambda: t["t1"] is not None, 15)
        assert t["t1"] - t["t0"] < 2
    finally:
        release.set()
    assert calls and calls[-1][1] == "device"
    th.join(15)
    assert wait_for(lambda: st_b.host is None, 15)


@NOGIL
def test_finalizer_on_agent_thread_uses_late_stop(connect, host_ip, monkeypatch):
    calls = _recorder(monkeypatch)
    late_calls = []
    orig_late = pyshieldnet.device._late_stop

    def rec_late(st):
        late_calls.append(st)
        return orig_late(st)

    monkeypatch.setattr(pyshieldnet.device, "_late_stop", rec_late)
    real_lib = pyshieldnet.device.lib
    stops = []

    class _Lib:
        def __getattr__(self, name):
            return getattr(real_lib, name)

        def sndev_stop(self, h):
            rc = real_lib.sndev_stop(h)
            stops.append((threading.get_ident(), rc))
            return rc

    monkeypatch.setattr(pyshieldnet.device, "lib", _Lib())
    holder = {}

    class H(DeviceHandler):
        def set_brightness(self, value):
            holder.clear()
            return 0

    emu = DeviceEmulator(H(GEO), ID, PSK, bind=host_ip, source_check=False)
    emu.start()
    holder["emu"] = emu
    st = emu._state
    port = emu.port
    dev = connect(emu)
    del emu
    try:
        dev.set_brightness(1)
    except SncError:
        pass
    assert calls and calls[-1][1] == "device"
    assert wait_for(lambda: len(late_calls) == 1, 5)
    assert (calls[-1][0], -1) in stops
    assert wait_for(lambda: st.host is None, 15)
    ctx = Context()
    try:
        with pytest.raises(SncError):
            ctx.connect(host_ip, port, ID, PSK, same_host=True, timeout_ms=1000)
    finally:
        ctx.close()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no os.fork")
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_fork_child_with_emulator_and_client(make_emulator, connect, host_ip):
    emu = make_emulator()
    connect(emu).ping()
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            try:
                emu.stop()
                try:
                    emu.start()
                except RuntimeError:
                    emu2 = DeviceEmulator(DeviceHandler(GEO), ID, PSK, bind=host_ip,
                                          source_check=False)
                    emu2.start()
                    ctx = Context()
                    ctx.connect(host_ip, emu2.port, ID, PSK, same_host=True,
                                timeout_ms=5000).ping()
                    code = 0
            except BaseException:
                code = 2
        finally:
            os._exit(code)
    deadline = time.monotonic() + 20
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


CHILD = """
{pre}
import sys
from pyshieldnet._native import lib
from pyshieldnet.client import Context
import pyshieldnet.device as d
from pyshieldnet.device import DeviceEmulator, DeviceHandler
orig = d._finalize
d._finalize = lambda st: (print("EMU_STOP", flush=True), orig(st))
ip = sys.argv[1]
i, k = bytes(range(1, 9)), bytes(range(32))
emu = DeviceEmulator(DeviceHandler(), i, k, bind=ip, source_check=False)
emu.start()
ctx = Context()
dev = ctx.connect(ip, emu.port, i, k, same_host=True, timeout_ms=5000)
dev.set_event_cb(lambda ev, reason: print("CLOSED", flush=True) if ev == lib.SNC_EV_CLOSED else None)
dev.ping()
"""

PRE = """
import weakref
class _X: pass
_x = _X()
weakref.finalize(_x, lambda: None)
"""


def _run_exit(host_ip, pre):
    r = subprocess.run([sys.executable, "-c", CHILD.format(pre=pre), host_ip],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "Exception ignored" not in r.stderr and "Fatal Python error" not in r.stderr
    assert "EMU_STOP" in r.stdout and "CLOSED" in r.stdout, r.stdout
    return r.stdout


def test_exit_stops_emulator_first_by_default(host_ip):
    out = _run_exit(host_ip, "")
    assert out.index("EMU_STOP") < out.index("CLOSED")


def test_exit_stops_emulator_after_context_when_finalize_registered_first(host_ip):
    out = _run_exit(host_ip, PRE)
    assert out.index("CLOSED") < out.index("EMU_STOP")
