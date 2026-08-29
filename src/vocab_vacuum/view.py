"""Slow parallax sway plus transient shake, aberration, and flash state."""

from __future__ import annotations

import math
from array import array

from .config import FX

SETTLED_SHAKE = 1e-3
SETTLED_ABERRATION = 1e-4
SETTLED_FLASH = 1e-3


class View:
    """Maintain the column-major view matrix without frame-time allocation."""

    def __init__(self) -> None:
        self.matrix = array("f", (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0))
        self.shake = 0.0
        self.aberration = 0.0
        self.flash = 0.0
        self._time = 0.0

    def pulse(self, strength: float) -> None:
        self.shake = min(1.6, self.shake + strength)
        self.aberration = min(1.4, self.aberration + strength)
        self.flash = min(1.0, self.flash + strength * 0.45)

    def update(self, dt_seconds: float) -> None:
        self._time += dt_seconds

        self.shake *= math.exp(-dt_seconds / (FX.shake_life / 3.0))
        self.aberration *= math.exp(-dt_seconds / (FX.aberration_life / 3.0))
        self.flash *= math.exp(-dt_seconds / 0.06)
        if self.shake < SETTLED_SHAKE:
            self.shake = 0.0
        if self.aberration < SETTLED_ABERRATION:
            self.aberration = 0.0
        if self.flash < SETTLED_FLASH:
            self.flash = 0.0

        sway_x = math.sin(self._time * 0.21) * 0.010 + math.sin(self._time * 0.13) * 0.006
        sway_y = math.cos(self._time * 0.17) * 0.008 + math.sin(self._time * 0.11) * 0.005

        shake = self.shake
        strength = shake * shake * 0.09
        translation_x = sway_x + strength * (
            math.sin(self._time * 61.0) * 0.6 + math.sin(self._time * 37.3) * 0.4
        )
        translation_y = sway_y + strength * (
            math.sin(self._time * 53.7) * 0.6 + math.sin(self._time * 29.1) * 0.4
        )
        rotation = shake * shake * 0.022 * math.sin(self._time * 43.1)
        zoom = 1.0 + shake * 0.03

        cosine = math.cos(rotation) * zoom
        sine = math.sin(rotation) * zoom
        matrix = self.matrix
        matrix[0] = cosine
        matrix[1] = sine
        matrix[2] = 0.0
        matrix[3] = -sine
        matrix[4] = cosine
        matrix[5] = 0.0
        matrix[6] = translation_x
        matrix[7] = translation_y
        matrix[8] = 1.0

    def reset(self) -> None:
        self.shake = 0.0
        self.aberration = 0.0
        self.flash = 0.0
        self.update(0.0)
