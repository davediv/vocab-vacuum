from __future__ import annotations

import pytest

from tests.hand_fixture import make_hand
from vocab_vacuum.config import LM, TRACKING
from vocab_vacuum.landmarks import HandFrame, hand_size_of, mirror_x, palm_center_x

ASPECT = 4.0 / 3.0


@pytest.mark.parametrize("value", [0.0, 0.13, 0.5, 0.87, 1.0])
def test_mirror_is_its_own_inverse(value: float) -> None:
    assert mirror_x(mirror_x(value)) == pytest.approx(value, abs=1e-12)


def test_mirror_maps_each_landmark_x_and_leaves_y_untouched() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    raw = make_hand(center_x=0.3, center_y=0.6)

    frame.ingest(raw, 0.0)

    for index in range(LM.count):
        assert frame.lm[index * 2] == pytest.approx(1.0 - raw[index].x, abs=1e-5)
        assert frame.lm[index * 2 + 1] == pytest.approx(raw[index].y, abs=1e-5)


def test_raw_frame_right_maps_to_display_left() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    raw = make_hand(center_x=0.15, center_y=0.5)

    assert raw[LM.wrist].x > 0.8
    frame.ingest(raw, 0.0)

    assert frame.palm_x < 0.3
    assert palm_center_x(frame.lm) == pytest.approx(frame.palm_x, abs=1e-6)


def test_mirroring_precedes_geometry_and_preserves_hand_size() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)

    frame.ingest(make_hand(scale=0.12), 0.0)

    assert frame.hand_size == pytest.approx(0.12, abs=1e-2)
    assert hand_size_of(frame.lm, ASPECT) == pytest.approx(frame.hand_size, abs=1e-6)


def test_well_steering_moves_the_same_direction_as_the_displayed_hand() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    frame.ingest(make_hand(center_x=0.3), 0.0)
    before = frame.palm_x

    frame.ingest(make_hand(center_x=0.7), 33.0)

    assert frame.palm_x > before


def test_prediction_steps_landmarks_along_measured_velocity() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    frame.ingest(make_hand(center_x=0.4), 0.0)
    frame.ingest(make_hand(center_x=0.43), 33.0)
    frame.ingest(make_hand(center_x=0.46), 66.0)
    at_sample = frame.view[LM.wrist * 2]

    frame.predict(82.0)
    ahead = frame.view[LM.wrist * 2]

    assert ahead > at_sample
    assert ahead - at_sample < 0.03


def test_prediction_never_exceeds_the_per_channel_clamp() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    frame.ingest(make_hand(center_x=0.2), 0.0)
    frame.ingest(make_hand(center_x=0.8), 16.0)
    base = frame.lm[LM.wrist * 2]

    frame.predict(5016.0)

    assert abs(frame.view[LM.wrist * 2] - base) <= TRACKING.max_extrapolate_step + 0.0001


def test_prediction_holds_a_stationary_hand_still() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    for index in range(8):
        frame.ingest(make_hand(center_x=0.5), index * 33.0)

    frame.predict(280.0)

    assert frame.view[LM.wrist * 2] == pytest.approx(frame.lm[LM.wrist * 2], abs=1e-4)


def test_prediction_updates_the_palm_center_with_the_landmarks() -> None:
    frame = HandFrame()
    frame.set_aspect(ASPECT)
    frame.ingest(make_hand(center_x=0.4), 0.0)
    frame.ingest(make_hand(center_x=0.44), 33.0)
    frame.ingest(make_hand(center_x=0.48), 66.0)
    measured = frame.palm_x

    frame.predict(82.0)

    assert frame.view_palm_x > measured
    assert frame.view_palm_x == pytest.approx(palm_center_x(frame.view), abs=1e-6)


def test_missing_detections_drop_filter_history_after_the_configured_count() -> None:
    frame = HandFrame()
    frame.ingest(make_hand(center_x=0.2), 0.0)
    frame.ingest(make_hand(center_x=0.8), 33.0)

    for _ in range(TRACKING.forget_frames):
        frame.mark_missing()
    frame.ingest(make_hand(center_x=0.35), 500.0)

    assert frame.palm_x == pytest.approx(0.35, abs=0.1)
