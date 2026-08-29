"""Accessible post-round study card built with safe DOM text nodes."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .browser import ProxyPool
from .deck import WordEntry
from .dom import DomBindings


@dataclass(frozen=True)
class RoundSummary:
    category_label: str
    score: int
    best: float
    is_record: bool
    collected: Sequence[WordEntry]
    rejected: Sequence[WordEntry]
    streak: int
    learned_count: int


class Results:
    """Render the untimed study screen that closes every round."""

    def __init__(self, document: Any = None, proxy_pool: ProxyPool | None = None) -> None:
        self.on_replay: Callable[[], None] | None = None
        self.on_next_category: Callable[[], None] | None = None
        self._dom = DomBindings(document, proxy_pool)

        self._root = self._dom.element("results")
        self._score = self._dom.element("results-score")
        self._headline = self._dom.element("results-headline")
        self._sub = self._dom.element("results-sub")
        self._list = self._dom.element("results-list")
        self._missed = self._dom.element("results-missed")
        self._missed_list = self._dom.element("results-missed-list")
        self._foot = self._dom.element("results-foot")
        self._scroll = self._dom.element("results-scroll")

        self._dom.listen(self._dom.element("results-replay"), "click", self._replay)
        self._dom.listen(self._dom.element("results-next"), "click", self._next_category)

    def _replay(self, *_args: object) -> None:
        if self.on_replay is not None:
            self.on_replay()

    def _next_category(self, *_args: object) -> None:
        if self.on_next_category is not None:
            self.on_next_category()

    @property
    def visible(self) -> bool:
        return not bool(self._root.hidden)

    def show(self, summary: RoundSummary) -> None:
        self._score.textContent = str(summary.score)
        self._score.classList.toggle("record", summary.is_record)

        if summary.is_record:
            headline = f"New best in {summary.category_label}!"
        elif summary.score == 0:
            headline = f"No {summary.category_label} words collected"
        else:
            headline = f"{summary.category_label} words collected"
        self._headline.textContent = headline

        if summary.best <= 0:
            sub = "That is your first score in this category. The bar to beat is set."
        elif summary.is_record:
            sub = f"Beat your old best of {_format_number(summary.best)}. Mantap!"
        else:
            sub = f"Your best is {_format_number(summary.best)}."
        self._sub.textContent = sub

        self._fill(self._list, summary.collected, show_meaning=True)
        has_missed = len(summary.rejected) > 0
        self._missed.hidden = not has_missed
        if has_missed:
            self._fill(self._missed_list, summary.rejected, show_meaning=False)

        bits = [f"{summary.learned_count} different words collected all-time"]
        if summary.streak > 1:
            bits.append(f"{summary.streak} clean rounds in a row")
        self._foot.textContent = " · ".join(bits)

        self._root.hidden = False
        self._scroll.scrollTop = 0
        toast = self._dom.optional("toast")
        if toast is not None:
            toast.hidden = True

    def hide(self) -> None:
        self._root.hidden = True

    def close(self) -> None:
        self._dom.close()

    def _fill(self, target: Any, words: Sequence[WordEntry], *, show_meaning: bool) -> None:
        target.textContent = ""
        if len(words) == 0:
            empty = self._dom.create("p")
            empty.className = "results-empty"
            empty.textContent = "Nothing this time. Open your palm wider and steer the well."
            target.append(empty)
            return

        counts: dict[str, int] = {}
        order: list[WordEntry] = []
        for entry in words:
            key = entry.word.lower()
            if key not in counts:
                counts[key] = 1
                order.append(entry)
            else:
                counts[key] += 1

        fragment = self._dom.document.createDocumentFragment()
        for entry in order:
            row = self._dom.create("li")
            row.className = "word-row"

            term = self._dom.create("span")
            term.className = "word-term"
            term.textContent = entry.word
            row.append(term)

            tally = counts[entry.word.lower()]
            if tally > 1:
                count = self._dom.create("span")
                count.className = "word-tally"
                count.textContent = f"x{tally}"
                row.append(count)

            if show_meaning and entry.meaning:
                meaning = self._dom.create("span")
                meaning.className = "word-meaning"
                meaning.textContent = entry.meaning
                row.append(meaning)
            elif not show_meaning:
                category = self._dom.create("span")
                category.className = "word-meaning"
                category.textContent = f"that one is {entry.category}"
                row.append(category)

            fragment.append(row)
        target.append(fragment)


def _format_number(value: float) -> str:
    numeric = float(value)
    return str(int(numeric)) if numeric.is_integer() else str(numeric)
