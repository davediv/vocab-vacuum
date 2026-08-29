"""Validated vocabulary content and deterministic round composition."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from .filters import Rng

MAX_WORD_LENGTH = 14
MIN_WORDS = 8
MIN_CATEGORIES = 2

LOGGER = logging.getLogger(__name__)
Warn = Callable[[str], None]
CategoryFile = Mapping[str, object]


DeckFetcher = Callable[[str], Awaitable[CategoryFile]]


@dataclass(frozen=True)
class WordEntry:
    word: str
    meaning: str
    category: str


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    words: tuple[WordEntry, ...]


def bundled_file() -> CategoryFile:
    """Load the packaged, offline vocabulary file."""

    path = Path(__file__).with_name("categories.json")
    with path.open(encoding="utf-8") as source:
        value = json.load(source)
    if not isinstance(value, dict):
        msg = "the bundled word list must be a JSON object"
        raise ValueError(msg)
    return cast("CategoryFile", value)


async def load_deck(
    *,
    words_parameter: str | None = None,
    fetch_json: DeckFetcher | None = None,
    warn: Warn | None = None,
) -> Deck:
    """Load the built-in deck or an explicitly requested tutor-edited file.

    ``words_parameter`` mirrors the browser's ``?words`` query value.  A blank
    value means ``words.json``.  The browser adapter supplies ``fetch_json`` so
    this content layer remains directly testable in CPython.
    """

    report = warn or _warn
    file = bundled_file()
    source_name = "built in"

    if words_parameter is not None:
        name = words_parameter or "words.json"
        try:
            if fetch_json is None:
                msg = "no browser fetch adapter is available"
                raise RuntimeError(msg)
            override = await fetch_json(name)
            if len(parse(override, warn=report)) >= MIN_CATEGORIES:
                file = override
                source_name = name
            else:
                report(
                    f"[deck] {name} has fewer than two usable categories; keeping the built-in list"
                )
        # Malformed or unreachable tutor files must fall back safely.
        except Exception as error:
            report(f"[deck] could not load {name} ({error}); using the built-in list")

    categories = parse(file, warn=report)
    if len(categories) < MIN_CATEGORIES:
        msg = (
            "The word list needs at least two categories to play — one to collect and one to avoid."
        )
        raise ValueError(msg)

    raw_name = file.get("name")
    deck_name = raw_name if isinstance(raw_name, str) else "word list"
    return Deck(categories, deck_name, source_name)


def parse(file: CategoryFile, *, warn: Warn | None = None) -> list[Category]:
    """Validate and normalize a hand-edited category file.

    Bad rows are reported and dropped individually; one typo never takes down
    the rest of the word list.
    """

    report = warn or _warn
    raw_rows = file.get("categories")
    rows = raw_rows if isinstance(raw_rows, list) else []
    categories: list[Category] = []
    seen_ids: set[str] = set()

    for index, raw_row in enumerate(rows):
        row = raw_row if isinstance(raw_row, Mapping) else {}
        raw_id = row.get("id")
        category_id = raw_id.strip().lower() if isinstance(raw_id, str) else ""
        if not category_id:
            report(f'[deck] category {index}: missing "id", skipped')
            continue
        if category_id in seen_ids:
            report(f'[deck] category "{category_id}" appears twice; the second one is skipped')
            continue

        raw_label = row.get("label")
        label = raw_label.strip() if isinstance(raw_label, str) else ""
        if not label:
            label = category_id.upper()

        words: list[WordEntry] = []
        seen_words: set[str] = set()
        raw_words = row.get("words")
        source_words = raw_words if isinstance(raw_words, list) else []

        for raw_entry in source_words:
            entry = raw_entry if isinstance(raw_entry, Mapping) else {}
            raw_word = entry.get("word")
            raw_meaning = entry.get("meaning")
            word = raw_word.strip() if isinstance(raw_word, str) else ""
            meaning = raw_meaning.strip() if isinstance(raw_meaning, str) else ""
            if not word:
                continue
            if len(word) > MAX_WORD_LENGTH:
                report(f'[deck] "{word}" is longer than {MAX_WORD_LENGTH} letters, skipped')
                continue
            key = word.lower()
            if key in seen_words:
                continue
            seen_words.add(key)
            words.append(WordEntry(word=word, meaning=meaning, category=category_id))

        if len(words) < MIN_WORDS:
            report(f'[deck] category "{category_id}" has only {len(words)} usable words, skipped')
            continue
        seen_ids.add(category_id)
        categories.append(Category(id=category_id, label=label, words=tuple(words)))

    return categories


class Deck:
    """The loaded word list and source of every round."""

    def __init__(self, categories: Sequence[Category], name: str, source: str) -> None:
        self.categories = tuple(categories)
        self.name = name
        self.source = source

    @property
    def word_count(self) -> int:
        return sum(len(category.words) for category in self.categories)

    def pick_category(self, rng: Rng, avoid: str | None) -> Category:
        """Choose a category without repeating the one that just finished."""

        count = len(self.categories)
        if count == 0:
            msg = "cannot pick a category from an empty deck"
            raise ValueError(msg)
        if count == 1 or avoid is None:
            return self.categories[rng.int(count)]

        skip = -1
        for index, category in enumerate(self.categories):
            if category.id == avoid:
                skip = index
                break
        if skip < 0:
            return self.categories[rng.int(count)]

        pick = rng.int(count - 1)
        return self.categories[pick if pick < skip else pick + 1]

    def open_round(self, target: Category, rng: Rng) -> RoundDeck:
        forbidden = {entry.word.lower() for entry in target.words}
        distractors: list[WordEntry] = []
        for category in self.categories:
            if category.id == target.id:
                continue
            distractors.extend(
                entry for entry in category.words if entry.word.lower() not in forbidden
            )
        return RoundDeck(target, distractors, rng)


class RoundDeck:
    """Shuffled, exhaust-before-repeat draw pools for one round."""

    def __init__(self, category: Category, distractors: list[WordEntry], rng: Rng) -> None:
        self.category = category
        self._rng = rng
        self._targets = list(category.words)
        self._distractors = distractors
        self._target_index = 0
        self._distractor_index = 0
        _reshuffle(self._targets, rng)
        _reshuffle(self._distractors, rng)

    def next(self, want_target: bool) -> WordEntry:
        if want_target or not self._distractors:
            if self._target_index >= len(self._targets):
                _reshuffle(self._targets, self._rng)
                self._target_index = 0
            entry = self._targets[self._target_index]
            self._target_index += 1
            return entry

        if self._distractor_index >= len(self._distractors):
            _reshuffle(self._distractors, self._rng)
            self._distractor_index = 0
        entry = self._distractors[self._distractor_index]
        self._distractor_index += 1
        return entry

    def is_target(self, entry: WordEntry) -> bool:
        return entry.category == self.category.id


def _reshuffle(items: list[WordEntry], rng: Rng) -> None:
    for index in range(len(items) - 1, 0, -1):
        swap = rng.int(index + 1)
        items[index], items[swap] = items[swap], items[index]


def _warn(message: str) -> None:
    LOGGER.warning("%s", message)
