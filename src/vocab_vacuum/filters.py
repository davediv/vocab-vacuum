"""Allocation-stable filters and deterministic random utilities."""

from __future__ import annotations

import math
from array import array

from .config import TRACKING


class OneEuroBank:
    """One Euro filters stored as flat arrays, one channel per signal axis."""

    def __init__(self, channels: int) -> None:
        self.channels = channels
        self._x_hat = array("f", [0.0]) * channels
        self._dx_hat = array("f", [0.0]) * channels
        self._primed = bytearray(channels)

    def reset(self) -> None:
        """Drop history so a reacquired hand snaps to its new position."""

        self._primed[:] = bytes(self.channels)

    def filter(self, channel: int, value: float, dt: float) -> float:
        """Filter one sample, where *dt* is seconds since the previous sample."""

        if not self._primed[channel]:
            self._primed[channel] = 1
            self._x_hat[channel] = value
            self._dx_hat[channel] = 0.0
            return value

        previous = self._x_hat[channel]
        derivative = (value - previous) / dt

        derivative_alpha = _alpha(TRACKING.d_cutoff, dt)
        derivative_hat = self._dx_hat[channel] + derivative_alpha * (
            derivative - self._dx_hat[channel]
        )
        self._dx_hat[channel] = derivative_hat

        cutoff = TRACKING.min_cutoff + TRACKING.beta * abs(derivative_hat)
        value_alpha = _alpha(cutoff, dt)
        value_hat = previous + value_alpha * (value - previous)
        self._x_hat[channel] = value_hat
        return value_hat


def _alpha(cutoff: float, dt: float) -> float:
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class RollingMean:
    """Fixed-size rolling mean backed by a preallocated float32 ring."""

    def __init__(self, size: int) -> None:
        if size <= 0:
            msg = "rolling mean size must be positive"
            raise ValueError(msg)
        self.size = size
        self._buffer = array("f", [0.0]) * size
        self._head = 0
        self._filled = 0
        self._sum = 0.0

    def push(self, value: float) -> float:
        if self._filled == self.size:
            self._sum -= self._buffer[self._head]
        else:
            self._filled += 1
        self._buffer[self._head] = value
        self._sum += value
        self._head = (self._head + 1) % self.size
        return self.mean

    @property
    def mean(self) -> float:
        return 0.0 if self._filled == 0 else self._sum / self._filled

    @property
    def full(self) -> bool:
        return self._filled == self.size

    def clear(self) -> None:
        self._head = 0
        self._filled = 0
        self._sum = 0.0


class Rng:
    """xorshift32 with the same unsigned semantics as the original client."""

    _MASK_32 = 0xFFFF_FFFF

    def __init__(self, seed: int = 0x02F6_E2B1) -> None:
        self._state = seed & self._MASK_32 or 1

    def next(self) -> float:
        """Return a uniform value in ``[0, 1)``."""

        state = self._state
        state ^= (state << 13) & self._MASK_32
        state ^= state >> 17
        state ^= (state << 5) & self._MASK_32
        self._state = state & self._MASK_32
        return (self._state & 0xFF_FFFF) / 0x100_0000

    def range(self, low: float, high: float) -> float:
        return low + self.next() * (high - low)

    def int(self, count: int) -> int:
        if count <= 0:
            msg = "random integer range must be positive"
            raise ValueError(msg)
        return min(count - 1, int(self.next() * count))
