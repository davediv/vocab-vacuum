"""Throttled production performance and gesture diagnostics HUD."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import PERF
from .dom import DomBindings
from .performance import Performance

SPARK_WIDTH = 240
SPARK_HEIGHT = 40
PAINT_INTERVAL_MS = 125.0


@dataclass(frozen=True)
class HudInput:
    draw_calls: int
    particles: int
    glyphs: int
    words: int
    hand: bool
    delegate: str
    state: str
    fistness: float
    raw_fistness: float
    tip_distance: float
    horizon_radius: float
    reach_radius: float
    renderer: str


class Hud:
    """Paint diagnostics a few times per second without taxing the frame path."""

    def __init__(self, document: Any = None) -> None:
        self.visible = False
        self._dom = DomBindings(document)
        self._root = self._dom.element("hud")
        self._text = self._dom.create("span")
        spark = self._dom.create("canvas")
        spark.width = SPARK_WIDTH
        spark.height = SPARK_HEIGHT
        spark.style.width = f"{SPARK_WIDTH // 2}px"
        spark.style.height = f"{SPARK_HEIGHT // 2}px"
        context = spark.getContext("2d")
        if context is None:
            msg = "no 2d context for the perf sparkline"
            raise RuntimeError(msg)
        self._context = context
        self._root.append(self._text, spark)
        self._last_paint = 0.0

    def toggle(self) -> None:
        self.visible = not self.visible
        self._root.hidden = not self.visible

    def update(self, performance: Performance, info: HudInput, now: float) -> None:
        if not self.visible or now - self._last_paint < PAINT_INTERVAL_MS:
            return
        self._last_paint = now

        def budget(label: str, milliseconds: float, cap: float) -> str:
            opening, closing = ("<i>", "</i>") if milliseconds > cap else ("<b>", "</b>")
            return f"{label.ljust(9)}{opening}{_pad(milliseconds)}{closing} / {cap:.1f}"

        heap = performance.heap_mb
        lines = [
            f"{'fps'.ljust(9)}<b>{_pad(performance.fps, 1)}</b>"
            f"{'  <i>low power</i>' if performance.low_power else ''}",
            budget("frame", performance.average_ms, PERF.budget_ms),
            budget("render", performance.work_ms, 10.0),
            f"{'detect'.ljust(9)}<b>{_pad(performance.detect_ms)}</b>   "
            f"{performance.detect_hz:.0f} hz",
            f"{'draws'.ljust(9)}<b>{str(info.draw_calls).rjust(6)}</b>",
            f"{'particles'.ljust(9)}<b>{str(info.particles).rjust(6)}</b>",
            f"{'glyphs'.ljust(9)}<b>{str(info.glyphs).rjust(6)}</b>  {info.words} words",
            f"{'heap'.ljust(9)}<b>{'     -' if heap < 0 else _pad(heap, 1)}</b> mb",
            "",
            f"{'hand'.ljust(9)}{'tracked' if info.hand else 'none'}  {info.delegate}",
            f"{'well'.ljust(9)}{info.state}",
            f"{'fist'.ljust(9)}{info.fistness:.3f}  raw {info.raw_fistness:.3f}",
            f"{'tipdist'.ljust(9)}{info.tip_distance:.3f} hand-widths",
            f"{'radii'.ljust(9)}horizon {info.horizon_radius:.3f}  reach {info.reach_radius:.3f}",
            f"{'gpu'.ljust(9)}{info.renderer[:26]}",
            "",
            "frame time, last 120",
        ]
        self._text.innerHTML = "\n".join(lines)
        self._draw_sparkline(performance)

    def _draw_sparkline(self, performance: Performance) -> None:
        context = self._context
        context.clearRect(0, 0, SPARK_WIDTH, SPARK_HEIGHT)

        scale = SPARK_HEIGHT / 33.0
        context.strokeStyle = "rgba(242,244,240,0.22)"
        context.lineWidth = 1
        context.beginPath()
        budget_y = SPARK_HEIGHT - PERF.budget_ms * scale
        context.moveTo(0, budget_y)
        context.lineTo(SPARK_WIDTH, budget_y)
        context.stroke()

        count = PERF.history
        step = SPARK_WIDTH / count
        context.beginPath()
        for index in range(count):
            value = performance.history[(performance.history_head + index) % count]
            y = SPARK_HEIGHT - min(SPARK_HEIGHT, value * scale)
            x = index * step
            if index == 0:
                context.moveTo(x, y)
            else:
                context.lineTo(x, y)
        context.strokeStyle = "#FF3D7F" if performance.average_ms > PERF.budget_ms else "#3FD68C"
        context.lineWidth = 1.5
        context.stroke()

    def close(self) -> None:
        self._dom.close()


def _pad(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".rjust(6)
