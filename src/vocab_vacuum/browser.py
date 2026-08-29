"""Small, explicit boundary between CPython-compatible logic and browser APIs."""

from __future__ import annotations

import asyncio
import importlib
import sys
from array import array
from collections.abc import Callable, Coroutine, Mapping
from functools import lru_cache
from typing import Any, TypeVar, cast

T = TypeVar("T")
Callback = Callable[..., Any]


class BrowserUnavailableError(RuntimeError):
    """Raised when a browser-only operation is attempted under CPython."""


def is_browser() -> bool:
    return sys.platform == "emscripten"


@lru_cache(maxsize=1)
def javascript() -> Any:
    """Return Pyodide's global JavaScript module."""

    if not is_browser():
        msg = "browser APIs are only available in the Pyodide build"
        raise BrowserUnavailableError(msg)
    return importlib.import_module("js")


@lru_cache(maxsize=1)
def bridge() -> Any:
    """Return the loader-registered MediaPipe and buffer bridge module."""

    if not is_browser():
        msg = "the JavaScript runtime bridge is unavailable under CPython"
        raise BrowserUnavailableError(msg)
    return importlib.import_module("vocab_vacuum_bridge")


@lru_cache(maxsize=1)
def _ffi() -> Any:
    if not is_browser():
        msg = "Pyodide FFI is unavailable under CPython"
        raise BrowserUnavailableError(msg)
    return importlib.import_module("pyodide.ffi")


def js_object(values: Mapping[str, object]) -> Any:
    """Convert a Python mapping to a plain JavaScript object."""

    js = javascript()
    return _ffi().to_js(values, dict_converter=js.Object.fromEntries)


def js_array(values: object) -> Any:
    """Convert a Python sequence into a native JavaScript array."""

    return _ffi().to_js(values)


def asset_url(path: str) -> str:
    return str(bridge().assetUrl(path))


async def fetch_json(
    path: str,
    *,
    fetcher: Callable[..., Any] | None = None,
    object_factory: Callable[[Mapping[str, object]], Any] | None = None,
    url_resolver: Callable[[str], str] | None = None,
) -> Mapping[str, object]:
    """Fetch and convert a JSON object for tutor-supplied word decks."""

    request = fetcher if fetcher is not None else javascript().fetch
    make_object = object_factory or js_object
    resolve = url_resolver or asset_url
    response = await request(resolve(path), make_object({"cache": "no-cache"}))
    if not bool(response.ok):
        msg = str(response.status)
        raise RuntimeError(msg)
    value = await response.json()
    converter = getattr(value, "to_py", None)
    converted = converter() if callable(converter) else value
    if not isinstance(converted, Mapping):
        msg = "word deck response must be a JSON object"
        raise ValueError(msg)
    return cast(Mapping[str, object], converted)


def schedule(coroutine: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    """Schedule an async browser operation on Pyodide's configured event loop."""

    return asyncio.create_task(coroutine)


def heap_megabytes() -> float:
    performance = javascript().performance
    memory = getattr(performance, "memory", None)
    if memory is None:
        return -1.0
    return float(memory.usedJSHeapSize) / 1_048_576.0


class ProxyPool:
    """Own persistent PyProxy callbacks and destroy them deterministically."""

    def __init__(self, factory: Callable[[Callback], Any] | None = None) -> None:
        self._factory = factory
        self._proxies: list[Any] = []

    def keep(self, callback: Callback) -> Any:
        factory = self._factory or _ffi().create_proxy
        proxy = factory(callback)
        self._proxies.append(proxy)
        return proxy

    def once(self, callback: Callback) -> Any:
        holder: list[Any] = []

        def wrapped(*args: object) -> Any:
            try:
                return callback(*args)
            finally:
                proxy = holder.pop()
                proxy.destroy()
                self._proxies.remove(proxy)

        proxy = self.keep(wrapped)
        holder.append(proxy)
        return proxy

    def discard(self, proxy: Any) -> None:
        if proxy not in self._proxies:
            return
        self._proxies.remove(proxy)
        proxy.destroy()

    def destroy_all(self) -> None:
        for proxy in self._proxies:
            proxy.destroy()
        self._proxies.clear()

    def __len__(self) -> int:
        return len(self._proxies)


class BufferView:
    """Persistent JavaScript typed-array view onto fixed Python array storage."""

    def __init__(self, raw_view: Any) -> None:
        self._raw_view = raw_view
        self.data = raw_view.data
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._raw_view.release()
        self._released = True

    def __enter__(self) -> Any:
        return self.data

    def __exit__(self, _kind: object, _error: object, _traceback: object) -> None:
        self.release()


def typed_view(buffer: array[Any]) -> BufferView:
    """Expose an ``array`` through the loader's zero-copy ``getBuffer`` helper."""

    return BufferView(bridge().bufferView(buffer))
