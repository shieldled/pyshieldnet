# SPDX-License-Identifier: Apache-2.0
"""Connect to one device and print DEVICE_INFO and STATUS.
usage: SHIELDNET_PSK_FILE=<file> python info.py [--same-host] <ipv4> <port> <device-id-hex-16>

--same-host is needed only for a device on this host (examples/emulate.py)."""
import sys

from common import context, die, esc, ipv4, load_psk, port, unhex, wipe
from pyshieldnet.errors import SncError

USAGE = "usage: SHIELDNET_PSK_FILE=<file> {} [--same-host] <ipv4> <port> <device-id-hex-16>"


def main(argv):
    args = argv[1:]
    same_host = "--same-host" in args
    args = [a for a in args if a != "--same-host"]
    if len(args) != 3:
        die(USAGE.format(argv[0]))
    addr, prt = ipv4(args[0]), port(args[1])
    device_id = unhex(args[2], 8, "device id")
    psk = load_psk()
    with context() as ctx:
        stage = "connect"
        try:
            try:
                dev = ctx.connect(addr, prt, device_id, psk, same_host=same_host)
            finally:
                wipe(psk)
            with dev:
                stage = "device info"
                i = dev.get_device_info(5000)
                print(f"envelope {i.envelope}  strips {i.strips}  leds {i.leds}  bpp {i.bpp}")
                print(f"caps {esc(i.caps)}")
                print(f"pixel {i.has_pixel:d}  pts {i.has_pts:d}"
                      + ("  (caps cut short)" if i.caps_truncated else ""))
                stage = "status"
                s = dev.get_status(5000)
                print(f"mode {s.mode}  output_enabled {s.output_enabled:d}  brightness "
                      f"{s.brightness}  target_fps {s.target_fps}")
                print(f"frames {s.frame_count}  commands {s.command_count}  "
                      f"pixel_frames_dropped {s.pixel_frames_dropped}")
        except SncError as e:
            hint = " (a device on this host needs --same-host)" if stage == "connect" \
                and not same_host and e.code == -1 else ""
            die(f"{stage} {addr}: {e}{hint}", 1)


if __name__ == "__main__":
    main(sys.argv)
