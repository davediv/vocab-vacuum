from __future__ import annotations

from typing import Any

import pytest

from tests.dom_fakes import FakeDocument, FakeElement
from vocab_vacuum.config import PERF
from vocab_vacuum.hud import PAINT_INTERVAL_MS, Hud, HudInput
from vocab_vacuum.performance import Performance


class FakeContext:
    def __init__(self) -> None:
        self.strokeStyle = ""
        self.lineWidth = 0.0
        self.calls: list[tuple[Any, ...]] = []

    def clearRect(self, *args: Any) -> None:
        self.calls.append(("clearRect", *args))

    def beginPath(self) -> None:
        self.calls.append(("beginPath",))

    def moveTo(self, *args: Any) -> None:
        self.calls.append(("moveTo", *args))

    def lineTo(self, *args: Any) -> None:
        self.calls.append(("lineTo", *args))

    def stroke(self) -> None:
        self.calls.append(("stroke", self.strokeStyle, self.lineWidth))


class FakeCanvas(FakeElement):
    def __init__(self, context: FakeContext | None) -> None:
        super().__init__("canvas")
        self.width = 0
        self.height = 0
        self.context = context

    def getContext(self, kind: str) -> FakeContext | None:
        return self.context if kind == "2d" else None


class HudDocument(FakeDocument):
    def __init__(self, context: FakeContext | None = None) -> None:
        super().__init__(("hud",))
        self.context = context if context is not None else FakeContext()
        self.canvas: FakeCanvas | None = None

    def createElement(self, kind: str) -> FakeElement:
        if kind == "canvas":
            self.canvas = FakeCanvas(self.context)
            return self.canvas
        return super().createElement(kind)


class MissingContextDocument(FakeDocument):
    def __init__(self) -> None:
        super().__init__(("hud",))

    def createElement(self, kind: str) -> FakeElement:
        return FakeCanvas(None) if kind == "canvas" else super().createElement(kind)


def is_hidden(document: FakeDocument, identifier: str) -> bool:
    return bool(document.nodes[identifier].hidden)


def is_visible(hud: Hud) -> bool:
    return bool(hud.visible)


def info() -> HudInput:
    return HudInput(
        draw_calls=9,
        particles=9216,
        glyphs=420,
        words=48,
        hand=True,
        delegate="GPU",
        state="collapsed",
        fistness=0.8,
        raw_fistness=0.85,
        tip_distance=1.1,
        horizon_radius=0.2,
        reach_radius=0.8,
        renderer="A very long fake graphics processor name",
    )


def feed(performance: Performance, frame_ms: float, work_ms: float) -> None:
    now = 1000.0
    performance.begin_frame(now)
    performance.begin_frame(now + frame_ms)
    performance.end_frame(now + frame_ms + work_ms)


def test_constructor_builds_fixed_resolution_sparkline_and_toggle() -> None:
    document = HudDocument()
    document.nodes["hud"].hidden = True
    hud = Hud(document)

    assert len(document.nodes["hud"].children) == 2
    assert document.canvas is not None
    assert (document.canvas.width, document.canvas.height) == (240, 40)
    assert (document.canvas.style.width, document.canvas.style.height) == ("120px", "20px")

    hud.toggle()
    assert is_visible(hud)
    assert not is_hidden(document, "hud")
    hud.toggle()
    assert not is_visible(hud)
    assert is_hidden(document, "hud")


def test_update_is_hidden_and_time_throttled() -> None:
    document = HudDocument()
    hud = Hud(document)
    performance = Performance()

    hud.update(performance, info(), 1000.0)
    assert not hasattr(document.nodes["hud"].children[0], "innerHTML")

    hud.toggle()
    hud.update(performance, info(), 1000.0)
    first = document.nodes["hud"].children[0].innerHTML
    hud.update(performance, info(), 1000.0 + PAINT_INTERVAL_MS - 1)
    assert document.nodes["hud"].children[0].innerHTML == first


def test_update_reports_metrics_and_draws_red_sparkline_over_budget() -> None:
    document = HudDocument()
    hud = Hud(document)
    performance = Performance(lambda: 12.5)
    feed(performance, 25.0, 12.0)
    performance.detect_ms = 7.5
    performance.detect_hz = 30.0
    performance.low_power = True
    hud.toggle()

    hud.update(performance, info(), 1000.0)

    text = document.nodes["hud"].children[0].innerHTML
    assert "low power" in text
    assert "render   <i>" in text
    assert "particles<b>  9216</b>" in text
    assert "tracked  GPU" in text
    assert "collapsed" in text
    assert "A very long fake graphics" in text
    assert document.context.calls[0][0] == "clearRect"
    strokes = [call for call in document.context.calls if call[0] == "stroke"]
    assert strokes[-1][1] == "#FF3D7F"
    assert len([call for call in document.context.calls if call[0] == "lineTo"]) == PERF.history


def test_heap_unavailable_uses_dash_and_fast_frames_draw_green() -> None:
    document = HudDocument()
    hud = Hud(document)
    performance = Performance()
    feed(performance, 10.0, 2.0)
    hud.toggle()

    hud.update(performance, info(), 1000.0)

    text = document.nodes["hud"].children[0].innerHTML
    assert "     -</b> mb" in text
    strokes = [call for call in document.context.calls if call[0] == "stroke"]
    assert strokes[-1][1] == "#3FD68C"


def test_missing_canvas_context_fails_clearly() -> None:
    with pytest.raises(RuntimeError, match="perf sparkline"):
        Hud(MissingContextDocument())
