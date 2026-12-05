"""The habitat index: curves, the mean, the classes, and the species file itself."""

from math import inf

import pytest

from breamfish import habitat


def test_a_curve_runs_straight_between_its_points_and_holds_beyond_them():
    points = [[0, 0.2], [10, 1.0], [30, 0.5]]
    assert habitat.interpolate(points, -3) == 0.2
    assert habitat.interpolate(points, 0) == 0.2
    assert habitat.interpolate(points, 5) == pytest.approx(0.6)
    assert habitat.interpolate(points, 10) == 1.0
    assert habitat.interpolate(points, 20) == pytest.approx(0.75)
    assert habitat.interpolate(points, 500) == 0.5


def test_the_index_is_a_weighted_geometric_mean():
    weights = {"a": 1.0, "b": 1.0, "c": 2.0}
    assert habitat.combine({"a": 0.5, "b": 0.5, "c": 0.5}, weights) == pytest.approx(0.5)
    # 0.25 and 1.0 average to 0.5 geometrically, not 0.625.
    assert habitat.combine({"a": 0.25, "b": 1.0, "c": None}, weights) == pytest.approx(0.5)
    # The heavier factor pulls harder.
    assert habitat.combine({"a": 1.0, "b": 1.0, "c": 0.25}, weights) == pytest.approx(0.5)


def test_one_hopeless_factor_cannot_be_averaged_away():
    weights = {"depth": 1.0, "bottom": 1.0, "reef": 1.0}
    assert habitat.combine({"depth": 0.0, "bottom": 1.0, "reef": 1.0}, weights) < 0.02


def test_a_factor_with_no_data_is_left_out_not_counted_as_zero():
    weights = {"depth": 1.0, "bottom": 1.0}
    assert habitat.combine({"depth": 0.8, "bottom": None}, weights) == pytest.approx(0.8)
    assert habitat.combine({"depth": None, "bottom": None}, weights) is None


def test_fifths_split_distinct_values_evenly():
    values = [i / 100 for i in range(100)]
    breaks = habitat.fifths(values)
    assert breaks == [0.2, 0.4, 0.6, 0.8]
    classes = [habitat.class_of(v, breaks) for v in values]
    assert [classes.count(c) for c in range(1, 6)] == [20] * 5


def test_water_with_the_same_index_shares_the_class_its_middle_falls_in():
    # A tenth low, a tenth high, and four fifths of the bay all the same.
    values = [0.1] * 10 + [0.5] * 80 + [0.9] * 10
    breaks = habitat.fifths(values)
    assert habitat.class_of(0.5, breaks) == 3  # the middle, not pushed up to the top
    assert habitat.class_of(0.1, breaks) == 1 and habitat.class_of(0.9, breaks) == 5
    # Nothing is in the second or fourth class, and no value falls between boundaries.
    assert breaks == [0.5, 0.5, 0.9, 0.9]


def test_a_class_nothing_reaches_has_a_boundary_at_infinity():
    breaks = habitat.fifths([0.3] * 10)
    assert habitat.class_of(0.3, breaks) == 3
    assert breaks == [0.3, 0.3, inf, inf]


def test_an_hourly_factor_at_one_leaves_the_seasons_index_as_it_was():
    assert habitat.hourly_index(0.6, 3.0, []) == pytest.approx(0.6)
    assert habitat.hourly_index(0.6, 3.0, [(1.0, 1.0), (1.0, 1.0)]) == pytest.approx(0.6)
    # And one with no weight at a cell, as the tide has in the open bay, changes nothing.
    assert habitat.hourly_index(0.6, 3.0, [(0.3, 0.0)]) == pytest.approx(0.6)


def test_an_hourly_factor_counts_as_much_as_a_seasons_factor_of_its_weight():
    weights = {"depth": 1.0, "bottom": 1.0, "reef": 1.0}
    season = habitat.combine({"depth": 0.8, "bottom": 0.5, "reef": 0.9}, weights)
    # Slack water at 0.3 lowers the index exactly as a depth score cut to 0.3 of itself.
    cut = habitat.combine({"depth": 0.8 * 0.3, "bottom": 0.5, "reef": 0.9}, weights)
    assert habitat.hourly_index(season, 3.0, [(0.3, 1.0)]) == pytest.approx(cut)
    # It can only lower, and lowers more where fewer of the season's factors had data.
    assert habitat.hourly_index(season, 3.0, [(0.3, 1.0)]) < season
    assert habitat.hourly_index(0.6, 2.0, [(0.3, 1.0)]) < habitat.hourly_index(
        0.6, 3.0, [(0.3, 1.0)]
    )
    # Half the weight, as where the tide is weak, is half the effect on the logarithm.
    half = habitat.hourly_index(0.6, 3.0, [(0.3, 0.5)])
    assert half == pytest.approx(0.6 * 0.3 ** (0.5 / 3.0))


def test_cold_water_takes_a_score_towards_the_other_curve_and_never_past_it():
    # Not cold: the cell's own score. Fully cold: the other curve's, if that is lower.
    assert habitat.held_back(1.0, 0.4, 0.0) == 1.0
    assert habitat.held_back(1.0, 0.4, 1.0) == pytest.approx(0.4)
    assert habitat.held_back(1.0, 0.4, 0.5) == pytest.approx(0.7)
    # Where the other curve is the higher one (deep water in winter) nothing is raised.
    assert habitat.held_back(0.5, 1.0, 1.0) == 1.0
    assert habitat.held_back(0.5, 0.5, 1.0) == 1.0
    # A score of nothing cannot be lowered further.
    assert habitat.held_back(0.0, 0.0, 1.0) == 1.0


def test_a_wind_is_dead_against_a_current_when_it_blows_from_where_the_water_is_going():
    # Water going north-east (45) meets a north-easterly (a wind from 45) head on.
    assert habitat.off_against(45, 45) == 0
    assert habitat.off_against(225, 45) == 180  # a south-westerly blows with it
    assert habitat.off_against(135, 45) == habitat.off_against(315, 45) == 90  # across
    # Either side counts the same, and north is no edge.
    assert habitat.off_against(350, 20) == habitat.off_against(20, 350) == 30
    assert habitat.off_against(360, 0) == 0 and habitat.off_against(0, 359) == 1
    assert all(0 <= habitat.off_against(a, b) <= 180 for a in range(0, 361, 7) for b in (0, 200))


def test_stored_values_keep_two_hundred_steps_and_zero_for_nothing():
    assert habitat.stored(None) == 0 and habitat.unstored(0) is None
    assert habitat.stored(0.0) == 1 and habitat.stored(1.0) == 201
    assert habitat.unstored(habitat.stored(0.615)) == pytest.approx(0.615)


def test_auc_is_the_chance_a_record_outranks_the_background():
    background = [0.1, 0.2, 0.3, 0.4]
    assert habitat.auc([0.5], background) == 1.0
    assert habitat.auc([0.0], background) == 0.0
    assert habitat.auc([0.25], background) == 0.5
    assert habitat.auc([0.2], background) == pytest.approx(0.375)  # one below, one tie
    assert habitat.auc([0.5, 0.0], background) == 0.5


# --- The snapper file ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def snapper():
    return habitat.load_species("snapper")


def test_the_snapper_file_loads_and_every_month_has_a_season(snapper):
    assert snapper.scientific_name == "Chrysophrys auratus"
    assert [f.key for f in snapper.factors] == ["depth", "bottom", "reef"]
    # The season's index is made of those three; these are laid over it hour by hour.
    assert [f.key for f in snapper.hourly] == ["tide", "wind_tide", "temperature"]
    assert all(f.hourly for f in snapper.hourly) and not any(f.hourly for f in snapper.factors)
    assert snapper.season_of(11) == "spring" and snapper.season_of(12) == "summer"
    assert {snapper.season_of(m) for m in range(1, 13)} == set(snapper.seasons)


def test_every_number_in_the_snapper_file_has_a_source_or_owns_up(snapper):
    """A curve says what is published and what was decided here; evidence cites a
    reference that exists, with a place to read it."""
    references = snapper.spec["reference"]
    cited = set()
    for factor in snapper.factors + snapper.hourly:
        spec = factor.spec
        assert spec["evidence"], factor.key
        cited |= {item["ref"] for item in spec["evidence"]}
        assert spec["confidence"] and spec["limits"], factor.key
        curves = list(spec["curve"].values()) if "curve" in spec else []
        curves += [spec] if "points" in spec else []
        tables = ("counts", "cold", "wind", "against", "running")
        curves += [spec[table] for table in tables if table in spec]
        assert curves or "scores" in spec, factor.key
        for curve in curves:
            assert curve["basis"].strip() and curve["judgement"].strip(), factor.key
        if "scores" in spec:
            assert set(spec["judgements"]) == set(spec["scores"]), factor.key
    assert cited == set(references), "a reference nobody cites, or a citation with no reference"
    for key, reference in references.items():
        assert reference["url"].startswith("https://"), key
        assert reference["citation"] and reference["read"], key


def test_depth_suits_the_shallows_in_summer_and_deeper_water_in_winter(snapper):
    depth = snapper.factors[0]
    assert depth.seasonal
    assert depth.suitability(15, "summer") == 1.0
    assert depth.suitability(60, "summer") < 0.4
    assert depth.suitability(60, "winter") == 1.0
    assert depth.suitability(5, "winter") < depth.suitability(5, "summer")
    for season in snapper.seasons:  # nobody catches snapper at 200 m, or on dry sand
        assert depth.suitability(200, season) <= 0.05
        assert depth.suitability(-2, season) <= 0.4
    assert depth.suitability(None, "summer") is None


def test_bottom_scores_are_close_together_with_reef_on_top(snapper):
    bottom = snapper.factors[1]
    scores = bottom.spec["scores"]
    assert max(scores, key=scores.get) == "rock"
    assert min(scores.values()) >= 0.4  # adults are found over every bottom
    assert bottom.suitability("soft", "") == pytest.approx((scores["sand"] + scores["mud"]) / 2)
    assert bottom.suitability(None, "") is None  # not mapped: left out, never zero


def test_distance_from_reef_falls_away_but_never_to_nothing(snapper):
    reef = snapper.factors[2]
    assert not reef.seasonal
    values = [reef.suitability(d, "") for d in (0, 100, 300, 700, 5000)]
    assert values == sorted(values, reverse=True)
    assert values[0] == 1.0 and values[-1] == 0.4


def test_the_tide_suits_from_half_its_usual_peak_and_least_at_dead_slack(snapper):
    tide = snapper.factor("tide")
    values = [tide.suitability(share, "") for share in (0, 0.1, 0.25, 0.4, 0.5, 0.9, 1.6)]
    assert values == sorted(values)
    assert values[0] == 0.3 and values[2] == 0.5 and values[4:] == [1.0, 1.0, 1.0]
    # The knee is the site owner's quarter, and "full" is what the forecast calls running.
    from breamfish import config

    assert tide.spec["points"][1][0] == config.TIDE_RUN["slack_share"]
    assert tide.spec["points"][2][0] == config.TIDE_RUN["running_share"]
    # It counts by the usual peak of the tide: not at all in the open bay.
    counts = tide.spec["counts"]["points"]
    assert habitat.interpolate(counts, 0.05) == 0.0
    assert habitat.interpolate(counts, 0.15) == pytest.approx(0.5)
    assert habitat.interpolate(counts, 0.6) == 1.0


def test_wind_against_tide_needs_wind_and_a_running_tide_and_the_two_opposed(snapper):
    wind = snapper.factor("wind_tide")
    lowest = wind.spec["lowest"]
    assert lowest == 0.5 and wind.spec["counts_with"] == "tide"
    # Enough wind, dead against a tide at its usual peak: the lowest value, and no lower
    # for a gale.
    assert habitat.wind_against(wind, 15, 0, 1.0) == lowest
    assert habitat.wind_against(wind, 40, 0, 1.6) == lowest
    # Any one of the three missing and it is 1: a light wind, slack water, a wind with
    # the tide or square across it.
    assert habitat.wind_against(wind, 9, 0, 1.0) == 1.0
    assert habitat.wind_against(wind, 15, 0, 0.2) == 1.0
    assert habitat.wind_against(wind, 15, 180, 1.0) == 1.0
    assert habitat.wind_against(wind, 15, 90, 1.0) == 1.0
    # Between, each counts in part, and the parts are multiplied.
    assert habitat.wind_against(wind, 11, 0, 1.0) == pytest.approx(0.75)
    assert habitat.wind_against(wind, 15, 75, 1.0) == pytest.approx(0.75)
    assert habitat.wind_against(wind, 15, 0, 0.375) == pytest.approx(0.75)
    assert habitat.wind_against(wind, 11, 75, 0.375) == pytest.approx(1 - 0.5**4)
    # Generous about the angle: in full out to 60 degrees either side of dead against.
    assert habitat.wind_against(wind, 15, 60, 1.0) == lowest
    values = [habitat.wind_against(wind, 15, off, 1.0) for off in range(0, 181, 15)]
    assert values == sorted(values) and all(lowest <= value <= 1 for value in values)


def test_the_wind_factors_starting_figures_are_the_ones_the_site_already_uses(snapper):
    from breamfish import config

    wind = snapper.factor("wind_tide")
    # In full from the comfort rating's wind against an ebb, as the approved plan says.
    assert wind.spec["wind"]["points"][-1] == [config.MODIFIERS["ebb_wind_kn"], 1.0]
    assert wind.spec["wind"]["points"][0][1] == 0.0
    # No wind is against slack water; in full against what the forecast calls running.
    assert wind.spec["running"]["points"] == [
        [config.TIDE_RUN["slack_share"], 0.0],
        [config.TIDE_RUN["running_share"], 1.0],
    ]
    # What it costs at most is what nearly slack water costs on the tide factor.
    tide = snapper.factor("tide")
    assert wind.spec["lowest"] == tide.suitability(config.TIDE_RUN["slack_share"], "")
    assert wind.weight == tide.weight


def test_cold_water_holds_the_shallows_back_and_does_nothing_in_winter(snapper):
    cold = snapper.factor("temperature")
    depth = snapper.factor(cold.spec["of"])
    assert cold.spec["towards"] == "winter" and cold.weight == depth.weight
    assert habitat.how_cold(cold, 14.0) == 1.0 and habitat.how_cold(cold, 19.0) == 0.0
    assert 0 < habitat.how_cold(cold, 16.4) < 1

    def left(metres, season, temperature):
        return habitat.held_back(
            depth.suitability(metres, season),
            depth.suitability(metres, "winter"),
            habitat.how_cold(cold, temperature),
        )

    # A cold spring day: 12 m scores what the winter curve gives it, and 5 m is held back.
    assert left(12, "spring", 15.0) * depth.suitability(12, "spring") == pytest.approx(
        depth.suitability(12, "winter")
    )
    assert left(5, "spring", 15.0) < 1 and left(5, "summer", 15.0) < left(5, "spring", 15.0)
    # Deep water is never lowered, warm water lowers nothing, and winter is winter already.
    for season in snapper.seasons:
        assert left(45, season, 15.0) == 1.0
        assert left(8, season, 19.0) == 1.0
    assert all(left(metres, "winter", 12.0) == 1.0 for metres in (0, 3, 8, 15, 25, 60))


def test_a_broken_species_file_is_refused(tmp_path, snapper):
    text = (habitat.SPECIES_DIR / "snapper.toml").read_text()
    cases = {
        "summer = [12, 1, 2]": "summer = [12, 1]",  # February has no season
        "weight = 1.0": "weight = 0",
        # The mix of depth curves is only the season's index again if it weighs the same.
        'weight = 1.0\nof = "depth"': 'weight = 0.5\nof = "depth"',
        'towards = "winter"': 'towards = "midwinter"',
        "points = [[0.1, 0.0], [0.2, 1.0]]": "points = [[0.2, 0.0], [0.1, 1.0]]",
        "within_m = 300": "within_m = 0",
        "lowest = 0.5": "lowest = 1.0",  # a wind against the tide that lowers nothing
        'counts_with = "tide"': 'counts_with = "depth"',  # depth does not say where
        "points = [[60, 1.0], [90, 0.0]]": "points = [[90, 1.0], [60, 0.0]]",
        "[factor.running]": "[factor.runs]",
        "points = [[0, 1.0], [100, 0.9], [300, 0.6], [700, 0.4]]": "points = [[0, 1.0], "
        "[300, 0.9], [100, 0.6]]",  # values out of order
        'ref = "egli2004"': 'ref = "nobody2099"',
    }
    for old, new in cases.items():
        assert old in text, old
        (tmp_path / "snapper.toml").write_text(text.replace(old, new, 1))
        with pytest.raises(ValueError):
            habitat.load_species("snapper", tmp_path)
