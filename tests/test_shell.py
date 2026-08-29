from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tests.dom_fakes import FakeDocument, FakeElement, FakeProxy
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.progress import Settings
from vocab_vacuum.shell import REJECT_LINES, Shell

SHELL_IDS = (
    "explainer",
    "explainer-foot",
    "loading",
    "loading-msg",
    "fatal",
    "fatal-msg",
    "settings",
    "empty-state",
    "play",
    "score",
    "score-fill",
    "ghost",
    "ghost-label",
    "timer-fill",
    "timer-value",
    "target-label",
    "hint",
    "toast",
    "deck-info",
    "ready",
    "ready-num",
    "opt-mirror",
    "opt-lowpower",
    "opt-intensity",
    "intensity-value",
    "start-btn",
    "fatal-retry",
    "settings-btn",
    "settings-close",
)


class Timers:
    def __init__(self) -> None:
        self.callbacks: dict[int, Any] = {}
        self.cleared: list[int] = []

    def set(self, callback: Any, _delay: int) -> int:
        handle = len(self.callbacks) + 1
        self.callbacks[handle] = callback
        return handle

    def clear(self, handle: int) -> None:
        self.cleared.append(handle)


def make_shell(
    settings: Settings | None = None,
) -> tuple[Shell, FakeDocument, Timers, Settings]:
    document = FakeDocument(SHELL_IDS)
    document.nodes["settings"].hidden = True
    timer_track = FakeElement("div")
    timer_track.append(document.nodes["timer-fill"])
    timers = Timers()
    current = settings or Settings()
    shell = Shell(
        current,
        document=document,
        proxy_pool=ProxyPool(FakeProxy),
        set_timeout=timers.set,
        clear_timeout=timers.clear,
    )
    return shell, document, timers, current


def is_hidden(document: FakeDocument, identifier: str) -> bool:
    return bool(document.nodes[identifier].hidden)


def is_settings_open(shell: Shell) -> bool:
    return shell.settings_open


def test_constructor_reflects_settings_and_routes_controls() -> None:
    shell, document, _timers, settings = make_shell(Settings(False, True, 125.0))
    calls: list[str] = []
    changes: list[tuple[bool, bool, float]] = []
    shell.on_start = lambda: calls.append("start")
    shell.on_retry = lambda: calls.append("retry")
    shell.on_settings_change = lambda value: changes.append(
        (value.mirror, value.low_power, value.intensity)
    )

    assert not document.nodes["opt-mirror"].checked
    assert document.nodes["opt-lowpower"].checked
    assert document.nodes["opt-intensity"].value == "125"
    assert document.nodes["intensity-value"].textContent == "125%"

    document.nodes["start-btn"].dispatch("click")
    document.nodes["fatal-retry"].dispatch("click")
    document.nodes["settings-btn"].dispatch("click")
    assert is_settings_open(shell)
    document.nodes["settings-close"].dispatch("click")
    assert not is_settings_open(shell)

    document.nodes["opt-mirror"].checked = True
    document.nodes["opt-lowpower"].checked = False
    document.nodes["opt-intensity"].value = "85"
    document.nodes["opt-intensity"].dispatch("input")
    assert calls == ["start", "retry"]
    assert changes == [(True, False, 85.0)]
    assert settings.intensity == 85.0
    assert document.nodes["intensity-value"].textContent == "85%"


def test_settings_backdrop_only_closes_for_the_panel_itself() -> None:
    shell, document, _timers, _settings = make_shell()
    panel = document.nodes["settings"]
    shell.toggle_settings(True)

    panel.dispatch("click", SimpleNamespace(target=FakeElement()))
    assert is_settings_open(shell)
    panel.dispatch("click", SimpleNamespace(target=panel))
    assert not is_settings_open(shell)


def test_screen_and_round_labels_update_expected_nodes() -> None:
    shell, document, _timers, settings = make_shell()

    shell.show_explainer("private")
    assert not is_hidden(document, "explainer")
    assert document.nodes["explainer-foot"].textContent == "private"
    shell.hide_explainer()
    assert is_hidden(document, "explainer")

    shell.show_loading("warming")
    assert document.nodes["loading-msg"].textContent == "warming"
    shell.show_fatal("camera failed")
    assert document.nodes["loading"].hidden
    assert document.nodes["fatal-msg"].textContent == "camera failed"
    assert not document.nodes["fatal"].hidden

    shell.set_deck_info("400 words")
    shell.set_low_power_toggle(True)
    shell.set_play_visible(False)
    shell.set_category("FOOD")
    shell.set_ready(3)
    assert document.nodes["deck-info"].textContent == "400 words"
    assert settings.low_power
    assert document.nodes["play"].hidden
    assert document.nodes["target-label"].textContent == "FOOD"
    assert document.nodes["ready-num"].textContent == "3"
    shell.set_ready(0)
    assert document.nodes["ready"].hidden


def test_score_fill_ghost_and_new_best_state_match_round_math() -> None:
    shell, document, _timers, _settings = make_shell()

    shell.place_ghost(8.0)
    assert not is_hidden(document, "ghost")
    assert document.nodes["ghost"].style.left == "80%"
    assert document.nodes["ghost-label"].textContent == "BEST 8"

    shell.set_score(4, 8.0)
    assert document.nodes["score"].textContent == "4"
    assert document.nodes["score-fill"].style.transform == "scaleX(0.4)"
    shell.set_score(9, 8.0)
    assert document.nodes["score"].classList.contains("ahead")
    assert document.nodes["score-fill"].classList.contains("ahead")
    assert document.nodes["ghost-label"].textContent == "NEW BEST"

    shell.place_ghost(0.0)
    assert is_hidden(document, "ghost")
    assert document.nodes["ghost-label"].textContent == "NO BEST YET"
    assert not document.nodes["score"].classList.contains("ahead")


def test_timer_hint_empty_state_and_penalty_use_cached_ui_paths() -> None:
    shell, document, _timers, _settings = make_shell()

    shell.set_time(4.2, 30.0)
    assert document.nodes["timer-fill"].style.transform == "scaleX(0.14)"
    assert document.nodes["timer-fill"].classList.contains("low")
    assert document.nodes["timer-value"].textContent == "5s"

    shell.set_hint("Close your fist")
    shell.set_empty_state(True)
    assert document.nodes["hint"].textContent == "Close your fist"
    assert not document.nodes["empty-state"].hidden

    shell.flash_penalty()
    parent = document.nodes["timer-fill"].parentElement
    assert parent is not None
    assert parent.classList.contains("penalty")


def test_rejection_copy_cycles_and_toasts_replace_their_timeout() -> None:
    shell, document, timers, _settings = make_shell()

    lines = [shell.next_reject_line() for _ in range(len(REJECT_LINES) + 1)]
    assert lines[:-1] == list(REJECT_LINES)
    assert lines[-1] == REJECT_LINES[0]

    shell.toast("first")
    shell.toast("second", warn=True)
    assert timers.cleared == [1]
    assert document.nodes["toast"].textContent == "second"
    assert document.nodes["toast"].className == "toast warn"
    assert not document.nodes["toast"].hidden
    timers.callbacks[2]()
    assert document.nodes["toast"].hidden


def test_close_cancels_timer_and_detaches_control_callbacks() -> None:
    shell, document, timers, _settings = make_shell()
    calls: list[str] = []
    shell.on_start = lambda: calls.append("start")
    shell.toast("active")

    shell.close()
    document.nodes["start-btn"].dispatch("click")

    assert calls == []
    assert timers.cleared == [1]
