"""The figures the constants build adds: each point's usual peak, and the named places."""

import numpy as np
import pytest

import build_currents
from currents import analysis

# Two days of quarter hours is enough to try the arithmetic on.
HOURS = np.arange(0, 48, 0.25)


def test_turning_rebuilds_a_wave_from_its_constants():
    rows = analysis.turning(["M2"], corrected=False, hours=HOURS)
    assert rows.shape == (len(HOURS), 3)
    assert np.all(rows[:, 0] == 1)
    # With the nodal factor at 1 the cosine and the sine are of one angle.
    assert rows[:, 1] ** 2 + rows[:, 2] ** 2 == pytest.approx(1)
    # The angle goes round once in M2's period, 12.42 hours: 49.68 quarter hours.
    assert rows[0, 1] == pytest.approx(rows[149, 1], abs=0.02)


def test_usual_peak_is_the_middle_one_of_the_fastest_in_each_tide():
    # Four tides of 50 quarter hours whose fastest are 1, 2, 3 and 10.
    speed = np.zeros(200)
    speed[[10, 60, 110, 160]] = [1, 2, 3, 10]
    assert analysis.usual_peak(speed) == pytest.approx(2.5)
    # A second axis is places, and a part of a tide left over at the end is not counted.
    both = np.column_stack([speed, 2 * speed])
    both = np.vstack([both, np.full((20, 2), 99.0)])
    assert analysis.usual_peak(both) == pytest.approx([2.5, 5.0])


def test_usual_peaks_are_the_same_a_few_points_at_a_time():
    year = analysis.turning(["M2", "S2"], corrected=False, hours=HOURS)
    rng = np.random.default_rng(1)
    u, v = rng.normal(size=(7, 5)), rng.normal(size=(7, 5))
    whole = analysis.usual_peak(np.hypot(year @ u.T, year @ v.T))
    assert build_currents.usual_peaks(year, u, v, at_once=3) == pytest.approx(whole)
    # A wave of amplitude 1 on its own peaks at 1 in every tide.
    alone = build_currents.usual_peaks(year[:, :3], np.array([[0.0, 1.0, 0.0]]), np.zeros((1, 3)))
    assert alone == pytest.approx([1.0], abs=0.01)


@pytest.fixture
def one_place(monkeypatch):
    place = {"id": "here", "name": "Here", "nztm": (1_700_000, 6_000_000), "checked": False}
    monkeypatch.setattr(build_currents, "PLACES", [place])
    # The gauge is the model's only point; where it is does not matter.
    monkeypatch.setattr(analysis, "gauge_node", lambda constants, lonlat: 0)


def places_for(v_constants, where_e=1_700_050.0):
    """One wet point whose current runs north and south, and a gauge whose level is cos."""
    year = analysis.turning(["M2"], corrected=False)
    constants = {"e_fit": np.array([[0.0], [1.0], [0.0]])}
    u, v = np.zeros((1, 3)), np.array([v_constants])
    peak = build_currents.usual_peaks(year, u, v)
    where = (np.array([where_e]), np.array([6_000_000.0]), np.array([174.5]), np.array([-35.8]))
    return build_currents.named_places(constants, ["M2"], year, u, v, peak, where)


def test_the_flood_is_the_way_the_water_goes_on_a_rising_tide(one_place):
    # The level is cos, so it rises while sin is negative. A current of minus sin goes
    # north on the rising tide; one of plus sin goes south.
    (north,) = places_for([0.0, 0.0, -0.5])
    assert north["flood_deg"] == 0
    assert north["usual_peak_m_s"] == pytest.approx(0.5, abs=0.005)
    assert (north["id"], north["point"], north["lat"], north["lon"]) == ("here", 0, -35.8, 174.5)
    (south,) = places_for([0.0, 0.0, 0.5])
    assert south["flood_deg"] == 180


def test_a_place_far_from_water_stops_the_build(one_place):
    with pytest.raises(SystemExit, match="here is 1000 m from water"):
        places_for([0.0, 0.0, -0.5], where_e=1_701_000.0)
