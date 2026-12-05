# Device emulator

`pyshieldnet.device` gives you a pretend device that behaves exactly like a real one
on the network. It's great for trying the client, testing your app, or building a
controller before the hardware arrives. Details are in the
[API reference](api.md#pyshieldnet.device).

```python
from pyshieldnet.device import DeviceEmulator, DeviceHandler, local_ipv4

device_id = bytes.fromhex("aabbccddeeff0000")   # any 8 bytes
psk = bytearray(32)                             # the key clients will use
with open("psk.bin", "rb", buffering=0) as f:
    if f.readinto(psk) != 32:
        raise ValueError("psk.bin must hold 32 bytes")

class Printer(DeviceHandler):
    def publish_pixel_frame(self, frame):
        print(len(frame.pixels), frame.not_before_ns)
        return super().publish_pixel_frame(frame)

with DeviceEmulator(Printer(), device_id, psk, bind=local_ipv4()[0],
                   source_check=False) as emu:
    print(emu.port)
    # client: ctx.connect(local_ipv4()[0], emu.port, device_id, psk, same_host=True)
psk[:] = bytes(32)                              # forget the key
```

## Setting it up

- `bind`: your machine's network address (not `127.0.0.1`). `local_ipv4()` lists them.
- `port`: leave it out to get a free one, then read `emu.port`.
- `source_check=False`: lets a client on the same machine connect (it uses
  `same_host=True`).
- `pixel=False`: a device without LEDs to drive.
- Use `with`, or call `start()` and `stop()`.

## Making it do things

Subclass `DeviceHandler` and override what you need. The default just remembers
everything: `frames`, `brightness`, `mode` and so on, so tests can check them.

| Method | Called when |
|---|---|
| `publish_pixel_frame(frame)` | a frame arrives; return `True` to accept it |
| `set_brightness(value)`, `set_fps(fps)` | the client changes them |
| `set_mode(mode)`, `set_output_enabled(on)` | the client asks; return `0` to say yes |
| `set_ntp_server(...)` | the client names a time server |
| `get_status()` | the client asks how it's doing; return a dict |

Pick the LED layout with `DeviceHandler(Geometry(strips=2, leds=60))`.

## Good to know

- Handler methods run on a background thread. Keep them quick, and use a lock for
  anything your other threads touch too.
- Don't keep a reference to the emulator inside your handler.
- Don't start, stop or close anything from inside a handler, or wait on a client
  call to the same device.
- If a handler raises, the error is printed and the device keeps running.
- The emulator supports pixel mode (mode 1) only.
