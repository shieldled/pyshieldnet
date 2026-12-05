# SPDX-License-Identifier: Apache-2.0
"""Client and emulated device in one process, with no hardware and no PSK file: a
smoke test of the whole stack. Needs a non-loopback IPv4 address on this host.
usage: python loopback.py"""
import secrets
import sys
import time

from pyshieldnet import kdf
from pyshieldnet.client import Context, version
from pyshieldnet.device import DeviceEmulator, DeviceHandler, local_ipv4
from pyshieldnet.errors import SncError


def main():
    addrs = local_ipv4()
    if not addrs:
        sys.exit("no non-loopback IPv4 address on this host")
    device_id = secrets.token_bytes(8)
    psk = bytearray(secrets.token_bytes(32))  # throwaway key; token_bytes keeps a copy
    handler = DeviceHandler()
    emu = DeviceEmulator(handler, device_id, psk, bind=addrs[0], source_check=False)
    with emu, Context() as ctx:
        print(f"libshieldnet-client {version()}; emulator on {addrs[0]}:{emu.port}")
        dev = ctx.connect(addrs[0], emu.port, device_id, psk, same_host=True)
        k_dev = kdf.provision_kdev(psk, device_id)  # what the device derived; wipes psk
        print(f"k_dev derived ({len(k_dev)} bytes); psk buffer wiped: {not any(psk)}")
        with dev:
            info = dev.get_device_info()
            print(f"device: {info.strips} strips x {info.leds} leds, caps {info.caps!r}")
            dev.ping()
            dev.set_brightness(128)
            dev.set_mode(1)
            px = bytes([255, 0, 0, 0]) * (info.strips * info.leds)
            for n in range(5):
                while not dev.push_frame(n, px):
                    time.sleep(0.005)
            deadline = time.monotonic() + 2
            while handler.frame_count < 5 and time.monotonic() < deadline:
                time.sleep(0.01)
            st = dev.get_status()
            print(f"device saw {handler.frame_count} frames; status: mode {st.mode}, "
                  f"brightness {st.brightness}")
    ok = handler.frame_count == 5 and handler.brightness == 128
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SncError as e:
        sys.exit(f"error: {e}")
