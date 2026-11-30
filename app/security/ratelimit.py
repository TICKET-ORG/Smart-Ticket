"""A small in-memory throttle for password attempts.

This is deliberately simple: one process, one dictionary, a lock. It exists so a
single client cannot grind passwords at machine speed. It is not a distributed
rate limiter, and it resets when the process restarts; that is acceptable for
the current single-process deployment, and it must be replaced with a shared
store before running several workers.

The key is the email plus the client address, so one attacker cannot lock out
everyone by spraying a single account, and one shared NAT cannot hide a brute
force of many accounts behind a single counter.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
LOCKOUT_SECONDS = 15 * 60


@dataclass
class _Entry:
    failures: int = 0
    first_failure: float = 0.0
    locked_until: float = 0.0


class LoginThrottle:
    def __init__(
        self,
        max_failures: int = MAX_FAILURES,
        window_seconds: int = WINDOW_SECONDS,
        lockout_seconds: int = LOCKOUT_SECONDS,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self._entries: dict[str, _Entry] = {}
        self._lock = threading.Lock()

    def _now(self) -> float:
        return time.monotonic()

    def _entry(self, key: str, now: float) -> _Entry:
        entry = self._entries.get(key)
        if entry is None:
            entry = _Entry(first_failure=now)
            self._entries[key] = entry
        elif now - entry.first_failure > self.window_seconds and entry.locked_until <= now:
            # The window has passed and no lock is active: start over.
            entry.failures = 0
            entry.first_failure = now
        return entry

    def retry_after(self, key: str) -> int:
        """Seconds left on an active lock, or 0 when the key may try again."""

        now = self._now()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry.locked_until <= now:
                return 0
            return max(1, int(round(entry.locked_until - now)))

    def record_failure(self, key: str) -> int:
        """Count a failed attempt; return seconds of lockout once it trips."""

        now = self._now()
        with self._lock:
            entry = self._entry(key, now)
            entry.failures += 1
            if entry.failures >= self.max_failures:
                entry.locked_until = now + self.lockout_seconds
                entry.failures = 0
                entry.first_failure = now
                return self.lockout_seconds
            return 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        """Drop every entry. Tests use this between cases."""

        with self._lock:
            self._entries.clear()


login_throttle = LoginThrottle()


def throttle_key(email: str, client_host: str | None) -> str:
    return f"{(client_host or 'unknown').lower()}|{email.strip().lower()}"
