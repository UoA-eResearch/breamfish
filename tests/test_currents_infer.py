"""Small waves at the tide model's boundary, made from the atlas's large ones."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from breamfish import harmonic
from currents import analysis, infer

START = datetime(2026, 1, 1, tzinfo=UTC)


def constants(response: dict[str, complex]) -> dict[str, np.ndarray]:
    """A constant for each pivot at two points: the potential times the answer given."""
    return {
        name: infer.POTENTIAL[name] * np.array([answer, 2 * answer])
        for name, answer in response.items()
    }


def test_an_ocean_that_answers_every_speed_alike_gives_the_potential_back():
    known = constants(dict.fromkeys(infer.PIVOTS, 1.3 * np.exp(0.4j)))
    for name in ("MU2", "NU2", "L2", "T2", "K2"):
        made = infer.infer(known, name)
        assert made == pytest.approx(infer.POTENTIAL[name] * np.array([1.3, 2.6]) * np.exp(0.4j))


def test_a_pivot_comes_back_as_itself():
    known = constants({"2N2": 1.4 + 0.2j, "N2": 1.2 - 0.5j, "M2": 0.9 - 0.9j, "S2": 0.1 - 0.4j})
    for name in infer.PIVOTS:
        assert infer.infer(known, name) == pytest.approx(known[name])


def test_a_wave_between_two_pivots_is_on_the_line_between_them():
    """MU2 is 13% of the way from 2N2 to N2 by speed; NU2 the same from N2 to M2."""
    known = constants({"2N2": 2.0, "N2": 1.0, "M2": 3.0j, "S2": -7.0})
    assert infer.infer(known, "MU2")[0] / infer.POTENTIAL["MU2"] == pytest.approx(
        2.0 - 0.1338, abs=1e-3
    )
    assert infer.infer(known, "NU2")[0] / infer.POTENTIAL["NU2"] == pytest.approx(
        1.0 + 0.1338 * (3.0j - 1.0), abs=1e-3
    )
    # L2 is a little past half way from M2 to S2.
    share = (harmonic.speed("L2") - harmonic.speed("M2")) / (30.0 - harmonic.speed("M2"))
    assert share == pytest.approx(0.536, abs=1e-3)
    assert infer.infer(known, "L2")[0] / infer.POTENTIAL["L2"] == pytest.approx(
        3.0j + share * (-7.0 - 3.0j)
    )


def test_a_wave_beyond_the_last_pivot_is_on_the_line_carried_on():
    known = constants({"2N2": 2.0, "N2": 1.0, "M2": 3.0, "S2": 1.0})
    beyond = (harmonic.speed("K2") - 30.0) / (30.0 - harmonic.speed("M2"))
    assert infer.infer(known, "K2")[0] / infer.POTENTIAL["K2"] == pytest.approx(1.0 - 2.0 * beyond)


def test_the_check_leaves_each_wave_out_of_its_own_making():
    known = constants({"2N2": 2.0, "N2": 1.0, "M2": 3.0, "S2": 1.0})
    known |= constants({"T2": 5.0, "K2": 5.0})
    for name, pivots in infer.LEFT_OUT.items():
        assert name not in pivots
    atlas, made = infer.check_against_atlas(known)["T2"]
    assert atlas == pytest.approx(infer.POTENTIAL["T2"] * 7.5)
    assert abs(made) < abs(atlas) / 2


@pytest.mark.parametrize("name", ["M2", "K1", "L2", "M4"])
def test_the_fit_takes_the_nodal_correction_of_each_day(name):
    """A wave's column is its factor times the cosine and sine of its angle, with the
    factor and the correction of the day the hour falls in."""
    hours = np.array([0.0, 30.0, 24 * 200 + 7.0, 24 * 364 + 23.0])
    rows = analysis.turning((name,), True, START, hours)
    for row, hour in zip(rows, hours, strict=True):
        f, angle = harmonic.argument(name, START + timedelta(hours=float(hour)), True)
        assert row[1] == pytest.approx(f * np.cos(np.radians(angle)), abs=2e-3)
        assert row[2] == pytest.approx(f * np.sin(np.radians(angle)), abs=2e-3)


def test_a_fit_without_the_correction_is_the_same_all_year():
    hours = np.arange(0.0, 24 * 300, 24 * 50)
    rows = analysis.turning(("L2",), False, START, hours)
    assert np.hypot(rows[:, 1], rows[:, 2]) == pytest.approx(1.0)
