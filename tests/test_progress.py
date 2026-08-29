from __future__ import annotations

import json
from typing import Any, cast

from vocab_vacuum.config import STORAGE_KEY
from vocab_vacuum.progress import LEARNED_LIMIT, Progress


class FakeStorage:
    def __init__(self, initial: str | None = None, *, fail: bool = False) -> None:
        self.values: dict[str, str] = {}
        if initial is not None:
            self.values[STORAGE_KEY] = initial
        self.fail = fail

    def getItem(self, key: str) -> str | None:
        if self.fail:
            raise RuntimeError("storage blocked")
        return self.values.get(key)

    def setItem(self, key: str, value: str) -> None:
        if self.fail:
            raise RuntimeError("quota exceeded")
        self.values[key] = value


def saved(storage: FakeStorage) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(storage.values[STORAGE_KEY]))


def test_defaults_stand_when_storage_is_empty_corrupt_or_unavailable() -> None:
    for storage in (FakeStorage(), FakeStorage("not json"), FakeStorage(fail=True)):
        progress = Progress(storage)
        assert progress.streak == 0
        assert progress.best_streak == 0
        assert progress.collected == 0
        assert progress.learned_count == 0
        assert progress.settings.mirror
        assert not progress.settings.low_power
        assert progress.settings.intensity == 100


def test_load_sanitizes_saved_progress_and_settings() -> None:
    storage = FakeStorage(
        json.dumps(
            {
                "streak": 3,
                "bestStreak": 9,
                "collected": 42,
                "bests": {"food": 8, "bad": "many", "nan": float("nan")},
                "learned": ["apple", 7, "banana", "apple"],
                "settings": {"mirror": False, "lowPower": True, "intensity": 999},
            }
        )
    )

    progress = Progress(storage)

    assert progress.streak == 3
    assert progress.best_streak == 9
    assert progress.collected == 42
    assert progress.best_for("food") == 8
    assert progress.best_for("bad") == 0
    assert progress.learned_count == 2
    assert not progress.settings.mirror
    assert progress.settings.low_power
    assert progress.settings.intensity == 150


def test_collect_counts_every_swallow_but_learns_distinct_lowercase_words() -> None:
    progress = Progress(FakeStorage())

    progress.collect("Apple")
    progress.collect("apple")
    progress.collect("BANANA")

    assert progress.collected == 3
    assert progress.learned_count == 2


def test_round_finish_tracks_records_and_clean_streaks() -> None:
    storage = FakeStorage()
    progress = Progress(storage)

    assert progress.finish_round("food", 4, 0)
    assert progress.streak == 1
    assert progress.best_streak == 1
    assert not progress.finish_round("food", 3, 0)
    assert progress.streak == 2
    assert not progress.finish_round("food", 0, 1)
    assert progress.streak == 0
    assert progress.best_for("food") == 4
    assert saved(storage)["bests"] == {"food": 4}


def test_zero_score_without_mistakes_leaves_existing_streak_unchanged() -> None:
    progress = Progress(FakeStorage())
    progress.streak = 5

    progress.finish_round("food", 0, 0)

    assert progress.streak == 5


def test_save_bounds_learned_history_and_persists_current_settings() -> None:
    storage = FakeStorage()
    progress = Progress(storage)
    for index in range(LEARNED_LIMIT + 5):
        progress.collect(f"word-{index}")
    progress.settings.mirror = False
    progress.settings.low_power = True
    progress.settings.intensity = 125

    progress.save()
    payload = saved(storage)

    assert len(payload["learned"]) == LEARNED_LIMIT
    assert payload["learned"][0] == "word-5"
    assert payload["settings"] == {
        "mirror": False,
        "lowPower": True,
        "intensity": 125,
    }


def test_storage_write_failure_never_interrupts_round_completion() -> None:
    progress = Progress(FakeStorage(fail=True))

    assert progress.finish_round("food", 1, 0)
    assert progress.streak == 1


def test_setting_snapshot_uses_python_field_names() -> None:
    progress = Progress(FakeStorage())
    assert progress.snapshot_settings() == {
        "mirror": True,
        "low_power": False,
        "intensity": 100,
    }
