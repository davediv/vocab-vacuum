"""Guarded local progress, personal bests, and browser settings persistence."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from typing import Any

from .browser import javascript
from .config import STORAGE_KEY

INTENSITY_MIN = 40
INTENSITY_MAX = 150
LEARNED_LIMIT = 600
_BROWSER_STORAGE = object()


@dataclass
class Settings:
    mirror: bool = True
    low_power: bool = False
    intensity: float = 100.0


class Progress:
    """Persist progress on change while treating storage failure as non-fatal."""

    def __init__(self, storage: Any = _BROWSER_STORAGE) -> None:
        self.streak = 0
        self.best_streak = 0
        self.collected = 0
        self.settings = Settings()
        self._bests: dict[str, float] = {}
        self._learned: dict[str, None] = {}
        self._storage = javascript().localStorage if storage is _BROWSER_STORAGE else storage
        self._load()

    def _load(self) -> None:
        try:
            raw = self._storage.getItem(STORAGE_KEY)
            if not raw:
                return
            saved = json.loads(str(raw))
            if not isinstance(saved, dict):
                return

            self.streak = int(_number(saved.get("streak"), 0.0))
            self.best_streak = int(_number(saved.get("bestStreak"), 0.0))
            self.collected = int(_number(saved.get("collected"), 0.0))

            bests = saved.get("bests")
            if isinstance(bests, dict):
                for category, value in bests.items():
                    score = _number(value, math.nan)
                    if isinstance(category, str) and math.isfinite(score):
                        self._bests[category] = score

            learned = saved.get("learned")
            if isinstance(learned, list):
                for word in learned:
                    if isinstance(word, str):
                        self._learned[word] = None

            settings = saved.get("settings")
            settings = settings if isinstance(settings, dict) else {}
            intensity = _number(settings.get("intensity"), 100.0)
            self.settings.intensity = max(INTENSITY_MIN, min(INTENSITY_MAX, intensity))
            self.settings.mirror = settings.get("mirror") is not False
            self.settings.low_power = settings.get("lowPower") is True
        except Exception:
            return

    def best_for(self, category_id: str) -> float:
        return self._bests.get(category_id, 0.0)

    @property
    def learned_count(self) -> int:
        return len(self._learned)

    def collect(self, word: str) -> None:
        self.collected += 1
        self._learned[word.lower()] = None

    def finish_round(self, category_id: str, score: int, mistakes: int) -> bool:
        previous = self.best_for(category_id)
        record = score > previous
        if record:
            self._bests[category_id] = score

        if mistakes == 0 and score > 0:
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
        elif mistakes > 0:
            self.streak = 0

        self.save()
        return record

    def save(self) -> None:
        try:
            learned = list(self._learned)[-LEARNED_LIMIT:]
            payload = {
                "streak": self.streak,
                "bestStreak": self.best_streak,
                "bests": self._bests,
                "collected": self.collected,
                "learned": learned,
                "settings": {
                    "mirror": self.settings.mirror,
                    "lowPower": self.settings.low_power,
                    "intensity": self.settings.intensity,
                },
            }
            self._storage.setItem(STORAGE_KEY, json.dumps(payload, separators=(",", ":")))
        except Exception:
            return

    def snapshot_settings(self) -> dict[str, object]:
        """Return a plain mapping useful at the browser boundary and in diagnostics."""

        return asdict(self.settings)


def _number(value: object, fallback: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    numeric = float(value)
    return numeric if math.isfinite(numeric) else fallback
