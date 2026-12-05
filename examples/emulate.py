# SPDX-License-Identifier: Apache-2.0
"""Run an emulated ShieldLED device on this host and print what clients send it.
usage: SHIELDNET_PSK_FILE=<file> python emulate.py <device-id-hex-16> [<ipv4> [<port>]]

Binds the first non-loopback IPv4 address (or <ipv4>) and an ephemeral port (or
<port>). Clients on this host must connect with same_host=True (info.py and fill.py:
--same-host). Stop with Ctrl-C."""
import sys
import threading

import ipaddress

from common import die, ipv4, load_psk, port, unhex, wipe
from pyshieldnet.device import DeviceEmulator, DeviceHandler, Geometry, local_ipv4


class Printer(DeviceHandler):
    """Runs on the emulator's agent thread: keep each method quick."""

    def publish_pixel_frame(self, frame):
        if self.frame_count % 30 == 0:  # print one frame in 30
            print(f"frame {self.frame_count}: {len(frame.pixels)} bytes, first pixel "
                  f"{frame.pixels[:4].hex()}, not_before_ns {frame.not_before_ns}", flush=True)
        return super().publish_pixel_frame(frame)

    def set_mode(self, wire_mode):
        print(f"set_mode {wire_mode}", flush=True)
        return super().set_mode(wire_mode)

    def set_brightness(self, value):
        print(f"set_brightness {value}", flush=True)
        super().set_brightness(value)


def main(argv):
    if not 2 <= len(argv) <= 4:
        die(f"usage: SHIELDNET_PSK_FILE=<file> {argv[0]} <device-id-hex-16> [<ipv4> [<port>]]")
    device_id = unhex(argv[1], 8, "device id")
    if len(argv) >= 3:
        bind = ipv4(argv[2])
        a = ipaddress.IPv4Address(bind)
        if a.is_unspecified or a.is_loopback:
            die("bad address: want an interface address (clients refuse loopback and 0.0.0.0)")
    else:
        addrs = local_ipv4()
        if not addrs:
            die("no non-loopback IPv4 address on this host", 1)
        bind = addrs[0]
    prt = port(argv[3]) if len(argv) == 4 else 0
    psk = load_psk()
    try:
        emu = DeviceEmulator(Printer(Geometry(strips=2, leds=60)), device_id, psk, bind=bind,
                             port=prt, source_check=False)
    finally:
        wipe(psk)
    try:
        emu.start()
    except OSError as e:
        die(f"bind {bind}:{prt}: {e.strerror or e}", 1)
    try:
        print(f"listening on {bind}:{emu.port}, device id {device_id.hex()}", flush=True)
        print(f"try: python info.py --same-host {bind} {emu.port} {device_id.hex()}", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        emu.stop()


if __name__ == "__main__":
    main(sys.argv)
