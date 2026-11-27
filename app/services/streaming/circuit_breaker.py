from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class _CircuitState:
    consecutive_failures: int = 0
    opened_at: float | None = None


class CircuitBreaker:
    """Circuit Breaker Pattern: prevents cascading hangs when an external platform is down."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0):
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown_seconds = max(1.0, cooldown_seconds)
        self._states: dict[str, _CircuitState] = {}

    def allow_request(self, platform_name: str) -> bool:
        state = self._states.get(platform_name.upper())
        if state is None or state.opened_at is None:
            return True
        if time.monotonic() - state.opened_at >= self.cooldown_seconds:
            # Half-open: allow one probe request
            return True
        return False

    def record_success(self, platform_name: str) -> None:
        self._states[platform_name.upper()] = _CircuitState()

    def record_failure(self, platform_name: str) -> None:
        key = platform_name.upper()
        state = self._states.setdefault(key, _CircuitState())
        state.consecutive_failures += 1
        if state.consecutive_failures >= self.failure_threshold:
            state.opened_at = time.monotonic()

    def status(self, platform_name: str) -> str:
        state = self._states.get(platform_name.upper())
        if state is None or state.opened_at is None:
            return "CLOSED"
        if time.monotonic() - state.opened_at >= self.cooldown_seconds:
            return "HALF_OPEN"
        return "OPEN"
