from __future__ import annotations

import math

import pytest

from tests.hand_fixture import make_hand
from vocab_vacuum.config import FIST
from vocab_vacuum.gestures import VacuumRecognizer, Well
from vocab_vacuum.landmarks import HandFrame, fistness_from_distance

ASPECT = 4.0 / 3.0
STEP = 33.0


class Signal:
    def __init__(self, present: bool, fistness: float) -> None:
        self.present = present
        self.fistness = fistness


def drive(
    recognizer: VacuumRecognizer,
    fistness: float,
    duration_ms: float,
    time_ms: float = 0.0,
) -> float:
    end = time_ms + duration_ms
    now = time_ms
    while now < end:
        now += STEP
        recognizer.update(Signal(True, fistness), now)
    return now


def engage(recognizer: VacuumRecognizer, time_ms: float = 0.0) -> float:
    return drive(recognizer, 0.0, FIST.open_hold_ms + STEP * 3.0, time_ms)


def assert_state(recognizer: VacuumRecognizer, expected: Well) -> None:
    assert recognizer.state == expected


def read_hand(*, curl: float, scale: float = 0.12, x: float = 0.5, y: float = 0.5) -> float:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    frame.ingest(make_hand(curl=curl, scale=scale, center_x=x, center_y=y), 0.0)
    return frame.fistness


def test_fistness_maps_the_calibrated_endpoints() -> None:
    assert fistness_from_distance(FIST.open_dist) == pytest.approx(0.0)
    assert fistness_from_distance(FIST.closed_dist) == pytest.approx(1.0)


def test_fistness_clamps_outside_the_calibrated_range() -> None:
    assert fistness_from_distance(FIST.open_dist + 0.9) == 0.0
    assert fistness_from_distance(FIST.closed_dist - 0.9) == 1.0


def test_fistness_is_a_continuous_monotonic_ramp() -> None:
    previous = -1.0
    seen: set[int] = set()
    distance = FIST.closed_dist
    while distance <= FIST.open_dist:
        fistness = fistness_from_distance(distance)
        assert fistness <= (1.0 if previous < 0.0 else previous + 1e-9)
        previous = fistness
        seen.add(round(fistness * 100.0))
        distance += 0.02

    assert len(seen) > 20


def test_synthetic_hand_reaches_both_analog_ends_with_headroom() -> None:
    assert read_hand(curl=0.0) == 0.0
    assert read_hand(curl=1.0) == 1.0
    assert read_hand(curl=0.9) == 1.0
    assert read_hand(curl=0.12) == 0.0
    assert 0.35 < read_hand(curl=0.5) < 0.7


def test_fistness_is_independent_of_camera_distance() -> None:
    assert read_hand(curl=0.5, scale=0.26) == pytest.approx(
        read_hand(curl=0.5, scale=0.07), abs=1e-6
    )
    assert read_hand(curl=0.5, scale=0.26) == pytest.approx(
        read_hand(curl=0.5, scale=0.12), abs=1e-6
    )


def test_fistness_is_independent_of_frame_position() -> None:
    assert read_hand(curl=0.5, x=0.15, y=0.2) == pytest.approx(
        read_hand(curl=0.5, x=0.85, y=0.8), abs=1e-6
    )


def test_recognizer_needs_an_open_palm_hold_to_engage() -> None:
    recognizer = VacuumRecognizer()
    assert_state(recognizer, Well.AWAY)

    recognizer.update(Signal(True, 0.0), STEP)
    assert_state(recognizer, Well.AWAY)

    drive(recognizer, 0.0, FIST.open_hold_ms + STEP * 2.0, STEP)
    assert_state(recognizer, Well.OPEN)


def test_hand_arriving_closed_never_collapses() -> None:
    recognizer = VacuumRecognizer()

    drive(recognizer, 1.0, 2000.0)

    assert_state(recognizer, Well.AWAY)
    assert not recognizer.collapsed


def test_fist_held_past_enter_threshold_collapses() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)

    drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 3.0, time_ms)

    assert_state(recognizer, Well.COLLAPSED)


def test_collapse_pulse_fires_once_per_collapse() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    pulses = 0
    end = time_ms + 900.0

    while time_ms < end:
        time_ms += STEP
        recognizer.update(Signal(True, 1.0), time_ms)
        if recognizer.collapsed:
            pulses += 1

    assert pulses == 1


def test_brief_threshold_twitch_does_not_collapse() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)

    recognizer.update(Signal(True, 1.0), time_ms + STEP)

    assert_state(recognizer, Well.OPEN)
    assert not recognizer.collapsed


def test_boundary_jitter_does_not_oscillate() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    midpoint = (FIST.collapse_on + FIST.collapse_off) / 2.0
    transitions = 0
    previous = recognizer.state

    for index in range(150):
        time_ms += STEP
        jitter = math.sin(index * 2.7) * 0.05 + math.sin(index * 11.3) * 0.03
        recognizer.update(Signal(True, midpoint + jitter), time_ms)
        if recognizer.state is not previous:
            transitions += 1
            previous = recognizer.state

    assert transitions == 0
    assert_state(recognizer, Well.OPEN)


def test_collapse_stays_latched_inside_the_hysteresis_band() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 3.0, time_ms)

    drive(recognizer, (FIST.collapse_on + FIST.collapse_off) / 2.0, 400.0, time_ms)

    assert_state(recognizer, Well.COLLAPSED)


def test_collapse_releases_only_past_the_exit_threshold() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 3.0, time_ms)

    drive(recognizer, 0.0, FIST.release_hold_ms + STEP * 4.0, time_ms)

    assert_state(recognizer, Well.OPEN)


def test_release_holds_a_cooldown_before_the_next_collapse() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    released_at = -1.0
    next_collapse_at = -1.0

    for fistness, duration in ((1.0, 400.0), (0.0, 200.0), (1.0, 600.0)):
        end = time_ms + duration
        while time_ms < end:
            time_ms += STEP
            recognizer.update(Signal(True, fistness), time_ms)
            if recognizer.released and released_at < 0.0:
                released_at = time_ms
            if recognizer.collapsed and released_at >= 0.0 and next_collapse_at < 0.0:
                next_collapse_at = time_ms

    assert released_at > 0.0
    assert next_collapse_at > 0.0
    assert next_collapse_at - released_at >= FIST.cooldown_ms


def test_repeated_hand_pumping_is_rate_limited() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    fired: list[float] = []

    for index in range(180):
        time_ms += STEP
        recognizer.update(Signal(True, 1.0 if index % 10 < 5 else 0.0), time_ms)
        if recognizer.collapsed:
            fired.append(time_ms)

    assert len(fired) > 2
    for index in range(1, len(fired)):
        assert fired[index] - fired[index - 1] >= FIST.cooldown_ms


def test_fist_commitment_is_deliberate_but_responsive() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    start = time_ms
    fired_at = -1.0

    for _ in range(30):
        if fired_at >= 0.0:
            break
        time_ms += STEP
        recognizer.update(Signal(True, 1.0), time_ms)
        if recognizer.collapsed:
            fired_at = time_ms

    assert 90.0 < fired_at - start < 200.0


def test_held_fist_goes_spent_and_only_an_open_hand_clears_it() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.max_collapse_ms + 400.0, time_ms)

    assert_state(recognizer, Well.SPENT)
    assert not recognizer.swallowing

    time_ms = drive(recognizer, 1.0, 3000.0, time_ms)
    assert_state(recognizer, Well.SPENT)

    drive(recognizer, 0.0, FIST.release_hold_ms + STEP * 4.0, time_ms)
    assert_state(recognizer, Well.OPEN)
    assert recognizer.swallowing


def test_hand_loss_drops_every_latch_and_rearms_from_scratch() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 3.0, time_ms)
    assert_state(recognizer, Well.COLLAPSED)

    time_ms += STEP
    recognizer.update(Signal(False, 0.0), time_ms)

    assert_state(recognizer, Well.AWAY)
    assert recognizer.fistness == 0.0

    drive(recognizer, 1.0, 1000.0, time_ms)
    assert_state(recognizer, Well.AWAY)


def test_hold_time_does_not_accumulate_across_a_dropout() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms * 0.5, time_ms)
    assert_state(recognizer, Well.OPEN)

    time_ms += STEP
    recognizer.update(Signal(False, 0.0), time_ms)
    time_ms = engage(recognizer, time_ms)
    drive(recognizer, 1.0, FIST.min_hold_ms * 0.5, time_ms)

    assert_state(recognizer, Well.OPEN)


def test_collapse_rises_faster_than_it_falls() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 2.0, time_ms)
    assert_state(recognizer, Well.COLLAPSED)

    time_ms = drive(recognizer, 1.0, 100.0, time_ms)
    rising_value = recognizer.collapse
    time_ms = drive(recognizer, 0.0, FIST.release_hold_ms + STEP * 2.0, time_ms)
    started_falling = recognizer.collapse
    drive(recognizer, 0.0, 100.0, time_ms)
    amount_fallen = started_falling - recognizer.collapse

    assert rising_value > 0.5
    assert amount_fallen < rising_value
    assert recognizer.collapse > 0.0


def test_collapse_ramp_settles_to_zero_after_opening() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)
    time_ms = drive(recognizer, 1.0, FIST.min_hold_ms + STEP * 2.0, time_ms)

    drive(recognizer, 0.0, 1500.0, time_ms)

    assert recognizer.collapse == 0.0


def test_analog_smoothing_follows_an_ordinary_fist() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)

    drive(recognizer, 1.0, 200.0, time_ms)

    assert recognizer.fistness > 0.8


def test_analog_smoothing_damps_a_single_detection_spike() -> None:
    recognizer = VacuumRecognizer()
    time_ms = engage(recognizer)

    recognizer.update(Signal(True, 1.0), time_ms + STEP)

    assert recognizer.fistness < FIST.collapse_on
