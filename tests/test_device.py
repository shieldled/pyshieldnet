import struct
import subprocess
import sys
import threading
import time

import pytest

from conftest import GEO, ID, PSK
from pyshieldnet._native import lib
from pyshieldnet.client import Context
from pyshieldnet.device import DeviceEmulator, DeviceHandler, Frame, local_ipv4
from pyshieldnet.errors import (
    EAdmission, EDevice, ESessionDead, SncError,
)

PIXELS = (bytes(range(256)) * 2)[: GEO.strips * GEO.leds * 4]
UNRAISABLE = pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")


def wait_for(pred, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def test_connect_and_ping(same_host_device):
    same_host_device.dev.ping()


def test_device_info_reflects_geometry_and_caps(same_host_device):
    info = same_host_device.dev.get_device_info()
    assert (info.strips, info.leds, info.bpp, info.envelope) == (3, 7, 4, 4096)
    assert info.has_pixel and info.has_pts


def test_caps_follow_op_groups(make_emulator, connect):
    emu = make_emulator(pts=False)
    dev = connect(emu)
    info = dev.get_device_info()
    assert info.has_pixel and not info.has_pts
    dev.set_mode(1)
    assert dev.push_frame(1, PIXELS, 1_000_000_000, 2_000_000_000)
    assert wait_for(lambda: emu.handler.frames)
    assert emu.handler.frames[-1] == Frame(PIXELS, 0, 0)


def test_brightness_fps_mode_reach_handler(same_host_device):
    dev, h = same_host_device.dev, same_host_device.handler
    dev.set_brightness(77)
    dev.set_fps(25)
    h.mode = 7
    dev.set_mode(1)
    assert (h.brightness, h.fps, h.mode) == (77, 25, 1)
    st = dev.get_status()
    assert (st.brightness, st.target_fps, st.mode) == (77, 25, 1)
    h.output_enabled = False
    assert dev.get_mode() == (1, False)


def test_push_frame_reaches_handler(same_host_device):
    dev, h = same_host_device.dev, same_host_device.handler
    dev.set_mode(1)
    assert dev.push_frame(1, PIXELS, 1_000_000_000, 2_000_000_000)
    assert wait_for(lambda: h.frames)
    assert h.frames[-1] == Frame(PIXELS, 1_000_000_000, 2_000_000_000, 1)


def test_push_frame_busy_returns_false(same_host_device):
    dev = same_host_device.dev
    dev.set_mode(1)
    results = []
    end = time.monotonic() + 2
    for n in range(10000):
        if time.monotonic() > end:
            break
        results.append(dev.push_frame(n, PIXELS))
    assert False in results


def test_frame_to_non_pixel_device_is_counted_dropped(make_emulator, connect):
    body = struct.pack(">qqqI", 1, 0, 0, len(PIXELS)) + PIXELS

    ctl = make_emulator(pixel=True)
    cdev = connect(ctl)
    cdev.request(0x00, body, flags=lib.SNC_NO_REPLY)
    assert wait_for(lambda: len(ctl.handler.frames) == 1)
    assert ctl.handler.pixel_frames_dropped == 0

    emu = make_emulator(pixel=False)
    dev = connect(emu)
    assert not dev.get_device_info().has_pixel
    dev.request(0x00, body, flags=lib.SNC_NO_REPLY)
    assert wait_for(lambda: emu.handler.pixel_frames_dropped == 1)
    assert len(emu.handler.frames) == 0
    assert emu.handler.events == []


def test_handler_error_becomes_device_error(make_emulator, connect):
    class H(DeviceHandler):
        def set_output_enabled(self, enabled):
            return 1

    dev = connect(make_emulator(H(GEO)))
    with pytest.raises(EDevice) as ei:
        dev.power_off()
    assert ei.value.ack.status == 1


@UNRAISABLE
def test_handler_none_return_is_failure(make_emulator, connect):
    class H(DeviceHandler):
        def set_output_enabled(self, enabled):
            return None

    dev = connect(make_emulator(H(GEO)))
    with pytest.raises(EDevice) as ei:
        dev.power_off()
    assert ei.value.ack.status != 0


@UNRAISABLE
def test_handler_out_of_range_return_is_failure(make_emulator, connect):
    class H(DeviceHandler):
        def set_output_enabled(self, enabled):
            return 2**40

    dev = connect(make_emulator(H(GEO)))
    with pytest.raises(EDevice) as ei:
        dev.power_off()
    assert ei.value.ack.status != 0


@UNRAISABLE
def test_handler_exception_does_not_kill_device(make_emulator, connect):
    class H(DeviceHandler):
        def set_output_enabled(self, enabled):
            raise RuntimeError("boom")

    dev = connect(make_emulator(H(GEO)))
    with pytest.raises(EDevice) as ei:
        dev.power_off()
    assert ei.value.ack.status != 0
    dev.get_status()


def test_set_brightness_reaches_handler_without_extension(same_host_device):
    dev, h = same_host_device.dev, same_host_device.handler
    dev.set_brightness(64)
    assert h.brightness == 64
    assert dev.get_status().brightness == 64


def test_set_mode_0_refused_without_extension(same_host_device):
    with pytest.raises(EDevice) as ei:
        same_host_device.dev.set_mode(0)
    assert ei.value.ack.status == 1
    assert ei.value.ack.detail == b"mode not supported"


def test_has_capability(same_host_device):
    dev = same_host_device.dev
    assert dev.has_capability("pixel") is True
    assert dev.has_capability("x-absent") is False
    assert dev.has_capability("pixe") is False
    assert dev.has_capability("envelope") is True
    with pytest.raises(TypeError):
        dev.has_capability(b"pixel")
    with pytest.raises(ValueError):
        dev.has_capability("pixel\0x")


def test_status_ext_bytes(same_host_device):
    assert same_host_device.dev.get_status().ext == bytes(44)


def test_request_reserved_kind_refused(same_host_device):
    with pytest.raises(EDevice) as ei:
        same_host_device.dev.request(0x20)
    assert ei.value.ack.status == 6
    assert same_host_device.handler.events == [lib.SHIELDNET_EVT_COMMAND_ERROR]


def test_request_with_expect_kind_invokes_reply_callback(same_host_device):
    a, body = same_host_device.dev.request(0x08, b"", flags=lib.SNC_PAD, expect_kind=0x81)
    assert a.status == 0
    assert a.orig_kind == 0x08
    assert isinstance(body, bytes) and len(body) > 0


def test_event_cb_on_close(same_host_device):
    events = []
    same_host_device.dev.set_event_cb(lambda ev, reason: events.append(ev))
    same_host_device.dev.close()
    assert lib.SNC_EV_CLOSED in events


def test_close_from_event_callback_raises(host_ip, make_emulator):
    emu = make_emulator()
    ctx = Context()
    try:
        dev = ctx.connect(host_ip, emu.port, ID, PSK, same_host=True, timeout_ms=5000)
        errors = []

        def cb(ev, reason):
            if ev == lib.SNC_EV_CLOSED:
                try:
                    ctx.close()
                except BaseException as e:
                    errors.append(e)

        dev.set_event_cb(cb)
        dev.close()
        assert len(errors) == 1 and type(errors[0]) is RuntimeError
        dev2 = ctx.connect(host_ip, emu.port, ID, PSK, same_host=True, timeout_ms=5000)
        dev2.ping()
    finally:
        ctx.close()


def test_device_close_from_event_callback_raises(host_ip, make_emulator):
    emu = make_emulator()
    ctx = Context()
    try:
        dev = ctx.connect(host_ip, emu.port, ID, PSK, same_host=True, timeout_ms=5000)
        dev2 = ctx.connect(host_ip, emu.port, ID, PSK, same_host=True, timeout_ms=5000)
        errors = []

        def cb(ev, reason):
            if ev == lib.SNC_EV_CLOSED:
                try:
                    dev2.close()
                except BaseException as e:
                    errors.append(e)

        dev.set_event_cb(cb)
        dev.close()
        assert len(errors) == 1 and type(errors[0]) is RuntimeError
        dev2.ping()
    finally:
        ctx.close()


def test_emulator_constructor_validation():
    h = DeviceHandler(GEO)
    ip = "10.0.0.1"
    with pytest.raises(ValueError, match="device_id must be 8"):
        DeviceEmulator(h, bytes(7), PSK, bind=ip)
    with pytest.raises(ValueError, match="psk must be 32"):
        DeviceEmulator(h, ID, bytes(31), bind=ip)
    with pytest.raises(ValueError, match="not 0.0.0.0"):
        DeviceEmulator(h, ID, PSK, bind="0.0.0.0")
    with pytest.raises(ValueError, match="pts requires pixel"):
        DeviceEmulator(h, ID, PSK, bind=ip, pixel=False, pts=True)
    with pytest.raises(ValueError, match="unknown tuning fields"):
        DeviceEmulator(h, ID, PSK, bind=ip, tuning={"no_such_field": 1})


def test_emulator_start_twice_raises(make_emulator):
    emu = make_emulator()
    with pytest.raises(RuntimeError, match="once"):
        emu.start()


def test_emulator_bind_failure_is_oserror():
    addr = "10.255.255.1"
    if addr in local_ipv4():
        pytest.skip(f"{addr} is a local address")
    emu = DeviceEmulator(DeviceHandler(GEO), ID, PSK, bind=addr)
    with pytest.raises(OSError):
        emu.start()


def test_reconnect_after_emulator_restart(make_emulator, connect):
    emu = make_emulator()
    dev = connect(emu)
    events = []
    dev.set_event_cb(lambda ev, reason: events.append(ev))
    dev.ping()
    port = emu.port
    emu.stop()
    make_emulator(port=port)
    end = time.monotonic() + 15
    dead = False
    while time.monotonic() < end and not dead:
        try:
            dev.ping(500)
        except ESessionDead:
            dead = True
        except SncError:
            pass
        dead = dead or lib.SNC_EV_SESSION_DEAD in events
    assert dead
    with pytest.raises(SncError):
        dev.has_capability("pixel")
    dev.reconnect(5000)
    dev.ping()


def test_wrong_psk_fails_admission(make_emulator, connect):
    emu = make_emulator()
    with pytest.raises(EAdmission):
        connect(emu, psk=bytes(32), timeout_ms=5000)


def test_source_check_on_rejects_same_host(make_emulator, connect):
    emu = make_emulator(source_check=True)
    with pytest.raises(EAdmission):
        connect(emu, timeout_ms=5000)


def test_stop_during_frames_does_not_hang(same_host_device):
    dev, emu = same_host_device.dev, same_host_device.emulator
    dev.set_mode(1)
    done = threading.Event()

    def pusher():
        n = 0
        while not done.is_set():
            n += 1
            try:
                dev.push_frame(n, PIXELS)
            except SncError:
                pass

    t = threading.Thread(target=pusher)
    t.start()
    try:
        time.sleep(0.3)
        t0 = time.monotonic()
        emu.stop()
        elapsed = time.monotonic() - t0
        print(f"stop took {elapsed:.3f}s")
        assert elapsed < 5
    finally:
        done.set()
        t.join(15)
    assert not t.is_alive()


def test_stop_from_handler_raises(make_emulator, connect):
    errors = []

    class H(DeviceHandler):
        def set_brightness(self, value):
            try:
                self.emu.stop()
            except BaseException as e:
                errors.append(e)

    h = H(GEO)
    h.emu = make_emulator(h)
    dev = connect(h.emu)
    dev.set_brightness(1)
    assert len(errors) == 1 and type(errors[0]) is RuntimeError and "callback thread" in str(errors[0])
    dev.ping()


def test_stop_from_handler_during_stop_raises(make_emulator, connect):
    errors = []
    entered = threading.Event()

    class H(DeviceHandler):
        def set_brightness(self, value):
            entered.set()
            time.sleep(0.3)
            try:
                self.emu.stop()
            except BaseException as e:
                errors.append(e)

    h = H(GEO)
    emu = h.emu = make_emulator(h)
    dev = connect(emu)

    def call():
        try:
            dev.set_brightness(1)
        except SncError:
            pass

    t = threading.Thread(target=call)
    t.start()
    try:
        assert entered.wait(5)
        t0 = time.monotonic()
        emu.stop()
        assert time.monotonic() - t0 < 5
    finally:
        t.join(15)
    assert not t.is_alive()
    assert len(errors) == 1 and type(errors[0]) is RuntimeError and "callback thread" in str(errors[0])


CHILD = """
import sys
from pyshieldnet._native import lib
from pyshieldnet.client import Context
from pyshieldnet.device import DeviceEmulator, DeviceHandler
ip = sys.argv[1]
i, k = bytes(range(1, 9)), bytes(range(32))
emu = DeviceEmulator(DeviceHandler(), i, k, bind=ip, source_check=False)
emu.start()
ctx = Context()
dev = ctx.connect(ip, emu.port, i, k, same_host=True, timeout_ms=5000)
dev.set_event_cb(lambda ev, reason: print("CLOSED", flush=True) if ev == lib.SNC_EV_CLOSED else None)
dev.ping()
"""


def test_exit_with_open_device_does_not_hang(host_ip):
    r = subprocess.run([sys.executable, "-c", CHILD, host_ip], capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    assert "CLOSED" in r.stdout


def test_two_emulators_one_process(make_emulator, host_ip):
    a, b = make_emulator(), make_emulator()
    assert a.port != b.port
    with Context() as ctx:
        da = ctx.connect(host_ip, a.port, ID, PSK, same_host=True, timeout_ms=5000)
        db = ctx.connect(host_ip, b.port, ID, PSK, same_host=True, timeout_ms=5000)
        da.ping()
        db.ping()
