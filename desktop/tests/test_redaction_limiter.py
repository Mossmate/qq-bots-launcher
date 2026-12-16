from __future__ import annotations

import types

from qqbl import limiter as limiter_module
from qqbl.limiter import FailureLimiter
from qqbl.redaction import DynamicRedactor, Redactor


def test_redactor_strips_known_secret_shapes() -> None:
    exact = "my-exact-secret-value"
    text = "\n".join(
        [
            "Authorization: Bearer abcdefgh12345678",
            '{"password": "hunter2secret", "api_key": "another-secret"}',
            "token=short-secret&keep=ok",
            "https://user:pass@example.com/private",
            "key sk-abcdefghijklmnop012345",
            "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturePart123",
            "value " + exact,
            "harmless line",
        ]
    )
    output = Redactor([exact]).redact(text)
    for leaked in ("abcdefgh12345678", "hunter2secret", "another-secret", "short-secret", "pass@", "sk-abcdefghijklmnop012345", "signaturePart123", exact):
        assert leaked not in output
    assert "harmless line" in output
    assert "keep=ok" in output


def test_dynamic_redactor_updates_exact_values() -> None:
    redactor = DynamicRedactor()
    redactor.update(["first-secret-value"])
    assert "first-secret-value" not in redactor.redact("x first-secret-value y")
    redactor.update(["second-secret-value"])
    assert "first-secret-value" in redactor.redact("first-secret-value")
    assert "second-secret-value" not in redactor.redact("second-secret-value")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


def test_failure_limiter_blocks_after_threshold(monkeypatch) -> None:
    clock = Clock()
    monkeypatch.setattr(limiter_module, "time", types.SimpleNamespace(monotonic=clock.monotonic))
    limiter = FailureLimiter(max_failures=10, window_seconds=60, block_seconds=120)
    for _ in range(9):
        limiter.record_failure("192.168.1.10")
    assert limiter.blocked_for("192.168.1.10") == 0
    limiter.record_failure("192.168.1.10")
    assert limiter.blocked_for("192.168.1.10") > 0

    clock.now += 120.5
    assert limiter.blocked_for("192.168.1.10") == 0


def test_success_resets_failure_history(monkeypatch) -> None:
    clock = Clock()
    monkeypatch.setattr(limiter_module, "time", types.SimpleNamespace(monotonic=clock.monotonic))
    limiter = FailureLimiter(max_failures=3, window_seconds=60, block_seconds=120)
    limiter.record_failure("ip")
    limiter.record_failure("ip")
    limiter.record_success("ip")
    limiter.record_failure("ip")
    limiter.record_failure("ip")
    assert limiter.blocked_for("ip") == 0
