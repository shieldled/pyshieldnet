# Keys

Every device has a secret 32-byte key, shared with whoever controls it. You pass it to
`connect()` and `DeviceEmulator()`; they take care of the rest. `pyshieldnet.kdf` is
for when you need the key's details yourself, like when setting up devices.

```python
from pyshieldnet import kdf

device_id = bytes.fromhex("aabbccddeeff0000")   # your device's ID
psk = bytearray(32)                             # your device's key
with open("psk.bin", "rb", buffering=0) as f:
    if f.readinto(psk) != 32:
        raise ValueError("psk.bin must hold 32 bytes")

k_dev = kdf.derive_kdev(psk, device_id)          # the device's own key
k_dev = kdf.provision_kdev(psk, device_id)       # the same, then forgets psk
```

| Function | Does |
|---|---|
| `derive_kdev(psk, device_id)` | works out the key the device itself uses |
| `provision_kdev(psk, device_id)` | the same, then wipes `psk` |
| `encrypt(key, nonce, data)`, `decrypt(...)` | the protocol's encryption, for tools and tests |

## Keeping keys safe

- Read keys into a `bytearray` (as above) and wipe it when you're done:
  `psk[:] = bytes(32)`.
- Keep key files private: `chmod 600 psk.bin`.
- Make a new key with `openssl rand -hex 32`. Never reuse a key from documentation or
  examples.
- Python can't wipe `bytes` objects, so avoid turning keys into them.
