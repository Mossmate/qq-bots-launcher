"""Short-lived, one-time pairing sessions and QR payloads."""

from __future__ import annotations

import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Literal

from .security import constant_time_equal, random_token

QR_SCHEME = "qqbl"
PAIRING_TTL_SECONDS = 300
PAIRING_MAX_ATTEMPTS = 5

VerifyStatus = Literal["ok", "unavailable", "expired", "exhausted", "invalid"]


@dataclass
class PairingSession:
    code: str
    created_at: float
    expires_at: float
    attempts_left: int

    def remaining(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        return max(0, int(self.expires_at - now))


class PairingManager:
    def __init__(self, ttl_seconds: int = PAIRING_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._session: PairingSession | None = None

    # ------------------------------------------------------------------
    def start(self) -> PairingSession:
        with self._lock:
            now = time.monotonic()
            code = random_token(24)
            self._session = PairingSession(
                code=code,
                created_at=now,
                expires_at=now + self.ttl_seconds,
                attempts_left=PAIRING_MAX_ATTEMPTS,
            )
            return self._session

    def cancel(self) -> None:
        with self._lock:
            self._session = None

    def current(self) -> PairingSession | None:
        with self._lock:
            session = self._session
            if session is None:
                return None
            if time.monotonic() >= session.expires_at or session.attempts_left <= 0:
                self._session = None
                return None
            return session

    def status(self) -> dict[str, object]:
        session = self.current()
        if session is None:
            return {"active": False, "remaining": 0}
        return {"active": True, "remaining": session.remaining()}

    def verify(self, code: str) -> VerifyStatus:
        code = code if isinstance(code, str) else ""
        with self._lock:
            session = self._session
            if session is None:
                return "unavailable"
            now = time.monotonic()
            if now >= session.expires_at:
                self._session = None
                return "expired"
            if session.attempts_left <= 0:
                self._session = None
                return "exhausted"
            if not code or not constant_time_equal(code, session.code):
                session.attempts_left -= 1
                if session.attempts_left <= 0:
                    self._session = None
                    return "exhausted"
                return "invalid"
            self._session = None
            return "ok"


def build_qr_payload(base_url: str, spki_b64: str, code: str) -> str:
    """Return the text encoded in the pairing QR code.

    The fingerprint and one-time code live in the URI.  The phone pins the
    certificate before it sends the code, so the code is never exposed to an
    unrelated TLS endpoint.
    """
    query = urllib.parse.urlencode({"v": "1", "u": base_url, "f": spki_b64, "c": code})
    return f"{QR_SCHEME}://pair?{query}"


def parse_qr_payload(text: str) -> dict[str, str]:
    """Desktop-side parser used by tests; the Android app has its own parser."""
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme != QR_SCHEME or parsed.netloc != "pair":
        raise ValueError("unexpected QR scheme")
    params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    result = {key: values[0] if values else "" for key, values in params.items()}
    required = ("u", "f", "c")
    if any(not result.get(key) for key in required):
        raise ValueError("incomplete QR payload")
    if not result["u"].startswith("https://"):
        raise ValueError("pairing URL must use https")
    return result
