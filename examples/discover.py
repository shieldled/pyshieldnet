# SPDX-License-Identifier: Apache-2.0
"""List ShieldLED devices found by mDNS.
usage: python discover.py [timeout_ms]   (default 3000)"""
import sys

from common import context, die, esc, number
from pyshieldnet.client import device_id_from_instance
from pyshieldnet.errors import SncError


def main(argv):
    if len(argv) > 2:
        die(f"usage: {argv[0]} [timeout_ms 1..600000]")
    timeout = number(argv[1], 1, 600000, "timeout_ms") if len(argv) == 2 else 3000
    with context() as ctx:
        try:
            found = ctx.discover(timeout)
        except SncError as e:
            die(f"discover: {e}", 1)
    for f in found:
        try:
            did = device_id_from_instance(f.instance).hex()
        except SncError:
            did = "-"
        print(f"{esc(f.instance)}\t{f.addr}:{f.port}\tid={did}\tif={esc(f.ifname)}"
              f"\tlabel={esc(f.label)}\tcaps={esc(f.caps)}")


if __name__ == "__main__":
    main(sys.argv)
