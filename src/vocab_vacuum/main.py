"""Browser entrypoint and fatal-startup fallback."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

from .app import App
from .browser import ProxyPool, javascript

CAMERA_UNAVAILABLE = (
    "This browser cannot open a camera. On a phone, use Chrome. "
    "Note that a camera also needs https or localhost."
)


class MainRuntime:
    """Keep the pagehide callback alive for exactly the application's lifetime."""

    def __init__(self, app: App, window: Any, proxy_pool: ProxyPool) -> None:
        self.app = app
        self._window = window
        self._proxies = proxy_pool
        self._closed = False
        self._pagehide_callback = self._proxies.keep(self._on_pagehide)
        self._window.addEventListener("pagehide", self._pagehide_callback)

    def _on_pagehide(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._window.removeEventListener("pagehide", self._pagehide_callback)
        self.app.destroy()
        self._proxies.destroy_all()


_runtime: MainRuntime | None = None


def start() -> None:
    """Start the initialized application after the loader receives consent."""

    if _runtime is not None:
        _runtime.app.start()


def main(
    *,
    navigator: Any = None,
    document: Any = None,
    window: Any = None,
    console: Any = None,
    app_factory: Callable[[], App] = App,
    proxy_pool: ProxyPool | None = None,
    auto_start: bool = False,
) -> MainRuntime | None:
    """Start the game once browser camera prerequisites have been verified."""

    global _runtime  # noqa: PLW0603

    js: Any = None
    if navigator is None or document is None or window is None or console is None:
        js = javascript()
    browser_navigator = navigator if navigator is not None else js.navigator
    browser_document = document if document is not None else js.document
    browser_window = window if window is not None else js.window
    browser_console = console if console is not None else js.console

    media_devices = getattr(browser_navigator, "mediaDevices", None)
    get_user_media = getattr(media_devices, "getUserMedia", None)
    if not _has_query_flag(browser_window, "demo") and not callable(get_user_media):
        fail(CAMERA_UNAVAILABLE, browser_document)
        return None

    app: App | None = None
    try:
        app = app_factory()
        if auto_start:
            app.start()
        else:
            app.present()
        _runtime = MainRuntime(
            app,
            browser_window,
            proxy_pool if proxy_pool is not None else ProxyPool(),
        )
        return _runtime
    except Exception as error:
        if app is not None:
            app.destroy()
        browser_console.error(error)
        message = str(getattr(error, "message", "") or error) or "Something went wrong."
        fail(message, browser_document)
        return None


def _has_query_flag(window: Any, flag: str) -> bool:
    location = getattr(window, "location", None)
    search = str(getattr(location, "search", ""))
    query = parse_qs(search.removeprefix("?"), keep_blank_values=True)
    return flag in query


def fail(message: str, document: Any = None) -> None:
    browser_document = document if document is not None else javascript().document
    fatal = browser_document.getElementById("fatal")
    fatal_message = browser_document.getElementById("fatal-msg")
    explainer = browser_document.getElementById("explainer")
    if explainer is not None:
        explainer.hidden = True
    if fatal_message is not None:
        fatal_message.textContent = message
    if fatal is not None:
        fatal.hidden = False
