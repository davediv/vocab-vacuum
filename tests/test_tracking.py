from __future__ import annotations

import asyncio
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from tests.hand_fixture import make_hand
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.demo import DemoHand
from vocab_vacuum.tracking import Tracker


class FakeProxy:
    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.destroyed = False

    def __call__(self, *args: object) -> None:
        self.callback(*args)

    def destroy(self) -> None:
        self.destroyed = True


class FakeFilesetResolver:
    def __init__(self) -> None:
        self.urls: list[str] = []

    async def forVisionTasks(self, url: str) -> str:
        self.urls.append(url)
        return "fileset"


class FakeHandLandmarkerFactory:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.options: list[dict[str, object]] = []

    async def createFromOptions(self, _fileset: str, options: dict[str, object]) -> Any:
        self.options.append(options)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeLandmarker:
    def __init__(self, results: list[Any]) -> None:
        self.results = results
        self.timestamps: list[float] = []
        self.closed = False

    def detectForVideo(self, _video: Any, timestamp: float) -> Any:
        self.timestamps.append(timestamp)
        outcome = self.results.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def close(self) -> None:
        self.closed = True


class FakeRuntime:
    def __init__(self, outcomes: list[Any]) -> None:
        self.FilesetResolver = FakeFilesetResolver()
        self.HandLandmarker = FakeHandLandmarkerFactory(outcomes)


class FakeVideo:
    def __init__(self) -> None:
        self.videoWidth = 640
        self.currentTime = 0.0
        self.callbacks: dict[int, Any] = {}
        self.cancelled: list[int] = []

    def requestVideoFrameCallback(self, callback: Any) -> int:
        handle = len(self.callbacks) + 1
        self.callbacks[handle] = callback
        return handle

    def cancelVideoFrameCallback(self, handle: int) -> None:
        self.cancelled.append(handle)


class FakePollingVideo:
    def __init__(self) -> None:
        self.videoWidth = 640
        self.currentTime = 0.0


class SequenceClock:
    def __init__(self, values: list[float]) -> None:
        self.values = values

    def __call__(self) -> float:
        return self.values.pop(0)


def plain_object(values: Mapping[str, object]) -> dict[str, object]:
    return dict(values)


def test_demo_load_skips_mediapipe_and_selects_cpu_delegate() -> None:
    tracker = Tracker(runtime=object())
    tracker.demo = DemoHand()

    asyncio.run(tracker.load())

    assert tracker.delegate == "CPU"


def test_load_uses_gpu_options_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vocab_vacuum.tracking.asset_url", lambda path: f"/assets/{path}")
    landmarker = FakeLandmarker([])
    runtime = FakeRuntime([landmarker])
    progress: list[str] = []
    tracker = Tracker(runtime=runtime, object_factory=plain_object)

    asyncio.run(tracker.load(progress.append))

    assert tracker.delegate == "GPU"
    assert progress == ["Loading hand model"]
    assert runtime.FilesetResolver.urls == ["/assets/wasm"]
    options = runtime.HandLandmarker.options[0]
    assert options["runningMode"] == "VIDEO"
    assert options["baseOptions"] == {
        "modelAssetPath": "/assets/models/hand_landmarker.task",
        "delegate": "GPU",
    }


def test_load_falls_back_to_cpu_after_gpu_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vocab_vacuum.tracking.asset_url", lambda path: f"/{path}")
    runtime = FakeRuntime([RuntimeError("delegate failed"), FakeLandmarker([])])
    progress: list[str] = []
    tracker = Tracker(runtime=runtime, object_factory=plain_object)

    asyncio.run(tracker.load(progress.append))

    assert tracker.delegate == "CPU"
    assert progress == ["Loading hand model", "Loading hand model (CPU)"]
    assert runtime.HandLandmarker.options[1]["baseOptions"] == {
        "modelAssetPath": "/models/hand_landmarker.task",
        "delegate": "CPU",
    }


def test_video_frame_clock_detects_ingests_and_reschedules() -> None:
    points = make_hand(center_x=0.3)
    landmarker = FakeLandmarker([SimpleNamespace(landmarks=[points])])
    clock = SequenceClock([100.0, 101.0, 106.5])
    pool = ProxyPool(FakeProxy)
    video = FakeVideo()
    detected: list[float] = []
    tracker = Tracker(clock=clock, proxy_pool=pool)
    tracker._landmarker = landmarker
    tracker.on_detect = detected.append

    tracker.start(video)
    video.callbacks[1]()

    assert tracker.hand.present
    assert tracker.hand.palm_x == pytest.approx(0.3, abs=0.1)
    assert tracker.detect_ms == pytest.approx(5.5)
    assert landmarker.timestamps == [100.0]
    assert detected == [100.0]
    assert len(video.callbacks) == 2

    tracker.stop()
    assert video.cancelled == [2]


def test_timestamp_always_advances_and_failed_detection_marks_missing() -> None:
    landmarker = FakeLandmarker(
        [SimpleNamespace(landmarks=[make_hand()]), RuntimeError("one bad frame")]
    )
    clock = SequenceClock([50.0, 51.0, 52.0, 50.0, 53.0, 54.0])
    tracker = Tracker(clock=clock)
    tracker._landmarker = landmarker
    tracker._video = FakeVideo()

    tracker._detect()
    tracker._detect()

    assert landmarker.timestamps == [50.0, 51.0]
    assert not tracker.hand.present


def test_polling_fallback_skips_duplicate_video_time_and_clears_timer() -> None:
    timers: dict[int, Any] = {}
    cleared: list[int] = []

    def set_timeout(callback: Any, _delay: float) -> int:
        handle = len(timers) + 1
        timers[handle] = callback
        return handle

    video = FakePollingVideo()
    tracker = Tracker(
        clock=SequenceClock([10.0, 11.0, 12.0]),
        set_timeout=set_timeout,
        clear_timeout=cleared.append,
        proxy_pool=ProxyPool(FakeProxy),
    )
    tracker._landmarker = FakeLandmarker([SimpleNamespace(landmarks=[make_hand()])])
    tracker.start(video)

    timers[1]()
    timers[2]()

    assert tracker.hand.present
    assert tracker._landmarker.timestamps == [10.0]
    tracker.stop()
    assert cleared == [3]


def test_demo_detection_and_rate_counter_use_the_same_callback_path() -> None:
    tracker = Tracker(clock=SequenceClock([100.0, 700.0]))
    tracker.demo = DemoHand()
    tracker._video = FakeVideo()
    detections: list[float] = []
    tracker.on_detect = detections.append

    tracker._detect()
    tracker._detect()

    assert tracker.hand.present
    assert detections == [100.0, 700.0]
    assert tracker.detect_hz == pytest.approx(2000 / 600)


def test_low_power_caps_detection_rate_without_delaying_the_first_frame() -> None:
    landmarker = FakeLandmarker(
        [SimpleNamespace(landmarks=[make_hand()]), SimpleNamespace(landmarks=[make_hand()])]
    )
    tracker = Tracker(clock=SequenceClock([100.0, 101.0, 105.0, 120.0, 167.0, 168.0, 170.0]))
    tracker._landmarker = landmarker
    tracker._video = FakeVideo()
    tracker.set_low_power(True)

    tracker._detect()
    tracker._detect()
    tracker._detect()

    assert tracker.low_power
    assert landmarker.timestamps == [100.0, 167.0]

    tracker.set_low_power(False)
    assert tracker._next_detection_ms == -1.0
    assert not tracker.low_power


def test_close_stops_landmarker_and_destroys_callbacks() -> None:
    pool = ProxyPool(FakeProxy)
    landmarker = FakeLandmarker([])
    tracker = Tracker(proxy_pool=pool)
    tracker._landmarker = landmarker
    tracker.start(FakeVideo())

    tracker.close()

    assert landmarker.closed
    assert len(pool) == 0
