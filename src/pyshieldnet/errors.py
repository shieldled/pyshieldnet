"""The exceptions pyshieldnet raises for libshieldnet-client's `SNC_E*` codes."""

from pyshieldnet._native import ffi, lib


class SncError(Exception):
    """An `SNC_E*` error from libshieldnet-client.

    `.code` holds the C code, `str()` its description.
    """

    def __init__(self, code: int):
        self.code = code
        super().__init__(code)

    def __str__(self) -> str:
        return ffi.string(lib.snc_strerror(self.code)).decode("utf-8", errors="replace")


class EArg(SncError):
    """A bad argument, or an address the source rule rejects (SNC_EARG)."""


class ENoMem(SncError):
    """Out of memory (SNC_ENOMEM)."""


class EIO(SncError):
    """A local I/O or internal send failure: no route, socket or interface (SNC_EIO)."""


class ETimeout(SncError):
    """The call's timeout expired (SNC_ETIMEOUT)."""


class EAdmission(SncError):
    """The handshake did not complete (SNC_EADMISSION)."""


class ESessionDead(SncError):
    """The session ended (liveness, broken, superseded, ...).

    `Device.reconnect()` (SNC_ESESSION_DEAD).
    """


class ENotConnected(SncError):
    """No session: closed, mid-reconnect or after a failed reconnect (SNC_ENOT_CONNECTED)."""


class EBusy(SncError):
    """A mailbox or queue is occupied, or another discovery runs; nothing was queued (SNC_EBUSY)."""


class ETooLarge(SncError):
    """A body over what the device's envelope or the session allows (SNC_ETOO_LARGE)."""


class EDesync(SncError):
    """The session's byte stream lost framing (SNC_EDESYNC)."""


class EDevice(SncError):
    """The device answered with a non-OK ACK status (SNC_EDEVICE).

    `.ack` holds the `Ack` from a command.
    """

    ack: "Ack | None" = None


class EProto(SncError):
    """The device's reply was malformed or missing (SNC_EPROTO)."""


class EDeadlk(SncError):
    """A blocking call was made from a callback (SNC_EDEADLK)."""


class ENotSup(SncError):
    """Not supported: an IPv6 address, NTP without `pts`, frames without `pixel` (SNC_ENOTSUP)."""


class ENotImpl(SncError):
    """Declared but not implemented yet (SNC_ENOTIMPL)."""


_BY_CODE = {
    -1: EArg, -2: ENoMem, -3: EIO, -4: ETimeout, -5: EAdmission, -6: ESessionDead,
    -7: ENotConnected, -8: EBusy, -9: ETooLarge, -10: EDesync, -11: EDevice, -12: EProto,
    -13: EDeadlk, -14: ENotSup, -15: ENotImpl,
}


def check(rc: int, ack=None) -> int:
    """Return `rc` if it is not negative, else raise the `SncError` subclass for it."""
    if rc >= 0:
        return rc
    exc = _BY_CODE.get(rc, SncError)(rc)
    if isinstance(exc, EDevice):
        exc.ack = ack
    raise exc
