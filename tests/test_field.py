from __future__ import annotations

import math
from array import array

import pytest

from vocab_vacuum.config import FIELD
from vocab_vacuum.deck import Category, Deck, WordEntry
from vocab_vacuum.field import EventKind, WellInput, WordField, WordState
from vocab_vacuum.filters import Rng

CATEGORIES = (
    Category(
        id="good",
        label="GOOD",
        words=tuple(
            WordEntry(word=f"good{index}", meaning=f"good word {index}", category="good")
            for index in range(10)
        ),
    ),
    Category(
        id="bad",
        label="BAD",
        words=tuple(
            WordEntry(word=f"bad{index}", meaning=f"bad word {index}", category="bad")
            for index in range(10)
        ),
    ),
)


def layout(_slot: int, word: str, _start: int) -> int:
    return min(len(word), FIELD.max_glyphs)


def make_well(**changes: object) -> WellInput:
    values: dict[str, object] = {
        "active": True,
        "x": 0.0,
        "y": 0.0,
        "horizon_radius": 0.2,
        "reach_radius": 0.9,
        "pull_scale": 1.0,
        "judging": True,
    }
    values.update(changes)
    return WellInput(**values)  # type: ignore[arg-type]


def make_field(*, seed: int = 1234, count: int = 8) -> WordField:
    deck = Deck(CATEGORIES, "test", "test")
    rng = Rng(seed)
    field = WordField(rng)
    field.set_aspect(16.0 / 9.0)
    field.begin(deck.open_round(CATEGORIES[0], rng), count, layout)
    return field


def park(field: WordField, slot: int, x: float, y: float) -> None:
    field.count = slot + 1
    field.pos_x[slot] = x
    field.pos_y[slot] = y
    field.velocity_x[slot] = 0.0
    field.velocity_y[slot] = 0.0
    field.state[slot] = WordState.DRIFT
    field.immune_until[slot] = 0.0


def stage(field: WordField, *, target: bool) -> None:
    park(field, 0, 0.02, 0.0)
    field.is_target[0] = 1 if target else 0


def test_field_uses_softened_inverse_square_attraction() -> None:
    field = make_field()
    dt = 1.0 / 60.0
    well = make_well(horizon_radius=0.0)
    damping = math.exp(-FIELD.drag_near * dt)

    for radius in (0.15, 0.3, 0.5, 0.8):
        park(field, 0, radius, 0.0)
        field.update(dt, well, layout)
        measured = -field.velocity_x[0]
        predicted = FIELD.pull / (radius * radius + FIELD.soft * FIELD.soft) * dt * damping
        assert measured == pytest.approx(predicted, abs=1e-5)

    park(field, 0, 0.15, 0.0)
    field.update(dt, well, layout)
    near = -field.velocity_x[0]
    park(field, 0, 0.3, 0.0)
    field.update(dt, well, layout)
    far = -field.velocity_x[0]
    assert 2.0 < near / far < 4.0


def test_field_adds_tangential_acceleration() -> None:
    field = make_field()
    park(field, 0, 0.3, 0.0)

    field.update(1.0 / 60.0, make_well(horizon_radius=0.0), layout)

    assert field.velocity_x[0] < 0.0
    assert abs(field.velocity_y[0]) > 1e-4


def test_words_outside_the_reach_only_drift() -> None:
    field = make_field()
    park(field, 0, 1.4, 0.0)

    field.update(
        1.0 / 60.0,
        make_well(reach_radius=0.5, horizon_radius=0.0),
        layout,
    )

    assert abs(field.velocity_x[0]) < 1e-9
    assert abs(field.velocity_y[0]) < 1e-9


def test_spent_well_pushes_words_away() -> None:
    field = make_field()
    park(field, 0, 0.3, 0.0)

    field.update(
        1.0 / 60.0,
        make_well(horizon_radius=0.0, pull_scale=-0.55),
        layout,
    )

    assert field.velocity_x[0] > 0.0


def test_field_never_exceeds_the_speed_clamp() -> None:
    field = make_field()
    well = make_well(horizon_radius=0.0)

    for _ in range(200):
        park(field, 0, 0.02, 0.0)
        field.update(1.0 / 60.0, well, layout)
        assert math.hypot(field.velocity_x[0], field.velocity_y[0]) <= FIELD.max_speed + 1e-6


def test_horizon_swallows_a_target_word() -> None:
    field = make_field(seed=99)
    stage(field, target=True)

    field.update(1.0 / 60.0, make_well(), layout)

    assert field.event_count == 1
    assert field.event_kind[0] == EventKind.SWALLOWED
    assert field.state[0] == WordState.SWALLOWED


def test_horizon_bounces_and_flags_a_wrong_word() -> None:
    field = make_field(seed=99)
    stage(field, target=False)

    field.update(1.0 / 60.0, make_well(), layout)

    assert field.event_count == 1
    assert field.event_kind[0] == EventKind.REJECTED
    assert field.state[0] == WordState.REJECTED
    assert field.velocity_x[0] > 0.0
    assert math.hypot(field.velocity_x[0], field.velocity_y[0]) == pytest.approx(
        FIELD.reject_speed, abs=1e-4
    )


def test_wrong_word_raises_one_penalty_per_bounce() -> None:
    field = make_field(seed=99)
    stage(field, target=False)
    rejections = 0

    for _ in range(40):
        field.pos_x[0] = 0.02
        field.pos_y[0] = 0.0
        field.update(1.0 / 60.0, make_well(), layout)
        for event in range(field.event_count):
            if field.event_kind[event] == EventKind.REJECTED:
                rejections += 1

    assert rejections == 1


def test_wrong_word_can_be_judged_after_immunity_lapses() -> None:
    field = make_field(seed=99)
    stage(field, target=False)
    rejections = 0

    for _ in range(120):
        field.pos_x[0] = 0.02
        field.pos_y[0] = 0.0
        field.update(1.0 / 30.0, make_well(), layout)
        for event in range(field.event_count):
            if field.event_kind[event] == EventKind.REJECTED:
                rejections += 1

    assert rejections > 1


def test_horizon_grows_with_the_analog_fist() -> None:
    def events_at(radius: float) -> int:
        field = make_field(seed=99)
        stage(field, target=True)
        field.pos_x[0] = 0.24
        field.update(1.0 / 60.0, make_well(horizon_radius=radius), layout)
        return field.event_count

    assert events_at(0.12) == 0
    assert events_at(0.34) == 1


def test_horizon_swallows_nothing_while_not_judging() -> None:
    field = make_field(seed=99)
    stage(field, target=True)

    field.update(1.0 / 60.0, make_well(judging=False), layout)

    assert field.event_count == 0
    assert field.state[0] == WordState.DRIFT


def test_zero_radius_horizon_swallows_nothing() -> None:
    field = make_field(seed=99)
    stage(field, target=True)

    field.update(1.0 / 60.0, make_well(horizon_radius=0.0), layout)

    assert field.event_count == 0


def test_swallowed_word_recycles_onto_a_new_entry() -> None:
    field = make_field(seed=99)
    stage(field, target=True)
    before = field.entries[0]
    field.update(1.0 / 60.0, make_well(), layout)

    for _ in range(40):
        field.update(1.0 / 60.0, make_well(judging=False), layout)

    assert field.state[0] == WordState.DRIFT
    assert field.entries[0] is not before
    assert field.alpha[0] < 1.0


def test_each_slot_owns_a_fixed_nonoverlapping_glyph_region() -> None:
    field = make_field(seed=7, count=12)

    for slot in range(field.count):
        assert field.glyph_start[slot] == slot * FIELD.max_glyphs
        assert 0 < field.glyph_count[slot] <= FIELD.max_glyphs


def test_round_opens_with_the_configured_target_share() -> None:
    field = make_field(seed=7, count=12)

    assert sum(field.is_target[: field.count]) == math.floor(field.count * FIELD.target_share + 0.5)


def test_toroidal_wrap_keeps_every_word_on_screen() -> None:
    field = make_field(seed=7, count=12)
    well = make_well(active=False, judging=False)
    limit_x = 16.0 / 9.0 + FIELD.wrap_margin
    limit_y = 1.0 + FIELD.wrap_margin

    for _ in range(2000):
        field.update(1.0 / 60.0, well, layout)

    for slot in range(field.count):
        assert abs(field.pos_x[slot]) <= limit_x + 1e-6
        assert abs(field.pos_y[slot]) <= limit_y + 1e-6


def test_state_packs_into_the_two_shader_rows() -> None:
    field = make_field(seed=7, count=12)
    width = FIELD.max_words
    output = array("f", [0.0]) * (width * 2 * 4)
    field.pos_x[0] = 0.4
    field.pos_y[0] = -0.2
    field.velocity_x[0] = 1.1
    field.velocity_y[0] = -0.3
    field.alpha[0] = 0.75
    field.size[0] = 0.09
    field.depth[0] = 0.2
    field.state[0] = WordState.DRIFT

    field.pack_state(output, width)

    assert output[:4] == pytest.approx([0.4, -0.2, 1.1, -0.3], abs=1e-6)
    second_row = width * 4
    assert output[second_row : second_row + 4] == pytest.approx([0.75, 0.09, 0.2, 0.0], abs=1e-6)


def test_flash_channel_sign_distinguishes_reject_and_swallow() -> None:
    field = make_field(seed=7, count=12)
    width = FIELD.max_words
    output = array("f", [0.0]) * (width * 2 * 4)
    second_row = width * 4
    field.state[0] = WordState.REJECTED
    field.timer[0] = 0.0
    field.state[1] = WordState.SWALLOWED
    field.timer[1] = FIELD.swallow_sec * 0.5

    field.pack_state(output, width)

    assert output[second_row + 3] > 0.0
    assert output[second_row + 7] < 0.0


def test_pack_blanks_alpha_beyond_the_live_count() -> None:
    field = make_field(seed=7, count=12)
    width = FIELD.max_words
    output = array("f", [9.0]) * (width * 2 * 4)

    field.pack_state(output, width)

    second_row = width * 4
    for slot in range(field.count, FIELD.max_words):
        assert output[second_row + slot * 4] == 0.0
