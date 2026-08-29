"""Preallocated drifting word field and gravity-well physics."""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable, MutableSequence
from dataclasses import dataclass
from enum import IntEnum

from .config import FIELD
from .deck import RoundDeck, WordEntry
from .filters import Rng

Layout = Callable[[int, str, int], int]
EVENT_CAPACITY = 32
ZERO_DISTANCE = 1e-5


class WordState(IntEnum):
    DRIFT = 0
    SWALLOWED = 1
    REJECTED = 2


class EventKind(IntEnum):
    SWALLOWED = 0
    REJECTED = 1


@dataclass
class WellInput:
    active: bool = False
    x: float = 0.0
    y: float = 0.0
    horizon_radius: float = 0.0
    reach_radius: float = 0.8
    pull_scale: float = 0.0
    judging: bool = False


class WordField:
    """Forty to sixty word sprites integrated in structure-of-arrays form."""

    def __init__(self, rng: Rng) -> None:
        self.count = FIELD.count
        self.pos_x = array("f", [0.0]) * FIELD.max_words
        self.pos_y = array("f", [0.0]) * FIELD.max_words
        self.velocity_x = array("f", [0.0]) * FIELD.max_words
        self.velocity_y = array("f", [0.0]) * FIELD.max_words
        self.depth = array("f", [0.0]) * FIELD.max_words
        self.alpha = array("f", [0.0]) * FIELD.max_words
        self.size = array("f", [0.0]) * FIELD.max_words
        self.state = bytearray(FIELD.max_words)
        self.timer = array("f", [0.0]) * FIELD.max_words
        self.is_target = bytearray(FIELD.max_words)
        self.immune_until = array("f", [0.0]) * FIELD.max_words
        self.glyph_start = array("i", [0]) * FIELD.max_words
        self.glyph_count = array("i", [0]) * FIELD.max_words
        self.entries: list[WordEntry | None] = [None] * FIELD.max_words

        self.event_slot = array("i", [0]) * EVENT_CAPACITY
        self.event_kind = bytearray(EVENT_CAPACITY)
        self.event_count = 0

        self.glyphs_dirty = True
        self._clock = 0.0
        self._aspect = 16.0 / 9.0
        self._deck: RoundDeck | None = None
        self._rng = rng

    def set_aspect(self, aspect: float) -> None:
        self._aspect = aspect

    def begin(self, deck: RoundDeck, count: int, layout: Layout) -> None:
        """Start a round with a deterministic target share and fresh positions."""

        self._deck = deck
        self.count = min(count, FIELD.max_words)
        self._clock = 0.0
        self.event_count = 0
        target_count = math.floor(self.count * FIELD.target_share + 0.5)

        for slot in range(self.count):
            self._assign(slot, deck.next(slot < target_count), layout)
            self._scatter(slot, False, 0.0, 0.0, 0.0)
            self.alpha[slot] = 1.0

        for slot in range(self.count, FIELD.max_words):
            self.glyph_count[slot] = 0
            self.alpha[slot] = 0.0
            self.entries[slot] = None
        self.glyphs_dirty = True

    def _assign(self, slot: int, entry: WordEntry, layout: Layout) -> None:
        deck = self._deck
        if deck is None:
            msg = "cannot assign a field slot before a round begins"
            raise RuntimeError(msg)
        self.entries[slot] = entry
        self.is_target[slot] = 1 if deck.is_target(entry) else 0
        start = slot * FIELD.max_glyphs
        self.glyph_start[slot] = start
        self.glyph_count[slot] = layout(slot, entry.word, start)

    def _scatter(
        self,
        slot: int,
        avoid_well: bool,
        well_x: float,
        well_y: float,
        reach: float,
    ) -> None:
        margin_x = self._aspect + FIELD.wrap_margin
        x = 0.0
        y = 0.0
        for _ in range(8):
            x = self._rng.range(-margin_x, margin_x)
            y = self._rng.range(-1.0 - FIELD.wrap_margin, 1.0 + FIELD.wrap_margin)
            if not avoid_well:
                break
            dx = x - well_x
            dy = y - well_y
            if dx * dx + dy * dy > reach * reach * 1.3:
                break
        self.pos_x[slot] = x
        self.pos_y[slot] = y

        angle = self._rng.range(0.0, math.tau)
        speed = FIELD.drift_speed * self._rng.range(0.5, 1.5)
        self.velocity_x[slot] = math.cos(angle) * speed
        self.velocity_y[slot] = math.sin(angle) * speed
        self.depth[slot] = self._rng.range(FIELD.depth_far, FIELD.depth_near)
        self.size[slot] = self._rng.range(FIELD.word_em_min, FIELD.word_em_max)
        self.state[slot] = WordState.DRIFT
        self.timer[slot] = 0.0
        self.alpha[slot] = 0.0
        self.immune_until[slot] = 0.0

    def _recycle(self, slot: int, well: WellInput, layout: Layout) -> None:
        deck = self._deck
        if deck is None:
            return
        wants_target = self._rng.next() < FIELD.target_share
        self._assign(slot, deck.next(wants_target), layout)
        self._scatter(slot, well.active, well.x, well.y, well.reach_radius)
        self.glyphs_dirty = True

    def update(self, dt: float, well: WellInput, layout: Layout) -> None:  # noqa: PLR0912, PLR0915
        """Advance physics and raise horizon events for one display frame."""

        self._clock += dt
        self.event_count = 0

        wrap_x = self._aspect + FIELD.wrap_margin
        wrap_y = 1.0 + FIELD.wrap_margin
        span_x = wrap_x * 2.0
        span_y = wrap_y * 2.0
        soft_squared = FIELD.soft * FIELD.soft
        reach_squared = well.reach_radius * well.reach_radius
        horizon_squared = well.horizon_radius * well.horizon_radius
        fade_step = dt / FIELD.fade_in_sec

        for slot in range(self.count):
            state = self.state[slot]

            if state == WordState.SWALLOWED:
                self.timer[slot] += dt
                elapsed = self.timer[slot]
                progress = min(1.0, elapsed / FIELD.swallow_sec)
                easing = min(1.0, progress * progress * 1.8)
                self.pos_x[slot] += (well.x - self.pos_x[slot]) * easing
                self.pos_y[slot] += (well.y - self.pos_y[slot]) * easing
                self.velocity_x[slot] = 0.0
                self.velocity_y[slot] = 0.0
                self.alpha[slot] = 1.0 - progress
                if elapsed >= FIELD.swallow_sec:
                    self._recycle(slot, well, layout)
                continue

            if state == WordState.REJECTED:
                self.timer[slot] += dt
                if self.timer[slot] >= FIELD.reject_sec:
                    self.state[slot] = WordState.DRIFT
                    self.timer[slot] = 0.0

            if self.alpha[slot] < 1.0:
                self.alpha[slot] = min(1.0, self.alpha[slot] + fade_step)

            velocity_x = self.velocity_x[slot]
            velocity_y = self.velocity_y[slot]
            drag = FIELD.drag

            if well.active and well.pull_scale != 0.0:
                dx = well.x - self.pos_x[slot]
                dy = well.y - self.pos_y[slot]
                radius_squared = dx * dx + dy * dy

                if radius_squared < reach_squared:
                    radius = math.sqrt(radius_squared) or ZERO_DISTANCE
                    inverse_radius = 1.0 / radius
                    normal_x = dx * inverse_radius
                    normal_y = dy * inverse_radius
                    acceleration = FIELD.pull * well.pull_scale / (radius_squared + soft_squared)
                    tangent = FIELD.swirl * abs(well.pull_scale) / (radius + FIELD.soft)
                    velocity_x += (normal_x * acceleration - normal_y * tangent) * dt
                    velocity_y += (normal_y * acceleration + normal_x * tangent) * dt
                    drag = FIELD.drag_near

            damping = math.exp(-drag * dt)
            velocity_x *= damping
            velocity_y *= damping
            speed_squared = velocity_x * velocity_x + velocity_y * velocity_y
            if speed_squared > FIELD.max_speed * FIELD.max_speed:
                scale = FIELD.max_speed / math.sqrt(speed_squared)
                velocity_x *= scale
                velocity_y *= scale

            self.velocity_x[slot] = velocity_x
            self.velocity_y[slot] = velocity_y
            x = self.pos_x[slot] + velocity_x * dt
            y = self.pos_y[slot] + velocity_y * dt

            if x > wrap_x or x < -wrap_x:
                x -= math.floor((x + wrap_x) / span_x) * span_x
            if y > wrap_y or y < -wrap_y:
                y -= math.floor((y + wrap_y) / span_y) * span_y
            self.pos_x[slot] = x
            self.pos_y[slot] = y

            if not well.judging or horizon_squared <= 0.0:
                continue
            if self._clock < self.immune_until[slot]:
                continue
            horizon_x = well.x - x
            horizon_y = well.y - y
            if horizon_x * horizon_x + horizon_y * horizon_y > horizon_squared:
                continue

            if self.is_target[slot] == 1:
                self.state[slot] = WordState.SWALLOWED
                self.timer[slot] = 0.0
                self._raise(slot, EventKind.SWALLOWED)
            else:
                distance = math.sqrt(horizon_x * horizon_x + horizon_y * horizon_y) or ZERO_DISTANCE
                self.velocity_x[slot] = -horizon_x / distance * FIELD.reject_speed
                self.velocity_y[slot] = -horizon_y / distance * FIELD.reject_speed
                self.state[slot] = WordState.REJECTED
                self.timer[slot] = 0.0
                self.immune_until[slot] = self._clock + FIELD.reject_immune_sec
                self._raise(slot, EventKind.REJECTED)

    def _raise(self, slot: int, kind: EventKind) -> None:
        if self.event_count >= EVENT_CAPACITY:
            return
        self.event_slot[self.event_count] = slot
        self.event_kind[self.event_count] = kind
        self.event_count += 1

    def pack_state(self, output: MutableSequence[float], texture_width: int) -> None:
        """Pack field data into the two RGBA rows consumed by the glyph shader."""

        second_row = texture_width * 4
        for slot in range(FIELD.max_words):
            offset = slot * 4
            if slot >= self.count:
                output[second_row + offset] = 0.0
                continue

            output[offset] = self.pos_x[slot]
            output[offset + 1] = self.pos_y[slot]
            output[offset + 2] = self.velocity_x[slot]
            output[offset + 3] = self.velocity_y[slot]

            state = self.state[slot]
            swallowed = state == WordState.SWALLOWED
            shrink = (
                1.0 - min(1.0, self.timer[slot] / FIELD.swallow_sec) * 0.7 if swallowed else 1.0
            )
            output[second_row + offset] = self.alpha[slot]
            output[second_row + offset + 1] = self.size[slot] * shrink
            output[second_row + offset + 2] = self.depth[slot]

            if state == WordState.REJECTED:
                output[second_row + offset + 3] = 1.0 - min(
                    1.0, self.timer[slot] / FIELD.reject_sec
                )
            elif swallowed:
                output[second_row + offset + 3] = -(
                    0.35 + 0.65 * min(1.0, self.timer[slot] / FIELD.swallow_sec)
                )
            else:
                output[second_row + offset + 3] = 0.0

    @property
    def glyph_total(self) -> int:
        return self.count * FIELD.max_glyphs

    @property
    def targets_visible(self) -> int:
        count = 0
        for slot in range(self.count):
            if self.is_target[slot] == 1 and self.state[slot] != WordState.SWALLOWED:
                count += 1
        return count
