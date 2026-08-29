"""Analog fist control and hysteretic vortex state machine."""

from __future__ import annotations

import math
from enum import IntEnum
from typing import Protocol

from .config import FIST


class HandSignal(Protocol):
    present: bool
    fistness: float


class Well(IntEnum):
    AWAY = 0
    OPEN = 1
    COLLAPSED = 2
    SPENT = 3


WELL_NAMES = ("away", "open", "collapsed", "spent")
COLLAPSE_EPSILON = 1e-3


class VacuumRecognizer:
    """Recognize deliberate open/close gestures without boundary oscillation."""

    def __init__(self) -> None:
        self.state = Well.AWAY
        self.fistness = 0.0
        self.raw_fistness = 0.0
        self.collapse = 0.0

        self.collapsed = False
        self.released = False
        self.spent = False
        self.collapse_ms = 0.0

        self._above_ms = 0.0
        self._below_ms = 0.0
        self._open_ms = 0.0
        self._cooldown_ms = 0.0
        self._last_ms = -1.0
        self._was_present = False

    def update(self, hand: HandSignal, time_ms: float) -> None:
        """Fold one measured detection into the analog value and state machine."""

        self.collapsed = False
        self.released = False
        self.spent = False

        elapsed_ms = 0.0 if self._last_ms < 0.0 else min(200.0, time_ms - self._last_ms)
        self._last_ms = time_ms

        if not hand.present:
            if self._was_present:
                self.hard_reset()
            self._was_present = False
            self.collapse *= math.exp(-elapsed_ms / 90.0)
            return

        if not self._was_present:
            self.fistness = hand.fistness
            self._above_ms = 0.0
            self._below_ms = 0.0
            self._open_ms = 0.0
        self._was_present = True

        self.raw_fistness = hand.fistness
        self.fistness += (hand.fistness - self.fistness) * FIST.smooth

        if self.fistness >= FIST.collapse_on:
            self._above_ms += elapsed_ms
        else:
            self._above_ms = 0.0

        if self.fistness <= FIST.collapse_off:
            self._below_ms += elapsed_ms
        else:
            self._below_ms = 0.0

        if self.fistness <= FIST.open_on:
            self._open_ms += elapsed_ms
        else:
            self._open_ms = 0.0

        if self._cooldown_ms > 0.0:
            self._cooldown_ms -= elapsed_ms

        self._step(elapsed_ms)

    def _step(self, elapsed_ms: float) -> None:
        if self.state is Well.AWAY:
            if self._open_ms >= FIST.open_hold_ms:
                self.state = Well.OPEN
        elif self.state is Well.OPEN:
            if self._above_ms >= FIST.min_hold_ms and self._cooldown_ms <= 0.0:
                self.state = Well.COLLAPSED
                self.collapse_ms = 0.0
                self.collapsed = True
        elif self.state is Well.COLLAPSED:
            self.collapse_ms += elapsed_ms
            if self._below_ms >= FIST.release_hold_ms:
                self.state = Well.OPEN
                self.released = True
                self._cooldown_ms = FIST.cooldown_ms
                self.collapse_ms = 0.0
            elif self.collapse_ms >= FIST.max_collapse_ms:
                self.state = Well.SPENT
                self.spent = True
        elif self.state is Well.SPENT and self._below_ms >= FIST.release_hold_ms:
            self.state = Well.OPEN
            self.released = True
            self._cooldown_ms = FIST.cooldown_ms
            self.collapse_ms = 0.0

        target = 1.0 if self.state is Well.COLLAPSED else 0.0
        rate = elapsed_ms / (90.0 if target > self.collapse else 130.0)
        self.collapse += (target - self.collapse) * min(1.0, rate)
        if self.collapse < COLLAPSE_EPSILON:
            self.collapse = 0.0

    @property
    def swallowing(self) -> bool:
        return self.state in (Well.OPEN, Well.COLLAPSED)

    def hard_reset(self) -> None:
        """Drop all gesture latches after a hand leaves the frame."""

        self.state = Well.AWAY
        self.fistness = 0.0
        self.raw_fistness = 0.0
        self.collapsed = False
        self.released = False
        self.spent = False
        self.collapse_ms = 0.0
        self._above_ms = 0.0
        self._below_ms = 0.0
        self._open_ms = 0.0
        self._cooldown_ms = 0.0

    @property
    def state_name(self) -> str:
        try:
            return WELL_NAMES[int(self.state)]
        except IndexError:
            return "?"
