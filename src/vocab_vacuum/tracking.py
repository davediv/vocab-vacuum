"""Independent camera-frame hand-tracking clock for the browser application."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from typing import Any, cast

from .browser import ProxyPool, asset_url, bridge, javascript, js_object
from .config import TRACKING, VIDEO
from .demo import DemoHand
from .landmarks import HandFrame, Point

LANDMARK_MINIMUM = 21
RATE_WINDOW_MS = 500.0


def _browser_now() -> float:
    return float(javascript().performance.now())


def _browser_set_timeout(callback: Any, delay_ms: float) -> Any:
    return javascript().setTimeout(callback, delay_ms)


def _browser_clear_timeout(handle: Any) -> None:
    javascript().clearTimeout(handle)


class Tracker:
    """Run MediaPipe at camera rate while rendering reads the latest hand state."""

    def __init__(
        self,
        *,
        runtime: Any = None,
        object_factory: Callable[[Mapping[str, object]], Any] | None = None,
        clock: Callable[[], float] | None = None,
        set_timeout: Callable[[Any, float], Any] | None = None,
        clear_timeout: Callable[[Any], None] | None = None,
        proxy_pool: ProxyPool | None = None,
    ) -> None:
        self.hand = HandFrame()
        self.delegate = "GPU"
        self.detect_ms = 0.0
        self.detect_hz = 0.0
        self.running = False
        self.low_power = False
        self.on_detect: Callable[[float], None] | None = None
        self.demo: DemoHand | None = None

        self._runtime = runtime
        self._object_factory = object_factory
        self._clock = clock or _browser_now
        self._set_timeout = set_timeout or _browser_set_timeout
        self._clear_timeout = clear_timeout or _browser_clear_timeout
        self._proxies = proxy_pool if proxy_pool is not None else ProxyPool()

        self._landmarker: Any = None
        self._video: Any = None
        self._last_timestamp = -1.0
        self._next_detection_ms = -1.0
        self._detection_interval_ms = 0.0
        self._video_frame_handle = 0
        self._poll_timer: Any = None
        self._last_polled_time = -1.0
        self._hz_count = 0
        self._hz_since = 0.0
        self._video_callback: Any = None
        self._poll_callback: Any = None

    async def load(self, on_progress: Callable[[str], None] | None = None) -> None:
        if self.demo is not None:
            self.delegate = "CPU"
            return

        if on_progress is not None:
            on_progress("Loading hand model")
        runtime = self._runtime if self._runtime is not None else bridge()
        make_object = self._object_factory or js_object
        fileset = await runtime.FilesetResolver.forVisionTasks(asset_url("wasm"))
        options = self._options("GPU")

        try:
            self._landmarker = await runtime.HandLandmarker.createFromOptions(
                fileset, make_object(options)
            )
            self.delegate = "GPU"
        except Exception:
            if on_progress is not None:
                on_progress("Loading hand model (CPU)")
            self._landmarker = await runtime.HandLandmarker.createFromOptions(
                fileset, make_object(self._options("CPU"))
            )
            self.delegate = "CPU"

    def _options(self, delegate: str) -> Mapping[str, object]:
        return {
            "baseOptions": {
                "modelAssetPath": asset_url("models/hand_landmarker.task"),
                "delegate": delegate,
            },
            "runningMode": "VIDEO",
            "numHands": TRACKING.num_hands,
            "minHandDetectionConfidence": TRACKING.min_hand_detection_confidence,
            "minHandPresenceConfidence": TRACKING.min_hand_presence_confidence,
            "minTrackingConfidence": TRACKING.min_tracking_confidence,
        }

    def set_video_aspect(self, aspect: float) -> None:
        self.hand.set_aspect(aspect)

    def set_low_power(self, enabled: bool) -> None:
        if enabled == self.low_power:
            return
        self.low_power = enabled
        self._detection_interval_ms = 1000.0 / TRACKING.low_power_fps if enabled else 0.0
        self._next_detection_ms = -1.0

    def start(self, video: Any) -> None:
        if self.running:
            return
        self._video = video
        self.running = True
        self._ensure_callbacks()
        self._schedule()

    def stop(self) -> None:
        self.running = False
        if self._poll_timer is not None:
            self._clear_timeout(self._poll_timer)
        self._poll_timer = None

        cancel = getattr(self._video, "cancelVideoFrameCallback", None)
        if self._video_frame_handle and callable(cancel):
            cancel(self._video_frame_handle)
        self._video_frame_handle = 0

    def close(self) -> None:
        self.stop()
        if self._landmarker is not None:
            close = getattr(self._landmarker, "close", None)
            if callable(close):
                close()
            self._landmarker = None
        self._proxies.destroy_all()
        self._video_callback = None
        self._poll_callback = None

    def _ensure_callbacks(self) -> None:
        if self._video_callback is None:
            self._video_callback = self._proxies.keep(self._on_video_frame)
        if self._poll_callback is None:
            self._poll_callback = self._proxies.keep(self._on_poll)

    def _schedule(self) -> None:
        video = self._video
        if not self.running or video is None:
            return

        request_frame = getattr(video, "requestVideoFrameCallback", None)
        if callable(request_frame):
            self._video_frame_handle = int(request_frame(self._video_callback))
            return
        self._poll_timer = self._set_timeout(self._poll_callback, 1000 / VIDEO.fps)

    def _on_video_frame(self, *_args: object) -> None:
        self._video_frame_handle = 0
        self._detect()
        self._schedule()

    def _on_poll(self, *_args: object) -> None:
        self._poll_timer = None
        video = self._video
        if video is not None and float(video.currentTime) != self._last_polled_time:
            self._last_polled_time = float(video.currentTime)
            self._detect()
        self._schedule()

    def _detect(self) -> None:
        video = self._video
        if video is None or int(video.videoWidth) == 0:
            return
        demo = self.demo
        if demo is None and self._landmarker is None:
            return

        now = self._clock()
        if self._next_detection_ms >= 0.0 and now < self._next_detection_ms:
            return
        self._next_detection_ms = now + self._detection_interval_ms
        if demo is not None:
            self._detect_demo(demo, now)
            return

        timestamp = self._last_timestamp + 1.0 if now <= self._last_timestamp else now
        self._last_timestamp = timestamp

        started = self._clock()
        result: Any = None
        with suppress(Exception):
            result = self._landmarker.detectForVideo(video, timestamp)
        self.detect_ms = self._clock() - started

        points = _first_hand(result)
        if points is not None and len(points) >= LANDMARK_MINIMUM:
            self.hand.ingest(points, now)
        else:
            self.hand.mark_missing()

        self._count_rate(now)
        if self.on_detect is not None:
            self.on_detect(now)

    def _detect_demo(self, demo: DemoHand, now: float) -> None:
        demo.update(now)
        self.detect_ms = 0.0

        if demo.present:
            self.hand.ingest(demo.points, now)
        else:
            self.hand.mark_missing()

        self._count_rate(now)
        if self.on_detect is not None:
            self.on_detect(now)

    def _count_rate(self, now: float) -> None:
        if self._hz_since == 0.0:
            self._hz_since = now
        self._hz_count += 1
        elapsed = now - self._hz_since
        if elapsed >= RATE_WINDOW_MS:
            self.detect_hz = self._hz_count * 1000.0 / elapsed
            self._hz_count = 0
            self._hz_since = now

    def predict(self, now_ms: float) -> None:
        self.hand.predict(now_ms)


def _first_hand(result: Any) -> Sequence[Point] | None:
    if result is None:
        return None
    landmarks = getattr(result, "landmarks", None)
    if landmarks is None or len(landmarks) == 0:
        return None
    return cast(Sequence[Point], landmarks[0])
