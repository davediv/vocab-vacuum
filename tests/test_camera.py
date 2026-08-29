from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.camera import start_camera, start_playback, stop_camera
from vocab_vacuum.config import VIDEO


class CameraError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class FakeProxy:
    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.destroyed = False

    def __call__(self, *args: object) -> None:
        self.callback(*args)

    def destroy(self) -> None:
        self.destroyed = True


class FakeTrack:
    def __init__(self) -> None:
        self.label = "Front Camera"
        self.settings: dict[str, object] = {
            "width": 800,
            "height": 600,
            "frameRate": 29.97,
        }
        self.stopped = False

    def getSettings(self) -> dict[str, object]:
        return self.settings

    def stop(self) -> None:
        self.stopped = True


class FakeStream:
    def __init__(self) -> None:
        self.track = FakeTrack()

    def getVideoTracks(self) -> list[FakeTrack]:
        return [self.track]

    def getTracks(self) -> list[FakeTrack]:
        return [self.track]


class FakeMediaDevices:
    def __init__(self, outcomes: list[FakeStream | BaseException]) -> None:
        self.outcomes = outcomes
        self.constraints: list[object] = []

    async def getUserMedia(self, constraints: object) -> FakeStream:
        self.constraints.append(constraints)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeNavigator:
    def __init__(self, outcomes: list[FakeStream | BaseException]) -> None:
        self.mediaDevices = FakeMediaDevices(outcomes)


class FakeVideo:
    def __init__(self, *, width: int = 640, play_error: BaseException | None = None) -> None:
        self.srcObject: Any = None
        self.playsInline = False
        self.muted = False
        self.videoWidth = width
        self.videoHeight = 480 if width else 0
        self.play_error = play_error
        self.listeners: dict[str, list[Any]] = {}

    async def _play(self) -> None:
        if self.play_error is not None:
            raise self.play_error

    def play(self) -> Any:
        return self._play()

    def addEventListener(self, name: str, callback: Any) -> None:
        self.listeners.setdefault(name, []).append(callback)

    def removeEventListener(self, name: str, callback: Any) -> None:
        self.listeners[name].remove(callback)

    def dispatch(self, name: str) -> None:
        for callback in list(self.listeners.get(name, [])):
            callback()


def plain_object(values: Mapping[str, object]) -> dict[str, object]:
    return dict(values)


def test_camera_uses_ideal_front_camera_constraints_and_reports_settings() -> None:
    async def scenario() -> tuple[FakeStream, FakeNavigator, FakeVideo, Any]:
        stream = FakeStream()
        navigator = FakeNavigator([stream])
        video = FakeVideo(width=0)
        task = asyncio.create_task(
            start_camera(video, navigator=navigator, object_factory=plain_object)
        )
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        video.videoWidth = 800
        video.videoHeight = 600
        video.dispatch("loadeddata")
        return stream, navigator, video, await task

    stream, navigator, video, info = asyncio.run(scenario())

    first = navigator.mediaDevices.constraints[0]
    assert isinstance(first, dict)
    assert first["video"] == {
        "facingMode": "user",
        "width": {"ideal": VIDEO.width},
        "height": {"ideal": VIDEO.height},
        "frameRate": {"ideal": VIDEO.fps},
    }
    assert info.width == 800
    assert info.height == 600
    assert info.fps == pytest.approx(29.97)
    assert info.label == "Front Camera"
    assert video.srcObject is stream
    assert video.playsInline
    assert video.muted


def test_camera_relaxes_constraints_after_device_errors() -> None:
    stream = FakeStream()
    navigator = FakeNavigator(
        [CameraError("OverconstrainedError"), CameraError("NotReadableError"), stream]
    )

    asyncio.run(start_camera(FakeVideo(), navigator=navigator, object_factory=plain_object))

    assert len(navigator.mediaDevices.constraints) == 3
    assert navigator.mediaDevices.constraints[-1] == {"video": True, "audio": False}


def test_camera_does_not_retry_denied_permission() -> None:
    navigator = FakeNavigator([CameraError("NotAllowedError"), FakeStream()])

    with pytest.raises(CameraError, match="NotAllowedError"):
        asyncio.run(start_camera(FakeVideo(), navigator=navigator, object_factory=plain_object))

    assert len(navigator.mediaDevices.constraints) == 1


def test_playback_waits_for_loaded_data_and_releases_event_proxy() -> None:
    async def scenario() -> tuple[FakeVideo, ProxyPool]:
        video = FakeVideo(width=0)
        pool = ProxyPool(FakeProxy)
        task = asyncio.create_task(start_playback(video, frame_timeout=0.1, proxy_pool=pool))
        for _ in range(10):
            await asyncio.sleep(0)
            if "resize" in video.listeners:
                break
        assert "resize" in video.listeners
        video.videoWidth = 640
        video.dispatch("resize")
        await task
        return video, pool

    video, pool = asyncio.run(scenario())

    assert len(pool) == 0
    assert video.listeners == {"loadeddata": [], "resize": []}


def test_playback_errors_and_missing_frames_are_bounded() -> None:
    video = FakeVideo(width=0, play_error=RuntimeError("autoplay blocked"))

    asyncio.run(
        start_playback(
            video,
            playback_timeout=0.01,
            frame_timeout=0.001,
            proxy_pool=ProxyPool(FakeProxy),
        )
    )

    assert video.videoWidth == 0


def test_stop_camera_stops_every_track_and_detaches_stream() -> None:
    video = FakeVideo()
    stream = FakeStream()
    video.srcObject = stream

    stop_camera(video)

    assert stream.track.stopped
    assert video.srcObject is None
