from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from vocab_vacuum.browser import (
    BrowserUnavailableError,
    BufferView,
    ProxyPool,
    bridge,
    fetch_json,
    javascript,
)


class FakeProxy:
    def __init__(self, callback: Callable[..., Any]) -> None:
        self.callback = callback
        self.destroyed = False

    def __call__(self, *args: object) -> Any:
        return self.callback(*args)

    def destroy(self) -> None:
        self.destroyed = True


class FakeRawView:
    def __init__(self) -> None:
        self.data = object()
        self.releases = 0

    def release(self) -> None:
        self.releases += 1


def test_browser_modules_fail_clearly_under_cpython() -> None:
    javascript.cache_clear()
    bridge.cache_clear()

    with pytest.raises(BrowserUnavailableError, match="browser APIs"):
        javascript()
    with pytest.raises(BrowserUnavailableError, match="runtime bridge"):
        bridge()


def test_proxy_pool_keeps_and_destroys_persistent_callbacks() -> None:
    pool = ProxyPool(FakeProxy)
    first = pool.keep(lambda: 1)
    second = pool.keep(lambda: 2)

    assert len(pool) == 2
    pool.destroy_all()

    assert len(pool) == 0
    assert first.destroyed
    assert second.destroyed


def test_once_proxy_destroys_itself_after_invocation() -> None:
    pool = ProxyPool(FakeProxy)
    proxy = pool.once(lambda value: int(value) + 1)

    assert proxy(4) == 5
    assert proxy.destroyed
    assert len(pool) == 0


def test_discard_is_idempotent_for_unknown_proxies() -> None:
    pool = ProxyPool(FakeProxy)
    kept = pool.keep(lambda: None)
    unknown = FakeProxy(lambda: None)

    pool.discard(unknown)
    pool.discard(kept)

    assert not unknown.destroyed
    assert kept.destroyed
    assert len(pool) == 0


def test_buffer_view_releases_exactly_once() -> None:
    raw = FakeRawView()
    view = BufferView(raw)

    with view as data:
        assert data is raw.data
    view.release()

    assert raw.releases == 1


class FakeJsonValue:
    def __init__(self, value: object) -> None:
        self.value = value

    def to_py(self) -> object:
        return self.value


class FakeResponse:
    def __init__(self, value: object, *, ok: bool = True, status: int = 200) -> None:
        self.ok = ok
        self.status = status
        self.value = value

    async def json(self) -> object:
        return self.value


def test_json_fetch_uses_no_cache_and_converts_js_values() -> None:
    requests: list[tuple[str, dict[str, object]]] = []

    async def fetch(url: str, options: dict[str, object]) -> FakeResponse:
        requests.append((url, options))
        return FakeResponse(FakeJsonValue({"name": "Class B"}))

    result = asyncio.run(
        fetch_json(
            "class-b.json",
            fetcher=fetch,
            object_factory=dict,
            url_resolver=lambda path: f"/base/{path}",
        )
    )

    assert result == {"name": "Class B"}
    assert requests == [("/base/class-b.json", {"cache": "no-cache"})]


def test_json_fetch_rejects_http_errors_and_non_object_payloads() -> None:
    async def missing(_url: str, _options: object) -> FakeResponse:
        return FakeResponse({}, ok=False, status=404)

    with pytest.raises(RuntimeError, match="404"):
        asyncio.run(
            fetch_json(
                "missing.json",
                fetcher=missing,
                object_factory=dict,
                url_resolver=str,
            )
        )

    async def array_value(_url: str, _options: object) -> FakeResponse:
        return FakeResponse([1, 2])

    with pytest.raises(ValueError, match="JSON object"):
        asyncio.run(
            fetch_json(
                "array.json",
                fetcher=array_value,
                object_factory=dict,
                url_resolver=str,
            )
        )
