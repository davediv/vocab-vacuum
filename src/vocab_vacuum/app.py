"""Browser application controller and complete Vocab Vacuum game loop."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from contextlib import suppress
from enum import IntEnum
from typing import Any
from urllib.parse import parse_qs

from .browser import ProxyPool, fetch_json, heap_megabytes, javascript, schedule
from .camera import start_camera, start_playback, stop_camera
from .config import FIELD, FIST, PERF, RECORD, RGB, ROUND
from .deck import Category, Deck, RoundDeck, WordEntry, load_deck
from .demo import DemoHand, create_demo_stream
from .field import EventKind, WellInput, WordField
from .filters import Rng
from .gestures import VacuumRecognizer, Well
from .hud import Hud, HudInput
from .performance import Performance
from .progress import Progress, Settings
from .recorder import Recorder, RecorderState
from .renderer import PopKind, Renderer
from .results import Results, RoundSummary
from .shell import Shell
from .tracking import Tracker

RESULTS_SETTLE_SECONDS = 0.4
LOW_POWER_FRAME_MS = 32.4
MAX_FRAME_SECONDS = 0.05
WELL_ALPHA_EPSILON = 0.003
RESULTS_PAUSE_REASON = "results"
PREVIEW_PAUSE_REASON = "preview"
HIDDEN_PAUSE_REASON = "hidden"


class Phase(IntEnum):
    READY = 0
    PLAYING = 1
    OVER = 2


class App:
    """Coordinate camera, tracking, game state, renderer, recording, and UI."""

    def __init__(  # noqa: PLR0915
        self,
        *,
        window: Any = None,
        document: Any = None,
        console: Any = None,
        clock: Callable[[], float] | None = None,
        request_frame: Callable[[Any], Any] | None = None,
        cancel_frame: Callable[[Any], None] | None = None,
        spawn: Callable[[Coroutine[Any, Any, Any]], Any] | None = None,
        next_frame: Callable[[], Awaitable[None]] | None = None,
        proxy_pool: ProxyPool | None = None,
        progress: Progress | None = None,
        shell: Shell | None = None,
        results: Results | None = None,
        performance: Performance | None = None,
        hud: Hud | None = None,
        tracker: Tracker | None = None,
        recognizer: VacuumRecognizer | None = None,
        rng: Rng | None = None,
        field: WordField | None = None,
        renderer_factory: Callable[[Any], Any] = Renderer,
        recorder_factory: Callable[[Any], Any] = Recorder,
        deck_loader: Callable[..., Awaitable[Deck]] = load_deck,
        camera_starter: Callable[[Any], Awaitable[Any]] = start_camera,
        playback_starter: Callable[[Any], Awaitable[None]] = start_playback,
        camera_stopper: Callable[[Any], None] = stop_camera,
        demo_stream_factory: Callable[[], Any] = create_demo_stream,
        json_fetcher: Callable[[str], Awaitable[Mapping[str, object]]] = fetch_json,
    ) -> None:
        js: Any = None
        if window is None or document is None or console is None or clock is None:
            js = javascript()
        self._window = window if window is not None else js.window
        self._document = document if document is not None else js.document
        self._console = console if console is not None else js.console
        self._clock = clock if clock is not None else lambda: float(js.performance.now())
        self._request_frame = request_frame or self._window.requestAnimationFrame
        self._cancel_frame = cancel_frame or self._window.cancelAnimationFrame
        self._spawn = spawn or schedule
        self._next_frame_callback = next_frame
        self._proxies = proxy_pool if proxy_pool is not None else ProxyPool()

        self.video = self._require("cam")
        self.canvas = self._require("gl")

        self.progress = progress if progress is not None else Progress()
        self.shell = (
            shell if shell is not None else Shell(self.progress.settings, document=self._document)
        )
        self.results = results if results is not None else Results(self._document)
        self.performance = performance if performance is not None else Performance(heap_megabytes)
        self.hud = hud if hud is not None else Hud(self._document)
        self.tracker = tracker if tracker is not None else Tracker()
        self.recognizer = recognizer if recognizer is not None else VacuumRecognizer()
        self.rng = rng if rng is not None else Rng(0x5EED_1234)
        self.field = field if field is not None else WordField(self.rng)

        self._renderer_factory = renderer_factory
        self._recorder_factory = recorder_factory
        self._deck_loader = deck_loader
        self._camera_starter = camera_starter
        self._playback_starter = playback_starter
        self._camera_stopper = camera_stopper
        self._demo_stream_factory = demo_stream_factory
        self._demo_stream_handle: Any = None
        self._json_fetcher = json_fetcher

        self.renderer: Any = None
        self.recorder: Any = None
        self.deck: Deck | None = None
        self.category: Category | None = None
        self.round: RoundDeck | None = None
        self.phase = Phase.READY
        self.ready_left = float(ROUND.ready_seconds)
        self.time_left = float(ROUND.seconds)
        self.over_for = 0.0
        self.score = 0
        self.mistakes = 0
        self.collected: list[WordEntry] = []
        self.rejected: list[WordEntry] = []

        self.running = False
        self._destroyed = False
        self._booting = False
        self._boot_task: Any = None
        self.framed = False
        self.video_dirty = True
        self.last_render_ms = 0.0
        self.video_aspect = 4.0 / 3.0
        self._frame_handle: Any = None
        self._loop_proxy: Any = None
        self._window_listeners: list[tuple[str, Any]] = []
        self._document_listeners: list[tuple[str, Any]] = []
        self._live_work_paused = False
        self._pause_reasons: set[str] = set()
        self._layout_callback = self._layout
        self._well_input = WellInput()

        query = parse_qs(
            str(self._window.location.search).removeprefix("?"),
            keep_blank_values=True,
        )
        self.demo_mode = "demo" in query
        self._words_parameter = query.get("words", [None])[0]

        self.shell.on_start = self._request_boot
        self.shell.on_retry = self._reload
        self.shell.on_settings_change = self.apply_settings
        self.results.on_replay = lambda: self._replay(False)
        self.results.on_next_category = lambda: self._replay(True)

    def _require(self, identifier: str) -> Any:
        element = self._document.getElementById(identifier)
        if element is None:
            msg = f"missing element #{identifier}"
            raise RuntimeError(msg)
        return element

    def _reload(self) -> None:
        self._window.location.reload()

    def _request_boot(self) -> None:
        if self._destroyed:
            return
        done = getattr(self._boot_task, "done", None)
        if self._booting or (callable(done) and not bool(done())):
            return
        self._boot_task = self._spawn(self.boot())

    def present(self) -> None:
        if self.demo_mode:
            self.start()
            return
        self.shell.show_explainer("Everything runs on this device. Nothing is uploaded, ever.")

    def start(self) -> None:
        """Schedule startup once; used by both the Python UI and deferred loader."""

        self._request_boot()

    async def boot(self) -> None:  # noqa: PLR0912, PLR0915
        if self.running or self._booting or self._destroyed:
            return
        self._booting = True
        self.shell.hide_explainer()
        self.shell.show_loading("Starting demo mode" if self.demo_mode else "Opening the camera")
        tracker_load: asyncio.Task[None] | None = None

        try:
            if self.demo_mode:
                self.tracker.demo = DemoHand()
            tracker_load = asyncio.create_task(self.tracker.load(self.shell.show_loading))

            if self.demo_mode:
                await self._start_demo_video()
            else:
                info = await self._camera_starter(self.video)
                if int(self.video.videoWidth) == 0:
                    msg = (
                        "The camera opened but never sent any video. Close anything else using "
                        "it — another tab, a video call — and reload."
                    )
                    raise RuntimeError(msg)
                self.video_aspect = float(info.width) / max(1.0, float(info.height))
            self.tracker.set_video_aspect(self.video_aspect)

            self.shell.show_loading("Warming up the graphics")
            self.renderer = self._renderer_factory(self.canvas)
            self.recorder = self._recorder_factory(self.canvas)
            self.recorder.set_framing = self._set_framing
            self.recorder.on_message = lambda message: self.shell.toast(message, True)
            self.recorder.on_state = self._on_recorder_state
            self._apply_canvas_size()

            self.shell.show_loading("Loading words")
            self.deck = await self._deck_loader(
                words_parameter=self._words_parameter,
                fetch_json=self._json_fetcher if self._words_parameter is not None else None,
                warn=self._warn,
            )
            self.shell.set_deck_info(
                f"{self.deck.word_count} words in {len(self.deck.categories)} categories, "
                f"from {self.deck.name} ({self.deck.source})."
            )

            await tracker_load
            self.shell.show_loading("Baking the letters")
            await self._next_frame()
            self.renderer.warmup()

            self._attach_governor()
            self.apply_settings(self.progress.settings)
            self._start_round(self.deck.pick_category(self.rng, None))

            self.tracker.on_detect = self._on_detect
            self._install_window_callbacks()

            self.shell.hide_loading()
            if self.demo_mode:
                self.shell.toast("Demo mode — scripted hand, no camera.")
            self.running = True
            if not self._live_work_paused:
                self.tracker.start(self.video)
            self._schedule_frame()
        except Exception as error:
            await self._cancel_startup_task(tracker_load)
            tracker_load = None
            self._close_runtime_resources()
            name = str(getattr(error, "name", ""))
            if name == "NotAllowedError":
                message = (
                    "The camera was blocked. Allow it in your browser settings and reload — "
                    "no camera, no vacuum."
                )
            elif name == "NotFoundError":
                message = "No camera found on this device."
            else:
                message = str(getattr(error, "message", "") or error)
                if not message:
                    message = "Something went wrong starting up."
            self.shell.show_fatal(message)
            self._console.error(error)
        finally:
            await self._cancel_startup_task(tracker_load)
            self._booting = False

    @staticmethod
    async def _cancel_startup_task(task: asyncio.Task[None] | None) -> None:
        if task is None:
            return
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task

    async def _next_frame(self) -> None:
        if self._next_frame_callback is not None:
            await self._next_frame_callback()
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        def ready(*_args: object) -> None:
            if not future.done():
                future.set_result(None)

        self._request_frame(self._proxies.once(ready))
        await future

    async def _start_demo_video(self) -> None:
        source = self._demo_stream_factory()
        self._demo_stream_handle = source if callable(getattr(source, "close", None)) else None
        self.video.srcObject = getattr(source, "stream", source)
        self.video.playsInline = True
        self.video.muted = True
        await self._playback_starter(self.video)
        width = int(self.video.videoWidth) or 640
        height = int(self.video.videoHeight) or 480
        self.video_aspect = width / height

    def _warn(self, message: str) -> None:
        self._console.warn(message)

    def _attach_governor(self) -> None:
        self.performance.on_low_power = self._auto_low_power

    def _auto_low_power(self) -> None:
        self.shell.set_low_power_toggle(True)
        self.tracker.set_low_power(True)
        self.renderer.set_low_power(True)
        self._apply_canvas_size()
        self.shell.toast("Phone was working too hard — dropped to low power mode.", True)

    def apply_settings(self, settings: Settings) -> None:
        if self.renderer is None:
            return
        self.renderer.intensity = settings.intensity / 100.0
        self.renderer.mirror = settings.mirror
        self.tracker.set_low_power(settings.low_power)
        if settings.low_power != self.performance.low_power:
            self.performance.set_low_power(settings.low_power)
            self.renderer.set_low_power(settings.low_power)
            self._apply_canvas_size()
        self.progress.save()

    def _start_round(self, category: Category) -> None:
        if self.deck is None or self.renderer is None:
            return
        self.category = category
        self.round = self.deck.open_round(category, self.rng)
        self.field.set_aspect(self.renderer.screen_aspect)
        self.field.begin(
            self.round,
            FIELD.count_low if self.performance.low_power else FIELD.count,
            self._layout_callback,
        )
        self.renderer.glyph_count = self.field.glyph_total
        self.renderer.upload_glyphs()
        self.field.glyphs_dirty = False
        self.renderer.respawn_disc()

        self.phase = Phase.READY
        self.ready_left = float(ROUND.ready_seconds)
        self.time_left = float(ROUND.seconds)
        self.score = 0
        self.mistakes = 0
        self.over_for = 0.0
        self.collected.clear()
        self.rejected.clear()

        best = self.progress.best_for(category.id)
        self.results.hide()
        self.shell.set_play_visible(True)
        self.shell.set_category(category.label)
        self.shell.place_ghost(best)
        self.shell.set_score(0, best)
        self.shell.set_time(float(ROUND.seconds), float(ROUND.seconds))
        self.shell.set_ready(ROUND.ready_seconds)
        self._resume_live_work(RESULTS_PAUSE_REASON)

    def _replay(self, switch_category: bool) -> None:
        if self.over_for < RESULTS_SETTLE_SECONDS or self.deck is None:
            return
        current = self.category
        if switch_category or current is None:
            category = self.deck.pick_category(
                self.rng, current.id if current is not None else None
            )
        else:
            category = current
        self._start_round(category)

    def _finish_round(self) -> None:
        self.phase = Phase.OVER
        self.over_for = 0.0
        category = self.category
        if category is None:
            return
        best = self.progress.best_for(category.id)
        is_record = self.progress.finish_round(category.id, self.score, self.mistakes)
        self.shell.set_play_visible(False)
        self.results.show(
            RoundSummary(
                category_label=category.label,
                score=self.score,
                best=best,
                is_record=is_record,
                collected=self.collected,
                rejected=self.rejected,
                streak=self.progress.streak,
                learned_count=self.progress.learned_count,
            )
        )

    def _layout(self, slot: int, word: str, start: int) -> int:
        glyphs = self.renderer.glyphs
        written = int(self.renderer.atlas.layout(glyphs, start, FIELD.max_glyphs, slot, word))
        for index in range(written, FIELD.max_glyphs):
            glyphs[(start + index) * 4] = -1.0
        return written

    def _on_detect(self, time_ms: float) -> None:
        self.video_dirty = True
        self.recognizer.update(self.tracker.hand, time_ms)
        if self.recognizer.collapsed:
            self.renderer.set_flash_color(RGB.yellow)
            self.renderer.view.pulse(0.22 + 0.3 * self.recognizer.fistness)
        if self.recognizer.spent and self.phase is Phase.PLAYING:
            self.shell.toast("Held too long — the well spat everything back out.", True)

    def _install_window_callbacks(self) -> None:
        if self._loop_proxy is not None:
            return
        self._loop_proxy = self._proxies.keep(self._loop)
        resize = self._proxies.keep(self._on_resize)
        keydown = self._proxies.keep(self._on_key)
        for event, callback in (
            ("resize", resize),
            ("orientationchange", resize),
            ("keydown", keydown),
        ):
            self._window.addEventListener(event, callback)
            self._window_listeners.append((event, callback))
        visibility = self._proxies.keep(self._on_visibility_change)
        self._document.addEventListener("visibilitychange", visibility)
        self._document_listeners.append(("visibilitychange", visibility))
        self._on_visibility_change()

    def _on_visibility_change(self, *_args: object) -> None:
        if bool(self._document.hidden):
            self._suspend_live_work(HIDDEN_PAUSE_REASON)
        else:
            self._resume_live_work(HIDDEN_PAUSE_REASON)

    def _schedule_frame(self) -> None:
        if (
            self.running
            and not self._live_work_paused
            and self._loop_proxy is not None
            and self._frame_handle is None
        ):
            self._frame_handle = self._request_frame(self._loop_proxy)

    def _on_recorder_state(self, state: RecorderState) -> None:
        if state is RecorderState.PREVIEW:
            self._suspend_live_work(PREVIEW_PAUSE_REASON)
        else:
            self._resume_live_work(PREVIEW_PAUSE_REASON)

    def _suspend_live_work(self, reason: str) -> None:
        self._pause_reasons.add(reason)
        self._sync_live_work()

    def _resume_live_work(self, reason: str) -> None:
        self._pause_reasons.discard(reason)
        self._sync_live_work()

    def _sync_live_work(self) -> None:
        recording = self.recorder is not None and self.recorder.state in (
            RecorderState.COUNTDOWN,
            RecorderState.RECORDING,
        )
        recording_can_continue = recording and self._pause_reasons <= {RESULTS_PAUSE_REASON}
        should_pause = bool(self._pause_reasons) and not recording_can_continue
        if should_pause == self._live_work_paused:
            return
        self._live_work_paused = should_pause
        if should_pause:
            if self._frame_handle is not None:
                self._cancel_frame(self._frame_handle)
                self._frame_handle = None
            if self.running:
                self.tracker.stop()
            return
        if self.running:
            self.performance.resume_at(self._clock())
            self.tracker.start(self.video)
            self._schedule_frame()

    def _loop(self, now_ms: float, *_args: object) -> None:
        self._frame_handle = None
        if not self.running or self._live_work_paused:
            return
        self._schedule_frame()

        if self.performance.low_power and now_ms - self.last_render_ms < LOW_POWER_FRAME_MS:
            return
        self.last_render_ms = now_ms
        elapsed_ms = self.performance.begin_frame(now_ms)
        elapsed = min(MAX_FRAME_SECONDS, elapsed_ms / 1000.0)

        if self.video_dirty:
            self.renderer.video.upload(self.video)
            self.video_dirty = False
        self.tracker.predict(now_ms)
        self._step(elapsed)
        self.renderer.frame(elapsed, now_ms / 1000.0)

        self.performance.detect_ms = self.tracker.detect_ms
        self.performance.detect_hz = self.tracker.detect_hz
        self.performance.end_frame(self._clock())
        self._update_hud(now_ms)

    def _step(self, elapsed: float) -> None:
        renderer = self.renderer
        hand = self.tracker.hand
        recognizer = self.recognizer
        well = renderer.well
        engaged = hand.present and recognizer.state is not Well.AWAY
        paused = self.shell.settings_open or (
            self.recorder is not None and self.recorder.state is RecorderState.PREVIEW
        )

        hand_world = _clamp(
            hand.hand_size * renderer.world_per_video_y,
            FIELD.hand_world_min,
            FIELD.hand_world_max,
        )
        reach_radius = _clamp(
            hand_world * FIELD.horizon_base * FIELD.reach_scale,
            FIELD.reach_min,
            FIELD.reach_max,
        )
        spent = recognizer.state is Well.SPENT
        horizon_radius = (
            0.0
            if spent
            else min(
                hand_world * (FIELD.horizon_base + FIELD.horizon_gain * recognizer.fistness),
                reach_radius * 0.55,
            )
        )

        well.active = engaged
        well.fistness = recognizer.fistness
        well.collapse = recognizer.collapse
        well.reach_radius = reach_radius
        well.horizon_radius = horizon_radius
        well.lens_radius = max(horizon_radius, hand_world * 0.3) * (
            1.35 + 1.25 * recognizer.collapse
        )
        if engaged:
            well.x = renderer.world_x_from_video(hand.view_palm_x)
            well.y = renderer.world_y_from_video(hand.view_palm_y)
        target_alpha = 1.0 if engaged else 0.0
        well.alpha += (target_alpha - well.alpha) * (
            1.0 - math.exp(-elapsed * (12.0 if engaged else 6.0))
        )
        if well.alpha < WELL_ALPHA_EPSILON:
            well.alpha = 0.0

        field_input = self._well_input
        field_input.active = engaged and not paused
        field_input.x = well.x
        field_input.y = well.y
        field_input.horizon_radius = horizon_radius
        field_input.reach_radius = reach_radius
        field_input.pull_scale = (
            -0.55 if spent else FIELD.pull_base + FIELD.pull_gain * recognizer.fistness
        )
        field_input.judging = self.phase is Phase.PLAYING and recognizer.swallowing and not paused

        self.field.update(elapsed, field_input, self._layout_callback)
        if self.field.glyphs_dirty:
            renderer.upload_glyphs()
            self.field.glyphs_dirty = False
        self.field.pack_state(renderer.word_state, FIELD.max_words)
        self._drain_events()

        self._tick_clock(elapsed, hand.present, paused)
        self.shell.set_empty_state(not hand.present and not self.results.visible)
        self._update_hint(hand.present)

    def _drain_events(self) -> None:
        if self.field.event_count == 0:
            return
        for event in range(self.field.event_count):
            slot = self.field.event_slot[event]
            entry = self.field.entries[slot]
            if entry is None:
                continue
            x = self.field.pos_x[slot]
            y = self.field.pos_y[slot]
            if self.field.event_kind[event] == EventKind.SWALLOWED:
                self.score += 1
                self.collected.append(entry)
                self.progress.collect(entry.word)
                self.renderer.pop(x, y, PopKind.SWALLOW)
                self.renderer.set_flash_color(RGB.yellow)
                self.renderer.view.pulse(0.12)
            else:
                self.mistakes += 1
                self.time_left = max(0.0, self.time_left - ROUND.penalty_sec)
                self.rejected.append(entry)
                self.renderer.pop(x, y, PopKind.REJECT)
                self.renderer.set_flash_color(RGB.magenta)
                self.renderer.view.pulse(0.34)
                self.shell.flash_penalty()
                if self.mistakes == 1:
                    self.shell.toast(
                        f"{self.shell.next_reject_line()} -{ROUND.penalty_sec:g}s",
                        True,
                    )
        self.field.event_count = 0
        if self.category is not None:
            self.shell.set_score(self.score, self.progress.best_for(self.category.id))

    def _tick_clock(self, elapsed: float, hand_present: bool, paused: bool) -> None:
        if paused:
            return
        if self.phase is Phase.READY:
            if not hand_present:
                return
            self.ready_left -= elapsed
            self.shell.set_ready(max(1, math.ceil(self.ready_left)))
            if self.ready_left <= 0.0:
                self.phase = Phase.PLAYING
                self.shell.set_ready(0)
            return
        if self.phase is Phase.PLAYING:
            self.time_left -= elapsed
            self.shell.set_time(self.time_left, float(ROUND.seconds))
            if self.time_left <= 0.0:
                self.time_left = 0.0
                self._finish_round()
            return
        before = self.over_for
        self.over_for += elapsed
        if before < RESULTS_SETTLE_SECONDS <= self.over_for:
            self._suspend_live_work(RESULTS_PAUSE_REASON)

    def _update_hint(self, hand_present: bool) -> None:
        if self.results.visible:
            return
        if not hand_present:
            self.shell.set_hint("")
        elif self.recognizer.state is Well.AWAY:
            self.shell.set_hint("Open your palm to start the vortex")
        elif self.recognizer.state is Well.SPENT:
            self.shell.set_hint("Open your hand — the well is full")
        elif self.phase is Phase.READY:
            self.shell.set_hint("Steer with your palm")
        elif self.recognizer.fistness > FIST.collapse_on:
            self.shell.set_hint("Swallowing")
        else:
            self.shell.set_hint("Close your fist to swallow")

    def _apply_canvas_size(self) -> None:
        if self.renderer is None:
            return
        if self.framed:
            low_power = self.performance.low_power
            self.renderer.resize(
                RECORD.width_low if low_power else RECORD.width,
                RECORD.height_low if low_power else RECORD.height,
            )
        else:
            low_power = self.performance.low_power
            cap = PERF.pixel_ratio_cap_low if low_power else PERF.pixel_ratio_cap
            pixel_budget = PERF.pixel_budget_low if low_power else PERF.pixel_budget
            ratio = float(getattr(self._window, "devicePixelRatio", 1.0) or 1.0)
            ratio = min(ratio, cap)
            width = max(1.0, float(self._window.innerWidth))
            height = max(1.0, float(self._window.innerHeight))
            ratio = min(ratio, math.sqrt(pixel_budget / (width * height)))
            self.renderer.resize(
                width * ratio,
                height * ratio,
            )
        self.renderer.set_video_aspect(self.video_aspect)
        self.field.set_aspect(self.renderer.screen_aspect)

    def _set_framing(self, enabled: bool) -> None:
        self.framed = enabled
        self.canvas.classList.toggle("framed", enabled)
        self._apply_canvas_size()

    def _on_resize(self, *_args: object) -> None:
        if self.recorder is not None and self.recorder.framing:
            return
        self._apply_canvas_size()

    def _on_key(self, event: Any) -> None:
        key = str(event.key)
        if key in ("d", "D"):
            self.hud.toggle()
        elif key == "Escape" and self.shell.settings_open:
            self.shell.toggle_settings(False)

    def _update_hud(self, now_ms: float) -> None:
        if not self.hud.visible:
            return
        hand = self.tracker.hand
        self.hud.update(
            self.performance,
            HudInput(
                draw_calls=self.renderer.draw_calls,
                particles=self.renderer.particles_drawn,
                glyphs=self.renderer.glyphs_drawn,
                words=self.field.count,
                hand=hand.present,
                delegate=self.tracker.delegate,
                state=self.recognizer.state_name,
                fistness=self.recognizer.fistness,
                raw_fistness=self.recognizer.raw_fistness,
                tip_distance=hand.tip_distance,
                horizon_radius=self.renderer.well.horizon_radius,
                reach_radius=self.renderer.well.reach_radius,
                renderer=self.renderer.capabilities.renderer,
            ),
            now_ms,
        )

    def destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self.running = False
        task = self._boot_task
        done = getattr(task, "done", None)
        cancel = getattr(task, "cancel", None)
        if callable(cancel) and (not callable(done) or not bool(done())):
            cancel()
        self._boot_task = None
        self._close_runtime_resources()
        for component in (self.results, self.hud, self.shell):
            self._close_component(component)
        self._proxies.destroy_all()
        self._loop_proxy = None

    def _close_runtime_resources(self) -> None:
        self.running = False
        if self._frame_handle is not None:
            self._cancel_frame(self._frame_handle)
            self._frame_handle = None
        for event, callback in self._window_listeners:
            self._window.removeEventListener(event, callback)
            self._proxies.discard(callback)
        self._window_listeners.clear()
        for event, callback in self._document_listeners:
            self._document.removeEventListener(event, callback)
            self._proxies.discard(callback)
        self._document_listeners.clear()
        if self._loop_proxy is not None:
            self._proxies.discard(self._loop_proxy)
            self._loop_proxy = None
        self.tracker.on_detect = None
        self._close_component(self.tracker)
        self._close_component(self._demo_stream_handle)
        self._demo_stream_handle = None
        try:
            self._camera_stopper(self.video)
        except Exception as error:
            self._console.error(error)
        if self.framed:
            self.framed = False
            self.canvas.classList.toggle("framed", False)
        self._close_component(self.recorder)
        self._close_component(self.renderer)
        self.recorder = None
        self.renderer = None
        self.performance.on_low_power = None

    def _close_component(self, component: Any) -> None:
        close = getattr(component, "close", None)
        if not callable(close):
            return
        try:
            close()
        except Exception as error:
            self._console.error(error)


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return minimum if value < minimum else maximum if value > maximum else value
