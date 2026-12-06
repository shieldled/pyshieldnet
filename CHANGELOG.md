# Changelog

## [1.1.0] - 2026-12-06

Built on libshieldnet 1.1.0 and libshieldnet-client 1.0.2.

### Changed

- `Context.discover()` finds devices of every family, the ESP32-S3 reference board
  (`_sled_s3._udp`) among them: built on a libshieldnet-client that enumerates the
  service types on the network and browses every `_sled_<family>._udp` one, as the
  specification now asks. Before, it browsed a fixed list, and finding the board
  needed `discover_services(["_sled_s3._udp"])`.

## [1.0.0] - 2026-12-05

First release. Built on libshieldnet 1.1.0 and libshieldnet-client 1.0.1.

### Added

- `pyshieldnet._native`: one CFFI (API mode) extension that compiles
  libshieldnet-client and libshieldnet (client and device roles) from sibling
  checkouts, or from the copies an sdist carries under `third_party/`. Only
  `PyInit__native` is exported; every C symbol, including a
  statically linked libsodium, is local to the extension.
- `pyshieldnet.client`: `Context` and `Device` wrap every public `snc_*` function
  (discovery, including `discover_services` for application-defined service types,
  connect, reconnect, queries, brightness, fps, mode, power, NTP,
  pixel frames, raw requests, `has_capability`, `Status.ext`),
  with `SncError` subclasses in `pyshieldnet.errors`. `close()` waits for calls
  already inside C, refuses from callback threads, and an `atexit` hook and a fork
  handler close or disown contexts.
- `pyshieldnet.kdf`: `derive_kdev`, `provision_kdev` (wipes the caller's PSK
  buffer), and the AEAD primitives `encrypt` / `decrypt`.
- `pyshieldnet.device`: `DeviceEmulator` runs a real libshieldnet device (admission,
  session, command core) whose ops are a Python `DeviceHandler`, on the host's own
  IPv4 address. A PTS frame's `Frame` carries its `frame_number`.
- Build: libsodium (1.0.22 in the release wheels, `ci/build-libsodium.sh`) is linked
  statically by default; `PYSHIELDNET_SODIUM=shared`
  links it dynamically. uv
  cache keys cover every C source and header, including the sibling checkouts.
- Tests: client, KDF (protocol vectors), emulator integration, lifecycle (exit
  order, fork, finalizer threads) and thread-concurrency tests; per-test timeout;
  a non-empty `PYSHIELDNET_REQUIRE_NET` turns network skips into failures.
- Examples: `discover.py`, `info.py` and `fill.py` (ports of libshieldnet-client's
  examples), `emulate.py` (an emulated device on this host) and `loopback.py` (client
  and emulator in one process, no hardware needed).
- CI (GitHub Actions): the suite on Python 3.10 to 3.14 and 3.14t, static and shared
  libsodium, and the loopback example, against the public libshieldnet,
  libshieldnet-client and shieldnet-protocol release tags; an sdist that carries the
  two libraries' sources; manylinux x86_64 and aarch64 wheels built from it with
  cibuildwheel and tested; and, on a `v*` tag, publication to PyPI through trusted
  publishing.
- Documentation: docstrings on every public class and function; `docs/` covers
  building, the client, keys, the device emulator, testing and releasing; a MkDocs
  site with an API reference generated from the docstrings, published to GitHub Pages
  (https://shieldled.github.io/pyshieldnet/) by `.github/workflows/docs.yml`.
- Free-threaded CPython 3.14t: importing pyshieldnet keeps the GIL disabled, and
  the suite passes with `PYTHON_GIL=0`.

### Fixed (before the first release)

- An emulator's finalizer no longer stops the emulator synchronously on a client
  I/O thread, on another emulator's agent thread, or after an event callback that
  held its last reference is released; the stop is handed to a background thread.
- From an emulator handler, `Context.close()`, `Device.close()`,
  `DeviceEmulator.start()` and `stop()` raise `RuntimeError` instead of being able to
  deadlock against the client's I/O thread.
