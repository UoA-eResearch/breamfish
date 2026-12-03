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
# A compound's speed is the sum of its parts', from the table above. 2MS2 and 2MN2 come
# out at the speeds tabulated for mu2 and L2, and MO3 at 2MK3's.
SUMMED = {
    "MSf": 30.0 - 28.9841042,
    "2MS2": 2 * 28.9841042 - 30.0,
    "2MN2": 2 * 28.9841042 - 28.4397295,
    "MO3": 28.9841042 + 13.9430356,
    "MK3": 28.9841042 + 15.0410686,
    "S4": 60.0,
    "2MN6": 2 * 28.9841042 + 28.4397295,
    "2MS6": 2 * 28.9841042 + 30.0,
}


@pytest.mark.parametrize("name", TABULATED)
def test_speeds_are_the_tabulated_ones(name):
    assert harmonic.speed(name) == pytest.approx(TABULATED[name], abs=2e-5)


@pytest.mark.parametrize("name", SUMMED)
def test_a_compound_has_the_speed_of_its_parts(name):
    assert harmonic.speed(name) == pytest.approx(SUMMED[name], abs=2e-5)


def test_every_wave_has_a_speed_checked_here():
    assert set(harmonic.NAMES) == set(TABULATED) | set(SUMMED)


def test_no_two_waves_have_the_same_speed():
    """Two columns at one speed could not be told apart by any length of record."""
    speeds = sorted(harmonic.speed(name) for name in harmonic.NAMES)
    assert min(b - a for a, b in zip(speeds, speeds[1:], strict=False)) > 0.05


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


def test_a_wave_taken_away_keeps_its_share_of_the_nodal_factor():
    """2MN2 is twice M2 less N2. Its size follows M2's cubed, not M2's alone, and its angle
    is the two M2s' less N2's."""
    t = datetime(2026, 5, 4, 3, 2, 1, tzinfo=UTC)
    fm, m2 = harmonic.argument("M2", t)
    fn, n2 = harmonic.argument("N2", t)
    f, angle = harmonic.argument("2MN2", t)
    assert fm != pytest.approx(1.0, abs=0.01)
    assert f == pytest.approx(fm**2 * fn)
    assert math.isclose((2 * m2 - n2 - angle + 180) % 360 - 180, 0.0, abs_tol=1e-9)


def test_the_fortnightly_wave_is_s2_less_m2():
    t = datetime(2026, 5, 4, 3, 2, 1, tzinfo=UTC)
    fm, m2 = harmonic.argument("M2", t)
    _, s2 = harmonic.argument("S2", t)
    f, angle = harmonic.argument("MSf", t)
    assert f == pytest.approx(fm)
    assert math.isclose((s2 - m2 - angle + 180) % 360 - 180, 0.0, abs_tol=1e-9)
    # Springs to springs: 14.77 days.
    assert 360 / harmonic.speed("MSf") / 24 == pytest.approx(14.765, abs=0.001)
