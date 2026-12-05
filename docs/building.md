# Building

Most people never need this: `pip install pyshieldnet` gets a ready-made wheel. Read
on if pip builds from source on your machine, or if you're working on pyshieldnet.

## What you need

- A C compiler and `pkg-config`.
- libsodium 1.0.19 or newer. Many distributions ship an older one, so use
  `ci/build-libsodium.sh`, which puts 1.0.22 in `~/.local`.
- To build from a clone: [libshieldnet](https://github.com/shieldled/libshieldnet) and
  [libshieldnet-client](https://github.com/shieldled/libshieldnet-client) cloned next
  to it. (The source package from PyPI already includes them.)

Then:

```sh
pip install ./pyshieldnet
```

## Settings

| Variable | Default | What it does |
|---|---|---|
| `SHIELDNET_DIR` | `../libshieldnet` | where libshieldnet is |
| `SHIELDNET_CLIENT_DIR` | `../libshieldnet-client` | where libshieldnet-client is |
| `PYSHIELDNET_SODIUM` | `static` | `shared` uses your system's libsodium instead of building it in |
| `PKG_CONFIG_PATH` | | where to look for libsodium first |

## Good to know

- Changed the C code or a setting? Delete `build/` (or pass `--reinstall-package`) so
  it rebuilds.
- libsodium is built into pyshieldnet. After a libsodium update, rebuild pyshieldnet
  to pick it up.
- Built-in libsodium never clashes with another copy in the same program, like PyNaCl's.
- Free-threaded Python (3.14t) is supported and keeps the GIL off.
- `uv build --sdist` makes a source package that includes the two libraries, so it
  builds anywhere without them.
