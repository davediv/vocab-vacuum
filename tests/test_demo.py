from __future__ import annotations

from typing import Any

import pytest

from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.config import LM
from vocab_vacuum.demo import DemoHand, create_demo_stream
from vocab_vacuum.landmarks import HandFrame


class FakeProxy:
    def __init__(self, callback: Any) -> None:
        self.callback = callback

    def __call__(self) -> None:
        self.callback()

    def destroy(self) -> None:
        return


class FakeGradient:
    def __init__(self) -> None:
        self.stops: list[tuple[float, str]] = []

    def addColorStop(self, offset: float, color: str) -> None:
        self.stops.append((offset, color))


class FakeContext:
    def __init__(self) -> None:
        self.fillStyle: Any = None
        self.font = ""
        self.rectangles: list[tuple[float, float, float, float]] = []
        self.text: list[tuple[str, float, float]] = []

    def createLinearGradient(self, *_args: object) -> FakeGradient:
        return FakeGradient()

    def fillRect(self, x: float, y: float, width: float, height: float) -> None:
        self.rectangles.append((x, y, width, height))

    def fillText(self, text: str, x: float, y: float) -> None:
        self.text.append((text, x, y))


class FakeCanvas:
    def __init__(self) -> None:
        self.width = 0
        self.height = 0
        self.context = FakeContext()
        self.stream = object()
        self.capture_fps = 0

    def getContext(self, kind: str) -> FakeContext | None:
        return self.context if kind == "2d" else None

    def captureStream(self, fps: int) -> object:
        self.capture_fps = fps
        return self.stream


class FakeDocument:
    def __init__(self) -> None:
        self.canvas = FakeCanvas()

    def createElement(self, kind: str) -> FakeCanvas:
        assert kind == "canvas"
        return self.canvas


def test_scripted_hand_moves_and_stays_inside_a_camera_frame() -> None:
    hand = DemoHand()
    hand.update(1000.0)
    first = [(point.x, point.y) for point in hand.points]
    hand.update(2500.0)

    assert len(hand.points) == LM.count
    assert first != [(point.x, point.y) for point in hand.points]
    assert all(0.0 < point.x < 1.0 and 0.0 < point.y < 1.0 for point in hand.points)


def test_scripted_hand_drives_real_fist_measurement_through_a_wide_range() -> None:
    demo = DemoHand()
    frame = HandFrame()
    frame.set_aspect(4 / 3)
    values: list[float] = []

    for step in range(180):
        now = step * 50.0
        demo.update(now)
        frame.ingest(demo.points, now)
        values.append(frame.fistness)

    assert min(values) < 0.2
    assert max(values) > 0.8


def test_demo_stream_paints_immediately_and_on_a_thirty_hz_timer() -> None:
    document = FakeDocument()
    callbacks: list[Any] = []
    delays: list[float] = []
    cleared: list[int] = []
    proxies = ProxyPool(FakeProxy)

    def set_interval(callback: Any, delay: float) -> int:
        callbacks.append(callback)
        delays.append(delay)
        return 1

    stream = create_demo_stream(
        document=document,
        set_interval=set_interval,
        clear_interval=cleared.append,
        proxy_pool=proxies,
    )

    assert stream.stream is document.canvas.stream
    assert (document.canvas.width, document.canvas.height) == (640, 480)
    assert document.canvas.capture_fps == 30
    assert document.canvas.context.text[-1][0] == "demo mode — no camera"
    assert delays == [pytest.approx(1000 / 30)]
    before = len(document.canvas.context.rectangles)
    callbacks[0]()
    assert len(document.canvas.context.rectangles) > before

    stream.close()
    stream.close()
    assert cleared == [1]
    assert len(proxies) == 0
