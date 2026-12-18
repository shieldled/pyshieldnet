# Security policy

pyshieldnet talks an authenticated, encrypted protocol to devices on the network
and handles a ShieldNet installation's PSK, so we treat a weakness in it as a
security issue. Thank you for reporting one responsibly.

## Reporting a vulnerability

**Do not open a public issue, pull request or discussion for a vulnerability.**
Report it privately through GitHub's private vulnerability reporting: open the
repository's **Security** tab and choose **Report a vulnerability**. Only the
maintainers see the report, and we can discuss it, prepare a fix and publish an
advisory there before the details become public.

Please include:

- the affected version (release tag, PyPI version or commit) and the module or file;
- what an attacker can do, and from where (on the network without the PSK, as
  a device answering the client, as an admitted controller of the emulator, ...);
- the steps, input or proof of concept that reproduces it;
- the impact as you understand it, and any fix you suggest.

We aim to acknowledge a report within a few working days, to keep you informed
while we investigate and fix it, and to credit you in the advisory unless you
prefer otherwise. Please give us a reasonable time to release a fix before
disclosing the issue publicly.

## Scope

In scope: the code in this repository, in particular

- the bindings to libshieldnet-client: how arguments, buffers and errors cross
  between Python and C, and key material left in Python or C memory;
- how answers from a device are parsed and checked, discovery results included;
- the emulated device (`pyshieldnet.device`), as far as it is documented for
  use outside tests;
- the wheels and source distributions published from this repository.

Out of scope:

- weaknesses in libshieldnet-client or libshieldnet, which are reported to
  [libshieldnet-client](https://github.com/shieldled/libshieldnet-client) and
  [libshieldnet](https://github.com/shieldled/libshieldnet), and in the protocol
  itself, which are reported to
  [shieldnet-protocol](https://github.com/shieldled/shieldnet-protocol) (report
  them there the same way);
- vulnerabilities in other dependencies, unless this repository uses them
  unsafely (report those upstream);
- options documented as for testing on one machine, such as turning off the
  same-host source check;
- denial of service by flooding the network;
- attacks that need the PSK.

## Supported versions

Security fixes go into the `master` branch and the next release.
