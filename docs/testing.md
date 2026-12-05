# Testing

```sh
pip install -e '.[test]'
pytest
```

Most tests start a pretend device on your network address, so you need one besides
`127.0.0.1`; without it they're skipped. Set `PYSHIELDNET_REQUIRE_NET=1` to make
that an error instead (CI does). Clone
[shieldnet-protocol](https://github.com/shieldled/shieldnet-protocol) next to this
folder (or set `SHIELDNET_PROTOCOL_DIR`) to check the encryption against the
protocol's test values too.

## Free-threaded Python

```sh
uv venv --python 3.14t .venv-ft
uv pip install --python .venv-ft/bin/python -e '.[test]'
PYTHON_GIL=0 .venv-ft/bin/pytest
```

A few tests skip there on purpose.

## CI

Every push runs the tests on Python 3.10 to 3.14 and 3.14t, and builds the source
package and the wheels for x86_64 and ARM64, testing each wheel. Tagging a release
publishes them to PyPI (see [Releasing](releasing.md)).

CI uses fixed versions of libshieldnet, libshieldnet-client and shieldnet-protocol,
set at the top of `.github/workflows/ci.yml`.
