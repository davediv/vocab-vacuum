"""Small DOM doubles shared by browser-facing Python tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any


class FakeProxy:
    def __init__(self, callback: Any) -> None:
        self.callback = callback
        self.destroyed = False

    def __call__(self, *args: object) -> Any:
        return self.callback(*args)

    def destroy(self) -> None:
        self.destroyed = True


class FakeClassList:
    def __init__(self, owner: FakeElement) -> None:
        self._owner = owner
        self.names: set[str] = set()

    def add(self, *names: str) -> None:
        self.names.update(names)

    def remove(self, *names: str) -> None:
        self.names.difference_update(names)

    def toggle(self, name: str, force: bool | None = None) -> bool:
        enabled = name not in self.names if force is None else force
        if enabled:
            self.names.add(name)
        else:
            self.names.discard(name)
        return enabled

    def contains(self, name: str) -> bool:
        return name in self.names


class FakeFragment:
    def __init__(self) -> None:
        self.children: list[Any] = []

    def append(self, *children: Any) -> None:
        self.children.extend(children)


class FakeElement:
    def __init__(self, tag: str = "div", identifier: str = "") -> None:
        self.tag = tag
        self.id = identifier
        self.hidden: bool = False
        self._text_content = ""
        self._class_name = ""
        self.classList = FakeClassList(self)
        self.style = SimpleNamespace(transform="", left="", width="", height="")
        self.dataset = SimpleNamespace()
        self.children: list[Any] = []
        self.listeners: dict[str, list[Any]] = {}
        self.parentElement: FakeElement | None = None
        self.scrollTop = 0
        self.checked: bool = False
        self.value = ""
        self.offsetWidth = 100
        self.href = ""
        self.download = ""
        self.src = ""

    @property
    def textContent(self) -> str:
        return self._text_content

    @textContent.setter
    def textContent(self, value: object) -> None:
        self._text_content = str(value)
        self.children.clear()

    @property
    def className(self) -> str:
        return self._class_name

    @className.setter
    def className(self, value: str) -> None:
        self._class_name = value
        self.classList.names = set(value.split())

    def append(self, *children: Any) -> None:
        for child in children:
            if isinstance(child, FakeFragment):
                self.append(*child.children)
                continue
            self.children.append(child)
            if isinstance(child, FakeElement):
                child.parentElement = self

    def addEventListener(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def removeEventListener(self, event: str, callback: Any) -> None:
        self.listeners[event].remove(callback)

    def dispatch(self, event: str, payload: Any = None) -> None:
        value = payload if payload is not None else SimpleNamespace(target=self)
        for callback in list(self.listeners.get(event, [])):
            callback(value)

    def removeAttribute(self, name: str) -> None:
        if name == "src":
            self.src = ""

    def pause(self) -> None:
        return

    def load(self) -> None:
        return


class FakeDocument:
    def __init__(self, identifiers: tuple[str, ...] = ()) -> None:
        self.nodes = {identifier: FakeElement(identifier=identifier) for identifier in identifiers}
        self.created: list[FakeElement] = []
        self.hidden = False
        self.listeners: dict[str, list[Any]] = {}

    def getElementById(self, identifier: str) -> FakeElement | None:
        return self.nodes.get(identifier)

    def createElement(self, kind: str) -> FakeElement:
        node = FakeElement(kind)
        self.created.append(node)
        return node

    def createDocumentFragment(self) -> FakeFragment:
        return FakeFragment()

    def addEventListener(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def removeEventListener(self, event: str, callback: Any) -> None:
        self.listeners[event].remove(callback)

    def dispatch(self, event: str) -> None:
        for callback in list(self.listeners.get(event, [])):
            callback()
