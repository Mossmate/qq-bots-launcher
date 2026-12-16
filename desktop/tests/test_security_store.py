from __future__ import annotations

from datetime import datetime, timezone

import pytest

from qqbl.paths import AppPaths
from qqbl.security import (
    b64url,
    b64url_decode,
    cert_not_after,
    constant_time_equal,
    generate_password,
    generate_tls_material,
    inspect_tls_material,
    random_token,
    sha256_hex,
)
from qqbl.store import Store


def test_store_keeps_only_known_settings_and_protects_secrets(tmp_path) -> None:
    paths = AppPaths(tmp_path / "home")
    store = Store(paths)
    store.update_settings({"theme": "darkred", "not_a_real_setting": "ignored"})
    assert store.get("theme") == "darkred"
    assert "not_a_real_setting" not in store.settings
    assert "not_a_real_setting" not in paths.settings_file.read_text(encoding="utf-8")

    secret = "sk-test-secret-value-0123456789"
    store.set_secret("deepseek_api_key", secret)
    assert store.secret("deepseek_api_key") == secret
    assert store.has_secret("deepseek_api_key") is True
    raw = paths.secrets_file.read_bytes()
    assert secret.encode("utf-8") not in raw
    assert secret not in paths.settings_file.read_text(encoding="utf-8")
    assert secret in store.secret_values()

    reloaded = Store(paths)
    assert reloaded.secret("deepseek_api_key") == secret
    assert reloaded.secrets_unreadable is False

    reloaded.set_secret("deepseek_api_key", None)
    assert Store(paths).has_secret("deepseek_api_key") is False


def test_unreadable_secret_file_does_not_break_startup(tmp_path) -> None:
    paths = AppPaths(tmp_path / "home")
    paths.secrets_file.write_bytes(b"not a dpapi blob")
    store = Store(paths)
    assert store.secrets_unreadable is True
    assert store.secret("anything") == ""


def test_tokens_and_passwords_have_expected_shape() -> None:
    first = random_token()
    second = random_token()
    assert first != second
    assert len(first) >= 32
    assert sha256_hex("abc") == sha256_hex(b"abc")
    assert constant_time_equal("abc", "abc") is True
    assert constant_time_equal("abc", "abd") is False

    for _ in range(20):
        password = generate_password()
        assert len(password) >= 24
        assert any(ch.islower() for ch in password)
        assert any(ch.isupper() for ch in password)
        assert any(ch.isdigit() for ch in password)


def test_b64url_round_trip() -> None:
    data = bytes(range(32))
    encoded = b64url(data)
    assert "=" not in encoded
    assert b64url_decode(encoded) == data


def test_tls_material_is_self_signed_and_consistent() -> None:
    material = generate_tls_material()
    inspected = inspect_tls_material(material.cert_pem, material.key_pem)
    assert inspected.spki_b64 == material.spki_b64
    assert len(b64url_decode(material.spki_b64)) == 32
    not_after = cert_not_after(material.cert_pem)
    assert not_after > datetime.now(timezone.utc)
    (not_after - datetime.now(timezone.utc)).days > 3000

    other = generate_tls_material()
    with pytest.raises(ValueError):
        inspect_tls_material(material.cert_pem, other.key_pem)
