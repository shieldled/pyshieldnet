"""Client for ShieldNet devices: discovery, connection, commands and pixel frames.

Wraps libshieldnet-client. Start with `Context`; see docs/client.md for the threading
rules."""

import atexit
import contextlib
import os
import sys
import threading
import weakref
from dataclasses import dataclass

from pyshieldnet._native import ffi, lib
from pyshieldnet.errors import EIO, check

_tls = threading.local()
_contexts = weakref.WeakSet()


def _in_callback():
    return getattr(_tls, "in_callback", None)


class _Report:
    """Raising from __del__ is the one public way to reach sys.unraisablehook."""

    def __init__(self, exc):
        self.exc = exc

    def __del__(self):
        raise self.exc


def _report(exc):
    _Report(exc)


def _dec(arr):
    return ffi.string(arr).decode("utf-8", errors="replace")


@dataclass
class Found:
    """One device seen by mDNS discovery; strings are decoded as UTF-8, invalid bytes replaced.

    `instance` is the mDNS instance name (verbatim), `addr` its IPv4 address, `service` the
    service type it answered for, `caps` a hint only (`Device.get_device_info()` is
    authoritative) and `ifname` the local interface it was seen on.
    """
    instance: str
    host: str
    addr: str
    port: int
    service: str
    label: str
    caps: str
    ifname: str


@dataclass
class DeviceInfo:
    """The device's DEVICE_INFO, cached from the connect handshake.

    `envelope` is the largest message the device accepts; `bpp` is the strip's colour depth
    (3 or 4), not the frame stride (always 4); `strips`, `leds` and `bpp` are 0 when the
    device reports no geometry.
    """
    envelope: int
    strips: int
    leds: int
    bpp: int
    caps: str
    has_pixel: bool
    has_pts: bool
    caps_truncated: bool


@dataclass
class Status:
    """The device's STATUS. `ext` is the 44-byte extension block (zero without one)."""
    frame_count: int
    command_count: int
    pixel_frames_dropped: int
    led_refresh_errors: int
    mode: int
    connected: bool
    output_enabled: bool
    ext: bytes
    brightness: int
    target_fps: int


@dataclass
class Ack:
    """The device's ACK to a command: `status` 0 is OK; `detail` holds `detail_len` bytes."""
    orig_kind: int
    status: int
    orig_message_num: int
    detail_len: int
    detail: bytes


def _found(f):
    return Found(_dec(f.instance), _dec(f.host), _dec(f.addr), f.port, _dec(f.service),
                 _dec(f.label), _dec(f.caps), _dec(f.ifname))


def _device_info(c):
    return DeviceInfo(c.envelope, c.strips, c.leds, c.bpp, _dec(c.caps),
                      bool(c.has_pixel), bool(c.has_pts), bool(c.caps_truncated))


def _status(c):
    return Status(
        c.frame_count, c.command_count, c.pixel_frames_dropped, c.led_refresh_errors, c.mode,
        bool(c.connected), bool(c.output_enabled), bytes(ffi.buffer(c.ext, 44)), c.brightness,
        c.target_fps)


def _ack(c):
    n = min(c.detail_len, lib.SNC_ACK_DETAIL_MAX)
    return Ack(c.orig_kind, c.status, c.orig_message_num, c.detail_len,
               bytes(ffi.buffer(c.detail, n)))


def _new_ack():
    ack = ffi.new("snc_ack *")
    ack.struct_size = ffi.sizeof("snc_ack")
    return ack


def _u8(buf):
    return ffi.from_buffer("uint8_t[]", buf)


class _DevState:
    def __init__(self, ptr):
        self.ptr = ptr
        self.closed = False
        self.inflight = 0


class _EventHolder:
    def __init__(self, ctx, key):
        self.fn = None
        self.ctx = weakref.ref(ctx)
        self.key = key


@ffi.def_extern()
def _py_found(ud, f):
    prev = _in_callback()
    _tls.in_callback = "found"
    try:
        ffi.from_handle(ud).append(_found(f))
    except BaseException as e:
        _report(e)
    finally:
        _tls.in_callback = prev


@ffi.def_extern()
def _py_reply(ud, kind, body, length):
    prev = _in_callback()
    _tls.in_callback = "reply"
    try:
        ffi.from_handle(ud).append((kind, bytes(ffi.buffer(body, length)) if length else b""))
    except BaseException as e:
        _report(e)
    finally:
        _tls.in_callback = prev


@ffi.def_extern()
def _py_event(ud, d, event, reason):
    prev = _in_callback()
    _tls.in_callback = "event"
    holder = ffi.from_handle(ud)
    try:
        fn = holder.fn
        if fn is not None:
            fn(event, reason)
    except BaseException as e:
        _report(e)
    finally:
        try:
            if event == lib.SNC_EV_CLOSED:
                ctx = holder.ctx()
                if ctx is not None:
                    with ctx._cond:
                        entry = ctx._handles.pop(holder.key, None)
                    entry = ctx = None
            fn = holder = None
        finally:
            _tls.in_callback = prev


def _close_device(ctx, st):
    with ctx._cond:
        if ctx._closing or st.closed:
            return
        st.closed = True
        while st.inflight:
            ctx._cond.wait()
        if ctx._closing:
            return
        ctx._inflight += 1
        ptr = st.ptr
    try:
        lib.snc_close(ptr)
    finally:
        with ctx._cond:
            ctx._inflight -= 1
            ctx._devstates.discard(st)
            st.ptr = ffi.NULL
            ctx._cond.notify_all()


class Context:
    """A client context: one I/O thread that serves any number of devices.

    Use it as a context manager or call `close()`. Raises `EIO` if the context cannot be
    created. Callbacks run on the I/O thread and must not block or close the context.
    """
    def __init__(self):
        self._ptr = ffi.NULL
        self._closing = False
        self._freed = False
        self._inflight = 0
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._handles = {}
        self._devstates = set()
        ptr = lib.snc_ctx_new(ffi.NULL)
        if ptr == ffi.NULL:
            self._closing = self._freed = True
            raise EIO(lib.SNC_EIO)
        self._ptr = ptr
        _contexts.add(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        if sys.is_finalizing() or getattr(self, "_closing", True) or _in_callback():
            return
        self.close()

    @contextlib.contextmanager
    def _guard(self, st=None):
        with self._lock:
            if self._closing:
                raise ValueError("context closed")
            if st is not None and st.closed:
                raise ValueError("device closed")
            self._inflight += 1
            if st is not None:
                st.inflight += 1
            ptr = self._ptr if st is None else st.ptr
        try:
            yield ptr
        finally:
            with self._cond:
                self._inflight -= 1
                if st is not None:
                    st.inflight -= 1
                self._cond.notify_all()

    def close(self):
        """Close every device and stop the I/O thread; idempotent.

        Waits until calls already inside C return (each bounded by its own timeout). Raises
        `RuntimeError` from a callback or emulator handler: close from another thread.
        """
        if _in_callback():
            raise RuntimeError("close() from a callback; close from another thread")
        with self._cond:
            if self._closing:
                while not self._freed:
                    self._cond.wait()
                return
            self._closing = True
            for st in self._devstates:
                st.closed = True
            while self._inflight:
                self._cond.wait()
            for st in self._devstates:
                st.closed = True
            ptr = self._ptr
        try:
            lib.snc_ctx_free(ptr)
        finally:
            with self._cond:
                self._ptr = ffi.NULL
                for st in self._devstates:
                    st.ptr = ffi.NULL
                self._devstates.clear()
                self._handles.clear()
                self._freed = True
                self._cond.notify_all()

    def discover(self, timeout_ms=3000):
        """Browse mDNS for `timeout_ms` for ShieldNet devices and return a list of `Found`.

        Finds devices of every family: asks the network which service types it has (DNS-SD
        service type enumeration) and browses each `_sled_<family>._udp` one, such as the
        ESP32-S3 reference board's `_sled_s3._udp`, plus `_sled_s1._udp`, `_sled_l1._udp`
        and `_sled_x1._udp` directly, on every up IPv4 interface. Blocks for the whole
        timeout (an expired timeout is the normal end); browse for a few seconds. A device seen on two interfaces is reported once per interface.
        Raises `EIO` when no interface could be opened, `EBusy` while another discovery runs on
        this context.
        """
        found = []
        h = ffi.new_handle(found)
        with self._guard() as ptr:
            rc = lib.snc_discover(ptr, timeout_ms, lib._py_found, h)
        check(rc)
        return found

    def discover_services(self, services, timeout_ms=3000):
        """As `discover()`, for the application's own service types instead of the standard ones.

        `services` lists 1 to `SNC_DISCOVER_SERVICES_MAX` (8) types, each `"_<name>._udp"`
        without `.local`, the name 1 to 15 letters, digits, `-` or `_`; they match regardless
        of letter case, and `Found.service` is the one a device answered for. Raises `EArg`
        (nothing sent) for an empty, too long or malformed list.
        """
        names = [ffi.new("char[]", s.encode()) for s in services]
        arr = ffi.new("const char *[]", names) if names else ffi.NULL
        found = []
        h = ffi.new_handle(found)
        with self._guard() as ptr:
            rc = lib.snc_discover_services(ptr, arr, len(names), timeout_ms, lib._py_found, h)
        check(rc)
        return found

    def connect(self, addr, port, device_id, psk, *, same_host=False, timeout_ms=0):
        """Take control of the device at `addr`:`port` and return a `Device`.

        `device_id` is 8 bytes and `psk` the 32-byte pre-shared key (not `k_dev`); the PSK is
        copied into C and that copy is wiped. `same_host=True` is required for an address of
        this host, such as a `DeviceEmulator`. `timeout_ms=0` uses the library's default.
        Raises `EAdmission` when the device refuses the handshake, `EIO` when there is no route.
        """
        did = memoryview(device_id).cast("B")
        key = memoryview(psk).cast("B")
        if len(did) != 8:
            raise ValueError(f"device_id must be 8 bytes, got {len(did)}")
        if len(key) != 32:
            raise ValueError(f"psk must be 32 bytes, got {len(key)}")
        caddr = ffi.new("char[]", addr.encode())
        opts = ffi.new("snc_connect_opts *")
        out = ffi.new("snc_device **")
        try:
            opts.struct_size = ffi.sizeof("snc_connect_opts")
            opts.addr = caddr
            opts.port = port
            ffi.memmove(opts.device_id, did, 8)
            ffi.memmove(opts.psk, key, 32)
            opts.timeout_ms = timeout_ms
            opts.flags = lib.SNC_CONNECT_SAME_HOST if same_host else 0
            with self._guard() as ptr:
                rc = lib.snc_connect(ptr, opts, out)
                check(rc)
                dev = out[0]
                st = _DevState(dev)
                handle_key = int(ffi.cast("uintptr_t", dev))
                holder = _EventHolder(self, handle_key)
                handle = ffi.new_handle(holder)
                with self._cond:
                    if self._closing:
                        st.closed = True
                        raise ValueError("context closed")
                    self._handles[handle_key] = (handle, holder)
                    self._devstates.add(st)
                rc = lib.snc_set_event_cb(dev, lib._py_event, handle)
                if rc < 0:
                    with self._cond:
                        self._devstates.discard(st)
                        self._handles.pop(handle_key, None)
                    lib.snc_close(dev)
                    check(rc)
        finally:
            lib.sodium_memzero(opts.psk, 32)
        return Device(self, st, holder)

    def frame_times(self, lead_ns, window_ns=0):
        """Return `(not_before_ns, not_after_ns)` for a pixel frame shown `lead_ns` from now.

        Times are nanoseconds since the Unix epoch on the host's real-time clock; compute them
        once per frame so every device in a show gets the same values.
        """
        nb = ffi.new("int64_t *")
        na = ffi.new("int64_t *")
        with self._guard() as ptr:
            rc = lib.snc_frame_times(ptr, lead_ns, window_ns, nb, na)
        check(rc)
        return nb[0], na[0]


class Device:
    """A connected device, returned by `Context.connect()`.

    Blocking methods take `timeout_ms` and raise `ETimeout` when it expires. Command methods
    return the device's `Ack` and raise `EDevice` (with `.ack`) for a non-OK status. Use it
    as a context manager or call `close()`.
    """
    def __init__(self, ctx, st, holder):
        self._ctx = ctx
        self._st = st
        self._holder = holder

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        st = getattr(self, "_st", None)
        if st is None or sys.is_finalizing() or st.closed:
            return
        threading.Thread(target=_close_device, args=(self._ctx, st), daemon=True).start()

    def _call(self):
        return self._ctx._guard(self._st)

    def close(self):
        """End the session and free the device.

        Idempotent. Raises `RuntimeError` from a callback.
        """
        if _in_callback():
            raise RuntimeError("close() from a callback; close from another thread")
        _close_device(self._ctx, self._st)

    def _cmd(self, fn, *args, timeout_ms):
        ack = _new_ack()
        with self._call() as ptr:
            rc = fn(ptr, *args, ack, timeout_ms)
        a = _ack(ack)
        check(rc, a)
        return a

    def reconnect(self, timeout_ms=8000):
        """Take control again after the session ended, from a new socket.

        Pixel mode is not restored: call `set_mode(1)` again. Retry on `EAdmission` and `EIO`
        (no route yet), pausing between attempts.
        """
        with self._call() as ptr:
            rc = lib.snc_reconnect(ptr, timeout_ms)
        check(rc)

    def device_id(self):
        """Return the 8-byte device_id passed to `connect()`."""
        out = ffi.new("uint8_t[8]")
        with self._call() as ptr:
            rc = lib.snc_device_id(ptr, out)
        check(rc)
        return bytes(out)

    def set_event_cb(self, fn):
        """Call `fn(event, reason)` on session events (`SNC_EV_*`, `SNC_END_*` codes).

        `fn` runs on the I/O thread: it must not block or close the device or context. `None`
        removes it.
        """
        self._holder.fn = fn

    def ping(self, timeout_ms=1000):
        """Send PING and wait for the device's ACK."""
        with self._call() as ptr:
            rc = lib.snc_ping(ptr, timeout_ms)
        check(rc)

    def get_device_info(self, timeout_ms=1000):
        """Return the `DeviceInfo` cached from the handshake; does not touch the network."""
        out = ffi.new("snc_device_info *")
        out.struct_size = ffi.sizeof("snc_device_info")
        with self._call() as ptr:
            rc = lib.snc_get_device_info(ptr, out, timeout_ms)
        check(rc)
        return _device_info(out)

    def get_device_info_raw(self):
        """Return this session's DEVICE_INFO body as received: name/value pairs, at most 1 KiB.
        """
        buf = ffi.new("uint8_t[1024]")
        n = ffi.new("size_t *")
        with self._call() as ptr:
            rc = lib.snc_get_device_info_raw(ptr, buf, 1024, n)
        check(rc)
        return bytes(ffi.buffer(buf, min(n[0], 1024)))

    def get_status(self, timeout_ms=1000):
        """Query the device's STATUS and return a `Status`."""
        out = ffi.new("snc_status *")
        out.struct_size = ffi.sizeof("snc_status")
        with self._call() as ptr:
            rc = lib.snc_get_status(ptr, out, timeout_ms)
        check(rc)
        return _status(out)

    def get_mode(self, timeout_ms=1000):
        """Return `(mode, output_enabled)`; mode 1 is PIXEL."""
        mode = ffi.new("uint8_t *")
        enabled = ffi.new("uint8_t *")
        with self._call() as ptr:
            rc = lib.snc_get_mode(ptr, mode, enabled, timeout_ms)
        check(rc)
        return mode[0], bool(enabled[0])

    def has_capability(self, name):
        """Return True if `name` is a field of this session's DEVICE_INFO, whatever its value.

        No round trip and no timeout, so it can be called from a callback. Raises `ValueError`
        on a closed device or a name containing NUL, `TypeError` for a non-`str`, and the
        session's `SncError` on a dead session.
        """
        if not isinstance(name, str):
            raise TypeError("name must be str")
        if "\0" in name:
            raise ValueError("name must not contain NUL")
        with self._call() as ptr:
            rc = lib.snc_has_capability(ptr, name.encode())
        check(rc)
        return rc == 1

    def set_brightness(self, value, timeout_ms=1000):
        """Set the output dimmer, 0 (dark) to 255 (unchanged), applied in every mode."""
        return self._cmd(lib.snc_set_brightness, value, timeout_ms=timeout_ms)

    def set_fps(self, fps, timeout_ms=1000):
        """Set the device's output frame rate, 1 to 255 (0 raises `EDevice`)."""
        return self._cmd(lib.snc_set_fps, fps, timeout_ms=timeout_ms)

    def set_mode(self, wire_mode, timeout_ms=1000):
        """Switch the device to `wire_mode` (1 is PIXEL); the device refuses a mode it lacks."""
        return self._cmd(lib.snc_set_mode, wire_mode, timeout_ms=timeout_ms)

    def power_on(self, timeout_ms=1000):
        """Turn the device's output on."""
        return self._cmd(lib.snc_power_on, timeout_ms=timeout_ms)

    def power_off(self, timeout_ms=1000):
        """Turn the device's output off."""
        return self._cmd(lib.snc_power_off, timeout_ms=timeout_ms)

    def set_ntp_server(self, addr_type, addr, port):
        """Name the time server the device should use (NTP_SERVER; the device sends no ACK).

        `addr_type` is 1 for a host name, 4 for IPv4 (4 bytes) or 6 for IPv6 (16 bytes).
        Raises `ENotSup`, nothing sent, unless the device has the `pts` capability. Waits up to
        an internal 2 s; there is no `timeout_ms`.
        """
        with self._call() as ptr:
            rc = lib.snc_set_ntp_server(ptr, addr_type, (b := _u8(addr)), len(b), port)
        check(rc)

    def push_frame(self, frame_no, px, not_before_ns=0, not_after_ns=0):
        """Hand one pixel frame to the device's one-slot mailbox; never blocks.

        `px` holds 4 bytes per pixel. Returns False, without queueing the frame, while the
        previous frame is still in the slot: drop it or retry on the next tick. The device must
        be in PIXEL mode (`set_mode(1)`). `not_before_ns`/`not_after_ns` come from
        `Context.frame_times()` (0 for none). Raises `EArg` when `len(px)` is not a nonzero
        multiple of 4 or exceeds `strips * leds * 4`, `ETooLarge` when it exceeds
        `frame_max_len()`, `ENotSup` for a device without `pixel`.
        """
        with self._call() as ptr:
            rc = lib.snc_push_frame(ptr, frame_no, (b := _u8(px)), len(b), not_before_ns, not_after_ns)
        if rc == lib.SNC_EBUSY:
            return False
        check(rc)
        return True

    def frame_max_len(self):
        """Return the largest `px` length `push_frame()` accepts now.

        Query again after a reconnect.
        """
        out = ffi.new("size_t *")
        with self._call() as ptr:
            rc = lib.snc_frame_max_len(ptr, out)
        check(rc)
        return out[0]

    def frame_busy(self):
        """Return True while the frame slot is occupied (`push_frame()` would return False)."""
        with self._call() as ptr:
            rc = lib.snc_frame_busy(ptr)
        check(rc)
        return rc == 1

    def request(self, kind, body=b"", flags=0, expect_kind=0, timeout_ms=1000):
        """Send a raw message of `kind` and return `(Ack, reply_body)`, for extension commands.

        With `expect_kind`, `reply_body` is the body of the typed reply of that kind (or None);
        with `SNC_NO_REPLY` in `flags`, nothing is awaited and `(None, None)` is returned. No
        capability rules are checked: send only what the device advertises.
        """
        ack = _new_ack()
        replies = []
        h = ffi.new_handle(replies)
        cb = lib._py_reply if expect_kind else ffi.NULL
        with self._call() as ptr:
            rc = lib.snc_request(ptr, kind, (b := _u8(body)), len(b), flags, expect_kind, cb, h,
                                 ack, timeout_ms)
        if flags & lib.SNC_NO_REPLY:
            check(rc)
            return None, None
        a = _ack(ack)
        check(rc, a)
        return a, (replies[-1][1] if replies else None)


def version():
    """Return the libshieldnet-client version compiled in, as "MAJOR.MINOR.PATCH"."""
    return ffi.string(lib.snc_version()).decode()


def strerror(code):
    """Return the library's description of an `SNC_E*` error code."""
    return ffi.string(lib.snc_strerror(code)).decode("utf-8", errors="replace")


def device_id_from_instance(instance):
    """Return the 8-byte device_id for an mDNS instance name that is a canonical UUID.

    The device_id is the UUID's last six bytes followed by two zero bytes; raises `EArg` for
    any other name.
    """
    out = ffi.new("uint8_t[8]")
    check(lib.snc_device_id_from_instance(instance.encode(), out))
    return bytes(out)


def _close_all():
    for ctx in list(_contexts):
        try:
            ctx.close()
        except Exception:
            pass


atexit.register(_close_all)


def _after_fork_in_child():
    for ctx in list(_contexts):
        ctx._closing = True
        ctx._freed = True
        ctx._ptr = ffi.NULL
        ctx._inflight = 0
        for st in ctx._devstates:
            st.closed = True
            st.ptr = ffi.NULL
            st.inflight = 0
        ctx._devstates = set()
        ctx._handles = {}
        ctx._lock = threading.RLock()
        ctx._cond = threading.Condition(ctx._lock)


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork_in_child)
