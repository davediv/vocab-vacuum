from __future__ import annotations

from typing import Any

from tests.dom_fakes import FakeDocument, FakeProxy
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.main import CAMERA_UNAVAILABLE, fail, main, start


class FakeMediaDevices:
    def getUserMedia(self) -> None:
        return


class FakeNavigator:
    def __init__(self, available: bool = True) -> None:
        self.mediaDevices = FakeMediaDevices() if available else None


class FakeWindow:
    def __init__(self, search: str = "") -> None:
        self.listeners: dict[str, list[Any]] = {}
        self.location = type("Location", (), {"search": search})()

    def addEventListener(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def removeEventListener(self, event: str, callback: Any) -> None:
        self.listeners[event].remove(callback)

    def dispatch(self, event: str) -> None:
        for callback in list(self.listeners.get(event, [])):
            callback()


class FakeConsole:
    def __init__(self) -> None:
        self.errors: list[Any] = []

    def error(self, error: Any) -> None:
        self.errors.append(error)


class FakeApp:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        start_error: Exception | None = None,
    ) -> None:
        if error is not None:
            raise error
        self.start_error = start_error
        self.presented = 0
        self.started = 0
        self.destroyed = 0

    def present(self) -> None:
        self.presented += 1

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.started += 1

    def destroy(self) -> None:
        self.destroyed += 1


def document() -> FakeDocument:
    result = FakeDocument(("fatal", "fatal-msg", "explainer"))
    result.nodes["fatal"].hidden = True
    return result


def test_fail_hides_explainer_and_shows_message() -> None:
    page = document()

    fail("broken", page)

    assert page.nodes["explainer"].hidden
    assert page.nodes["fatal-msg"].textContent == "broken"
    assert not page.nodes["fatal"].hidden


def test_main_rejects_browsers_without_camera_api() -> None:
    page = document()

    runtime = main(
        navigator=FakeNavigator(False),
        document=page,
        window=FakeWindow(),
        console=FakeConsole(),
        app_factory=FakeApp,  # type: ignore[arg-type]
        proxy_pool=ProxyPool(FakeProxy),
    )

    assert runtime is None
    assert page.nodes["fatal-msg"].textContent == CAMERA_UNAVAILABLE


def test_main_allows_camera_free_demo_mode() -> None:
    app = FakeApp()

    runtime = main(
        navigator=FakeNavigator(False),
        document=document(),
        window=FakeWindow("?demo"),
        console=FakeConsole(),
        app_factory=lambda: app,  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
        auto_start=True,
    )

    assert runtime is not None
    assert app.started == 1
    runtime.close()


def test_main_presents_app_and_pagehide_destroys_it_once() -> None:
    page = document()
    window = FakeWindow()
    app = FakeApp()

    runtime = main(
        navigator=FakeNavigator(),
        document=page,
        window=window,
        console=FakeConsole(),
        app_factory=lambda: app,  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
    )

    assert runtime is not None
    assert app.presented == 1
    window.dispatch("pagehide")
    runtime.close()
    assert app.destroyed == 1
    assert window.listeners["pagehide"] == []


def test_main_can_autostart_after_loader_consumes_first_click() -> None:
    app = FakeApp()

    runtime = main(
        navigator=FakeNavigator(),
        document=document(),
        window=FakeWindow(),
        console=FakeConsole(),
        app_factory=lambda: app,  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
        auto_start=True,
    )

    assert runtime is not None
    assert app.presented == 0
    assert app.started == 1
    runtime.close()


def test_start_dispatches_consent_to_an_initialized_runtime() -> None:
    app = FakeApp()
    runtime = main(
        navigator=FakeNavigator(),
        document=document(),
        window=FakeWindow(),
        console=FakeConsole(),
        app_factory=lambda: app,  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
    )

    start()

    assert runtime is not None
    assert app.presented == 1
    assert app.started == 1
    runtime.close()


def test_main_surfaces_constructor_errors_without_escaping() -> None:
    page = document()
    console = FakeConsole()

    runtime = main(
        navigator=FakeNavigator(),
        document=page,
        window=FakeWindow(),
        console=console,
        app_factory=lambda: FakeApp(error=RuntimeError("bad gpu")),  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
    )

    assert runtime is None
    assert page.nodes["fatal-msg"].textContent == "bad gpu"
    assert len(console.errors) == 1


def test_main_destroys_created_app_when_autostart_fails() -> None:
    page = document()
    console = FakeConsole()
    app = FakeApp(start_error=RuntimeError("no event loop"))

    runtime = main(
        navigator=FakeNavigator(),
        document=page,
        window=FakeWindow(),
        console=console,
        app_factory=lambda: app,  # type: ignore[arg-type, return-value]
        proxy_pool=ProxyPool(FakeProxy),
        auto_start=True,
    )

    assert runtime is None
    assert app.destroyed == 1
    assert page.nodes["fatal-msg"].textContent == "no event loop"
    assert console.errors == [app.start_error]
