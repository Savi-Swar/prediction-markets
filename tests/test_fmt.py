"""The write-up's rounding rule."""

from __future__ import annotations

from prediction_markets import fmt


def test_each_direction() -> None:
    assert fmt.up(0.0010235, 4) == "0.0011"
    assert fmt.up(4.2481e-08 * 1e8, 1) == "4.3"
    assert fmt.down(30.80668, 2) == "30.80"
    assert fmt.weaker(33.66986, 2) == "33.66"
    assert fmt.weaker(-88.2375, 2) == "−88.23"
    assert fmt.stronger(0.0932, 2) == "0.10"
    assert fmt.interval(-91.7612, -84.5964, 2) == "−91.77 to −84.59"


def test_binary_noise_does_not_move_an_exact_figure() -> None:
    assert fmt.up(0.0050000000000000044 * 100, 1) == "0.5"
    assert fmt.up(16.324999999998226, 0) == "17"
    assert fmt.down(0.014999999999999986 * 100, 1) == "1.5"
    assert fmt.weaker(2.0, 0) == "2" and fmt.up(2.0, 1) == "2.0"


def test_no_negative_zero() -> None:
    assert fmt.weaker(-0.004, 2) == "0.00"
    assert fmt.up(-0.0001, 2) == "0.00"
