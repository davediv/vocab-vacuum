"""Owned DOM lookups and persistent Pyodide event-listener proxies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .browser import ProxyPool, javascript


class DomBindings:
    """Keep browser event callbacks alive and detach them deterministically."""

    def __init__(self, document: Any = None, proxy_pool: ProxyPool | None = None) -> None:
        self.document = document if document is not None else javascript().document
        self._proxies = proxy_pool if proxy_pool is not None else ProxyPool()
        self._listeners: list[tuple[Any, str, Any]] = []

    def element(self, identifier: str) -> Any:
        node = self.document.getElementById(identifier)
        if node is None:
            msg = f"missing element #{identifier}"
            raise RuntimeError(msg)
        return node

    def optional(self, identifier: str) -> Any:
        return self.document.getElementById(identifier)

    def create(self, kind: str) -> Any:
        return self.document.createElement(kind)

    def keep(self, callback: Callable[..., Any]) -> Any:
        """Keep a non-event callback alive, such as a browser timer."""

        return self._proxies.keep(callback)

    def listen(self, node: Any, event: str, callback: Callable[..., Any]) -> Any:
        proxy = self._proxies.keep(callback)
        node.addEventListener(event, proxy)
        self._listeners.append((node, event, proxy))
        return proxy

    def close(self) -> None:
        for node, event, proxy in self._listeners:
            node.removeEventListener(event, proxy)
        self._listeners.clear()
        self._proxies.destroy_all()
