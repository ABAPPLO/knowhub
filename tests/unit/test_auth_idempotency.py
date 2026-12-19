"""Key 生成与幂等指纹（D-鉴权 / FR-7.2）。"""

from __future__ import annotations

import re

from knowhub.services.auth import generate_key, hash_key, ROLE_ORDER
from knowhub.services.idempotency import fingerprint


class TestKeyGeneration:
    def test_key_format_and_hash(self):
        raw, key_hash, prefix = generate_key("curator")
        assert re.fullmatch(r"kh_[0-9a-f]{32}", raw)
        assert prefix == raw[:8]
        assert key_hash == hash_key(raw)
        assert raw != generate_key("curator")[0]  # 随机

    def test_hash_is_sha256_hex(self):
        import hashlib

        raw = "kh_" + "0" * 32
        assert hash_key(raw) == hashlib.sha256(raw.encode()).hexdigest()


class TestFingerprint:
    def test_same_input_same_fingerprint(self):
        assert fingerprint("POST /x", "a", ["t1", "t2"]) == fingerprint("POST /x", "a", ["t1", "t2"])

    def test_different_input_different_fingerprint(self):
        assert fingerprint("POST /x", "a", ["t1"]) != fingerprint("POST /x", "b", ["t1"])
        assert fingerprint("POST /x", "a", ["t1"]) != fingerprint("POST /y", "a", ["t1"])

    def test_tag_order_insensitive(self):
        assert fingerprint("POST /x", "a", ["t1", "t2"]) == fingerprint("POST /x", "a", ["t2", "t1"])


class TestRoles:
    def test_role_order_complete(self):
        assert set(ROLE_ORDER) == {"admin", "curator", "reader"}
