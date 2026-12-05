# Releasing

Releases go to [PyPI](https://pypi.org/project/pyshieldnet/) automatically when you
push a version tag. Nobody uploads anything by hand.

## Before the first release

1. On PyPI, add a trusted publisher for `pyshieldnet`: owner `shieldled`, repository
   `pyshieldnet`, workflow `ci.yml`, environment `pypi`.
2. On GitHub, create an environment called `pypi`. Requiring a reviewer is a good idea.
3. Make the repository public (the ARM64 builds and the docs site need it), and set
   Settings → Pages → Source to "GitHub Actions".

## Making a release

1. In `CHANGELOG.md`, rename `## Unreleased` to `## [1.2.3] - 2027-01-31`.
2. In `pyproject.toml`, set `version = "1.2.3"`.
3. Check the build locally:

   ```sh
   uv build --sdist -o dist
   uv build --wheel -o dist dist/pyshieldnet-1.2.3.tar.gz
   ```

4. Merge to `master` and wait for CI to go green.
5. Tag and push:

   ```sh
   git tag -a v1.2.3 -m "pyshieldnet 1.2.3"
   git push origin v1.2.3
   ```

6. Approve the `pypi` deployment if asked, then check the PyPI page.

The tag must match the version in `pyproject.toml`, or CI stops. PyPI never accepts
the same version twice, so fix a bad release with a new version.

## Updating the C libraries

1. Read their changelogs for anything that breaks, and update `build_ffi.py` and
   `csrc/` to match. New functions should be wrapped: pyshieldnet covers them all.
2. Run the tests against the new versions.
3. In `.github/workflows/ci.yml`, update the three `*_REF` commits together.
4. Update the version numbers in `README.md` and `tests/test_build.py`.

## Updating libsodium

1. Download the new release and its `.minisig` from
   [libsodium.org](https://download.libsodium.org/libsodium/releases/), and check the
   signature: `minisign -Vm <file> -P RWQf6LRCGA9i53mlYecO4IzT51TGPpvWucNSCh1CBM0QTaLn73Y7GFO3`.
2. Put the new version and checksum in `ci/build-libsodium.sh`.
3. Update the version in `README.md`, and the years in `LICENSE` and `NOTICE` if
   libsodium's license changed.
