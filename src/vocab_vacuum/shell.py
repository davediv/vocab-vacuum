"""Cached, low-allocation DOM shell for settings and in-round feedback."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from .browser import ProxyPool, javascript
from .dom import DomBindings
from .progress import Settings

REJECT_LINES = (
    "Wrong shelf! The vacuum spat it out.",
    "Not that one — salah kategori.",
    "Nope. Back out it goes.",
    "The vacuum has standards.",
    "Rejected. Try the other ones.",
)
TOAST_MS = 3000
TIME_LOW_SECONDS = 5.0


def _browser_set_timeout(callback: Any, delay_ms: int) -> Any:
    return javascript().setTimeout(callback, delay_ms)


def _browser_clear_timeout(handle: Any) -> None:
    javascript().clearTimeout(handle)


class Shell:
    """Own every DOM node touched by the application's active-play UI."""

    def __init__(
        self,
        settings: Settings,
        *,
        document: Any = None,
        proxy_pool: ProxyPool | None = None,
        set_timeout: Callable[[Any, int], Any] | None = None,
        clear_timeout: Callable[[Any], None] | None = None,
    ) -> None:
        self.on_settings_change: Callable[[Settings], None] | None = None
        self.on_start: Callable[[], None] | None = None
        self.on_retry: Callable[[], None] | None = None
        self._settings = settings
        self._dom = DomBindings(document, proxy_pool)
        self._set_timeout = set_timeout or _browser_set_timeout
        self._clear_timeout = clear_timeout or _browser_clear_timeout

        self._bind_elements()

        self._scale_x = tuple(f"scaleX({index / 100:g})" for index in range(101))
        self._last_empty: bool | None = None
        self._last_score = -1
        self._last_fill = -1
        self._last_timer = -1
        self._last_seconds = -1
        self._last_hint = ""
        self._last_ahead = False
        self._toast_timer: Any = None
        self._reject_index = 0

        self._dom.listen(self._dom.element("start-btn"), "click", self._start)
        self._dom.listen(self._dom.element("fatal-retry"), "click", self._retry)
        self._dom.listen(self._dom.element("settings-btn"), "click", self._open_settings)
        self._dom.listen(self._dom.element("settings-close"), "click", self._close_settings)
        self._dom.listen(self._settings_panel, "click", self._settings_backdrop)

        self._mirror.checked = settings.mirror
        self._low_power.checked = settings.low_power
        self._intensity.value = _format_number(settings.intensity)
        self._intensity_value.textContent = f"{_format_number(settings.intensity)}%"
        self._dom.listen(self._mirror, "change", self._push_settings)
        self._dom.listen(self._low_power, "change", self._push_settings)
        self._dom.listen(self._intensity, "input", self._push_settings)
        self._hide_toast_callback = self._dom.keep(self._hide_toast)

    def _bind_elements(self) -> None:
        """Resolve the fixed page shell once during construction."""

        self._explainer = self._dom.element("explainer")
        self._explainer_foot = self._dom.element("explainer-foot")
        self._loading = self._dom.element("loading")
        self._loading_message = self._dom.element("loading-msg")
        self._fatal = self._dom.element("fatal")
        self._fatal_message = self._dom.element("fatal-msg")
        self._settings_panel = self._dom.element("settings")
        self._empty_state = self._dom.element("empty-state")
        self._play = self._dom.element("play")

        self._score = self._dom.element("score")
        self._score_fill = self._dom.element("score-fill")
        self._ghost = self._dom.element("ghost")
        self._ghost_label = self._dom.element("ghost-label")
        self._timer_fill = self._dom.element("timer-fill")
        self._timer_value = self._dom.element("timer-value")
        self._target_label = self._dom.element("target-label")
        self._hint = self._dom.element("hint")
        self._toast = self._dom.element("toast")
        self._deck_info = self._dom.element("deck-info")
        self._ready = self._dom.element("ready")
        self._ready_number = self._dom.element("ready-num")

        self._mirror = self._dom.element("opt-mirror")
        self._low_power = self._dom.element("opt-lowpower")
        self._intensity = self._dom.element("opt-intensity")
        self._intensity_value = self._dom.element("intensity-value")

    def _start(self, *_args: object) -> None:
        if self.on_start is not None:
            self.on_start()

    def _retry(self, *_args: object) -> None:
        if self.on_retry is not None:
            self.on_retry()

    def _open_settings(self, *_args: object) -> None:
        self.toggle_settings(True)

    def _close_settings(self, *_args: object) -> None:
        self.toggle_settings(False)

    def _settings_backdrop(self, event: Any) -> None:
        if event.target == self._settings_panel:
            self.toggle_settings(False)

    def _push_settings(self, *_args: object) -> None:
        self._settings.mirror = bool(self._mirror.checked)
        self._settings.low_power = bool(self._low_power.checked)
        self._settings.intensity = float(self._intensity.value)
        self._intensity_value.textContent = f"{_format_number(self._settings.intensity)}%"
        if self.on_settings_change is not None:
            self.on_settings_change(self._settings)

    def show_explainer(self, note: str) -> None:
        self._explainer_foot.textContent = note
        self._explainer.hidden = False

    def hide_explainer(self) -> None:
        self._explainer.hidden = True

    def show_loading(self, message: str) -> None:
        self._loading_message.textContent = message
        self._loading.hidden = False

    def hide_loading(self) -> None:
        self._loading.hidden = True

    def show_fatal(self, message: str) -> None:
        self._loading.hidden = True
        self._explainer.hidden = True
        self._fatal_message.textContent = message
        self._fatal.hidden = False

    def toggle_settings(self, opened: bool) -> None:
        self._settings_panel.hidden = not opened

    @property
    def settings_open(self) -> bool:
        return not bool(self._settings_panel.hidden)

    def set_deck_info(self, text: str) -> None:
        self._deck_info.textContent = text

    def set_low_power_toggle(self, enabled: bool) -> None:
        self._low_power.checked = enabled
        self._settings.low_power = enabled

    def set_play_visible(self, visible: bool) -> None:
        self._play.hidden = not visible

    def set_ready(self, count: int) -> None:
        if count <= 0:
            self._ready.hidden = True
            return
        self._ready.hidden = False
        self._ready_number.textContent = str(count)

    def set_category(self, label: str) -> None:
        self._target_label.textContent = label

    def set_score(self, score: int, best: float) -> None:
        if score != self._last_score:
            self._last_score = score
            self._score.textContent = str(score)

        scale = max(best, 10.0)
        fill = math.floor(min(1.0, score / scale) * 100.0 + 0.5)
        if fill != self._last_fill:
            self._last_fill = fill
            self._score_fill.style.transform = self._scale_x[fill]

        ahead = best > 0 and score > best
        if ahead != self._last_ahead:
            self._last_ahead = ahead
            self._score_fill.classList.toggle("ahead", ahead)
            self._score.classList.toggle("ahead", ahead)
            self._ghost_label.textContent = "NEW BEST" if ahead else f"BEST {_format_number(best)}"

    def place_ghost(self, best: float) -> None:
        scale = max(best, 10.0)
        self._ghost.hidden = best <= 0
        self._ghost.style.left = f"{_format_number(min(100.0, best / scale * 100.0))}%"
        self._ghost_label.textContent = (
            f"BEST {_format_number(best)}" if best > 0 else "NO BEST YET"
        )
        self._last_ahead = False
        self._last_fill = -1
        self._last_score = -1
        self._score_fill.classList.remove("ahead")
        self._score.classList.remove("ahead")

    def set_time(self, remaining: float, total: float) -> None:
        ratio = max(0.0, min(1.0, remaining / total))
        quantized = math.floor(ratio * 100.0 + 0.5)
        if quantized != self._last_timer:
            self._last_timer = quantized
            self._timer_fill.style.transform = self._scale_x[quantized]
            self._timer_fill.classList.toggle("low", remaining <= TIME_LOW_SECONDS)
        seconds = max(0, math.ceil(remaining))
        if seconds != self._last_seconds:
            self._last_seconds = seconds
            self._timer_value.textContent = f"{seconds}s"

    def flash_penalty(self) -> None:
        bar = self._timer_fill.parentElement
        if bar is None:
            return
        bar.classList.remove("penalty")
        _ = bar.offsetWidth
        bar.classList.add("penalty")

    def set_hint(self, text: str) -> None:
        if text == self._last_hint:
            return
        self._last_hint = text
        self._hint.textContent = text

    def set_empty_state(self, visible: bool) -> None:
        if visible == self._last_empty:
            return
        self._last_empty = visible
        self._empty_state.hidden = not visible

    def next_reject_line(self) -> str:
        line = REJECT_LINES[self._reject_index % len(REJECT_LINES)]
        self._reject_index += 1
        return line

    def toast(self, text: str, warn: bool = False) -> None:
        self._toast.textContent = text
        self._toast.className = "toast warn" if warn else "toast"
        self._toast.hidden = False
        if self._toast_timer is not None:
            self._clear_timeout(self._toast_timer)
        self._toast_timer = self._set_timeout(self._hide_toast_callback, TOAST_MS)

    def _hide_toast(self, *_args: object) -> None:
        self._toast.hidden = True
        self._toast_timer = None

    def close(self) -> None:
        if self._toast_timer is not None:
            self._clear_timeout(self._toast_timer)
            self._toast_timer = None
        self._dom.close()


def _format_number(value: float) -> str:
    numeric = float(value)
    return str(int(numeric)) if numeric.is_integer() else str(numeric)
