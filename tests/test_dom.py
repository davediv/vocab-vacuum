from __future__ import annotations

from typing import Any

import pytest

from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.dom import DomBindings


class FakeProxy:
    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.destroyed = False

    def __call__(self, *args: object) -> Any:
        return self.callback(*args)

    def destroy(self) -> None:
        self.destroyed = True


class FakeNode:
    def __init__(self) -> None:
        self.listeners: dict[str, list[Any]] = {}

    def addEventListener(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def removeEventListener(self, event: str, callback: Any) -> None:
        self.listeners[event].remove(callback)

    def dispatch(self, event: str, *args: object) -> None:
        for callback in list(self.listeners.get(event, [])):
            callback(*args)


class FakeDocument:
    def __init__(self) -> None:
        self.nodes = {"known": FakeNode()}
        self.created: list[str] = []

    def getElementById(self, identifier: str) -> FakeNode | None:
        return self.nodes.get(identifier)

    def createElement(self, kind: str) -> FakeNode:
        self.created.append(kind)
        return FakeNode()


def test_required_and_optional_dom_lookups() -> None:
    document = FakeDocument()
    bindings = DomBindings(document, ProxyPool(FakeProxy))

    assert bindings.element("known") is document.nodes["known"]
    assert bindings.optional("missing") is None
    with pytest.raises(RuntimeError, match=r"missing element #missing"):
        bindings.element("missing")


def test_create_delegates_to_document() -> None:
    document = FakeDocument()
    bindings = DomBindings(document, ProxyPool(FakeProxy))

    created = bindings.create("canvas")

    assert isinstance(created, FakeNode)
    assert document.created == ["canvas"]


def test_listeners_stay_alive_then_detach_and_destroy_on_close() -> None:
    document = FakeDocument()
    pool = ProxyPool(FakeProxy)
    bindings = DomBindings(document, pool)
    received: list[int] = []
    node = document.nodes["known"]
    proxy = bindings.listen(node, "click", received.append)

    node.dispatch("click", 7)
    assert received == [7]
    assert len(pool) == 1

    bindings.close()
    node.dispatch("click", 8)
    assert received == [7]
    assert proxy.destroyed
    assert len(pool) == 0
