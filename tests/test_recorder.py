from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping
from types import SimpleNamespace
from typing import Any, cast

from tests.dom_fakes import FakeDocument, FakeElement, FakeProxy
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.config import RECORD
from vocab_vacuum.recorder import Recorder, RecorderState

RECORDER_IDS = (
    "record-btn",
    "countdown",
    "countdown-num",
    "preview",
    "preview-video",
    "preview-share",
    "preview-download",
    "preview-close",
)


class FakeTrack:
    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


class FakeStream:
    def __init__(self) -> None:
        self.track = FakeTrack()

    def getTracks(self) -> list[FakeTrack]:
        return [self.track]


class FakeCanvas:
    def __init__(self, stream: FakeStream | None = None, error: Exception | None = None) -> None:
        self.stream = stream or FakeStream()
        self.error = error
        self.fps: list[int] = []

    def captureStream(self, fps: int) -> FakeStream:
        self.fps.append(fps)
        if self.error is not None:
            raise self.error
        return self.stream


class FakeMediaRecorder:
    def __init__(self, stream: FakeStream, options: dict[str, object]) -> None:
        self.stream = stream
        self.options = options
        self.ondataavailable: Any = None
        self.onstop: Any = None
        self.started: list[int] = []
        self.stop_error: Exception | None = None

    def start(self, interval: int) -> None:
        self.started.append(interval)

    def stop(self) -> None:
        if self.stop_error is not None:
            raise self.stop_error
        if callable(self.onstop):
            self.onstop()

    def data(self, blob: Any) -> None:
        self.ondataavailable(SimpleNamespace(data=blob))


class FakeMediaFactory:
    def __init__(self, supported: tuple[str, ...] = ("video/webm;codecs=vp8",)) -> None:
        self.supported = supported
        self.instances: list[FakeMediaRecorder] = []

    def isTypeSupported(self, mime: str) -> bool:
        return mime in self.supported

    def new(self, stream: FakeStream, options: dict[str, object]) -> FakeMediaRecorder:
        recorder = FakeMediaRecorder(stream, options)
        self.instances.append(recorder)
        return recorder


class FakeBlob:
    def __init__(self, parts: list[Any], content_type: str) -> None:
        self.parts = parts
        self.type = content_type
        self.size = sum(getattr(part, "size", 0) for part in parts)


class FakeBlobFactory:
    def new(self, parts: list[Any], options: dict[str, object]) -> FakeBlob:
        return FakeBlob(parts, str(options["type"]))


class FakeFile:
    def __init__(self, parts: list[Any], name: str, content_type: str) -> None:
        self.parts = parts
        self.name = name
        self.type = content_type


class FakeFileFactory:
    def new(self, parts: list[Any], name: str, options: dict[str, object]) -> FakeFile:
        return FakeFile(parts, name, str(options["type"]))


class FakeURL:
    def __init__(self) -> None:
        self.created: list[Any] = []
        self.revoked: list[str] = []

    def createObjectURL(self, blob: Any) -> str:
        self.created.append(blob)
        return f"blob:clip-{len(self.created)}"

    def revokeObjectURL(self, url: str) -> None:
        self.revoked.append(url)


class ShareError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class FakeNavigator:
    def __init__(self, *, can_share: bool = True, error: Exception | None = None) -> None:
        self.can_share = can_share
        self.error = error
        self.checked: list[dict[str, object]] = []
        self.shared: list[dict[str, object]] = []

    def canShare(self, payload: dict[str, object]) -> bool:
        self.checked.append(payload)
        return self.can_share

    async def share(self, payload: dict[str, object]) -> None:
        self.shared.append(payload)
        if self.error is not None:
            raise self.error


class PreviewVideo(FakeElement):
    def __init__(self) -> None:
        super().__init__("video", "preview-video")
        self.played = 0
        self.paused = 0
        self.loaded = 0

    async def play(self) -> None:
        self.played += 1

    def pause(self) -> None:
        self.paused += 1

    def load(self) -> None:
        self.loaded += 1


class Timers:
    def __init__(self) -> None:
        self.next_handle = 0
        self.timeouts: dict[int, Any] = {}
        self.intervals: dict[int, Any] = {}
        self.cleared_timeouts: list[int] = []
        self.cleared_intervals: list[int] = []

    def timeout(self, callback: Any, _delay: float) -> int:
        self.next_handle += 1
        self.timeouts[self.next_handle] = callback
        return self.next_handle

    def clear_timeout(self, handle: int) -> None:
        self.cleared_timeouts.append(handle)

    def interval(self, callback: Any, _delay: float) -> int:
        self.next_handle += 1
        self.intervals[self.next_handle] = callback
        return self.next_handle

    def clear_interval(self, handle: int) -> None:
        self.cleared_intervals.append(handle)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def plain_object(values: Mapping[str, object]) -> dict[str, object]:
    return dict(values)


def plain_array(values: object) -> list[Any]:
    assert isinstance(values, list)
    return values.copy()


def run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coroutine)


def make_recorder(
    *,
    canvas: FakeCanvas | None = None,
    media: FakeMediaFactory | None = None,
    navigator: FakeNavigator | None = None,
) -> tuple[
    Recorder,
    FakeDocument,
    Timers,
    Clock,
    FakeMediaFactory,
    FakeURL,
    FakeNavigator,
]:
    document = FakeDocument(RECORDER_IDS)
    document.nodes["preview-video"] = PreviewVideo()
    timers = Timers()
    clock = Clock()
    media_factory = media or FakeMediaFactory()
    urls = FakeURL()
    browser_navigator = navigator or FakeNavigator()
    recorder = Recorder(
        canvas or FakeCanvas(),
        document=document,
        media_recorder=media_factory,
        blob_factory=FakeBlobFactory(),
        file_factory=FakeFileFactory(),
        url_api=urls,
        navigator=browser_navigator,
        object_factory=plain_object,
        array_factory=plain_array,
        clock=clock,
        set_timeout=timers.timeout,
        clear_timeout=timers.clear_timeout,
        set_interval=timers.interval,
        clear_interval=timers.clear_interval,
        spawn=run,
        proxy_pool=ProxyPool(FakeProxy),
    )
    return recorder, document, timers, clock, media_factory, urls, browser_navigator


def roll(recorder: Recorder, timers: Timers) -> FakeMediaRecorder:
    recorder.toggle()
    timers.timeouts[1]()
    timers.timeouts[2]()
    timers.timeouts[3]()
    timers.timeouts[4]()
    assert recorder_state(recorder) is RecorderState.RECORDING
    return cast(FakeMediaRecorder, recorder._recorder)


def recorder_state(recorder: Recorder) -> RecorderState:
    return recorder.state


def test_capability_detection_selects_first_supported_mime_and_hides_when_absent() -> None:
    recorder, document, *_rest = make_recorder()
    assert recorder.supported
    assert recorder.mime == "video/webm;codecs=vp8"
    assert not document.nodes["record-btn"].hidden

    unsupported, unsupported_document, *_ = make_recorder(media=FakeMediaFactory(()))
    assert not unsupported.supported
    assert unsupported_document.nodes["record-btn"].hidden


def test_countdown_updates_numbers_rolls_and_sets_export_framing() -> None:
    recorder, document, timers, _clock, media, _urls, _navigator = make_recorder()
    framing: list[bool] = []
    states: list[RecorderState] = []
    recorder.set_framing = framing.append
    recorder.on_state = states.append

    recorder.toggle()
    assert recorder_state(recorder) is RecorderState.COUNTDOWN
    assert recorder.framing
    assert framing == [True]
    assert document.nodes["record-btn"].classList.contains("recording")
    assert len(timers.timeouts) == RECORD.countdown_seconds + 1

    timers.timeouts[1]()
    assert document.nodes["countdown-num"].textContent == "3"
    timers.timeouts[4]()
    assert recorder_state(recorder) is RecorderState.RECORDING
    assert media.instances[0].started == [1000]
    assert media.instances[0].options == {
        "mimeType": "video/webm;codecs=vp8",
        "videoBitsPerSecond": RECORD.bitrate,
    }
    assert states == [RecorderState.COUNTDOWN, RecorderState.RECORDING]


def test_cancel_countdown_clears_timers_and_restores_idle_framing() -> None:
    recorder, document, timers, *_rest = make_recorder()
    framing: list[bool] = []
    recorder.set_framing = framing.append

    recorder.toggle()
    recorder.toggle()

    assert recorder.state is RecorderState.IDLE
    assert not recorder.framing
    assert framing == [True, False]
    assert document.nodes["countdown"].hidden
    assert len(timers.cleared_timeouts) == 4


def test_recorded_chunks_finish_into_preview_download_and_share_file() -> None:
    recorder, document, timers, _clock, _media, urls, navigator = make_recorder()
    framing: list[bool] = []
    recorder.set_framing = framing.append
    media_recorder = roll(recorder, timers)
    chunk = SimpleNamespace(size=123, type="video/webm")
    media_recorder.data(chunk)

    recorder.stop()

    preview = document.nodes["preview-video"]
    assert recorder.state is RecorderState.PREVIEW
    assert framing == [True, False]
    assert media_recorder.stream.track.stopped
    assert preview.src == "blob:clip-1"
    assert document.nodes["preview-download"].href == "blob:clip-1"
    assert document.nodes["preview-download"].download == "vocab-vacuum.webm"
    assert not document.nodes["preview-share"].hidden
    assert not document.nodes["preview"].hidden
    assert isinstance(preview, PreviewVideo)
    assert preview.played == 1
    assert urls.created[0].parts == [chunk]
    assert navigator.checked

    asyncio.run(recorder.share())
    shared_file = cast(list[FakeFile], navigator.shared[0]["files"])[0]
    assert shared_file.name == "vocab-vacuum.webm"


def test_empty_recording_returns_idle_and_reports_message() -> None:
    recorder, _document, timers, *_rest = make_recorder()
    messages: list[str] = []
    recorder.on_message = messages.append
    roll(recorder, timers)

    recorder.stop()

    assert recorder.state is RecorderState.IDLE
    assert messages == ["Nothing got recorded. Coba lagi?"]


def test_capture_failure_resets_and_reports_reason() -> None:
    recorder, _document, timers, *_rest = make_recorder(
        canvas=FakeCanvas(error=RuntimeError("encoder unavailable"))
    )
    messages: list[str] = []
    recorder.on_message = messages.append

    recorder.toggle()
    timers.timeouts[4]()

    assert recorder.state is RecorderState.IDLE
    assert messages == ["Could not start recording: encoder unavailable"]


def test_remaining_time_max_timer_and_stop_error_fallback() -> None:
    recorder, document, timers, clock, *_rest = make_recorder()
    media_recorder = roll(recorder, timers)
    clock.now += 5500.0
    next(iter(timers.intervals.values()))()
    assert document.nodes["record-btn"].dataset.remaining == "25s"

    media_recorder.stop_error = RuntimeError("already stopped")
    timers.timeouts[max(timers.timeouts)]()
    assert recorder.state is RecorderState.IDLE


def test_share_errors_only_report_non_abort_failures() -> None:
    for error, expected in (
        (ShareError("AbortError"), []),
        (ShareError("NetworkError"), ["Sharing did not work — use Download instead."]),
    ):
        navigator = FakeNavigator(error=error)
        recorder, _document, timers, *_rest = make_recorder(navigator=navigator)
        messages: list[str] = []
        recorder.on_message = messages.append
        active = roll(recorder, timers)
        active.data(SimpleNamespace(size=1, type="video/webm"))
        recorder.stop()

        asyncio.run(recorder.share())
        assert messages == expected


def test_close_preview_resets_video_and_close_revokes_url_and_detaches_buttons() -> None:
    recorder, document, timers, _clock, _media, urls, _navigator = make_recorder()
    active = roll(recorder, timers)
    active.data(SimpleNamespace(size=1, type="video/webm"))
    recorder.stop()
    preview = document.nodes["preview-video"]

    document.nodes["preview-close"].dispatch("click")
    assert recorder.state is RecorderState.IDLE
    assert document.nodes["preview"].hidden
    assert isinstance(preview, PreviewVideo)
    assert (preview.paused, preview.loaded, preview.src) == (1, 1, "")

    recorder.close()
    document.nodes["record-btn"].dispatch("click")
    assert recorder.state is RecorderState.IDLE
    assert urls.revoked == ["blob:clip-1"]


def test_close_during_recording_detaches_native_callbacks_and_stops_stream() -> None:
    recorder, document, timers, *_rest = make_recorder()
    framing: list[bool] = []
    recorder.set_framing = framing.append
    active = roll(recorder, timers)

    recorder.close()
    recorder.close()

    assert recorder.state is RecorderState.IDLE
    assert recorder._recorder is None
    assert active.ondataavailable is None
    assert active.onstop is None
    assert active.stream.track.stopped
    assert framing == [True, False]
    assert document.nodes["countdown"].hidden
    assert not document.nodes["record-btn"].classList.contains("recording")
    assert timers.cleared_intervals
