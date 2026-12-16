# Client

Everything you need to talk to ShieldNet devices lives in `pyshieldnet.client`. Every
method is listed in the [API reference](api.md#pyshieldnet.client).

## The basics

```python
from pyshieldnet.client import Context

device_id = bytes.fromhex("aabbccddeeff0000")   # your device's ID
psk = bytearray(32)                             # your device's key
with open("psk.bin", "rb", buffering=0) as f:
    if f.readinto(psk) != 32:
        raise ValueError("psk.bin must hold 32 bytes")

with Context() as ctx:
    try:
        dev = ctx.connect("192.168.1.50", 7000, device_id, psk)
    finally:
        psk[:] = bytes(len(psk))                # forget the key

    with dev:
        info = dev.get_device_info()
        if info.has_pixel:
            if dev.get_mode()[0] != 1:
                dev.set_mode(1)                 # pixel mode
            nb, na = (0, 0)
            if info.has_pts:                    # show it 1/30 s from now
                nb, na = ctx.frame_times(1_000_000_000 // 30)
            px = bytes(info.strips * info.leds * 4)  # every LED off
            dev.push_frame(1, px, nb, na)
```

A `Context` is your connection to the network; one is enough for any number of
devices. Always close it, or use `with` as above.

## Find devices

```python
found = ctx.discover(3000)      # look for 3 seconds
```

Each result has the device's address, port and name. Turn the name into a device ID
with `device_id_from_instance(f.instance)`. Building your own kind of device? Use
`ctx.discover_services(["_mydevice._udp"])` to look for it instead.

Finding nothing? Check your firewall. Devices answer straight back to the port the
search was sent from, and a firewall that drops incoming traffic by default (such as
`ufw`) throws those answers away. With `ufw`, allow answers from your network:

```sh
sudo ufw allow in on eth0 from 192.168.1.0/24 port 5353 proto udp
```

Use your own interface and network in place of `eth0` and `192.168.1.0/24`.

## Connect

`ctx.connect(addr, port, device_id, psk)` returns a `Device`. The key is the device's
32-byte key. Connecting to something on your own machine, like the
[emulator](device-emulator.md)? Add `same_host=True`.

If the connection drops, `dev.reconnect()` gets it back. Set pixel mode again
afterwards.

## Send pixels

1. Switch to pixel mode once: `dev.set_mode(1)`.
2. Send frames with `dev.push_frame(number, pixels)`. Each LED takes 4 bytes.

`push_frame` never waits. It returns `False` if the previous frame is still on its
way; just skip that frame. To keep several devices in sync, pass the same
`ctx.frame_times(...)` to each.

## Control a device

| To | Call |
|---|---|
| dim or brighten (0 to 255) | `dev.set_brightness(128)` |
| set the frame rate | `dev.set_fps(30)` |
| turn the output on or off | `dev.power_on()`, `dev.power_off()` |
| check it's alive | `dev.ping()` |
| see what it can do | `dev.get_device_info()`, `dev.has_capability("pts")` |
| see how it's doing | `dev.get_status()`, `dev.get_mode()` |
| set its time server | `dev.set_ntp_server(4, bytes([192, 168, 1, 1]), 123)` |

Commands return the device's answer (an `Ack`). For custom commands, use
`dev.request(...)`.

## When things go wrong

Problems raise exceptions from `pyshieldnet.errors`, all based on `SncError`:

- `ETimeout`: the device didn't answer in time.
- `EAdmission`: the device didn't accept you. Check the key and device ID.
- `ESessionDead`: the connection dropped. Call `dev.reconnect()`.
- `EDevice`: the device said no. Its answer is in `.ack`.

The [API reference](api.md#pyshieldnet.errors) lists the rest.

## Threads and asyncio

- Every call can be used from any thread.
- Event callbacks (`dev.set_event_cb`) run on a background thread. Keep them short,
  don't make blocking calls from them, and don't close anything from them.
- Close your `Context` when you're done. Don't rely on garbage collection.
- With asyncio, run calls in `asyncio.to_thread(...)`.
- After `fork()`, the child process needs a new `Context`.
- `close()` waits for any calls still running to finish.
