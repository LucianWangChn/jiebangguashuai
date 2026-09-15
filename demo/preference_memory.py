"""Small durable preference store for the no-hardware XiaoXing demo."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final


PREFERENCE_KEYS: Final[frozenset[str]] = frozenset(
    {"preferred_temperature", "preferred_light_mode", "preferred_curtain_position"}
)


class PreferenceValidationError(ValueError):
    """Raised when an unbounded or unsupported preference is supplied."""


@dataclass(frozen=True)
class PreferenceSnapshot:
    preferred_temperature: str | None
    preferred_light_mode: str | None
    preferred_curtain_position: str | None


class PreferenceMemory:
    """Persist only the three demo preferences using atomic replacement.

    The store intentionally contains no account, cloud, device, or command
    data. The caller decides whether to turn a preference into a future Agent
    request, and must still go through Product Agent authorization.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._values = self._read()

    def snapshot(self) -> PreferenceSnapshot:
        return PreferenceSnapshot(**self._values)

    def get(self, key: str) -> str | None:
        self._validate_key(key)
        return self._values[key]

    def set(self, key: str, value: str | None) -> PreferenceSnapshot:
        self._validate_key(key)
        if value is not None:
            value = value.strip()
            if not value or len(value) > 64:
                raise PreferenceValidationError("preference value must contain 1..64 characters")
        self._values[key] = value
        self._write()
        return self.snapshot()

    def _read(self) -> dict[str, str | None]:
        defaults = {key: None for key in PREFERENCE_KEYS}
        if not self._path.is_file():
            return defaults
        try:
            decoded = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PreferenceValidationError("preference store cannot be read") from exc
        if not isinstance(decoded, dict) or set(decoded) != PREFERENCE_KEYS:
            raise PreferenceValidationError("preference store has an unsupported schema")
        for key, value in decoded.items():
            if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > 64):
                raise PreferenceValidationError("preference store has an invalid value")
            defaults[key] = value
        return defaults

    def _write(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(self._path.suffix + ".tmp")
        serialized = json.dumps(self._values, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        temporary.write_text(serialized, encoding="utf-8")
        os.replace(temporary, self._path)

    @staticmethod
    def _validate_key(key: str) -> None:
        if key not in PREFERENCE_KEYS:
            raise PreferenceValidationError("unsupported preference key")


def default_store_path() -> Path:
    """Return ignored local storage; callers may inject a test/demo path."""
    return Path(__file__).resolve().parents[1] / ".local" / "demo" / "preferences.json"
