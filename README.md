# pyshieldnet

[![Documentation](https://img.shields.io/badge/docs-shieldled.github.io%2Fpyshieldnet-blue.svg)](https://shieldled.github.io/pyshieldnet/)
[![CI](https://github.com/shieldled/pyshieldnet/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/shieldled/pyshieldnet/actions/workflows/ci.yml)
[![Docs](https://github.com/shieldled/pyshieldnet/actions/workflows/docs.yml/badge.svg?branch=master)](https://github.com/shieldled/pyshieldnet/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/pyshieldnet.svg)](https://pypi.org/project/pyshieldnet/)
[![Python 3.10-3.14 | 3.14t](https://img.shields.io/badge/python-3.10%E2%80%933.14%20%7C%203.14t-blue.svg)](https://pypi.org/project/pyshieldnet/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/shieldled/pyshieldnet/blob/master/LICENSE)
[![Platform: Linux](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](#install)

Control ShieldNet devices from Python: find them on your network, connect, and send
them colours.

**[Read the documentation](https://shieldled.github.io/pyshieldnet/)**

- **Talk to devices**: discover, connect, change brightness and mode, stream pixels.
- **No hardware? No problem**: a built-in emulated device for trying things out and
  for tests.
- **Just works**: one `pip install`, nothing else to set up on Linux.

## Install

```sh
pip install pyshieldnet
```

Works on Linux (x86_64 and ARM64) with Python 3.10 or newer. On other Linux machines
pip builds it from source; see [Building](https://shieldled.github.io/pyshieldnet/building/).

## Try it

This runs a pretend device and talks to it, all on your machine:

```python
import secrets
import time

from pyshieldnet.client import Context
from pyshieldnet.device import DeviceEmulator, DeviceHandler, local_ipv4

addr = local_ipv4()[0]
device_id = secrets.token_bytes(8)
psk = bytearray(secrets.token_bytes(32))        # a throwaway key

handler = DeviceHandler()                       # records what arrives
emu = DeviceEmulator(handler, device_id, psk, bind=addr, source_check=False)
with emu, Context() as ctx:
    with ctx.connect(addr, emu.port, device_id, psk, same_host=True) as dev:
        info = dev.get_device_info()
        print(f"{info.strips} strips x {info.leds} LEDs, caps {info.caps!r}")
        dev.set_mode(1)                         # PIXEL mode
        red = bytes([255, 0, 0, 0])             # 4 bytes per pixel
        dev.push_frame(1, red * (info.strips * info.leds))
        for _ in range(100):                    # frames arrive asynchronously
            if handler.frames:
                break
            time.sleep(0.01)
        print(f"the device received frame {handler.frames[-1].frame_number}: "
              f"{len(handler.frames[-1].pixels) // 4} pixels")
```

## Use a real device

You need the device's 32-byte key in a file (here `psk.bin`):

```python
from pyshieldnet.client import Context, device_id_from_instance

with open("psk.bin", "rb", buffering=0) as f:   # into a wipeable buffer
    psk = bytearray(32)
    if f.readinto(psk) != 32:
        raise ValueError("psk.bin must hold 32 bytes")

with Context() as ctx:
    found = ctx.discover(3000)                  # browses mDNS for 3 s
    for f in found:
        print(f.instance, f.addr, f.port, f.label)

    d = found[0]
    try:
        device_id = device_id_from_instance(d.instance)
        dev = ctx.connect(d.addr, d.port, device_id, psk)
    finally:
        psk[:] = bytes(32)                      # wipe your own copy
    with dev:
        info = dev.get_device_info()            # cached from the handshake
        if info.has_pixel:                      # else it refuses frames
            if dev.get_mode()[0] != 1:
                dev.set_mode(1)                 # PIXEL; again after reconnect()
            px = bytes(info.strips * info.leds * 4)  # 4 B per pixel: off
            dev.push_frame(1, px)               # False when the mailbox is busy
```

Something went wrong? Errors are exceptions from `pyshieldnet.errors`, such as
`ETimeout`. Using threads or asyncio? Read the
[few rules](https://shieldled.github.io/pyshieldnet/client/#threads-and-asyncio) first.

## Learn more

- [Client guide](https://shieldled.github.io/pyshieldnet/client/): everything you can do
  with a device
- [Device emulator](https://shieldled.github.io/pyshieldnet/device-emulator/): fake
  devices for testing
- [Keys](https://shieldled.github.io/pyshieldnet/keys/): handling device keys safely
- [Examples](https://shieldled.github.io/pyshieldnet/examples/): ready-to-run scripts
- [API reference](https://shieldled.github.io/pyshieldnet/api/): every class and
  function
- [Changelog](https://shieldled.github.io/pyshieldnet/changelog/)

## For AI assistants

- [AGENTS.md](https://github.com/shieldled/pyshieldnet/blob/master/AGENTS.md) gives
  coding agents (Claude Code, Codex, Cursor, Copilot and others) the rules for using
  and changing pyshieldnet.
- The docs site has
  [llms.txt](https://shieldled.github.io/pyshieldnet/llms.txt), an index for LLMs, and
  [llms-full.txt](https://shieldled.github.io/pyshieldnet/llms-full.txt), all the docs
  in one file to attach to a chat.

## Building from source

```sh
git clone https://github.com/shieldled/pyshieldnet
git clone https://github.com/shieldled/libshieldnet
git clone https://github.com/shieldled/libshieldnet-client
git clone https://github.com/shieldled/shieldnet-protocol   # test vectors
pyshieldnet/ci/build-libsodium.sh               # libsodium 1.0.22 into ~/.local
cd pyshieldnet
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test]' && pytest
```

More in [Building](https://shieldled.github.io/pyshieldnet/building/),
[Testing](https://shieldled.github.io/pyshieldnet/testing/) and
[Releasing](https://shieldled.github.io/pyshieldnet/releasing/).

## License

Apache 2.0, Copyright (c) 2025-2026 BlackShield LDA. See
[LICENSE](https://github.com/shieldled/pyshieldnet/blob/master/LICENSE).

pyshieldnet also includes these open-source projects:

| Project | License |
|---|---|
| [libshieldnet-client](https://github.com/shieldled/libshieldnet-client) 1.0.1 | Apache 2.0 |
| [libshieldnet](https://github.com/shieldled/libshieldnet) 1.1.0 | Apache 2.0 |
| [libsodium](https://libsodium.org) 1.0.22 | ISC |
| [LZ4](https://github.com/lz4/lz4) 1.10.0 | BSD 2-Clause |
| [KCP](https://github.com/skywind3000/kcp) (modified) | MIT |
| [mdns](https://github.com/mjansson/mdns) | Unlicense (public domain) |

Sharing a wheel? Keep its `LICENSE` and `NOTICE` files with it (every wheel already
includes them). [NOTICE](https://github.com/shieldled/pyshieldnet/blob/master/NOTICE)
has the full credits.
