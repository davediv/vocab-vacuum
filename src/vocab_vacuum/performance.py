"""Frame timing metrics and the latched low-power governor."""

from __future__ import annotations

from array import array
from collections.abc import Callable

from .config import PERF
from .filters import RollingMean


class Performance:
    """Track wall/work time separately and degrade sustained slow devices."""

    def __init__(self, heap_reader: Callable[[], float] | None = None) -> None:
        self.frame_ms = PERF.budget_ms
        self.render_ms = 0.0
        self.detect_ms = 0.0
        self.detect_hz = 0.0

        self.low_power = False
        self.auto_low_power = False
        self.on_low_power: Callable[[], None] | None = None

        self.history = array("f", [0.0]) * PERF.history
        self.history_head = 0

        self._wall = RollingMean(PERF.window)
        self._work = RollingMean(PERF.window)
        self._last_frame = -1.0
        self._over_budget_ms = 0.0
        self._frame_start = 0.0
        self._heap_reader = heap_reader or _unavailable_heap

    def begin_frame(self, now: float) -> float:
        elapsed = PERF.budget_ms if self._last_frame < 0.0 else min(200.0, now - self._last_frame)
        self._last_frame = now
        self.frame_ms = elapsed
        self._frame_start = now
        self._wall.push(elapsed)
        self.history[self.history_head] = elapsed
        self.history_head = (self.history_head + 1) % PERF.history
        return elapsed

    def end_frame(self, now: float) -> None:
        self.render_ms = now - self._frame_start
        self._work.push(self.render_ms)
        self._governor(self.frame_ms)

    def resume_at(self, now: float) -> None:
        """Exclude time spent intentionally paused from the next frame."""

        self._last_frame = now

    def _governor(self, elapsed: float) -> None:
        if self.low_power or not self._wall.full:
            return
        if self._wall.mean > PERF.degrade_ms:
            self._over_budget_ms += elapsed
            if self._over_budget_ms >= PERF.degrade_hold_ms:
                self.low_power = True
                self.auto_low_power = True
                if self.on_low_power is not None:
                    self.on_low_power()
        else:
            self._over_budget_ms = 0.0

    def set_low_power(self, enabled: bool) -> None:
        self.low_power = enabled
        self.auto_low_power = False
        self._over_budget_ms = 0.0

    @property
    def fps(self) -> float:
        average = self._wall.mean
        return 1000.0 / average if average > 0.0 else 0.0

    @property
    def average_ms(self) -> float:
        return self._wall.mean

    @property
    def work_ms(self) -> float:
        return self._work.mean

    @property
    def heap_mb(self) -> float:
        return self._heap_reader()


def _unavailable_heap() -> float:
    return -1.0
