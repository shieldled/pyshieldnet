# AGENTS.md: pyshieldnet for LLMs and coding agents

This file is for AI assistants and coding agents that write code **with** pyshieldnet
or change pyshieldnet itself. People should start with `README.md`. The whole
documentation is also on the site as one file,
[`llms-full.txt`](https://shieldled.github.io/pyshieldnet/llms-full.txt).

## What it is

Python bindings for ShieldNet devices (LED controllers speaking ShieldNet v1):
discover them over mDNS, connect, query and command them, and stream pixel frames.
`pyshieldnet.client` wraps libshieldnet-client; `pyshieldnet.device` is an emulated
device for tests; `pyshieldnet.kdf` derives keys. Linux only, IPv4 only, Python 3.10+
(including free-threaded 3.14t). Install with `pip install pyshieldnet`.

## Where the facts are

- The docstrings (rendered as the
  [API reference](https://shieldled.github.io/pyshieldnet/api/)): every public class,
  method and exception. Read them before using a call.
- `docs/client.md`, `docs/device-emulator.md`, `docs/keys.md`: guides and the
  threading rules.
- `examples/`: small complete programs that are run and tested.
- The C header behind the client:
  `libshieldnet-client/include/shieldnet_client.h`. The protocol:
  [shieldnet-protocol](https://github.com/shieldled/shieldnet-protocol).

## Writing code that uses pyshieldnet

Rules a program gets wrong most often:

1. **Close what you open.** Use `with Context() as ctx:` and `with dev:`. One
   `Context` serves any number of devices. Do not rely on garbage collection.
2. **A device is named by** IPv4 address, UDP port, an 8-byte `device_id` and a
   32-byte PSK. When the mDNS instance name is a UUID,
   `device_id_from_instance(found.instance)` gives the `device_id`. `ctx.discover()`
   finds standard devices; `ctx.discover_services(["_<name>._udp"])` finds the
   application's own types.
3. **The PSK is the caller's to load and wipe.** Read it into a `bytearray` (not
   `bytes`), wipe it (`psk[:] = bytes(32)`) right after `connect()`, never log it, and
   never put a key value in code or docs. `connect()` and `DeviceEmulator()` take the
   PSK, not `k_dev`.
4. **Pixel frames are 4 bytes per pixel, R, G, B, W,** strip by strip; the length is
   a nonzero multiple of 4, at most `strips * leds * 4` and at most
   `dev.frame_max_len()`. Only devices with `info.has_pixel` take frames. Call
   `dev.set_mode(1)` first, and again after every `dev.reconnect()`.
5. **`push_frame` never blocks** and has one slot per device: `False` means this frame
   was not queued (skip it). To be sure a last frame arrived before closing, wait until
   `dev.frame_busy()` is `False`, then `dev.ping()`.
6. **Frame times:** pass `0, 0` unless every device has `info.has_pts`; otherwise
   compute one pair per frame with `ctx.frame_times(lead_ns)` and give every device the
   same pair.
7. **Errors** are `pyshieldnet.errors.SncError` subclasses (`ETimeout`, `EAdmission`,
   `ESessionDead`, ...); `EDevice.ack` holds the device's answer. Closed objects and
   a wrong key or `device_id` length raise `ValueError`; a bad frame length raises
   `EArg`.
8. **No automatic reconnect.** After `ESessionDead` (or the `SNC_EV_SESSION_DEAD`
   event), call `dev.reconnect()`; retry on `EAdmission` and `EIO` with a pause.
9. **Threads:** any call from any thread. Event callbacks and emulator handlers run on
   library threads: no blocking calls there (`EDeadlk`) and no `close()`, `start()` or
   `stop()` (`RuntimeError`). With asyncio, use `asyncio.to_thread`. After `fork()`,
   the child needs a new `Context`.
10. **Same host:** connecting to an address of this machine (the emulator) needs
    `same_host=True`, and the emulator needs `source_check=False`. Loopback is refused;
    bind the emulator to `local_ipv4()[0]`.

## Changing pyshieldnet

```sh
# libshieldnet, libshieldnet-client and shieldnet-protocol cloned next to this repo
ci/build-libsodium.sh                       # libsodium into ~/.local
pip install -e '.[test]'
PYSHIELDNET_REQUIRE_NET=1 pytest            # all must pass
pip install -r docs/requirements.txt && mkdocs build --strict
```

- `build_ffi.py` holds the cffi declarations (`CDEF`); they must match the C headers
  (API mode checks them at compile time). The package wraps every public `snc_*`
  function: wrap a new one in `client.py`, with a docstring, a test and a line in
  `docs/client.md`.
- The extension exports only `PyInit__native` (`csrc/native.map`;
  `tests/test_build.py` checks it).
- C-to-Python callbacks (`@ffi.def_extern`) catch `BaseException` and pass it to
  `_report`, and mark the thread with `_tls.in_callback`.
- Every public class and function has a docstring; the API reference is generated
  from them. Documentation is short and friendly; code in `README.md` and `docs/`
  must run as written (check it against the emulator).
- New C and example files start with an SPDX line, as the existing ones do:
  `/* SPDX-License-Identifier: Apache-2.0 */` or `# SPDX-License-Identifier: Apache-2.0`.
- Record user-visible changes under `## Unreleased` in `CHANGELOG.md`. Releases:
  `docs/releasing.md`. Commit messages: `pyshieldnet: <what changed>`.
