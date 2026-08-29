from __future__ import annotations

import pytest

from vocab_vacuum.config import PERF
from vocab_vacuum.performance import Performance


def frame(performance: Performance, now: float, *, work_ms: float = 2.0) -> float:
    elapsed = performance.begin_frame(now)
    performance.end_frame(now + work_ms)
    return elapsed


def assert_low_power(performance: Performance, expected: bool) -> None:
    assert performance.low_power is expected


def test_first_frame_uses_the_nominal_budget_then_measures_wall_time() -> None:
    performance = Performance()

    assert frame(performance, 100.0) == pytest.approx(PERF.budget_ms)
    assert frame(performance, 116.0) == pytest.approx(16.0)
    assert performance.render_ms == pytest.approx(2.0)
    assert performance.work_ms == pytest.approx(2.0)


def test_frame_gap_is_clamped_after_a_stalled_tab() -> None:
    performance = Performance()
    frame(performance, 0.0)

    assert frame(performance, 5000.0) == pytest.approx(200.0)


def test_resume_excludes_an_intentional_pause_from_frame_time() -> None:
    performance = Performance()
    frame(performance, 100.0)

    performance.resume_at(5000.0)

    assert frame(performance, 5004.0) == pytest.approx(4.0)


def test_fps_comes_from_the_rolling_wall_average() -> None:
    performance = Performance()
    now = 0.0
    frame(performance, now)
    for _ in range(PERF.window):
        now += 20.0
        frame(performance, now)

    assert performance.average_ms == pytest.approx(20.0, abs=0.05)
    assert performance.fps == pytest.approx(50.0, abs=0.2)


def test_governor_waits_for_a_full_window_and_sustained_slow_frames() -> None:
    performance = Performance()
    callbacks = 0

    def degraded() -> None:
        nonlocal callbacks
        callbacks += 1

    performance.on_low_power = degraded
    now = 0.0
    frame(performance, now)
    for _ in range(PERF.window - 2):
        now += 25.0
        frame(performance, now)
    assert_low_power(performance, False)

    for _ in range(200):
        if performance.low_power:
            break
        now += 25.0
        frame(performance, now)

    assert performance.auto_low_power
    assert callbacks == 1

    for _ in range(100):
        now += 25.0
        frame(performance, now)
    assert callbacks == 1


def test_fast_frame_resets_the_sustained_over_budget_clock() -> None:
    performance = Performance()
    now = 0.0
    frame(performance, now)
    for _ in range(PERF.window + 30):
        now += 25.0
        frame(performance, now)

    for _ in range(PERF.window):
        now += 10.0
        frame(performance, now)

    for _ in range(40):
        now += 25.0
        frame(performance, now)

    assert_low_power(performance, False)


def test_manual_low_power_clears_the_auto_flag() -> None:
    performance = Performance()
    performance.auto_low_power = True

    performance.set_low_power(True)

    assert performance.low_power
    assert not performance.auto_low_power


def test_history_is_a_fixed_ring() -> None:
    performance = Performance()
    now = 0.0
    frame(performance, now)
    for _ in range(PERF.history + 5):
        now += 17.0
        frame(performance, now)

    assert len(performance.history) == PERF.history
    assert performance.history_head == (PERF.history + 6) % PERF.history


def test_heap_reading_is_injected_and_defaults_to_unavailable() -> None:
    assert Performance().heap_mb == -1.0
    assert Performance(lambda: 12.5).heap_mb == 12.5
