"""The tide's constituents: speeds against the tables, and phases against known moments."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from breamfish import harmonic

# Degrees an hour, as tabulated (for example NOAA's list of harmonic constituents).
TABULATED = {
    "Q1": 13.3986609,
    "O1": 13.9430356,
    "P1": 14.9589314,
    "K1": 15.0410686,
    "2N2": 27.8953548,
    "N2": 28.4397295,
    "M2": 28.9841042,
    "S2": 30.0,
    "K2": 30.0821373,
    "MN4": 57.4238337,
    "M4": 57.9682084,
    "MS4": 58.9841042,
    "M6": 86.9523127,
    "M8": 115.9364166,
}


@pytest.mark.parametrize("name", TABULATED)
def test_speeds_are_the_tabulated_ones(name):
    assert harmonic.speed(name) == pytest.approx(TABULATED[name], abs=2e-5)


@pytest.mark.parametrize("name", harmonic.NAMES)
def test_an_angle_moves_at_its_own_speed_across_midnight(name):
    before = datetime(2026, 3, 1, 23, tzinfo=UTC)
    _, a = harmonic.argument(name, before, corrected=False)
    _, b = harmonic.argument(name, before + timedelta(hours=2), corrected=False)
    moved = (b - a - 2 * harmonic.speed(name) + 180) % 360 - 180
    assert abs(moved) < 0.01


def test_s2_is_highest_at_noon_and_midnight_greenwich():
    assert harmonic.argument("S2", datetime(2026, 7, 1, 12, tzinfo=UTC)) == (1.0, 0.0)


def test_m2_and_s2_come_together_at_new_moon():
    """The new moon of 18 January 2026 was at 19:52 UTC: spring tides, so M2 and S2 agree."""
    t = datetime(2026, 1, 18, 19, 52, tzinfo=UTC)
    _, m2 = harmonic.argument("M2", t, corrected=False)
    _, s2 = harmonic.argument("S2", t, corrected=False)
    # Mean longitudes, not the true moon's, so within about a day's drift (24 degrees).
    assert abs((m2 - s2 + 180) % 360 - 180) < 24


def test_nodal_factors_over_the_cycle():
    assert harmonic.nodal("M2", 0.0)[0] == pytest.approx(0.963)
    assert harmonic.nodal("M2", 180.0)[0] == pytest.approx(1.037)
    assert harmonic.nodal("O1", 0.0)[0] == pytest.approx(1.196)
    assert harmonic.nodal(None, 77.0) == (1.0, 0.0)


def test_a_compound_is_the_sum_of_its_parts():
    t = datetime(2026, 5, 4, 3, 2, 1, tzinfo=UTC)
    fm, m2 = harmonic.argument("M2", t)
    f4, m4 = harmonic.argument("M4", t)
    assert f4 == pytest.approx(fm**2)
    assert math.isclose((2 * m2 - m4 + 180) % 360 - 180, 0.0, abs_tol=1e-9)
