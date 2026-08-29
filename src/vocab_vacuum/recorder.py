"""Canvas clip capture, countdown, preview, download, and native sharing."""

from __future__ import annotations

import math
from collections.abc import Callable, Coroutine, Mapping
from contextlib import suppress
from enum import Enum
from typing import Any

from .browser import ProxyPool, javascript, js_array, js_object, schedule
from .config import RECORD
from .dom import DomBindings

_BROWSER = object()
CHUNK_INTERVAL_MS = 1000
REMAINING_INTERVAL_MS = 500


class RecorderState(str, Enum):
    IDLE = "idle"
    COUNTDOWN = "countdown"
    RECORDING = "recording"
    PREVIEW = "preview"


def _browser_set_timeout(callback: Any, delay_ms: float) -> Any:
    return javascript().setTimeout(callback, delay_ms)


def _browser_clear_timeout(handle: Any) -> None:
    javascript().clearTimeout(handle)


def _browser_set_interval(callback: Any, delay_ms: float) -> Any:
    return javascript().setInterval(callback, delay_ms)


def _browser_clear_interval(handle: Any) -> None:
    javascript().clearInterval(handle)


def _browser_clock() -> float:
    return float(javascript().performance.now())


class Recorder:
    """Record the compositor canvas without a second render or GPU readback."""

    def __init__(
        self,
        canvas: Any,
        *,
        document: Any = _BROWSER,
        media_recorder: Any = _BROWSER,
        blob_factory: Any = _BROWSER,
        file_factory: Any = _BROWSER,
        url_api: Any = _BROWSER,
        navigator: Any = _BROWSER,
        object_factory: Callable[[Mapping[str, object]], Any] | None = None,
        array_factory: Callable[[object], Any] | None = None,
        clock: Callable[[], float] | None = None,
        set_timeout: Callable[[Any, float], Any] | None = None,
        clear_timeout: Callable[[Any], None] | None = None,
        set_interval: Callable[[Any, float], Any] | None = None,
        clear_interval: Callable[[Any], None] | None = None,
        spawn: Callable[[Coroutine[Any, Any, Any]], Any] | None = None,
        proxy_pool: ProxyPool | None = None,
    ) -> None:
        js: Any = None
        if any(
            value is _BROWSER
            for value in (document, media_recorder, blob_factory, file_factory, url_api, navigator)
        ):
            js = javascript()

        browser_document = js.document if document is _BROWSER else document
        self._media_factory = js.MediaRecorder if media_recorder is _BROWSER else media_recorder
        self._blob_factory = js.Blob if blob_factory is _BROWSER else blob_factory
        self._file_factory = js.File if file_factory is _BROWSER else file_factory
        self._url_api = js.URL if url_api is _BROWSER else url_api
        self._navigator = js.navigator if navigator is _BROWSER else navigator
        self._make_object = object_factory or js_object
        self._make_array = array_factory or js_array
        self._clock = clock or _browser_clock
        self._set_timeout = set_timeout or _browser_set_timeout
        self._clear_timeout = clear_timeout or _browser_clear_timeout
        self._set_interval = set_interval or _browser_set_interval
        self._clear_interval = clear_interval or _browser_clear_interval
        self._spawn = spawn or schedule

        self._canvas = canvas
        self._dom = DomBindings(browser_document, proxy_pool)
        self.state = RecorderState.IDLE
        self.on_state: Callable[[RecorderState], None] | None = None
        self.set_framing: Callable[[bool], None] | None = None
        self.on_message: Callable[[str], None] | None = None

        self._recorder: Any = None
        self._chunks: list[Any] = []
        self._stream: Any = None
        self._url: str | None = None
        self._blob: Any = None
        self._started_at = 0.0
        self._timers: list[Any] = []
        self._tick: Any = None
        self._closed = False

        self._bind_ui()

    def _bind_ui(self) -> None:
        """Resolve recorder controls and keep every callback proxy alive."""

        self._button = self._dom.element("record-btn")
        self._countdown = self._dom.element("countdown")
        self._count_number = self._dom.element("countdown-num")
        self._preview = self._dom.element("preview")
        self._preview_video = self._dom.element("preview-video")
        self._share_button = self._dom.element("preview-share")
        self._download = self._dom.element("preview-download")

        capture = getattr(self._canvas, "captureStream", None)
        self.mime = self._supported_mime() if callable(capture) else ""
        self.supported = bool(self.mime)

        self._dom.listen(self._button, "click", self._toggle_event)
        close_button = self._dom.optional("preview-close")
        if close_button is not None:
            self._dom.listen(close_button, "click", self._close_preview_event)
        self._dom.listen(self._share_button, "click", self._share_event)

        self._count_callbacks = tuple(
            self._dom.keep(self._countdown_step(index)) for index in range(RECORD.countdown_seconds)
        )
        self._roll_callback = self._dom.keep(self._roll_event)
        self._stop_callback = self._dom.keep(self._stop_event)
        self._remaining_callback = self._dom.keep(self._remaining_event)
        self._data_callback = self._dom.keep(self._data_available)
        self._finished_callback = self._dom.keep(self._finished_event)

        if not self.supported:
            self._button.hidden = True

    def _supported_mime(self) -> str:
        factory = self._media_factory
        supported = getattr(factory, "isTypeSupported", None) if factory is not None else None
        if not callable(supported):
            return ""
        return next((mime for mime in RECORD.mime_candidates if bool(supported(mime))), "")

    def _toggle_event(self, *_args: object) -> None:
        self.toggle()

    def _close_preview_event(self, *_args: object) -> None:
        self.close_preview()

    def _share_event(self, *_args: object) -> None:
        self._spawn(self.share())

    def _roll_event(self, *_args: object) -> None:
        self._countdown.hidden = True
        self._roll()

    def _stop_event(self, *_args: object) -> None:
        self.stop()

    def _remaining_event(self, *_args: object) -> None:
        self._update_remaining()

    def _finished_event(self, *_args: object) -> None:
        self._finish()

    def _countdown_step(self, index: int) -> Callable[..., None]:
        def update(*_args: object) -> None:
            self._count_number.textContent = str(RECORD.countdown_seconds - index)

        return update

    def toggle(self) -> None:
        if self.state is RecorderState.IDLE:
            self._begin()
        elif self.state is RecorderState.RECORDING:
            self.stop()
        elif self.state is RecorderState.COUNTDOWN:
            self.cancel()

    def _begin(self) -> None:
        if not self.supported:
            return
        self._set_state(RecorderState.COUNTDOWN)
        if self.set_framing is not None:
            self.set_framing(True)
        self._button.classList.add("recording")
        self._countdown.hidden = False

        for index, callback in enumerate(self._count_callbacks):
            self._timers.append(self._set_timeout(callback, index * 1000))
        self._timers.append(self._set_timeout(self._roll_callback, RECORD.countdown_seconds * 1000))

    def _roll(self) -> None:
        try:
            self._stream = self._canvas.captureStream(RECORD.fps)
            self._chunks.clear()
            options = self._make_object(
                {"mimeType": self.mime, "videoBitsPerSecond": RECORD.bitrate}
            )
            recorder = _construct(self._media_factory, self._stream, options)
            recorder.ondataavailable = self._data_callback
            recorder.onstop = self._finished_callback
            recorder.start(CHUNK_INTERVAL_MS)
            self._recorder = recorder
        except Exception as error:
            if self.on_message is not None:
                self.on_message(f"Could not start recording: {error}")
            self._reset()
            return

        self._started_at = self._clock()
        self._set_state(RecorderState.RECORDING)
        self._update_remaining()
        self._tick = self._set_interval(self._remaining_callback, REMAINING_INTERVAL_MS)
        self._timers.append(self._set_timeout(self._stop_callback, RECORD.max_seconds * 1000))

    def _data_available(self, event: Any) -> None:
        if int(event.data.size) > 0:
            self._chunks.append(event.data)

    def _update_remaining(self) -> None:
        elapsed = (self._clock() - self._started_at) / 1000.0
        remaining = max(0.0, RECORD.max_seconds - elapsed)
        self._button.dataset.remaining = f"{math.ceil(remaining)}s"

    def stop(self) -> None:
        if self.state is not RecorderState.RECORDING or self._recorder is None:
            return
        self._clear_timers()
        try:
            self._recorder.stop()
        except Exception:
            self._finish()

    def cancel(self) -> None:
        self._clear_timers()
        self._countdown.hidden = True
        self._reset()

    def _finish(self) -> None:
        self._clear_timers()
        tracks = self._stream.getTracks() if self._stream is not None else ()
        for track in tracks:
            track.stop()
        self._stream = None
        self._recorder = None
        self._button.classList.remove("recording")
        _delete_attribute(self._button.dataset, "remaining")
        if self.set_framing is not None:
            self.set_framing(False)

        if len(self._chunks) == 0:
            self._set_state(RecorderState.IDLE)
            if self.on_message is not None:
                self.on_message("Nothing got recorded. Coba lagi?")
            return

        content_type = self.mime or "video/webm"
        blob = _construct(
            self._blob_factory,
            self._make_array(self._chunks),
            self._make_object({"type": content_type}),
        )
        self._chunks.clear()
        if self._url is not None:
            self._url_api.revokeObjectURL(self._url)
        self._url = str(self._url_api.createObjectURL(blob))
        self._blob = blob

        extension = "mp4" if "mp4" in content_type else "webm"
        self._preview_video.src = self._url
        self._download.href = self._url
        self._download.download = f"vocab-vacuum.{extension}"
        self._share_button.hidden = not self._can_share(blob, extension)
        self._preview.hidden = False
        self._set_state(RecorderState.PREVIEW)
        self._spawn(_play_ignoring_errors(self._preview_video))

    def _can_share(self, blob: Any, extension: str) -> bool:
        can_share = getattr(self._navigator, "canShare", None)
        share = getattr(self._navigator, "share", None)
        if not callable(can_share) or not callable(share):
            return False
        try:
            file = self._file(blob, extension)
            return bool(can_share(self._make_object({"files": self._make_array([file])})))
        except Exception:
            return False

    def _file(self, blob: Any, extension: str) -> Any:
        return _construct(
            self._file_factory,
            self._make_array([blob]),
            f"vocab-vacuum.{extension}",
            self._make_object({"type": str(blob.type)}),
        )

    async def share(self) -> None:
        if self._blob is None:
            return
        extension = "mp4" if "mp4" in str(self._blob.type) else "webm"
        file = self._file(self._blob, extension)
        try:
            await self._navigator.share(
                self._make_object(
                    {
                        "files": self._make_array([file]),
                        "title": "Vocab Vacuum",
                    }
                )
            )
        except Exception as error:
            if getattr(error, "name", "") != "AbortError" and self.on_message is not None:
                self.on_message("Sharing did not work — use Download instead.")

    def close_preview(self) -> None:
        self._preview.hidden = True
        self._preview_video.pause()
        self._preview_video.removeAttribute("src")
        self._preview_video.load()
        self._set_state(RecorderState.IDLE)

    def _reset(self) -> None:
        self._button.classList.remove("recording")
        _delete_attribute(self._button.dataset, "remaining")
        if self.set_framing is not None:
            self.set_framing(False)
        self._set_state(RecorderState.IDLE)

    def _clear_timers(self) -> None:
        for timer in self._timers:
            self._clear_timeout(timer)
        self._timers.clear()
        if self._tick is not None:
            self._clear_interval(self._tick)
        self._tick = None

    def _set_state(self, state: RecorderState) -> None:
        self.state = state
        if self.on_state is not None:
            self.on_state(state)

    @property
    def framing(self) -> bool:
        return self.state in (RecorderState.COUNTDOWN, RecorderState.RECORDING)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        was_framing = self.framing
        had_preview = self._url is not None
        self._clear_timers()
        if self._recorder is not None:
            self._recorder.ondataavailable = None
            self._recorder.onstop = None
            with suppress(Exception):
                self._recorder.stop()
            self._recorder = None
        if self._stream is not None:
            for track in self._stream.getTracks():
                track.stop()
            self._stream = None
        self._chunks.clear()
        if self._url is not None:
            self._url_api.revokeObjectURL(self._url)
            self._url = None
        self._blob = None
        if had_preview:
            self._preview_video.pause()
            self._preview_video.removeAttribute("src")
            self._preview_video.load()
        self._preview.hidden = True
        self._countdown.hidden = True
        self._button.classList.remove("recording")
        _delete_attribute(self._button.dataset, "remaining")
        if was_framing and self.set_framing is not None:
            self.set_framing(False)
        self.state = RecorderState.IDLE
        self.on_state = None
        self.set_framing = None
        self.on_message = None
        self._dom.close()


async def _play_ignoring_errors(video: Any) -> None:
    with suppress(Exception):
        await video.play()


def _construct(factory: Any, *args: object) -> Any:
    constructor = getattr(factory, "new", None)
    return constructor(*args) if callable(constructor) else factory(*args)


def _delete_attribute(target: Any, name: str) -> None:
    with suppress(AttributeError):
        delattr(target, name)
