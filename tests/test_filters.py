from __future__ import annotations

import math

import pytest

from vocab_vacuum.filters import OneEuroBank, Rng, RollingMean


def test_rng_matches_the_typescript_xorshift_sequence() -> None:
    generator = Rng()
    expected = [
        0.7073021531105042,
        0.13216251134872437,
        0.14014440774917603,
        0.26349782943725586,
        0.8617238998413086,
        0.7165241837501526,
        0.11453390121459961,
        0.5848669409751892,
    ]

    assert [generator.next() for _ in expected] == expected


def test_rng_range_and_int_stay_inside_their_half_open_intervals() -> None:
    generator = Rng(0xBEEF)

    for _ in range(500):
        assert -2.5 <= generator.range(-2.5, 7.25) < 7.25
        assert 0 <= generator.int(9) < 9


def test_rng_rejects_an_empty_integer_range() -> None:
    with pytest.raises(ValueError, match="positive"):
        Rng().int(0)


def test_rolling_mean_replaces_the_oldest_sample_when_full() -> None:
    mean = RollingMean(3)

    assert mean.push(3.0) == pytest.approx(3.0)
    assert mean.push(6.0) == pytest.approx(4.5)
    assert mean.push(9.0) == pytest.approx(6.0)
    assert mean.full
    assert mean.push(12.0) == pytest.approx(9.0)


def test_rolling_mean_clear_drops_all_history() -> None:
    mean = RollingMean(2)
    mean.push(1.0)
    mean.push(2.0)

    mean.clear()

    assert mean.mean == 0.0
    assert not mean.full


def test_one_euro_filter_primes_immediately_then_smooths() -> None:
    bank = OneEuroBank(1)

    assert bank.filter(0, 0.25, 1 / 30) == 0.25
    smoothed = bank.filter(0, 1.0, 1 / 30)

    assert 0.25 < smoothed < 1.0
    assert math.isfinite(smoothed)


def test_one_euro_reset_makes_the_next_sample_a_fresh_prime() -> None:
    bank = OneEuroBank(1)
    bank.filter(0, 0.0, 1 / 30)
    bank.filter(0, 1.0, 1 / 30)

    bank.reset()

    assert bank.filter(0, -3.0, 1 / 30) == -3.0
