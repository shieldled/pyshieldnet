import json
import os
from pathlib import Path

import pytest

from pyshieldnet import kdf

# Copied from shieldnet-protocol/vectors/shieldnet-v1-vectors.json and
# shieldnet-msglayer-vectors.json at 60c5481.
PSK = bytes.fromhex("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
DEVICE_ID = bytes.fromhex("1111111111111111")
PSK2 = bytes.fromhex("a0a1a2a3a4a5a6a7a8a9aaabacadaeafa0a1a2a3a4a5a6a7a8a9aaabacadaeaf")
DEVICE_ID2 = bytes.fromhex("2222222222222222")
K_DEV = bytes.fromhex("9d2dc9b4d9b47262d4a4084266816d2aec487c1696630a361301a89d8fb4ed93")
K_DEV_PSK2 = bytes.fromhex("4cd45f3bd3e64c2e89dba75a0a4e064910741a34d0e828ef9ab348d58d7c1d98")
K_DEV_DEV2 = bytes.fromhex("342d8b5f1a599200d9a22b35b0ccedcc3dc6086fff78166b5feed60b41022921")
MSG_KEY = bytes.fromhex("a0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebf")
MSG_CASES = [
    {
        "name": "plain",
        "nonce": "000000000000000001020304050607080000000000000000",
        "sealed_body": "736869656c646e6574206d657373616765206c6179657220676f6c64656e20766563746f72207061796c6f6164",
        "header_aad": "0000003d0000002d001122330102030405060708",
        "frame": "0000003d0000002d0011223301020304050607087b58b84f53d0efa1f5de1ad8d89965f8e607b3bb04709fe4a6db66913eeef71645a73ed824426e970c6f0328036f481744c2ef6db7ecf447dfc9de0bc8",
    },
    {
        "name": "padded",
        "nonce": "000000000000000000000000000000010000000000000000",
        "sealed_body": "00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000",
        "header_aad": "0000005000000000000000070000000000000001",
        "frame": "0000005000000000000000070000000000000001773071f1efdbefcc1c9913f021189b9c8e3bd104005f6adc780fbe5597954067b37fb8a4fde146ec150354b6c90e5c842044533f85d8a4981794373c0de7eebc15a8e770e299fb7e1ac7d5304da13da0",
    },
    {
        "name": "padded-45",
        "nonce": "000000000000000000000000000000020000000000000000",
        "sealed_body": "736869656c646e6574206d657373616765206c6179657220676f6c64656e20766563746f72207061796c6f616400000000000000000000000000000000000000",
        "header_aad": "000000500000002d000000600000000000000002",
        "frame": "000000500000002d000000600000000000000002b89477c02f655b035beafb9750f331b283d54b4fd07f89f67135cf72158cd5ba385b2a5e47d6c64d6c595ea718457a301d6632f3c4275f5d9aa34589cfaec4a50e27845b70c964597fe4de7182900a7b",
    },
    {
        "name": "compressed-decode",
        "nonce": "000000000000000000000000000000030000000000000000",
        "sealed_body": "f01941414141414141414141414141414141414141414141414141414141414141414141414141414141",
        "header_aad": "0000003a00000028800000000000000000000003",
        "frame": "0000003a00000028800000000000000000000003e92a24e604a775126bc505b54045435dc308e96f5cdad81eb08a5bbb8910dd2c2c8f9f0bf60ec10645f7d461e3c53cd0913689da3d7d31380b3b",
    },
]




def test_derive_kdev_vector():
    assert kdf.derive_kdev(PSK, DEVICE_ID) == K_DEV


def test_derive_kdev_psk2():
    assert kdf.derive_kdev(PSK2, DEVICE_ID) == K_DEV_PSK2


def test_derive_kdev_dev2():
    assert kdf.derive_kdev(PSK, DEVICE_ID2) == K_DEV_DEV2


def test_provision_kdev_matches_vector_and_wipes():
    psk = bytearray(PSK)
    assert kdf.provision_kdev(psk, DEVICE_ID) == K_DEV
    assert psk == bytearray(32)


def test_provision_kdev_requires_bytearray():
    with pytest.raises(TypeError):
        kdf.provision_kdev(PSK, DEVICE_ID)


def test_provision_kdev_wipes_on_bad_device_id():
    psk = bytearray(PSK)
    with pytest.raises(ValueError):
        kdf.provision_kdev(psk, DEVICE_ID[:7])
    assert psk == bytearray(32)


def test_vectors_match_protocol_repo():
    root = os.environ.get("SHIELDNET_PROTOCOL_DIR")
    base = Path(root) if root else Path(__file__).resolve().parents[2] / "shieldnet-protocol"
    vec = base / "vectors"
    if not vec.is_dir():
        pytest.skip(f"{vec} not found")
    v1 = json.loads((vec / "shieldnet-v1-vectors.json").read_text())
    assert bytes.fromhex(v1["inputs"]["psk"]) == PSK
    assert bytes.fromhex(v1["inputs"]["device_id"]) == DEVICE_ID
    assert bytes.fromhex(v1["inputs"]["psk2"]) == PSK2
    assert bytes.fromhex(v1["inputs"]["device_id2"]) == DEVICE_ID2
    assert bytes.fromhex(v1["schedule"]["k_dev"]) == K_DEV
    assert bytes.fromhex(v1["schedule"]["k_dev_psk2"]) == K_DEV_PSK2
    assert bytes.fromhex(v1["schedule"]["k_dev_dev2"]) == K_DEV_DEV2
    ml = json.loads((vec / "shieldnet-msglayer-vectors.json").read_text())
    assert bytes.fromhex(ml["key"]) == MSG_KEY
    assert len(ml["cases"]) == len(MSG_CASES)
    for got, want in zip(ml["cases"], MSG_CASES):
        for k, val in want.items():
            assert got[k] == val


@pytest.mark.parametrize("case", MSG_CASES, ids=[c["name"] for c in MSG_CASES])
def test_encrypt_msglayer_vectors(case):
    nonce = bytes.fromhex(case["nonce"])
    body = bytes.fromhex(case["sealed_body"])
    aad = bytes.fromhex(case["header_aad"])
    frame = bytes.fromhex(case["frame"])
    sealed = kdf.encrypt(MSG_KEY, nonce, body, aad)
    assert sealed == frame[len(aad):]
    assert kdf.decrypt(MSG_KEY, nonce, sealed, aad) == body


def test_aead_roundtrip():
    key, nonce, aad = b"k" * 32, b"n" * 24, b"header"
    ct = kdf.encrypt(key, nonce, b"hello world", aad)
    assert len(ct) == 11 + 16
    assert kdf.decrypt(key, nonce, ct, aad) == b"hello world"
    empty = kdf.encrypt(key, nonce, b"", aad)
    assert len(empty) == 16
    assert kdf.decrypt(key, nonce, empty, aad) == b""


def test_aead_tamper_fails():
    key, nonce, aad = b"k" * 32, b"n" * 24, b"header"
    ct = kdf.encrypt(key, nonce, b"hello world", aad)
    assert kdf.decrypt(key, nonce, ct, aad) == b"hello world"

    def flip(b, i):
        return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]

    for bad_ct in (flip(ct, 0), flip(ct, len(ct) - 1)):
        with pytest.raises(ValueError):
            kdf.decrypt(key, nonce, bad_ct, aad)
    with pytest.raises(ValueError):
        kdf.decrypt(key, nonce, ct, flip(aad, 0))
    with pytest.raises(ValueError):
        kdf.decrypt(key, flip(nonce, 0), ct, aad)


def test_lengths_rejected():
    for n in (31, 33):
        with pytest.raises(ValueError, match="psk must be 32"):
            kdf.derive_kdev(bytes(n), DEVICE_ID)
        psk = bytearray(range(1, n + 1))
        with pytest.raises(ValueError, match="psk must be 32"):
            kdf.provision_kdev(psk, DEVICE_ID)
        assert psk == bytearray(range(1, n + 1))
    for n in (7, 9):
        with pytest.raises(ValueError, match="device_id must be 8"):
            kdf.derive_kdev(PSK, bytes(n))
        psk = bytearray(range(1, 33))
        with pytest.raises(ValueError, match="device_id must be 8"):
            kdf.provision_kdev(psk, bytes(n))
        assert psk == bytearray(32)  # deliberate wipe on invalid device_id
    for n in (31, 33):
        with pytest.raises(ValueError, match="key must be 32"):
            kdf.encrypt(bytes(n), bytes(24), b"x")
        with pytest.raises(ValueError, match="key must be 32"):
            kdf.decrypt(bytes(n), bytes(24), bytes(16))
    for n in (23, 25):
        with pytest.raises(ValueError, match="nonce must be 24"):
            kdf.encrypt(bytes(32), bytes(n), b"x")
        with pytest.raises(ValueError, match="nonce must be 24"):
            kdf.decrypt(bytes(32), bytes(n), bytes(16))
    with pytest.raises(ValueError, match="ciphertext must be at least 16"):
        kdf.decrypt(bytes(32), bytes(24), bytes(15))
