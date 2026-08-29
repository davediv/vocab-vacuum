"""Scripted hand and camera stream used by the browser's ``?demo`` mode."""

from __future__ import annotations

import math
from typing import Any

from .browser import ProxyPool, javascript
from .config import FIST, LM
from .landmarks import RawPoint

MCP: tuple[tuple[float, float], ...] = (
    (0.38, -0.9),
    (0.05, -1.0),
    (-0.28, -0.95),
    (-0.55, -0.85),
)

FINGER_DIRECTION: tuple[tuple[float, float], ...] = (
    (0.05, -0.999),
    (0.0, -1.0),
    (-0.08, -0.997),
    (-0.15, -0.989),
)

FINGER_BASE = (LM.index_mcp, LM.middle_mcp, LM.ring_mcp, LM.pinky_mcp)
DEMO_NOTE = f"fist range {FIST.open_dist} - {FIST.closed_dist} hand-widths"


class DemoStream:
    """Own the canvas stream's painting timer and callback proxy."""

    def __init__(
        self,
        stream: Any,
        timer: Any,
        callback: Any,
        clear_interval: Any,
        proxy_pool: ProxyPool,
    ) -> None:
        self.stream = stream
        self._timer = timer
        self._callback = callback
        self._clear_interval = clear_interval
        self._proxies = proxy_pool
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._clear_interval(self._timer)
        self._proxies.discard(self._callback)


class DemoHand:
    """Generate 21 raw landmarks that exercise the production hand pipeline."""

    def __init__(self) -> None:
        self.present = True
        self.points = [RawPoint(0.5, 0.5) for _ in range(LM.count)]
        self._started_ms = -1.0

    def update(self, now_ms: float) -> None:
        if self._started_ms < 0.0:
            self._started_ms = now_ms
        time_seconds = (now_ms - self._started_ms) / 1000.0

        center_x = 0.5 + math.sin(time_seconds * 0.55) * 0.22
        center_y = 0.5 + math.sin(time_seconds * 1.1) * 0.17
        cycle = (math.sin(time_seconds * 0.72) + 1.0) / 2.0
        curl = cycle * cycle
        scale = 0.115 + math.sin(time_seconds * 0.31) * 0.02
        self._write(center_x, center_y, scale, curl)

    def _write(self, center_x: float, center_y: float, scale: float, curl: float) -> None:
        aspect = 4.0 / 3.0

        def put(index: int, local_x: float, local_y: float) -> None:
            point = self.points[index]
            point.x = 1.0 - (center_x + local_x * scale / aspect)
            point.y = center_y + local_y * scale

        put(LM.wrist, 0.0, 0.0)

        thumb_curl = curl * 0.55
        put(1, 0.28 - thumb_curl * 0.1, -0.16)
        put(LM.thumb_mcp, 0.52 - thumb_curl * 0.22, -0.34 + thumb_curl * 0.05)
        put(3, 0.68 - thumb_curl * 0.36, -0.52 + thumb_curl * 0.12)
        put(LM.thumb_tip, 0.8 - thumb_curl * 0.52, -0.68 + thumb_curl * 0.22)

        for finger in range(4):
            mcp_x, mcp_y = MCP[finger]
            direction_x, direction_y = FINGER_DIRECTION[finger]
            base = FINGER_BASE[finger]
            put(base, mcp_x, mcp_y)
            put(base + 1, mcp_x + direction_x * 0.42, mcp_y + direction_y * 0.42)

            tip_out = 0.95 * (1.0 - curl)
            fold_x = mcp_x * (0.85 + 0.1 * (1.0 - curl))
            fold_y = mcp_y * (0.85 + 0.1 * (1.0 - curl))
            put(
                base + 2,
                _lerp(mcp_x + direction_x * 0.68, mcp_x * 0.95, curl),
                _lerp(mcp_y + direction_y * 0.68, mcp_y * 0.95, curl),
            )
            put(
                base + 3,
                _lerp(mcp_x + direction_x * tip_out, fold_x, curl),
                _lerp(mcp_y + direction_y * tip_out, fold_y, curl),
            )


def create_demo_stream(
    *,
    document: Any = None,
    set_interval: Any = None,
    clear_interval: Any = None,
    proxy_pool: ProxyPool | None = None,
) -> DemoStream:
    """Create the animated canvas stream that stands in for a webcam."""

    if document is None or set_interval is None or clear_interval is None:
        js = javascript()
        if document is None:
            document = js.document
        if set_interval is None:
            set_interval = js.setInterval
        if clear_interval is None:
            clear_interval = js.clearInterval
    browser_document = document
    interval = set_interval
    proxies = proxy_pool if proxy_pool is not None else ProxyPool()

    canvas = browser_document.createElement("canvas")
    canvas.width = 640
    canvas.height = 480
    context = canvas.getContext("2d")
    if context is None:
        msg = "demo mode needs a 2d context"
        raise RuntimeError(msg)

    frame = 0

    def paint() -> None:
        nonlocal frame
        frame += 1
        gradient = context.createLinearGradient(0, 0, 0, 480)
        gradient.addColorStop(0, "#16203a")
        gradient.addColorStop(1, "#0b0f1a")
        context.fillStyle = gradient
        context.fillRect(0, 0, 640, 480)
        context.fillStyle = "rgba(63, 214, 140, 0.10)"
        for index in range(12):
            x = ((index * 97 + frame) % 700) - 30
            context.fillRect(x, index * 40, 22, 22)
        context.fillStyle = "rgba(242,244,240,0.5)"
        context.font = "600 22px system-ui, sans-serif"
        context.fillText("demo mode — no camera", 24, 44)

    paint()
    stream = canvas.captureStream(30)
    callback = proxies.keep(paint)
    timer = interval(callback, 1000 / 30)
    return DemoStream(stream, timer, callback, clear_interval, proxies)


def _lerp(start: float, end: float, value: float) -> float:
    return start + (end - start) * value
