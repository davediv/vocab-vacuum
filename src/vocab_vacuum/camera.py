"""Browser camera acquisition, bounded playback startup, and shutdown."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from .browser import ProxyPool, javascript, js_object
from .config import VIDEO

PLAYBACK_TIMEOUT_SECONDS = 4.0
FIRST_FRAME_TIMEOUT_SECONDS = 3.0


@dataclass(frozen=True)
class CameraInfo:
    width: int
    height: int
    fps: float
    label: str


async def start_camera(
    video: Any,
    *,
    navigator: Any = None,
    object_factory: Callable[[Mapping[str, object]], Any] | None = None,
) -> CameraInfo:
    """Open the front camera, relaxing ideal constraints when necessary."""

    browser_navigator = navigator if navigator is not None else javascript().navigator
    make_object = object_factory or js_object
    attempts: tuple[Mapping[str, object], ...] = (
        {
            "video": {
                "facingMode": "user",
                "width": {"ideal": VIDEO.width},
                "height": {"ideal": VIDEO.height},
                "frameRate": {"ideal": VIDEO.fps},
            },
            "audio": False,
        },
        {"video": {"facingMode": "user"}, "audio": False},
        {"video": True, "audio": False},
    )

    stream: Any = None
    last_error: Exception | None = None
    for constraints in attempts:
        try:
            stream = await browser_navigator.mediaDevices.getUserMedia(make_object(constraints))
            break
        except Exception as error:
            last_error = error
            if getattr(error, "name", "") == "NotAllowedError":
                raise

    if stream is None:
        if last_error is not None:
            raise last_error
        msg = "no camera available"
        raise RuntimeError(msg)

    video.srcObject = stream
    video.playsInline = True
    video.muted = True
    await start_playback(video)

    tracks = stream.getVideoTracks()
    track = tracks[0] if len(tracks) > 0 else None
    settings = track.getSettings() if track is not None else None
    width = int(video.videoWidth or _property(settings, "width", VIDEO.width))
    height = int(video.videoHeight or _property(settings, "height", VIDEO.height))
    fps = float(_property(settings, "frameRate", VIDEO.fps))
    label = str(getattr(track, "label", None) or "camera")
    return CameraInfo(width=width, height=height, fps=fps, label=label)


async def start_playback(
    video: Any,
    *,
    playback_timeout: float = PLAYBACK_TIMEOUT_SECONDS,
    frame_timeout: float = FIRST_FRAME_TIMEOUT_SECONDS,
    proxy_pool: ProxyPool | None = None,
) -> None:
    """Start playback and wait for a first frame, never indefinitely."""

    try:
        play_result = video.play()
    except Exception:
        play_result = None
    if play_result is not None:
        await _settle_with_timeout(play_result, playback_timeout)
    if video.videoWidth != 0:
        return

    loop = asyncio.get_running_loop()
    first_frame: asyncio.Future[None] = loop.create_future()
    proxies = proxy_pool if proxy_pool is not None else ProxyPool()

    def done(*_args: object) -> None:
        if not first_frame.done():
            first_frame.set_result(None)

    callback = proxies.keep(done)
    video.addEventListener("loadeddata", callback)
    video.addEventListener("resize", callback)
    try:
        await asyncio.wait_for(first_frame, timeout=frame_timeout)
    except asyncio.TimeoutError:
        pass
    finally:
        video.removeEventListener("loadeddata", callback)
        video.removeEventListener("resize", callback)
        proxies.discard(callback)


async def _settle_with_timeout(awaitable: Any, timeout: float) -> None:
    async def settle() -> None:
        with suppress(Exception):
            await awaitable

    with suppress(asyncio.TimeoutError):
        await asyncio.wait_for(settle(), timeout=timeout)


def stop_camera(video: Any) -> None:
    stream = video.srcObject
    if stream is None:
        return
    for track in stream.getTracks():
        track.stop()
    video.srcObject = None


def _property(value: Any, name: str, fallback: Any) -> Any:
    if value is None:
        return fallback
    result = value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)
    return result if result is not None else fallback
