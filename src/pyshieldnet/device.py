"""An emulated ShieldNet device whose behaviour is Python, for tests and development."""

import ipaddress
import os
import threading
import weakref
from collections import deque
from dataclasses import dataclass

from pyshieldnet._native import ffi, lib
from pyshieldnet.client import _report, _tls as _client_tls, _in_callback

_DEFAULT_TUNING = {"snd_wnd": 32, "rcv_wnd": 8, "nodelay": 1, "interval": 20, "resend": 2, "nc": 1}


@dataclass
class Geometry:
    """The emulated device's LED geometry, fixed for the emulator's life.

    `bpp` is the strip's colour depth (3 or 4), `max_payload` the largest message it
    accepts. Raises `ValueError` for out-of-range fields.
    """
    strips: int = 2
    leds: int = 10
    bpp: int = 3
    max_payload: int = 8256

    def __post_init__(self):
        if not (0 <= self.strips <= 65535 and 0 <= self.leds <= 65535):
            raise ValueError("strips and leds must be 0..65535")
        if self.bpp not in (3, 4):
            raise ValueError("bpp must be 3 or 4")
        if not 0 <= self.max_payload <= 0xFFFFFFFF:
            raise ValueError("max_payload must fit in 32 bits")


@dataclass
class Frame:
    """A pixel frame as the device received it: 4 bytes per pixel.

    With PTS, `not_before_ns`/`not_after_ns` and `frame_number` are the client's; without,
    all three are 0.
    """
    pixels: bytes
    not_before_ns: int
    not_after_ns: int
    frame_number: int = 0


class DeviceHandler:
    """The emulated device's behaviour: override any method; the base is an in-memory device.

    Methods run on the emulator's agent thread: keep them quick and lock state your own
    threads share. An exception is reported through `sys.unraisablehook`; see
    docs/device-emulator.md for what the client then sees.
    """

    def __init__(self, geometry=None):
        self.geometry = geometry if geometry is not None else Geometry()
        self.brightness = 255
        self.fps = 30
        self.mode = 1
        self.output_enabled = True
        self.ntp_server = None
        self.frames = deque(maxlen=64)
        self.frame_count = 0
        self.pixel_frames_dropped = 0
        self.events = []

    def get_status(self):
        """Return a dict keyed by `shieldnet_device_status_t` field names; missing fields are 0."""
        return {
            "frame_count": self.frame_count,
            "pixel_frames_dropped": self.pixel_frames_dropped,
            "mode": self.mode,
            "output_enabled": self.output_enabled,
            "brightness": self.brightness,
            "target_fps": self.fps,
        }

    def set_brightness(self, value):
        """The client set the dimmer (0 to 255)."""
        self.brightness = value

    def set_fps(self, fps):
        """The client set the output frame rate."""
        self.fps = fps

    def set_mode(self, wire_mode):
        """The client asked for `wire_mode`; return 0 to accept, anything else to refuse."""
        self.mode = wire_mode
        return 0

    def set_output_enabled(self, enabled):
        """The client turned the output on or off; return 0 to accept, anything else to refuse."""
        self.output_enabled = enabled
        return 0

    def publish_pixel_frame(self, frame):
        """A `Frame` arrived; return True if accepted, False to count it as dropped."""
        self.frames.append(frame)
        self.frame_count += 1
        return True

    def set_ntp_server(self, addr_type, addr, port):
        """The client named a time server (`addr_type` 1 name, 4 IPv4, 6 IPv6)."""
        self.ntp_server = (addr_type, addr, port)

    def note_frame_dropped(self):
        """The device dropped a pixel frame."""
        self.pixel_frames_dropped += 1

    def emit_event(self, event):
        """The device core reported an event (`SHIELDNET_EVT_*`)."""
        self.events.append(event)


class _State:
    """Everything the finalizer and the trampolines need. Never refers to the emulator."""

    def __init__(self, handler, cfg):
        self.handler = handler
        self.cfg = cfg
        self.handle = ffi.new_handle(self)
        cfg.py = self.handle
        self.host = None
        self.started = False
        self.agent_ident = None
        self.lock = threading.Lock()


_states = weakref.WeakSet()
_pending = []


def _late_stop(st):
    try:
        lib.sndev_stop(st.host)
        st.host = None
    finally:
        try:
            _pending.remove(st)
        except ValueError:
            pass


def _finalize(st):
    lib.sodium_memzero(st.cfg.k_dev, 32)
    if st.host is None:
        return
    cb = _in_callback()
    if cb in ("found", "reply", "event") or (cb == "device" and threading.get_ident() != st.agent_ident):
        _pending.append(st)
        threading.Thread(target=_late_stop, args=(st,), daemon=True).start()
        return
    if not st.lock.acquire(blocking=False):
        return
    try:
        if st.host is None:
            return
        if lib.sndev_stop(st.host) == -1:
            _pending.append(st)
            threading.Thread(target=_late_stop, args=(st,), daemon=True).start()
        else:
            st.host = None
    finally:
        st.lock.release()


def _after_fork_in_child():
    for st in list(_states):
        st.host = None
        st.agent_ident = None
        st.lock = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork_in_child)


def _ctx(py):
    st = ffi.from_handle(py)
    _client_tls.in_callback = "device"
    st.agent_ident = threading.get_ident()
    return st.handler


def _rc(rv):
    rv = int(rv)
    if not 0 <= rv <= 255:
        raise ValueError(f"handler returned {rv}, outside 0..255")
    return rv


@ffi.def_extern()
def _py_dev_set_brightness(py, value):
    try:
        _ctx(py).set_brightness(value)
    except BaseException as e:
        _report(e)


@ffi.def_extern()
def _py_dev_set_fps(py, fps):
    try:
        _ctx(py).set_fps(fps)
    except BaseException as e:
        _report(e)


@ffi.def_extern(error=1)
def _py_dev_set_mode(py, wire_mode):
    try:
        return _rc(_ctx(py).set_mode(wire_mode))
    except BaseException as e:
        _report(e)
        return 1


@ffi.def_extern(error=1)
def _py_dev_set_output_enabled(py, enabled):
    try:
        return _rc(_ctx(py).set_output_enabled(bool(enabled)))
    except BaseException as e:
        _report(e)
        return 1


@ffi.def_extern()
def _py_dev_publish_pixel_frame(py, pixels, num_pixels):
    try:
        h = _ctx(py)
        px = bytes(ffi.buffer(pixels, num_pixels * lib.SLED_PIXEL_WIRE_BPP))
        return bool(h.publish_pixel_frame(Frame(px, 0, 0)))
    except BaseException as e:
        _report(e)
        return False


@ffi.def_extern()
def _py_dev_publish_pixel_frame_at(py, pixels, num_pixels, frame_number, not_before_ns,
                                   not_after_ns):
    try:
        h = _ctx(py)
        px = bytes(ffi.buffer(pixels, num_pixels * lib.SLED_PIXEL_WIRE_BPP))
        return bool(h.publish_pixel_frame(Frame(px, not_before_ns, not_after_ns, frame_number)))
    except BaseException as e:
        _report(e)
        return False


@ffi.def_extern()
def _py_dev_set_ntp_server(py, req):
    try:
        h = _ctx(py)
        h.set_ntp_server(req.addr_type, bytes(ffi.buffer(req.addr, req.addr_len)), req.port)
    except BaseException as e:
        _report(e)


@ffi.def_extern()
def _py_dev_note_frame_dropped(py):
    try:
        _ctx(py).note_frame_dropped()
    except BaseException as e:
        _report(e)


@ffi.def_extern()
def _py_dev_get_status(py, out):
    ffi.memmove(out, bytes(ffi.sizeof("shieldnet_device_status_t")),
                ffi.sizeof("shieldnet_device_status_t"))
    try:
        for k, v in _ctx(py).get_status().items():
            setattr(out, k, v)
    except BaseException as e:
        _report(e)


@ffi.def_extern()
def _py_dev_emit_event(py, event, arg):
    try:
        _ctx(py).emit_event(int(event))
    except BaseException as e:
        _report(e)


class DeviceEmulator:
    """A real libshieldnet device on this host whose ops are a Python `DeviceHandler`.

    `psk` is the 32-byte PSK a client passes (`k_dev` is derived here) and `device_id` 8
    bytes. `bind` is one IPv4 interface address, not loopback (see `local_ipv4()`); `port`
    0 picks an ephemeral one, read from `.port` after `start()`. `source_check=False` admits
    a client on this host (which connects with `same_host=True`). `pixel` and `pts` choose
    the advertised op groups (`pts` defaults to `pixel`); `tuning` overrides KCP fields
    (`snd_wnd`, `rcv_wnd`, `nodelay`, `interval`, `resend`, `nc`). Use it as a context
    manager or call `start()` and `stop()`; a handler must not hold a strong reference to
    its emulator.
    """
    def __init__(self, handler, device_id, psk, *, bind, port=0, source_check=True,
                 pixel=True, pts=None, tuning=None):
        did = memoryview(device_id).cast("B")
        key = memoryview(psk).cast("B")
        if len(did) != 8:
            raise ValueError(f"device_id must be 8 bytes, got {len(did)}")
        if len(key) != 32:
            raise ValueError(f"psk must be 32 bytes, got {len(key)}")
        addr = ipaddress.IPv4Address(bind)
        if addr.is_unspecified:
            raise ValueError("bind must be an interface address, not 0.0.0.0")
        if pts is None:
            pts = pixel
        if pts and not pixel:
            raise ValueError("pts requires pixel")
        t = dict(_DEFAULT_TUNING)
        if tuning:
            unknown = set(tuning) - set(t)
            if unknown:
                raise ValueError(f"unknown tuning fields: {sorted(unknown)}")
            t.update(tuning)
        geometry = handler.geometry
        cfg = ffi.new("sndev_config *")
        try:
            ffi.memmove(cfg.bind_ip, addr.packed, 4)
            cfg.port = port
            ffi.memmove(cfg.device_id, did, 8)
            lib.sn_derive_kdev(ffi.from_buffer("uint8_t[]", key), cfg.device_id, cfg.k_dev)
            cfg.source_check = 1 if source_check else 0
            cfg.pixel = 1 if pixel else 0
            cfg.pts = 1 if pts else 0
            cfg.geometry.num_strips = geometry.strips
            cfg.geometry.leds_per_strip = geometry.leds
            cfg.geometry.led_bpp = geometry.bpp
            cfg.geometry.max_payload = geometry.max_payload
            for k, v in t.items():
                setattr(cfg.tuning, k, v)
        except BaseException:
            lib.sodium_memzero(cfg.k_dev, 32)
            raise
        self.port = 0
        self._state = _State(handler, cfg)
        _states.add(self._state)
        weakref.finalize(self, _finalize, self._state)

    def start(self):
        """Bind the socket and start serving.

        May be called once. Raises `OSError` if binding fails.
        """
        if _in_callback():
            raise RuntimeError("start() from a callback thread; start from another thread")
        st = self._state
        with st.lock:
            if st.started:
                raise RuntimeError("start() may be called once")
            st.started = True
            port = ffi.new("uint16_t *")
            host = lib.sndev_start(st.cfg, port)
            if host == ffi.NULL:
                err = ffi.errno
                raise OSError(err, os.strerror(err))
            st.host = host
            self.port = port[0]

    def stop(self):
        """Stop serving and wipe the device's keys.

        Idempotent. Raises `RuntimeError` from a handler.
        """
        if _in_callback():
            raise RuntimeError("stop() from a callback thread; stop from another thread")
        st = self._state
        with st.lock:
            if st.host is None:
                return
            if lib.sndev_stop(st.host) == -1:
                raise RuntimeError("stop() called from the emulator's own thread")
            st.host = None
            st.agent_ident = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()


def local_ipv4():
    """Return this host's non-loopback IPv4 addresses, as strings, for `DeviceEmulator(bind=...)`.
    """
    out = ffi.new("uint8_t[32][4]")
    n = lib.sndev_local_ipv4(out, 32)
    return [str(ipaddress.IPv4Address(bytes(out[i]))) for i in range(n)]
