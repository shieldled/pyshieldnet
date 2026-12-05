from pyshieldnet._native import ffi, lib

if lib.sodium_init() < 0:
    raise RuntimeError("libsodium initialisation failed")

_TAG = 16


def _check(name, value, size):
    if len(value) != size:
        raise ValueError(f"{name} must be {size} bytes, got {len(value)}")


def derive_kdev(psk: bytes, device_id: bytes) -> bytes:
    """Return k_dev (32 bytes) for a PSK (32 bytes) and device_id (8 bytes)."""
    _check("psk", psk, 32)
    _check("device_id", device_id, 8)
    psk_c = ffi.new("uint8_t[32]", bytes(psk))
    out = ffi.new("uint8_t[32]")
    try:
        lib.sn_derive_kdev(psk_c, bytes(device_id), out)
        return bytes(ffi.buffer(out, 32))
    finally:
        lib.sodium_memzero(psk_c, 32)
        lib.sodium_memzero(out, 32)


def provision_kdev(psk: bytearray, device_id: bytes) -> bytes:
    """Return k_dev and wipe `psk` in place.

    `psk` must be the caller's own bytearray: a slice (`ba[i:j]`) is a copy, so wiping
    it misses the original. Any other copy of the PSK is the caller's to wipe. The
    returned bytes are immutable and cannot be wiped from Python.
    """
    if not isinstance(psk, bytearray):
        raise TypeError("psk must be a bytearray")
    _check("psk", psk, 32)
    psk_c = ffi.from_buffer("uint8_t[]", psk, require_writable=True)
    try:
        _check("device_id", device_id, 8)
    except ValueError:
        lib.sodium_memzero(psk_c, 32)
        raise
    out = ffi.new("uint8_t[32]")
    try:
        if lib.sn_provision_kdev(psk_c, bytes(device_id), out) != 0:
            raise RuntimeError("sn_provision_kdev failed")
        return bytes(ffi.buffer(out, 32))
    finally:
        lib.sodium_memzero(out, 32)


def encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """XChaCha20-Poly1305 seal; returns ciphertext || 16-byte tag.

    The caller must never reuse a nonce under a key. Protocol nonces are
    0^8 || be64(MessageNum) || 0^8 per direction key, MessageNum 0 being reserved for
    the handshake tag. This is a test/tooling primitive, not a secure channel.
    """
    _check("key", key, 32)
    _check("nonce", nonce, 24)
    plaintext = bytes(plaintext)
    aad = bytes(aad)
    out = ffi.new("uint8_t[]", max(len(plaintext) + _TAG, 1))
    out_len = ffi.new("size_t *")
    try:
        rc = lib.crypto_encrypt(bytes(key), bytes(nonce), plaintext, len(plaintext),
                                aad, len(aad), out, out_len)
        if rc != 0:
            raise RuntimeError("crypto_encrypt failed")
        return bytes(ffi.buffer(out, out_len[0]))
    finally:
        lib.sodium_memzero(out, max(len(plaintext) + _TAG, 1))


def decrypt(key: bytes, nonce: bytes, ciphertext: bytes, aad: bytes = b"") -> bytes:
    """Open ciphertext || tag; raises ValueError("authentication failed") on mismatch.

    The caller must never reuse a nonce under a key (see `encrypt`). This is a
    test/tooling primitive, not a secure channel.
    """
    _check("key", key, 32)
    _check("nonce", nonce, 24)
    if len(ciphertext) < _TAG:
        raise ValueError(f"ciphertext must be at least {_TAG} bytes, got {len(ciphertext)}")
    ciphertext = bytes(ciphertext)
    aad = bytes(aad)
    size = max(len(ciphertext) - _TAG, 1)
    out = ffi.new("uint8_t[]", size)
    out_len = ffi.new("size_t *")
    try:
        rc = lib.crypto_decrypt(bytes(key), bytes(nonce), ciphertext, len(ciphertext),
                                aad, len(aad), out, out_len)
        if rc != 0:
            raise ValueError("authentication failed")
        return bytes(ffi.buffer(out, out_len[0]))
    finally:
        lib.sodium_memzero(out, size)
