from __future__ import annotations

from tests.dom_fakes import FakeDocument
from tests.test_dom import FakeProxy
from vocab_vacuum.browser import ProxyPool
from vocab_vacuum.deck import WordEntry
from vocab_vacuum.results import Results, RoundSummary

RESULT_IDS = (
    "results",
    "results-score",
    "results-headline",
    "results-sub",
    "results-list",
    "results-missed",
    "results-missed-list",
    "results-foot",
    "results-scroll",
    "results-replay",
    "results-next",
    "toast",
)


def entry(word: str, meaning: str = "a meaning", category: str = "food") -> WordEntry:
    return WordEntry(word=word, meaning=meaning, category=category)


def summary(**changes: object) -> RoundSummary:
    values = {
        "category_label": "FOOD",
        "score": 3,
        "best": 2.0,
        "is_record": True,
        "collected": [entry("Apple"), entry("Apple"), entry("Rice")],
        "rejected": [entry("Helmet", category="objects")],
        "streak": 2,
        "learned_count": 17,
    }
    values.update(changes)
    return RoundSummary(**values)  # type: ignore[arg-type]


def make_results() -> tuple[Results, FakeDocument]:
    document = FakeDocument(RESULT_IDS)
    document.nodes["results"].hidden = True
    return Results(document, ProxyPool(FakeProxy)), document


def test_show_builds_deduplicated_study_and_rejection_lists() -> None:
    results, document = make_results()
    document.nodes["results-scroll"].scrollTop = 900
    document.nodes["toast"].hidden = False

    results.show(summary())

    assert results.visible
    assert document.nodes["results-score"].textContent == "3"
    assert document.nodes["results-score"].classList.contains("record")
    assert document.nodes["results-headline"].textContent == "New best in FOOD!"
    assert document.nodes["results-sub"].textContent == "Beat your old best of 2. Mantap!"
    collected = document.nodes["results-list"].children
    assert len(collected) == 2
    assert [child.textContent for child in collected[0].children] == ["Apple", "x2", "a meaning"]
    rejected = document.nodes["results-missed-list"].children
    assert [child.textContent for child in rejected[0].children] == [
        "Helmet",
        "that one is objects",
    ]
    assert document.nodes["results-foot"].textContent == (
        "17 different words collected all-time · 2 clean rounds in a row"
    )
    assert document.nodes["results-scroll"].scrollTop == 0
    assert document.nodes["toast"].hidden


def test_empty_first_round_uses_non_record_copy_and_empty_state() -> None:
    results, document = make_results()

    results.show(summary(score=0, best=0.0, is_record=False, collected=[], rejected=[], streak=0))

    assert document.nodes["results-headline"].textContent == "No FOOD words collected"
    assert document.nodes["results-sub"].textContent.startswith("That is your first score")
    assert document.nodes["results-missed"].hidden
    empty = document.nodes["results-list"].children[0]
    assert empty.className == "results-empty"
    assert "Nothing this time" in empty.textContent
    assert document.nodes["results-foot"].textContent == ("17 different words collected all-time")


def test_non_record_round_reports_existing_best_without_decimal_noise() -> None:
    results, document = make_results()

    results.show(summary(is_record=False, best=8.0))

    assert document.nodes["results-headline"].textContent == "FOOD words collected"
    assert document.nodes["results-sub"].textContent == "Your best is 8."
    assert not document.nodes["results-score"].classList.contains("record")


def test_replay_buttons_call_current_handlers_and_close_detaches_them() -> None:
    results, document = make_results()
    calls: list[str] = []
    results.on_replay = lambda: calls.append("replay")
    results.on_next_category = lambda: calls.append("next")

    document.nodes["results-replay"].dispatch("click")
    document.nodes["results-next"].dispatch("click")
    assert calls == ["replay", "next"]

    results.close()
    document.nodes["results-replay"].dispatch("click")
    assert calls == ["replay", "next"]


def test_hide_controls_visibility() -> None:
    results, _document = make_results()
    results.show(summary())

    results.hide()

    assert not results.visible
