"""Mirrored, smoothed hand landmarks and derived gesture geometry."""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence
from typing import Protocol

from .config import FIST, LM, MCPS, TIPS, TRACKING
from .filters import OneEuroBank

COORDS = LM.count * 2


class Point(Protocol):
    x: float
    y: float


class RawPoint:
    """Mutable point compatible with MediaPipe's JavaScript landmark objects."""

    __slots__ = ("x", "y")

    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y


def mirror_x(x: float) -> float:
    """Map a raw camera x coordinate into mirrored display space."""

    return 1.0 - x


def distance_normalized(landmarks: Sequence[float], a: int, b: int, aspect: float) -> float:
    """Measure distance while correcting normalized x for video aspect ratio."""

    dx = (landmarks[a * 2] - landmarks[b * 2]) * aspect
    dy = landmarks[a * 2 + 1] - landmarks[b * 2 + 1]
    return math.sqrt(dx * dx + dy * dy)


def hand_size_of(landmarks: Sequence[float], aspect: float) -> float:
    """Return wrist-to-middle-MCP distance, clamped away from zero."""

    return max(1e-4, distance_normalized(landmarks, LM.wrist, LM.middle_mcp, aspect))


def palm_center_x(landmarks: Sequence[float]) -> float:
    total = landmarks[LM.wrist * 2]
    for index in MCPS:
        total += landmarks[index * 2]
    return total / (len(MCPS) + 1)


def palm_center_y(landmarks: Sequence[float]) -> float:
    total = landmarks[LM.wrist * 2 + 1]
    for index in MCPS:
        total += landmarks[index * 2 + 1]
    return total / (len(MCPS) + 1)


def mean_tip_distance(
    landmarks: Sequence[float],
    aspect: float,
    hand_size: float,
) -> float:
    """Mean fingertip-to-wrist distance measured in hand widths."""

    total = 0.0
    for index in TIPS:
        total += distance_normalized(landmarks, index, LM.wrist, aspect)
    return total / (len(TIPS) * hand_size)


def fistness_from_distance(mean_distance: float) -> float:
    """Map calibrated mean tip distance to the analog closedness range 0..1."""

    value = (FIST.open_dist - mean_distance) / (FIST.open_dist - FIST.closed_dist)
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


class HandFrame:
    """One tracked hand with preallocated measured and predicted state."""

    def __init__(self) -> None:
        self.present = False
        self.missing = 999
        self.lm = array("f", [0.0]) * COORDS
        self.velocity = array("f", [0.0]) * COORDS
        self.view = array("f", [0.0]) * COORDS

        self.hand_size = 0.1
        self.palm_x = 0.5
        self.palm_y = 0.5
        self.view_palm_x = 0.5
        self.view_palm_y = 0.5
        self.tip_distance = 1.6
        self.fistness = 0.0
        self.sample_ms = -1.0

        self._aspect = 4.0 / 3.0
        self._filters = OneEuroBank(COORDS)
        self._primed = False

    def set_aspect(self, aspect: float) -> None:
        self._aspect = aspect

    def ingest(self, points: Sequence[Point], time_ms: float) -> None:
        """Mirror, smooth, differentiate, and derive one MediaPipe detection."""

        elapsed = (time_ms - self.sample_ms) / 1000.0
        dt = 1.0 / 30.0 if self.sample_ms < 0.0 else min(0.2, max(1e-3, elapsed))
        inverse_dt = 1.0 / dt

        for index in range(LM.count):
            point = points[index]
            mirrored_x = mirror_x(point.x)
            measured_y = point.y

            filtered_x = self._filters.filter(index * 2, mirrored_x, dt)
            filtered_y = self._filters.filter(index * 2 + 1, measured_y, dt)

            if self._primed:
                measured_vx = (filtered_x - self.lm[index * 2]) * inverse_dt
                measured_vy = (filtered_y - self.lm[index * 2 + 1]) * inverse_dt
                self.velocity[index * 2] += (measured_vx - self.velocity[index * 2]) * 0.5
                self.velocity[index * 2 + 1] += (measured_vy - self.velocity[index * 2 + 1]) * 0.5

            self.lm[index * 2] = filtered_x
            self.lm[index * 2 + 1] = filtered_y
            self.view[index * 2] = filtered_x
            self.view[index * 2 + 1] = filtered_y

        self.present = True
        self.missing = 0
        self._primed = True
        self.sample_ms = time_ms

        self.hand_size = hand_size_of(self.lm, self._aspect)
        self.palm_x = palm_center_x(self.lm)
        self.palm_y = palm_center_y(self.lm)
        self.view_palm_x = self.palm_x
        self.view_palm_y = self.palm_y
        self.tip_distance = mean_tip_distance(self.lm, self._aspect, self.hand_size)
        self.fistness = fistness_from_distance(self.tip_distance)

    def mark_missing(self) -> None:
        self.present = False
        self.missing += 1
        if self.missing == TRACKING.forget_frames:
            self.reset()

    def reset(self) -> None:
        self._filters.reset()
        for index in range(COORDS):
            self.velocity[index] = 0.0
        self._primed = False
        self.sample_ms = -1.0
        self.fistness = 0.0
        self.tip_distance = FIST.open_dist

    def predict(self, now_ms: float) -> None:
        """Extrapolate landmarks from the detection clock to the display clock."""

        if not self._primed or self.sample_ms < 0.0:
            return
        gap_ms = now_ms - self.sample_ms
        if gap_ms <= 0.0:
            return

        step_seconds = min(gap_ms, TRACKING.max_extrapolate_ms) / 1000.0
        over = max(0.0, gap_ms - TRACKING.extrapolate_hold_ms)
        span = max(1.0, TRACKING.max_extrapolate_ms - TRACKING.extrapolate_hold_ms)
        confidence = 1.0 - TRACKING.extrapolate_falloff * min(1.0, over / span)
        coefficient = step_seconds * confidence
        cap = TRACKING.max_extrapolate_step

        for index in range(COORDS):
            step = self.velocity[index] * coefficient
            if step > cap:
                step = cap
            elif step < -cap:
                step = -cap
            self.view[index] = self.lm[index] + step

        self.view_palm_x = palm_center_x(self.view)
        self.view_palm_y = palm_center_y(self.view)
