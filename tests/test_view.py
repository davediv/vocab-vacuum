from __future__ import annotations

import pytest

from vocab_vacuum.view import View


def test_view_starts_as_an_identity_matrix() -> None:
    view = View()

    assert list(view.matrix) == [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]


def test_pulse_accumulates_and_clamps_each_effect() -> None:
    view = View()

    for _ in range(10):
        view.pulse(1.0)

    assert view.shake == 1.6
    assert view.aberration == 1.4
    assert view.flash == 1.0


def test_effects_decay_and_eventually_settle_to_exact_zero() -> None:
    view = View()
    view.pulse(1.0)

    for _ in range(600):
        view.update(1.0 / 60.0)

    assert view.shake == 0.0
    assert view.aberration == 0.0
    assert view.flash == 0.0


def test_sway_changes_translation_without_disturbing_homogeneous_terms() -> None:
    view = View()

    view.update(1.0)

    assert abs(view.matrix[6]) > 0.0
    assert abs(view.matrix[7]) > 0.0
    assert view.matrix[2] == 0.0
    assert view.matrix[5] == 0.0
    assert view.matrix[8] == 1.0


def test_shake_adds_zoom_and_rotation_then_decays() -> None:
    view = View()
    view.update(0.1)
    baseline_scale = view.matrix[0]
    view.pulse(1.0)

    view.update(1.0 / 60.0)

    assert view.matrix[0] > baseline_scale
    assert view.matrix[1] != pytest.approx(0.0, abs=1e-6)


def test_reset_clears_transients_but_keeps_continuous_sway_time() -> None:
    view = View()
    view.update(2.0)
    translation_before = (view.matrix[6], view.matrix[7])
    view.pulse(0.8)

    view.reset()

    assert view.shake == 0.0
    assert view.aberration == 0.0
    assert view.flash == 0.0
    assert (view.matrix[6], view.matrix[7]) == pytest.approx(translation_before, abs=1e-6)
