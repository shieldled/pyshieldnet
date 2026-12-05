# SPDX-License-Identifier: Apache-2.0
"""Fill N devices with one solid colour for a number of seconds, using the same frame
times for every device in each frame.
usage: SHIELDNET_PSK_FILE=<file> python fill.py [--same-host] <rrggbb> <seconds>
       <ipv4:port:device-id-hex-16>...

One PSK (the file's) is used for every device. Pixels are R,G,B,W bytes. Every device
is connected and checked first (frame fits, output enabled); only then is any device
switched to PIXEL mode. On exit each switched device is put back to the mode it was in."""
import sys
import time

from common import context, die, ipv4, load_psk, number, port, unhex, wipe
from pyshieldnet.errors import SncError

FPS = 30
MAX_DEV = 16
USAGE = ("usage: SHIELDNET_PSK_FILE=<file> {} [--same-host] <rrggbb> <seconds> "
         "<ipv4:port:id16>... (max {})")


def parse_spec(spec):
    parts = spec.split(":")
    if len(parts) != 3:
        die(f"bad device '{spec}': want ipv4:port:device-id-hex-16")
    return ipv4(parts[0]), port(parts[1]), unhex(parts[2], 8, "device id")


class Failed(Exception):
    pass


def call(stage, addr, fn, *args):
    """fn(*args), turning an SncError into Failed naming the stage and the device."""
    try:
        return fn(*args)
    except SncError as e:
        raise Failed(f"{stage} {addr}: {e}") from None


def run(ctx, specs, colour, secs, psk, same_host):
    devs = []  # [addr, Device, pixels, has_pixel, has_pts, prev_mode, switched]
    try:
        # Pass 1: connect and check every device. Nothing is changed on any device.
        try:
            for addr, prt, did in specs:
                try:
                    dev = ctx.connect(addr, prt, did, psk, same_host=same_host)
                except SncError as e:
                    hint = " (a device on this host needs --same-host)" \
                        if not same_host and e.code == -1 else ""
                    raise Failed(f"connect {addr}: {e}{hint}") from None
                d = [addr, dev, b"", False, False, 0, False]
                devs.append(d)
                info = call("info", addr, dev.get_device_info, 5000)
                n = info.strips * info.leds * 4  # stride is always 4 bytes, whatever bpp says
                cap = call("frame limit", addr, dev.frame_max_len)
                if n == 0 or n > cap:
                    raise Failed(f"{addr}: a full frame of {info.strips} x {info.leds} LEDs does "
                                 f"not fit (needs {n} bytes of pixels, limit {cap}); device "
                                 "left untouched")
                st = call("status", addr, dev.get_status, 5000)
                if not st.output_enabled:
                    raise Failed(f"{addr}: output is not enabled (Art-Net may have taken over); "
                                 "device left untouched")
                d[2] = (colour + b"\0") * (n // 4)
                d[3], d[4], d[5] = info.has_pixel, info.has_pts, st.mode
        finally:
            wipe(psk)

        # Pass 2: the device drops frames outside PIXEL mode.
        for d in devs:
            if d[3] and d[5] != 1:
                call("set mode", d[0], d[1].set_mode, 1, 5000)
                d[6] = True

        # A display that mixes devices with and without pts sends 0/0 to every device.
        # With every device advertising pts this assumes the host clock is NTP-synced; a
        # sender whose clock is not synced must send 0/0.
        all_pts = all(d[4] for d in devs)
        frame_no, stamped = 0, False
        for _ in range(secs * FPS):
            # A display drops a frame for every device or for none.
            if not any(call("frame", d[0], d[1].frame_busy) for d in devs):
                nb = na = 0
                if all_pts:
                    try:
                        nb, na = ctx.frame_times(1_000_000_000 // FPS)
                    except SncError:
                        nb = na = 0
                for d in devs:
                    if not call("push", d[0], d[1].push_frame, frame_no, d[2], nb, na):
                        raise Failed(f"push {d[0]}: mailbox busy")
                stamped = nb != 0
                frame_no += 1
            time.sleep(1 / FPS)

        # A sender that stops repeats its last frame with both timestamps 0. Errors here
        # are ignored: the fill itself is done.
        if frame_no and stamped:
            for d in devs:
                for _ in range(40):
                    try:
                        if d[1].push_frame(frame_no, d[2], 0, 0):
                            break
                    except SncError:
                        break
                    time.sleep(0.005)
            # The repeat only reaches the send queue; the ping's ACK follows it.
            for d in devs:
                try:
                    for _ in range(40):
                        if not d[1].frame_busy():
                            break
                        time.sleep(0.005)
                    d[1].ping(500)
                except SncError:
                    pass
    finally:
        for d in devs:
            if d[6]:
                try:
                    d[1].set_mode(d[5], 2000)
                except SncError as e:
                    print(f"restore mode {d[0]}: {e}", file=sys.stderr)
            d[1].close()


def main(argv):
    args = argv[1:]
    same_host = "--same-host" in args
    args = [a for a in args if a != "--same-host"]
    if len(args) < 3 or len(args) - 2 > MAX_DEV:
        die(USAGE.format(argv[0], MAX_DEV))
    colour = unhex(args[0], 3, "colour")
    secs = number(args[1], 1, 3600, "seconds")
    specs = [parse_spec(s) for s in args[2:]]
    psk = load_psk()
    try:
        with context() as ctx:
            run(ctx, specs, colour, secs, psk, same_host)
    except Failed as e:
        die(str(e), 1)
    except KeyboardInterrupt:
        sys.exit(130)  # every switched device has had its mode restored
    finally:
        wipe(psk)


if __name__ == "__main__":
    main(sys.argv)
