from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import cast

import pytest

from vocab_vacuum.deck import Category, Deck, WordEntry, bundled_file, load_deck, parse
from vocab_vacuum.filters import Rng


def rng() -> Rng:
    return Rng(0xBEEF)


def categories() -> list[Category]:
    return parse(bundled_file(), warn=lambda _message: None)


def test_bundled_word_list_loads_twenty_categories() -> None:
    assert len(categories()) == 20


def test_every_bundled_category_has_between_fifteen_and_twenty_five_words() -> None:
    for category in categories():
        assert 15 <= len(category.words) <= 25, category.id


def test_every_bundled_word_has_a_meaning_worth_reading() -> None:
    for category in categories():
        for entry in category.words:
            assert len(entry.meaning) > 8, f"{category.id}/{entry.word}"


def test_every_bundled_word_fits_the_sprite_layout() -> None:
    for category in categories():
        for entry in category.words:
            assert len(entry.word) <= 14, f"{category.id}/{entry.word}"


def test_parser_drops_bad_rows_without_losing_the_category() -> None:
    payload: dict[str, object] = {
        "categories": [
            {
                "id": "ok",
                "label": "OK",
                "words": [
                    *[{"word": f"w{index}", "meaning": "a word"} for index in range(9)],
                    {"word": "thisoneiswaytoolongtofit", "meaning": "dropped"},
                    {"meaning": "no word at all"},
                ],
            }
        ]
    }

    output = parse(payload, warn=lambda _message: None)

    assert len(output) == 1
    assert len(output[0].words) == 9


def test_parser_skips_a_category_too_small_for_a_round() -> None:
    payload = {"categories": [{"id": "tiny", "words": [{"word": "one"}]}]}

    assert parse(payload, warn=lambda _message: None) == []


@pytest.mark.parametrize("payload", [{}, {"categories": "nope"}])
def test_parser_survives_values_that_are_not_word_lists(payload: dict[str, object]) -> None:
    assert parse(payload, warn=lambda _message: None) == []


def test_round_never_offers_a_shared_target_spelling_as_a_distractor() -> None:
    all_categories = categories()
    deck = Deck(all_categories, "test", "test")

    for target in all_categories:
        own = {entry.word.lower() for entry in target.words}
        round_deck = deck.open_round(target, rng())
        for _ in range(500):
            entry = round_deck.next(False)
            assert not round_deck.is_target(entry), f"{target.id} drew {entry.word}"
            assert entry.word.lower() not in own, f"{target.id} drew {entry.word}"


def test_bundled_deck_contains_shared_spellings() -> None:
    seen: dict[str, list[str]] = {}
    for category in categories():
        for entry in category.words:
            seen.setdefault(entry.word.lower(), []).append(category.id)

    assert any(len(category_ids) > 1 for category_ids in seen.values())


def test_every_target_draw_is_marked_as_a_target() -> None:
    all_categories = categories()
    deck = Deck(all_categories, "test", "test")
    target = all_categories[0]
    round_deck = deck.open_round(target, rng())

    for _ in range(200):
        assert round_deck.is_target(round_deck.next(True))


def test_shuffled_pool_exhausts_before_any_word_repeats() -> None:
    all_categories = categories()
    target = all_categories[0]
    round_deck = Deck(all_categories, "test", "test").open_round(target, rng())

    seen = {round_deck.next(True).word for _ in range(len(target.words))}

    assert len(seen) == len(target.words)


def test_round_falls_back_to_targets_when_there_are_no_distractors() -> None:
    only = Category(
        id="solo",
        label="SOLO",
        words=tuple(
            WordEntry(word=f"w{index}", meaning="m", category="solo") for index in range(10)
        ),
    )
    round_deck = Deck([only], "test", "test").open_round(only, rng())

    assert round_deck.next(False).category == "solo"


def test_category_rotation_never_picks_the_category_that_just_finished() -> None:
    deck = Deck(categories(), "test", "test")
    generator = rng()
    previous: str | None = None

    for _ in range(200):
        chosen = deck.pick_category(generator, previous)
        assert chosen.id != previous
        previous = chosen.id


def test_category_rotation_returns_the_only_category() -> None:
    one = categories()[:1]
    deck = Deck(one, "test", "test")

    assert deck.pick_category(rng(), one[0].id).id == one[0].id


def test_custom_deck_override_uses_the_requested_source() -> None:
    raw_categories = bundled_file()["categories"]
    override = {"name": "Class B", "categories": cast("list[object]", raw_categories)[:2]}

    async def fetch(name: str) -> Mapping[str, object]:
        assert name == "class-b.json"
        return override

    deck = asyncio.run(
        load_deck(
            words_parameter="class-b.json",
            fetch_json=fetch,
            warn=lambda _message: None,
        )
    )

    assert deck.name == "Class B"
    assert deck.source == "class-b.json"
    assert len(deck.categories) == 2


def test_invalid_custom_deck_falls_back_to_bundled_content() -> None:
    async def fetch(_name: str) -> Mapping[str, object]:
        return {"categories": []}

    deck = asyncio.run(
        load_deck(
            words_parameter="bad.json",
            fetch_json=fetch,
            warn=lambda _message: None,
        )
    )

    assert deck.source == "built in"
    assert len(deck.categories) == 20
