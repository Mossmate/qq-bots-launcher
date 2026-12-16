from __future__ import annotations

from qqbl.devices import DeviceStore, clean_device_name, valid_device_id
from qqbl.security import sha256_hex


def test_device_registry_stores_only_token_hashes(tmp_path) -> None:
    path = tmp_path / "devices.json"
    store = DeviceStore(path)
    token = "device-token-0123456789abcdef"
    public = store.add(token, "phone-001-abc", "我的手机")
    assert public["device_id"] == "phone-001-abc"
    assert public["name"] == "我的手机"
    raw = path.read_text(encoding="utf-8")
    assert token not in raw
    assert sha256_hex(token) in raw
    assert store.verify(token) is True
    assert store.verify(token + "x") is False
    assert store.list_public() == [public]
    assert "token_hash" not in store.list_public()[0]

    assert store.revoke("phone-001-abc") is True
    assert store.verify(token) is False
    assert store.revoke("phone-001-abc") is False


def test_device_ids_and_names_are_validated_and_cleaned() -> None:
    assert valid_device_id("phone-001-abc") is True
    assert valid_device_id("short") is False
    assert valid_device_id("phone 001 abc") is False
    assert clean_device_name("  a\tb\r\n  ") == "ab"
    assert len(clean_device_name("x" * 100)) == 48
    assert clean_device_name("\n\t") == "手机"


def test_only_twenty_devices_are_kept(tmp_path) -> None:
    store = DeviceStore(tmp_path / "devices.json")
    tokens = []
    for index in range(24):
        token = f"device-token-{index:02d}-abcdefghij"
        tokens.append(token)
        store.add(token, f"phone-{index:04d}", f"手机 {index}")
    assert len(store.list_public()) == 20
    assert store.verify(tokens[0]) is False
    assert store.verify(tokens[-1]) is True


def test_replacing_a_device_replaces_its_token(tmp_path) -> None:
    store = DeviceStore(tmp_path / "devices.json")
    old_token = "old-device-token-0123456789"
    new_token = "new-device-token-9876543210"
    store.add(old_token, "phone-same-id", "旧名字")
    store.add(new_token, "phone-same-id", "新名字")
    assert len(store.list_public()) == 1
    assert store.verify(old_token) is False
    assert store.verify(new_token) is True
    assert store.list_public()[0]["name"] == "新名字"
