"""Synthetic MediaPipe landmarks used by geometry and gesture tests."""

from __future__ import annotations

from vocab_vacuum.config import LM
from vocab_vacuum.landmarks import RawPoint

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


def make_hand(
    *,
    center_x: float = 0.5,
    center_y: float = 0.5,
    scale: float = 0.12,
    curl: float = 0.0,
    aspect: float = 4.0 / 3.0,
) -> list[RawPoint]:
    """Build 21 raw, unmirrored hand landmarks."""

    points = [RawPoint(0.5, 0.5) for _ in range(LM.count)]

    def put(index: int, local_x: float, local_y: float) -> None:
        points[index].x = 1.0 - (center_x + local_x * scale / aspect)
        points[index].y = center_y + local_y * scale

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
        put(
            base + 2,
            _lerp(mcp_x + direction_x * 0.68, mcp_x * 0.95, curl),
            _lerp(mcp_y + direction_y * 0.68, mcp_y * 0.95, curl),
        )
        put(
            base + 3,
            _lerp(mcp_x + direction_x * 0.95, mcp_x * 0.85, curl),
            _lerp(mcp_y + direction_y * 0.95, mcp_y * 0.85, curl),
        )

    return points


def _lerp(start: float, end: float, value: float) -> float:
    return start + (end - start) * value
