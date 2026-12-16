from __future__ import annotations

import types

import pytest

from qqbl import pairing as pairing_module
from qqbl.pairing import PairingManager, build_qr_payload, parse_qr_payload


class Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    value = Clock()
    monkeypatch.setattr(pairing_module, "time", types.SimpleNamespace(monotonic=value.monotonic))
    return value


def test_session_is_one_time_and_cleared_on_success(clock: Clock) -> None:
    manager = PairingManager(ttl_seconds=300)
    session = manager.start()
    assert len(session.code) >= 24
    assert manager.status()["active"] is True
    assert manager.verify(session.code) == "ok"
    assert manager.verify(session.code) == "unavailable"
    assert manager.status() == {"active": False, "remaining": 0}


def test_wrong_code_has_five_attempts(clock: Clock) -> None:
    manager = PairingManager(ttl_seconds=300)
    session = manager.start()
    for _ in range(4):
        assert manager.verify("not-the-code") == "invalid"
    assert manager.verify("not-the-code") == "exhausted"
    assert manager.verify(session.code) == "unavailable"


def test_expired_session_is_rejected(clock: Clock) -> None:
    manager = PairingManager(ttl_seconds=300)
    session = manager.start()
    clock.now += 301
    assert manager.verify(session.code) == "expired"
    assert manager.status()["active"] is False


def test_remaining_seconds_are_clamped(clock: Clock) -> None:
    manager = PairingManager(ttl_seconds=300)
    clock.now = 1000.0
    session = manager.start()
    clock.now = 1250.7
    assert 49 <= session.remaining() <= 50


def test_qr_payload_round_trip() -> None:
    payload = build_qr_payload("https://192.168.1.20:8765", "pin-value_123", "one-time-code")
    parsed = parse_qr_payload(payload)
    assert parsed == {
        "v": "1",
        "u": "https://192.168.1.20:8765",
        "f": "pin-value_123",
        "c": "one-time-code",
    }


@pytest.mark.parametrize(
    "text",
    [
        "http://pair?u=https://x&f=a&c=b",
        "qqbl://not-pair?u=https://x&f=a&c=b",
        "qqbl://pair?u=http://x&f=a&c=b",
        "qqbl://pair?u=https://x&f=a",
        "qqbl://pair?u=https://x&c=b",
    ],
)
def test_bad_qr_payload_is_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_qr_payload(text)
