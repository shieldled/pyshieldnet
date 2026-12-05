# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for the examples: argument parsing and the PSK file. Not part of
pyshieldnet."""
import ipaddress
import os
import stat
import sys


def die(msg, code=2):
    print(msg, file=sys.stderr)
    sys.exit(code)


def wipe(buf):
    buf[:] = bytes(len(buf))


def _nibble(c):
    if 0x30 <= c <= 0x39:
        return c - 0x30
    c |= 0x20
    if 0x61 <= c <= 0x66:
        return c - 0x57
    raise ValueError


def unhex(text, n, what):
    """Exactly 2*n hex characters to bytes, or exit with a usage error."""
    try:
        out = bytes.fromhex(text)
    except ValueError:
        out = b""
    if len(text) != 2 * n or len(out) != n:
        die(f"bad {what}: want exactly {2 * n} hex characters")
    return out


def ipv4(text):
    try:
        return str(ipaddress.IPv4Address(text))
    except ValueError:
        die("bad address: want a dotted-decimal IPv4 address")


def number(text, lo, hi, what):
    """An ASCII decimal integer in lo..hi, or exit with a usage error."""
    if not (text.isascii() and text.isdigit()) or not lo <= int(text) <= hi:
        die(f"bad {what}: want {lo}..{hi}")
    return int(text)


def port(text):
    return number(text, 1, 65535, "port")


def context():
    """A new Context, or exit 1 with a message."""
    from pyshieldnet.client import Context
    from pyshieldnet.errors import SncError
    try:
        return Context()
    except SncError as e:
        die(f"Context(): {e}", 1)


def load_psk():
    """The 32-byte PSK from the file named by SHIELDNET_PSK_FILE: 64 hex characters,
    trailing whitespace allowed. A file readable by group or other only warns. The key
    is read into a bytearray and decoded without making str or bytes copies, so the
    caller can wipe it; Python gives no stronger guarantee. The key is never printed."""
    path = os.environ.get("SHIELDNET_PSK_FILE")
    if not path:
        die("no PSK: set SHIELDNET_PSK_FILE to a file holding 64 hex characters")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError as e:
        die(f"{path}: {e.strerror}")
    buf = bytearray(130)
    psk = bytearray(32)
    try:
        if stat.S_IMODE(os.fstat(fd).st_mode) & 0o077:
            print(f"warning: {path} is accessible to group/other", file=sys.stderr)
        n = 0
        with memoryview(buf) as view:
            while n < len(buf) - 1:
                r = os.readv(fd, [view[n:len(buf) - 1]])
                if r == 0:
                    break
                n += r
        if n < len(buf) - 1:
            while n and buf[n - 1] in b" \t\r\n":
                n -= 1
        if n != 64:
            raise ValueError
        for i in range(32):
            psk[i] = _nibble(buf[2 * i]) << 4 | _nibble(buf[2 * i + 1])
    except (ValueError, OSError):
        wipe(psk)
        die("bad PSK file: want exactly 64 hex characters")
    finally:
        wipe(buf)
        os.close(fd)
    return psk


def esc(s):
    """Network strings for printing: 0x20-0x7e pass, a backslash doubles, every other
    character becomes an escape. Keeps control characters out of the terminal."""
    out = []
    for c in s:
        if c == "\\":
            out.append("\\\\")
        elif 0x20 <= ord(c) <= 0x7E:
            out.append(c)
        else:
            out.append(c.encode("unicode_escape").decode("ascii"))
    return "".join(out)
