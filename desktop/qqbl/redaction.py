"""Best-effort credential stripping for captured logs and error messages."""

from __future__ import annotations

import re
from typing import Iterable

_REDACTED = "[已隐藏]"

_EXACT_MIN = 6


class Redactor:
    def __init__(self, exact_values: Iterable[str] = ()) -> None:
        self._exact: list[str] = []
        self._patterns: list[tuple[re.Pattern[str], str]] = []
        self.set_exact(exact_values)

    def set_exact(self, exact_values: Iterable[str]) -> None:
        values = {value for value in exact_values if isinstance(value, str) and len(value) >= _EXACT_MIN}
        self._exact = sorted(values, key=len, reverse=True)

    # ------------------------------------------------------------------
    @staticmethod
    def _key_value(value: str) -> str:
        return value

    def redact(self, text: str | None) -> str:
        if not text:
            return ""
        output = str(text)
        for secret in self._exact:
            if secret and secret in output:
                output = output.replace(secret, _REDACTED)

        # Authorization header and bare bearer tokens.
        output = re.sub(
            r"(?i)(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s\"',;]+",
            r"\1" + _REDACTED,
            output,
        )
        output = re.sub(
            r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]{8,}",
            r"\1" + _REDACTED,
            output,
        )

        # Quoted JSON / key=value pairs.
        key_pattern = (
            r"(?:password|passwd|pwd|token|access[_-]?token|refresh[_-]?token|"
            r"api[_-]?key|apikey|client[_-]?secret|secret|ws[_-]?reverse[_-]?token|"
            r"jwt(?:[_-]?secret)?|cookie|set[_-]?cookie)"
        )
        output = re.sub(
            r"(?i)([\"']?" + key_pattern + r"[\"']?\s*[:=]\s*[\"'])([^\"'\r\n]+)([\"'])",
            lambda m: m.group(1) + _REDACTED + m.group(3),
            output,
        )
        output = re.sub(
            r"(?i)(?<![\w-])(" + key_pattern + r")\s*=\s*([^\s&;\"']+)",
            lambda m: m.group(1) + "=" + _REDACTED,
            output,
        )
        # URL query credentials.
        output = re.sub(
            r"(?i)([?&](?:token|access_token|key|api_key|password|secret|code)=)[^&#\s]+",
            r"\1" + _REDACTED,
            output,
        )
        # Common API key and JWT shapes.
        output = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", _REDACTED, output)
        output = re.sub(
            r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
            _REDACTED,
            output,
        )
        # URL userinfo.
        output = re.sub(r"(https?://)([^/\s:@]+):([^/\s@]+)@", r"\1" + _REDACTED + "@", output)
        return output


class DynamicRedactor:
    """Redactor whose provider can change when credentials are updated."""

    def __init__(self) -> None:
        self._exact: list[str] = []

    @property
    def exact_values(self) -> list[str]:
        return list(self._exact)

    def update(self, values: Iterable[str]) -> None:
        self._exact = sorted(
            {value for value in values if isinstance(value, str) and len(value) >= _EXACT_MIN},
            key=len,
            reverse=True,
        )

    def redact(self, text: str | None) -> str:
        if not text:
            return ""
        # A Redactor is cheap; reuse the same rules with the current exact set.
        return Redactor(self._exact).redact(text)
