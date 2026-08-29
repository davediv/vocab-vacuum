from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.dom_fakes import FakeDocument, FakeProxy
from vocab_vacuum.app import RESULTS_SETTLE_SECONDS, App, Phase
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.config import FIELD, PERF, RECORD, RGB, ROUND
from vocab_vacuum.deck import Category, Deck, WordEntry
from vocab_vacuum.field import EventKind
from vocab_vacuum.gestures import Well
from vocab_vacuum.progress import Settings
from vocab_vacuum.recorder import RecorderState
from vocab_vacuum.renderer import PopKind


class FakeLocation:
    def __init__(self, search: str) -> None:
        self.search = search
        self.reloads = 0

    def reload(self) -> None:
        self.reloads += 1


class FakeWindow:
    def __init__(self, search: str = "") -> None:
        self.location = FakeLocation(search)
        self.innerWidth = 800
        self.innerHeight = 600
        self.devicePixelRatio = 3.0
        self.listeners: dict[str, list[Any]] = {}

    def addEventListener(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def removeEventListener(self, event: str, callback: Any) -> None:
        self.listeners[event].remove(callback)


class Frames:
    def __init__(self) -> None:
        self.next_handle = 0
        self.callbacks: dict[int, Any] = {}
        self.cancelled: list[int] = []

    def request(self, callback: Any) -> int:
        self.next_handle += 1
        self.callbacks[self.next_handle] = callback
        return self.next_handle

    def cancel(self, handle: int) -> None:
        self.cancelled.append(handle)


class FakeConsole:
    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.errors: list[Any] = []

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def error(self, error: Any) -> None:
        self.errors.append(error)


class FakeProgress:
    def __init__(self) -> None:
        self.settings = Settings()
        self.streak = 0
        self.best_streak = 0
        self.collected = 0
        self.learned: set[str] = set()
        self.bests: dict[str, int] = {}
        self.saved = 0
        self.finished: list[tuple[str, int, int]] = []

    def best_for(self, category: str) -> float:
        return float(self.bests.get(category, 0))

    @property
    def learned_count(self) -> int:
        return len(self.learned)

    def collect(self, word: str) -> None:
        self.collected += 1
        self.learned.add(word.lower())

    def finish_round(self, category: str, score: int, mistakes: int) -> bool:
        self.finished.append((category, score, mistakes))
        previous = self.bests.get(category, 0)
        record = score > previous
        if record:
            self.bests[category] = score
        if mistakes == 0 and score > 0:
            self.streak += 1
        elif mistakes > 0:
            self.streak = 0
        return record

    def save(self) -> None:
        self.saved += 1


class FakeShell:
    def __init__(self) -> None:
        self.on_start: Any = None
        self.on_retry: Any = None
        self.on_settings_change: Any = None
        self.settings_open = False
        self.loading: list[str] = []
        self.fatals: list[str] = []
        self.toasts: list[tuple[str, bool]] = []
        self.scores: list[tuple[int, float]] = []
        self.times: list[tuple[float, float]] = []
        self.ready: list[int] = []
        self.hints: list[str] = []
        self.empty: list[bool] = []
        self.play_visible: list[bool] = []
        self.categories: list[str] = []
        self.ghosts: list[float] = []
        self.deck_info = ""
        self.explainer = ""
        self.loading_hidden = False
        self.low_power_toggles: list[bool] = []
        self.penalties = 0
        self.closed = False

    def show_explainer(self, note: str) -> None:
        self.explainer = note

    def hide_explainer(self) -> None:
        self.explainer = ""

    def show_loading(self, message: str) -> None:
        self.loading.append(message)

    def hide_loading(self) -> None:
        self.loading_hidden = True

    def show_fatal(self, message: str) -> None:
        self.fatals.append(message)

    def set_deck_info(self, text: str) -> None:
        self.deck_info = text

    def set_low_power_toggle(self, enabled: bool) -> None:
        self.low_power_toggles.append(enabled)

    def toast(self, text: str, warn: bool = False) -> None:
        self.toasts.append((text, warn))

    def set_play_visible(self, visible: bool) -> None:
        self.play_visible.append(visible)

    def set_category(self, label: str) -> None:
        self.categories.append(label)

    def place_ghost(self, best: float) -> None:
        self.ghosts.append(best)

    def set_score(self, score: int, best: float) -> None:
        self.scores.append((score, best))

    def set_time(self, remaining: float, total: float) -> None:
        self.times.append((remaining, total))

    def set_ready(self, count: int) -> None:
        self.ready.append(count)

    def flash_penalty(self) -> None:
        self.penalties += 1

    def next_reject_line(self) -> str:
        return "Wrong shelf!"

    def set_empty_state(self, visible: bool) -> None:
        self.empty.append(visible)

    def set_hint(self, text: str) -> None:
        self.hints.append(text)

    def toggle_settings(self, opened: bool) -> None:
        self.settings_open = opened

    def close(self) -> None:
        self.closed = True


class FakeResults:
    def __init__(self) -> None:
        self.on_replay: Any = None
        self.on_next_category: Any = None
        self.visible = False
        self.summaries: list[Any] = []
        self.hides = 0
        self.closed = False

    def show(self, summary: Any) -> None:
        self.visible = True
        self.summaries.append(summary)

    def hide(self) -> None:
        self.visible = False
        self.hides += 1

    def close(self) -> None:
        self.closed = True


class FakePerformance:
    def __init__(self) -> None:
        self.low_power = False
        self.on_low_power: Any = None
        self.detect_ms = 0.0
        self.detect_hz = 0.0
        self.frames: list[float] = []
        self.ends: list[float] = []
        self.resumes: list[float] = []

    def set_low_power(self, enabled: bool) -> None:
        self.low_power = enabled

    def begin_frame(self, now: float) -> float:
        self.frames.append(now)
        return 16.0

    def end_frame(self, now: float) -> None:
        self.ends.append(now)

    def resume_at(self, now: float) -> None:
        self.resumes.append(now)


class FakeHud:
    def __init__(self) -> None:
        self.visible = False
        self.toggles = 0
        self.updates: list[Any] = []
        self.closed = False

    def toggle(self) -> None:
        self.visible = not self.visible
        self.toggles += 1

    def update(self, performance: Any, info: Any, now: float) -> None:
        self.updates.append((performance, info, now))

    def close(self) -> None:
        self.closed = True


def hand() -> SimpleNamespace:
    return SimpleNamespace(
        present=False,
        hand_size=0.2,
        view_palm_x=0.5,
        view_palm_y=0.5,
        tip_distance=1.4,
    )


class FakeTracker:
    def __init__(self) -> None:
        self.hand = hand()
        self.demo: Any = None
        self.on_detect: Any = None
        self.delegate = "GPU"
        self.detect_ms = 3.0
        self.detect_hz = 30.0
        self.aspects: list[float] = []
        self.low_power = False
        self.power_modes: list[bool] = []
        self.loaded: list[str] = []
        self.started: list[Any] = []
        self.stops = 0
        self.running = False
        self.predicted: list[float] = []
        self.closed = False

    def set_video_aspect(self, aspect: float) -> None:
        self.aspects.append(aspect)

    def set_low_power(self, enabled: bool) -> None:
        self.low_power = enabled
        self.power_modes.append(enabled)

    async def load(self, progress: Any) -> None:
        progress("Loading hand model")
        self.loaded.append("loaded")

    def start(self, video: Any) -> None:
        if self.running:
            return
        self.running = True
        self.started.append(video)

    def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        self.stops += 1

    def predict(self, now: float) -> None:
        self.predicted.append(now)

    def close(self) -> None:
        self.running = False
        self.closed = True


class FakeRecognizer:
    def __init__(self) -> None:
        self.state = Well.AWAY
        self.fistness = 0.0
        self.raw_fistness = 0.0
        self.collapse = 0.0
        self.collapsed = False
        self.spent = False
        self.swallowing = False
        self.state_name = "away"
        self.updates: list[float] = []

    def update(self, _hand: Any, now: float) -> None:
        self.updates.append(now)


class FakeField:
    def __init__(self) -> None:
        self.count = FIELD.count
        self.glyph_total = FIELD.count * FIELD.max_glyphs
        self.glyphs_dirty = False
        self.event_count = 0
        self.event_slot = [0] * 32
        self.event_kind = [0] * 32
        self.entries: list[WordEntry | None] = [None] * FIELD.max_words
        self.pos_x = [0.0] * FIELD.max_words
        self.pos_y = [0.0] * FIELD.max_words
        self.aspects: list[float] = []
        self.begins: list[tuple[Any, int, Any]] = []
        self.updates: list[SimpleNamespace] = []
        self.packs: list[tuple[Any, int]] = []

    def set_aspect(self, aspect: float) -> None:
        self.aspects.append(aspect)

    def begin(self, round_deck: Any, count: int, layout: Any) -> None:
        self.count = count
        self.glyph_total = count * FIELD.max_glyphs
        self.begins.append((round_deck, count, layout))

    def update(self, _elapsed: float, value: Any, _layout: Any) -> None:
        self.updates.append(SimpleNamespace(**value.__dict__))

    def pack_state(self, output: Any, width: int) -> None:
        self.packs.append((output, width))


class FakeAtlas:
    def __init__(self) -> None:
        self.layouts: list[tuple[int, str, int]] = []

    def layout(self, _glyphs: Any, start: int, _limit: int, slot: int, word: str) -> int:
        self.layouts.append((slot, word, start))
        return 2


class FakeRenderer:
    def __init__(self, _canvas: Any) -> None:
        self.intensity = 1.0
        self.mirror = True
        self.screen_aspect = 4 / 3
        self.world_per_video_y = 2.0
        self.glyphs = [0.0] * (FIELD.max_words * FIELD.max_glyphs * 4)
        self.word_state = [0.0] * (FIELD.max_words * 2 * 4)
        self.glyph_count = 0
        self.atlas = FakeAtlas()
        self.well = SimpleNamespace(
            active=False,
            x=0.0,
            y=0.0,
            alpha=0.0,
            fistness=0.0,
            collapse=0.0,
            horizon_radius=0.16,
            reach_radius=0.8,
            lens_radius=0.2,
        )
        self.view = SimpleNamespace(pulses=[])
        self.view.pulse = self.view.pulses.append
        self.video = SimpleNamespace(uploads=[])
        self.video.upload = self.video.uploads.append
        self.capabilities = SimpleNamespace(renderer="Fake GPU")
        self.draw_calls = 9
        self.particles_drawn = 9216
        self.glyphs_drawn = 500
        self.resizes: list[tuple[float, float]] = []
        self.video_aspects: list[float] = []
        self.low_power: list[bool] = []
        self.flashes: list[Any] = []
        self.pops: list[tuple[float, float, PopKind]] = []
        self.frames: list[tuple[float, float]] = []
        self.uploads = 0
        self.respawns = 0
        self.warmed = 0
        self.closed = False

    def resize(self, width: float, height: float) -> None:
        self.resizes.append((width, height))
        self.screen_aspect = width / height

    def set_video_aspect(self, aspect: float) -> None:
        self.video_aspects.append(aspect)

    def set_low_power(self, enabled: bool) -> None:
        self.low_power.append(enabled)

    def upload_glyphs(self) -> None:
        self.uploads += 1

    def respawn_disc(self) -> None:
        self.respawns += 1

    def warmup(self) -> None:
        self.warmed += 1

    def set_flash_color(self, color: Any) -> None:
        self.flashes.append(color)

    def pop(self, x: float, y: float, kind: PopKind) -> None:
        self.pops.append((x, y, kind))

    def world_x_from_video(self, value: float) -> float:
        return value * 2 - 1

    def world_y_from_video(self, value: float) -> float:
        return 1 - value * 2

    def frame(self, elapsed: float, now: float) -> None:
        self.frames.append((elapsed, now))

    def close(self) -> None:
        self.closed = True


class FakeRecorder:
    def __init__(self, _canvas: Any) -> None:
        self.state = RecorderState.IDLE
        self.set_framing: Any = None
        self.on_message: Any = None
        self.on_state: Any = None
        self.framing = False
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDemoStream:
    def __init__(self) -> None:
        self.stream = "demo-stream"
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeLoader:
    def __init__(self, deck: Deck) -> None:
        self.deck = deck
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Deck:
        self.calls.append(kwargs)
        return self.deck


class CameraError(Exception):
    def __init__(self, name: str, message: str) -> None:
        super().__init__(message)
        self.name = name
        self.message = message


def deck() -> Deck:
    food = Category("food", "FOOD", (WordEntry("Apple", "fruit", "food"),))
    objects = Category("objects", "OBJECTS", (WordEntry("Helmet", "gear", "objects"),))
    return Deck((food, objects), "Test Deck", "built in")


class Bundle(SimpleNamespace):
    pass


def make_app(
    *,
    search: str = "",
    camera_error: Exception | None = None,
) -> tuple[App, Bundle]:
    window = FakeWindow(search)
    document = FakeDocument(("cam", "gl"))
    video = cast(Any, document.nodes["cam"])
    video.videoWidth = 640
    video.videoHeight = 480
    video.srcObject = None
    video.playsInline = False
    video.muted = False
    canvas = document.nodes["gl"]
    frames = Frames()
    console = FakeConsole()
    progress = FakeProgress()
    shell = FakeShell()
    results = FakeResults()
    performance = FakePerformance()
    hud = FakeHud()
    tracker = FakeTracker()
    recognizer = FakeRecognizer()
    field = FakeField()
    loaded_deck = deck()
    loader = FakeLoader(loaded_deck)
    renderers: list[FakeRenderer] = []
    recorders: list[FakeRecorder] = []
    stopped: list[Any] = []
    demo_stream = FakeDemoStream()

    async def camera_starter(_video: Any) -> Any:
        if camera_error is not None:
            raise camera_error
        return SimpleNamespace(width=640, height=480, fps=30, label="camera")

    async def playback(_video: Any) -> None:
        return

    async def next_frame() -> None:
        return

    async def json_fetch(_path: str) -> Mapping[str, object]:
        return {}

    def renderer_factory(value: Any) -> FakeRenderer:
        renderer = FakeRenderer(value)
        renderers.append(renderer)
        return renderer

    def recorder_factory(value: Any) -> FakeRecorder:
        recorder = FakeRecorder(value)
        recorders.append(recorder)
        return recorder

    def spawn(coroutine: Coroutine[Any, Any, Any]) -> Any:
        return asyncio.run(coroutine)

    app = App(
        window=window,
        document=document,
        console=console,
        clock=lambda: 105.0,
        request_frame=frames.request,
        cancel_frame=frames.cancel,
        spawn=spawn,
        next_frame=next_frame,
        proxy_pool=ProxyPool(FakeProxy),
        progress=progress,  # type: ignore[arg-type]
        shell=shell,  # type: ignore[arg-type]
        results=results,  # type: ignore[arg-type]
        performance=performance,  # type: ignore[arg-type]
        hud=hud,  # type: ignore[arg-type]
        tracker=tracker,  # type: ignore[arg-type]
        recognizer=recognizer,  # type: ignore[arg-type]
        field=field,  # type: ignore[arg-type]
        renderer_factory=renderer_factory,
        recorder_factory=recorder_factory,
        deck_loader=loader,
        camera_starter=camera_starter,
        playback_starter=playback,
        camera_stopper=stopped.append,
        demo_stream_factory=lambda: demo_stream,
        json_fetcher=json_fetch,
    )
    bundle = Bundle(
        window=window,
        document=document,
        video=video,
        canvas=canvas,
        frames=frames,
        console=console,
        progress=progress,
        shell=shell,
        results=results,
        performance=performance,
        hud=hud,
        tracker=tracker,
        recognizer=recognizer,
        field=field,
        loader=loader,
        deck=loaded_deck,
        renderers=renderers,
        recorders=recorders,
        stopped=stopped,
        demo_stream=demo_stream,
    )
    return app, bundle


def boot(app: App) -> None:
    asyncio.run(app.boot())


def phase_of(app: App) -> Phase:
    return app.phase


def test_present_explains_privacy_and_retry_reloads() -> None:
    app, bundle = make_app()

    app.present()
    bundle.shell.on_retry()

    assert bundle.shell.explainer == "Everything runs on this device. Nothing is uploaded, ever."
    assert bundle.window.location.reloads == 1


def test_explicit_start_schedules_boot_once() -> None:
    app, bundle = make_app()

    app.start()
    app.start()

    assert app.running
    assert len(bundle.renderers) == 1


def test_boot_initializes_every_layer_and_custom_deck_query() -> None:
    app, bundle = make_app(search="?words=class-b.json")

    boot(app)

    renderer = bundle.renderers[0]
    recorder = bundle.recorders[0]
    assert app.running
    assert bundle.tracker.aspects == [4 / 3]
    assert bundle.tracker.loaded == ["loaded"]
    assert bundle.tracker.started == [bundle.video]
    assert bundle.tracker.power_modes == [False]
    assert renderer.warmed == 1
    assert renderer.respawns == 1
    assert recorder.set_framing == app._set_framing
    assert recorder.on_state == app._on_recorder_state
    assert bundle.loader.calls[0]["words_parameter"] == "class-b.json"
    assert bundle.loader.calls[0]["fetch_json"] is not None
    assert bundle.shell.deck_info == "2 words in 2 categories, from Test Deck (built in)."
    assert bundle.shell.loading_hidden
    assert set(bundle.window.listeners) == {"resize", "orientationchange", "keydown"}
    assert set(bundle.document.listeners) == {"visibilitychange"}
    assert len(bundle.frames.callbacks) == 1


def test_boot_loads_tracking_while_camera_acquisition_is_in_flight() -> None:
    app, bundle = make_app()

    async def scenario() -> None:
        camera_started = asyncio.Event()
        tracking_started = asyncio.Event()

        async def camera_starter(_video: Any) -> Any:
            camera_started.set()
            await tracking_started.wait()
            return SimpleNamespace(width=640, height=480, fps=30, label="camera")

        async def tracker_load(progress: Any) -> None:
            tracking_started.set()
            await camera_started.wait()
            progress("Loading hand model")
            bundle.tracker.loaded.append("loaded")

        app._camera_starter = camera_starter
        bundle.tracker.load = tracker_load
        await asyncio.wait_for(app.boot(), timeout=0.1)

    asyncio.run(scenario())

    assert app.running
    assert bundle.tracker.loaded == ["loaded"]


def test_boot_cancels_inflight_tracking_after_camera_failure() -> None:
    app, bundle = make_app()

    async def scenario() -> bool:
        tracking_started = asyncio.Event()
        never = asyncio.Event()
        cancelled = False

        async def camera_starter(_video: Any) -> Any:
            await tracking_started.wait()
            raise CameraError("NotAllowedError", "permission denied")

        async def tracker_load(_progress: Any) -> None:
            nonlocal cancelled
            tracking_started.set()
            try:
                await never.wait()
            finally:
                cancelled = True

        app._camera_starter = camera_starter
        bundle.tracker.load = tracker_load
        await app.boot()
        return cancelled

    assert asyncio.run(scenario())
    assert not app.running
    assert "camera was blocked" in bundle.shell.fatals[0].lower()


def test_demo_present_boots_without_camera_and_attaches_scripted_stream() -> None:
    app, bundle = make_app(search="?demo")

    app.present()

    assert app.running
    assert bundle.video.srcObject == "demo-stream"
    assert bundle.video.playsInline
    assert bundle.video.muted
    assert bundle.tracker.demo is not None
    assert bundle.shell.toasts[-1] == ("Demo mode — scripted hand, no camera.", False)

    app.destroy()
    assert bundle.demo_stream.closed


def test_boot_maps_permission_failure_and_cleans_camera() -> None:
    app, bundle = make_app(camera_error=CameraError("NotAllowedError", "permission denied"))

    boot(app)

    assert not app.running
    assert "camera was blocked" in bundle.shell.fatals[0].lower()
    assert bundle.stopped == [bundle.video]
    assert len(bundle.console.errors) == 1


def test_boot_failure_closes_resources_created_before_the_error() -> None:
    app, bundle = make_app()

    async def fail_deck(**_kwargs: Any) -> Deck:
        raise RuntimeError("bad deck")

    app._deck_loader = fail_deck
    boot(app)

    assert not app.running
    assert bundle.shell.fatals == ["bad deck"]
    assert bundle.recorders[0].closed
    assert bundle.renderers[0].closed
    assert bundle.tracker.closed
    assert bundle.stopped == [bundle.video]
    assert app.recorder is None
    assert app.renderer is None


def test_round_start_resets_state_and_lays_out_fixed_glyph_regions() -> None:
    app, bundle = make_app()
    boot(app)
    renderer = bundle.renderers[0]
    app.score = 99
    app.mistakes = 4
    app.collected.append(WordEntry("Old", "", "food"))

    app._start_round(bundle.deck.categories[1])
    written = app._layout(3, "Hat", 42)

    assert phase_of(app) is Phase.READY
    assert app.score == 0
    assert app.mistakes == 0
    assert app.collected == []
    assert app.rejected == []
    assert bundle.field.begins[-1][1] == FIELD.count
    assert renderer.glyph_count == FIELD.count * FIELD.max_glyphs
    assert written == 2
    assert renderer.atlas.layouts[-1] == (3, "Hat", 42)
    assert all(renderer.glyphs[(42 + index) * 4] == -1 for index in range(2, FIELD.max_glyphs))


def test_drain_events_scores_targets_penalizes_wrong_words_and_teaches_once() -> None:
    app, bundle = make_app()
    boot(app)
    target = WordEntry("Apple", "fruit", "food")
    wrong = WordEntry("Helmet", "gear", "objects")
    bundle.field.entries[0] = target
    bundle.field.entries[1] = wrong
    bundle.field.entries[2] = wrong
    bundle.field.pos_x[:3] = [0.1, 0.2, 0.3]
    bundle.field.pos_y[:3] = [-0.1, -0.2, -0.3]
    bundle.field.event_slot[:3] = [0, 1, 2]
    bundle.field.event_kind[:3] = [
        EventKind.SWALLOWED,
        EventKind.REJECTED,
        EventKind.REJECTED,
    ]
    bundle.field.event_count = 3
    app.phase = Phase.PLAYING
    before = app.time_left

    app._drain_events()

    renderer = bundle.renderers[0]
    assert app.score == 1
    assert app.mistakes == 2
    assert app.time_left == pytest.approx(before - ROUND.penalty_sec * 2)
    assert app.collected == [target]
    assert app.rejected == [wrong, wrong]
    assert bundle.progress.collected == 1
    assert [pop[2] for pop in renderer.pops] == [
        PopKind.SWALLOW,
        PopKind.REJECT,
        PopKind.REJECT,
    ]
    assert renderer.flashes == [RGB.yellow, RGB.magenta, RGB.magenta]
    assert bundle.shell.penalties == 2
    warning_toasts = [toast for toast in bundle.shell.toasts if toast[1]]
    assert warning_toasts == [("Wrong shelf! -1.5s", True)]
    assert bundle.field.event_count == 0


def test_clock_waits_for_hand_finishes_round_and_delays_replay() -> None:
    app, bundle = make_app()
    boot(app)
    app.ready_left = 0.1

    app._tick_clock(1.0, False, False)
    assert phase_of(app) is Phase.READY
    app._tick_clock(0.2, True, False)
    assert phase_of(app) is Phase.PLAYING

    app.score = 2
    app.time_left = 0.05
    app._tick_clock(0.1, True, False)
    assert phase_of(app) is Phase.OVER
    assert bundle.results.visible
    assert app.category is not None
    assert bundle.progress.finished == [(app.category.id, 2, 0)]

    current_round = app.round
    app._replay(False)
    assert app.round is current_round
    app._tick_clock(RESULTS_SETTLE_SECONDS, True, False)
    assert bundle.tracker.stops == 1
    assert not bundle.tracker.running
    assert app._frame_handle is None
    app._replay(False)
    assert phase_of(app) is Phase.READY
    assert app.round is not current_round
    assert bundle.tracker.running
    assert bundle.tracker.started == [bundle.video, bundle.video]
    assert bundle.performance.resumes == [105.0]
    assert app._frame_handle is not None


def test_recording_preview_stops_hidden_live_work_until_closed() -> None:
    app, bundle = make_app()
    boot(app)
    recorder = bundle.recorders[0]
    renderer = bundle.renderers[0]

    recorder.state = RecorderState.PREVIEW
    recorder.on_state(RecorderState.PREVIEW)

    assert bundle.tracker.stops == 1
    assert not bundle.tracker.running
    assert app._frame_handle is None
    app._loop(100.0)
    assert renderer.frames == []

    recorder.state = RecorderState.IDLE
    recorder.on_state(RecorderState.IDLE)

    assert bundle.tracker.running
    assert bundle.tracker.started == [bundle.video, bundle.video]
    assert bundle.performance.resumes == [105.0]
    assert app._frame_handle is not None


def test_hidden_page_stops_live_work_and_resumes_without_a_time_gap() -> None:
    app, bundle = make_app()
    boot(app)

    bundle.document.hidden = True
    bundle.document.dispatch("visibilitychange")

    assert bundle.tracker.stops == 1
    assert not bundle.tracker.running
    assert app._frame_handle is None

    bundle.document.hidden = False
    bundle.document.dispatch("visibilitychange")

    assert bundle.tracker.running
    assert bundle.performance.resumes == [105.0]
    assert app._frame_handle is not None


def test_boot_stays_idle_when_the_page_became_hidden_during_startup() -> None:
    app, bundle = make_app()
    bundle.document.hidden = True

    boot(app)

    assert app.running
    assert bundle.tracker.started == []
    assert app._frame_handle is None

    bundle.document.hidden = False
    bundle.document.dispatch("visibilitychange")

    assert bundle.tracker.started == [bundle.video]
    assert app._frame_handle is not None


def test_results_keep_live_work_running_until_an_active_recording_finishes() -> None:
    app, bundle = make_app()
    boot(app)
    recorder = bundle.recorders[0]
    recorder.state = RecorderState.RECORDING
    app._finish_round()

    app._tick_clock(RESULTS_SETTLE_SECONDS, True, False)

    assert bundle.tracker.running
    assert bundle.tracker.stops == 0
    assert app._frame_handle is not None

    recorder.state = RecorderState.PREVIEW
    recorder.on_state(RecorderState.PREVIEW)

    assert bundle.tracker.stops == 1
    assert not bundle.tracker.running
    assert app._frame_handle is None


def test_step_maps_hand_to_analog_well_and_pauses_field_and_clock_for_preview() -> None:
    app, bundle = make_app()
    boot(app)
    renderer = bundle.renderers[0]
    recorder = bundle.recorders[0]
    bundle.tracker.hand.present = True
    bundle.tracker.hand.hand_size = 0.15
    bundle.tracker.hand.view_palm_x = 0.7
    bundle.tracker.hand.view_palm_y = 0.4
    bundle.recognizer.state = Well.OPEN
    bundle.recognizer.state_name = "open"
    bundle.recognizer.fistness = 0.5
    bundle.recognizer.collapse = 0.25
    bundle.recognizer.swallowing = True
    app.phase = Phase.PLAYING
    before = app.time_left

    app._step(0.1)

    assert renderer.well.active
    assert renderer.well.x == pytest.approx(0.4)
    assert renderer.well.y == pytest.approx(0.2)
    assert renderer.well.horizon_radius > 0
    assert renderer.well.lens_radius > renderer.well.horizon_radius
    update = bundle.field.updates[-1]
    assert update.active
    assert update.judging
    assert update.pull_scale == pytest.approx(FIELD.pull_base + FIELD.pull_gain * 0.5)
    assert app.time_left == pytest.approx(before - 0.1)

    recorder.state = RecorderState.PREVIEW
    paused_at = app.time_left
    app._step(0.2)
    update = bundle.field.updates[-1]
    assert not update.active
    assert not update.judging
    assert app.time_left == paused_at


def test_canvas_sizing_keyboard_and_low_power_governor_paths() -> None:
    app, bundle = make_app()
    boot(app)
    renderer = bundle.renderers[0]

    assert renderer.resizes[0] == (1600.0, 1200.0)
    bundle.performance.set_low_power(True)
    app._apply_canvas_size()
    assert renderer.resizes[-1] == (1000.0, 750.0)
    app._set_framing(True)
    assert renderer.resizes[-1] == (RECORD.width_low, RECORD.height_low)
    assert bundle.canvas.classList.contains("framed")

    app._on_key(SimpleNamespace(key="d"))
    assert bundle.hud.toggles == 1
    bundle.shell.settings_open = True
    app._on_key(SimpleNamespace(key="Escape"))
    assert not bundle.shell.settings_open

    bundle.performance.on_low_power()
    assert bundle.shell.low_power_toggles[-1]
    assert bundle.tracker.low_power
    assert renderer.low_power[-1]
    assert bundle.shell.toasts[-1][1]


def test_canvas_sizing_caps_large_hidpi_viewports_by_pixel_budget() -> None:
    app, bundle = make_app()
    bundle.window.innerWidth = 1024
    bundle.window.innerHeight = 1366
    boot(app)
    renderer = bundle.renderers[0]

    high_width, high_height = renderer.resizes[-1]
    assert high_width * high_height == pytest.approx(PERF.pixel_budget)
    assert high_width < bundle.window.innerWidth * PERF.pixel_ratio_cap

    bundle.performance.set_low_power(True)
    app._apply_canvas_size()
    low_width, low_height = renderer.resizes[-1]
    assert low_width * low_height == pytest.approx(PERF.pixel_budget_low)
    assert low_width < bundle.window.innerWidth * PERF.pixel_ratio_cap_low


def test_render_loop_uploads_new_video_updates_metrics_and_throttles_low_power() -> None:
    app, bundle = make_app()
    boot(app)
    renderer = bundle.renderers[0]
    initial_requests = len(bundle.frames.callbacks)
    app.video_dirty = True

    app._loop(100.0)

    assert len(bundle.frames.callbacks) == initial_requests + 1
    assert renderer.video.uploads == [bundle.video]
    assert bundle.tracker.predicted == [100.0]
    assert renderer.frames == [(0.016, 0.1)]
    assert bundle.performance.detect_ms == bundle.tracker.detect_ms
    assert bundle.performance.ends == [105.0]

    bundle.performance.low_power = True
    app.last_render_ms = 100.0
    app._loop(110.0)
    assert renderer.frames == [(0.016, 0.1)]


def test_destroy_cancels_frame_detaches_window_and_closes_every_owned_component() -> None:
    app, bundle = make_app()
    boot(app)
    renderer = bundle.renderers[0]
    recorder = bundle.recorders[0]
    frame_handle = app._frame_handle

    app.destroy()

    assert not app.running
    assert bundle.frames.cancelled == [frame_handle]
    assert all(callbacks == [] for callbacks in bundle.window.listeners.values())
    assert bundle.document.listeners["visibilitychange"] == []
    assert bundle.tracker.closed
    assert bundle.stopped[-1] is bundle.video
    assert recorder.closed
    assert renderer.closed
    assert bundle.results.closed
    assert bundle.hud.closed
    assert bundle.shell.closed


def test_destroy_cancels_pending_boot_and_prevents_restart() -> None:
    app, bundle = make_app()

    class PendingBoot:
        def __init__(self) -> None:
            self.cancelled = False

        def done(self) -> bool:
            return False

        def cancel(self) -> None:
            self.cancelled = True

    pending = PendingBoot()
    app._boot_task = pending

    app.destroy()
    app.start()

    assert pending.cancelled
    assert not app.running
    assert bundle.renderers == []
