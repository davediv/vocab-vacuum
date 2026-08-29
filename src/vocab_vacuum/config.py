"""Immutable application tuning values.

All behavior and rendering constants live here so the browser and CPython test
paths read the same values.  The frozen dataclasses make the TypeScript
``as const`` contract explicit in Python.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class VideoConfig:
    width: int = 640
    height: int = 480
    fps: int = 30


@dataclass(frozen=True)
class LandmarkIndices:
    """MediaPipe landmark indices for one hand."""

    count: int = 21
    wrist: int = 0
    thumb_mcp: int = 2
    thumb_tip: int = 4
    index_mcp: int = 5
    index_pip: int = 6
    index_tip: int = 8
    middle_mcp: int = 9
    middle_pip: int = 10
    middle_tip: int = 12
    ring_mcp: int = 13
    ring_pip: int = 14
    ring_tip: int = 16
    pinky_mcp: int = 17
    pinky_pip: int = 18
    pinky_tip: int = 20


@dataclass(frozen=True)
class TrackingConfig:
    num_hands: int = 1
    min_hand_detection_confidence: float = 0.5
    min_hand_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    min_cutoff: float = 1.0
    beta: float = 0.007
    d_cutoff: float = 1.0
    max_extrapolate_ms: int = 40
    max_extrapolate_step: float = 0.05
    extrapolate_hold_ms: int = 34
    extrapolate_falloff: float = 0.5
    forget_frames: int = 5


@dataclass(frozen=True)
class FistConfig:
    open_dist: float = 1.62
    closed_dist: float = 0.98
    smooth: float = 0.42
    open_on: float = 0.42
    open_hold_ms: int = 110
    collapse_on: float = 0.62
    min_hold_ms: int = 70
    collapse_off: float = 0.40
    release_hold_ms: int = 60
    max_collapse_ms: int = 900
    cooldown_ms: int = 180


@dataclass(frozen=True)
class FieldConfig:
    count: int = 48
    count_low: int = 40
    max_words: int = 64
    max_glyphs: int = 14
    target_share: float = 0.42
    word_em_min: float = 0.078
    word_em_max: float = 0.104
    drift_speed: float = 0.085
    depth_near: float = 0.34
    depth_far: float = -0.40
    pull: float = 0.44
    soft: float = 0.12
    pull_base: float = 0.30
    pull_gain: float = 0.85
    swirl: float = 0.55
    drag: float = 0.62
    drag_near: float = 1.05
    max_speed: float = 3.4
    reach_scale: float = 4.6
    reach_min: float = 0.62
    reach_max: float = 1.35
    horizon_base: float = 0.55
    horizon_gain: float = 0.80
    hand_world_min: float = 0.16
    hand_world_max: float = 0.40
    stretch_speed: float = 2.1
    stretch_max: float = 2.6
    swallow_sec: float = 0.28
    reject_sec: float = 0.55
    reject_speed: float = 1.9
    reject_immune_sec: float = 1.1
    fade_in_sec: float = 0.5
    wrap_margin: float = 0.22


@dataclass(frozen=True)
class RoundConfig:
    seconds: int = 30
    penalty_sec: float = 1.5
    ready_seconds: int = 3


@dataclass(frozen=True)
class PerformanceConfig:
    window: int = 60
    degrade_ms: int = 20
    degrade_hold_ms: int = 2000
    budget_ms: float = 16.6
    history: int = 120


@dataclass(frozen=True)
class EffectsConfig:
    particle_tex: int = 96
    particle_tex_low: int = 64
    bloom_divisor: int = 4
    bloom_divisor_low: int = 8
    pop_life: float = 0.42
    shake_life: float = 0.42
    aberration_life: float = 0.5


@dataclass(frozen=True)
class RecordConfig:
    width: int = 1080
    height: int = 1920
    width_low: int = 720
    height_low: int = 1280
    fps: int = 30
    max_seconds: int = 30
    countdown_seconds: int = 3
    bitrate: int = 8_000_000
    mime_candidates: tuple[str, ...] = (
        "video/mp4;codecs=avc1",
        "video/webm;codecs=vp9",
        "video/webm;codecs=vp8",
        "video/webm",
    )


@dataclass(frozen=True)
class ColorConfig:
    base: str = "#0B0F1A"
    green: str = "#3FD68C"
    yellow: str = "#FFC531"
    magenta: str = "#FF3D7F"
    text: str = "#F2F4F0"


@dataclass(frozen=True)
class RgbConfig:
    green: tuple[float, float, float] = (0.25, 0.84, 0.55)
    yellow: tuple[float, float, float] = (1.0, 0.77, 0.19)
    magenta: tuple[float, float, float] = (1.0, 0.24, 0.5)
    text: tuple[float, float, float] = (0.95, 0.96, 0.94)


VIDEO: Final = VideoConfig()
LM: Final = LandmarkIndices()
TIPS: Final = (LM.thumb_tip, LM.index_tip, LM.middle_tip, LM.ring_tip, LM.pinky_tip)
MCPS: Final = (LM.index_mcp, LM.middle_mcp, LM.ring_mcp, LM.pinky_mcp)
TRACKING: Final = TrackingConfig()
FIST: Final = FistConfig()
FIELD: Final = FieldConfig()
ROUND: Final = RoundConfig()
PERF: Final = PerformanceConfig()
FX: Final = EffectsConfig()
RECORD: Final = RecordConfig()
COLORS: Final = ColorConfig()
RGB: Final = RgbConfig()
STORAGE_KEY: Final = "vocab-vacuum.v1"
