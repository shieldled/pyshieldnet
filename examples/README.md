# Examples

Ready-to-run scripts. Install pyshieldnet, then run them from the `examples` folder.

| Script | What it does |
|---|---|
| `loopback.py` | a pretend device and a client in one go: the quickest way to check everything works |
| `discover.py [ms]` | lists the devices on your network |
| `info.py [--same-host] <ip> <port> <device-id>` | shows what a device is and how it's doing |
| `fill.py [--same-host] <rrggbb> <seconds> <ip:port:device-id>...` | lights up to 16 devices in one colour, in sync |
| `emulate.py <device-id> [<ip> [<port>]]` | runs a pretend device and prints what it receives (Ctrl-C to stop) |

Try two of them together, no hardware needed:

```sh
openssl rand -hex 32 > key.hex && chmod 600 key.hex
SHIELDNET_PSK_FILE=key.hex python emulate.py 0011223344556677
# in another terminal, with the address and port it printed:
SHIELDNET_PSK_FILE=key.hex python fill.py --same-host ff0000 5 192.168.1.20:40000:0011223344556677
```

`--same-host` is only for devices on your own machine, like `emulate.py`.

## The key file

The scripts that connect read the device's key from the file named by
`SHIELDNET_PSK_FILE`: 64 hex characters, like the one `openssl` made above.

- Keep it private (`chmod 600`); the scripts warn you if it isn't.
- Use your own key, never one from documentation.
- The scripts wipe the key from memory once they've connected. See [Keys](../docs/keys.md).
