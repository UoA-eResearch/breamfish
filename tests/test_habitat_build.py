"""The habitat build: on a made-up bay, and then the files that are committed.

The made-up bay is 30 cells square. Its west three columns are land, a reef sits in the
middle, the sea deepens eastwards, and a reserve covers the north-east corner. A tide
model has three points in it: one where the tide runs hard, one where it runs half as
hard as it must to count in full, and one where it hardly runs.
"""

import gzip
import json
from array import array
from pathlib import Path

import pytest

import build_habitat
from breamfish import config, grids, habitat, nztm

ROOT = Path(__file__).parent.parent
PUBLISHED = ROOT / "web" / "public" / "habitat"

N = 30
GRID = grids.Grid(west_e=1_724_100.0, north_n=6_039_600.0, cell_m=100.0, ncols=N, nrows=N)
REEF = (15, 15)
UNMAPPED = (20, 10)
# The tide model's points, as (row, col) of the cell each sits in the middle of, with
# the usual peak of the tide there in m/s.
TIDE = [((15, 6), 0.30), ((5, 20), 0.15), ((25, 25), 0.05)]


def at(row, col):
    return row * N + col


def record(row, col, month, source="tagging"):
    lon, lat = nztm.unproject(*GRID.centre(at(row, col)))
    return {"source": source, "lon": f"{lon:.6f}", "lat": f"{lat:.6f}", "month": month}


@pytest.fixture(scope="module")
def scene():
    cells = [divmod(i, N) for i in range(N * N)]
    sea = [col >= 3 for _, col in cells]
    bottom = ["sand" if s else None for s in sea]
    bottom[at(*REEF)] = "rock"
    bottom[at(*UNMAPPED)] = None
    inputs = build_habitat.Inputs(
        grid=GRID,
        sea=sea,
        depth=[(col - 3) * 4.0 if s else None for (_, col), s in zip(cells, sea, strict=True)],
        bottom=bottom,
        reef=[
            100.0 * ((row - REEF[0]) ** 2 + (col - REEF[1]) ** 2) ** 0.5 if s else None
            for (row, col), s in zip(cells, sea, strict=True)
        ],
        shore=[(col - 2) * 100.0 if s else None for (_, col), s in zip(cells, sea, strict=True)],
        reserve=[row < 3 and col >= 27 for row, col in cells],
        bottom_labels={
            "rock": "Reef or rock",
            "sand": "Sand",
            "mud": "Mud",
            "soft": "Soft",
            "shell": "Shell",
            "coarse": "Gravel",
        },
        seabed_built="2026-01-01",
        tide=build_habitat.TidePoints(
            version="feedf00d",
            east=[GRID.centre(at(*cell))[0] for cell, _ in TIDE],
            north=[GRID.centre(at(*cell))[1] for cell, _ in TIDE],
            usual_peak_m_s=[peak for _, peak in TIDE],
        ),
    )
    records = [
        record(15, 15, "11"),  # on the reef, in spring
        record(15, 6, "1"),  # in the shallows, in summer
        record(15, 29, "11", source="trawl"),  # far out and deep
        record(15, 15, ""),  # no month
        record(15, 1, "11"),  # on land, with water within a kilometre
    ]
    species = habitat.load_species("snapper")
    return species, inputs, build_habitat.build(species, inputs, records)


def values(built, name):
    return [build_habitat.unstored(code) for code in built.layers[name]]


def test_land_and_the_reserve_are_not_rated(scene):
    _, inputs, built = scene
    for name, codes in built.layers.items():
        if name == "reach.bin.gz" or "_tide_" in name:
            continue
        assert codes[at(10, 1)] == 0, name  # land
        assert codes[at(1, 28)] == 0, name  # reserve
    assert built.manifest["not_rated"]["reserve_cells"] == 9
    assert built.facts["rated_cells"] == sum(inputs.sea) - 9


def test_the_index_is_the_mean_of_exactly_the_factors_published_beside_it(scene):
    species, _, built = scene
    weights = {f.key: f.weight for f in species.factors}
    for season in species.seasons:
        index = values(built, f"snapper_index_{season}.bin.gz")
        parts = {
            "depth": values(built, f"snapper_depth_{season}.bin.gz"),
            "bottom": values(built, "snapper_bottom.bin.gz"),
            "reef": values(built, "snapper_reef.bin.gz"),
        }
        for cell in (at(*REEF), at(5, 8), at(25, 29), at(*UNMAPPED)):
            expected = habitat.combine({key: part[cell] for key, part in parts.items()}, weights)
            assert index[cell] == pytest.approx(expected, abs=1 / build_habitat.STEPS / 2 + 1e-9)


def test_the_reef_outranks_the_sand_beside_it_in_every_season(scene):
    species, _, built = scene
    for season in species.seasons:
        index = values(built, f"snapper_index_{season}.bin.gz")
        assert index[at(*REEF)] > index[at(REEF[0], REEF[1] + 3)] > 0
    assert values(built, "snapper_bottom.bin.gz")[at(*REEF)] == 1.0
    assert values(built, "snapper_reef.bin.gz")[at(*REEF)] == 1.0


def test_where_the_bottom_is_not_mapped_the_factor_is_left_out(scene):
    _, _, built = scene
    assert built.layers["snapper_bottom.bin.gz"][at(*UNMAPPED)] == 0
    assert built.layers["snapper_index_summer.bin.gz"][at(*UNMAPPED)] != 0
    assert built.facts["bottom_not_mapped"] == 1


def test_classes_are_cut_season_by_season_and_count_every_rated_cell(scene):
    species, _, built = scene
    classes = built.manifest["classes"]
    for season in species.seasons:
        stored = classes["breaks_stored"][season]
        assert stored == sorted(stored) and len(stored) == 4
        assert sum(classes["cells"][season]) == built.facts["rated_cells"]
        # A cell's class can be read from its stored index and the stored boundaries.
        codes = built.layers[f"snapper_index_{season}.bin.gz"]
        counted = [0] * 5
        for code in codes:
            if code:
                counted[sum(code >= b for b in stored)] += 1
        assert counted == classes["cells"][season]
    assert classes["labels"] == ["Lowest", "Low", "Middle", "High", "Highest"]


def test_reach_is_measured_from_the_mainland_shore(scene):
    _, _, built = scene
    reach = built.layers["reach.bin.gz"]
    bit = build_habitat.REACH_BIT
    assert reach[at(10, 1)] == 0  # land
    assert reach[at(10, 3)] == bit["boat"] | bit["kayak"] | bit["shore"]  # 100 m off
    assert reach[at(10, 5)] == bit["boat"] | bit["kayak"]  # 300 m: past a cast
    assert reach[at(10, 29)] == bit["boat"] | bit["kayak"]  # 2.7 km: within a paddle
    assert built.manifest["reach"]["within_m_of_mainland_shore"] == config.REACH_M
    assert built.manifest["reach"]["cells"]["shore"] == N  # one column of cells


def test_the_shore_is_a_line_of_points_each_with_a_class_for_every_season(scene):
    species, _, built = scene
    features = built.shore["features"]
    assert len(features) == N
    west = min(f["geometry"]["coordinates"][0] for f in features)
    east = max(f["geometry"]["coordinates"][0] for f in features)
    assert east - west < 0.001  # one column of cells, running north to south
    lon, lat = features[0]["geometry"]["coordinates"]
    assert nztm.project(lon, lat) == pytest.approx(GRID.centre(at(0, 3)), abs=1)
    for feature in features:
        assert set(feature["properties"]) == set(species.seasons)
        assert all(1 <= c <= 5 for c in feature["properties"].values())


def test_records_are_ranked_against_the_bay_in_their_own_season(scene):
    _, _, built = scene
    validation = built.manifest["validation"]
    assert validation["records"] == 5
    assert validation["unused"] == {"no_month": 1, "outside_or_no_water": 0}
    groups = {(g["source"], g["season"]): g for g in validation["groups"]}
    assert groups[("tagging", "spring")]["places"] == 2
    assert groups[("tagging", "summer")]["places"] == 1
    assert groups[("trawl", "spring")]["places"] == 1
    assert groups[("all", None)]["places"] == 4
    # The shallows outrank most of the bay in summer; the deep east in spring does not.
    assert groups[("tagging", "summer")]["auc"] > 0.6
    assert groups[("trawl", "spring")]["auc"] < 0.4
    assert "auc_low" not in groups[("all", None)]  # too few places for an interval


def test_the_tide_counts_where_the_models_nearest_point_runs_hard_enough(scene):
    species, _, built = scene
    point = built.layers["snapper_tide_point.bin.gz"]
    weight = built.layers["snapper_tide_weight.bin.gz"]
    within = species.factor("tide").spec["counts"]["within_m"]
    full, half = habitat.stored(1.0), habitat.stored(0.5)
    # In full beside the hard-running point, by half beside the middling one.
    assert weight[at(15, 6)] == full and weight[at(15, 7)] == full
    assert weight[at(5, 20)] == half and weight[at(6, 21)] == half
    # The two points that count are numbered in the order the model holds them.
    assert point[at(15, 6)] == 1 and point[at(5, 20)] == 2
    # Not at all where the tide hardly runs, nor further from a point than the limit.
    assert weight[at(25, 25)] == 0 and point[at(25, 25)] == 0
    assert within == 300
    assert weight[at(15, 9)] == full  # 300 m east of the point: just within
    assert weight[at(15, 10)] == 0 and weight[at(12, 9)] == 0  # 400 m, and 424 m
    assert weight[at(10, 1)] == 0 and weight[at(1, 28)] == 0  # land, and the reserve
    assert all((point[i] == 0) == (weight[i] == 0) for i in range(GRID.cells))
    cells = built.manifest["hourly"]["cells"]
    assert cells["tide_points"] == 2
    assert cells["tide"] == sum(1 for code in weight if code) > cells["tide_in_full"] > 0


def test_the_server_is_left_one_row_for_each_cell_an_hourly_factor_reaches(scene):
    species, inputs, built = scene
    hourly = built.hourly
    meta = hourly.meta
    assert meta["schema"] == 1 and meta["tide_version"] == "feedf00d"
    assert meta["version"] == built.manifest["hourly"]["version"]
    assert len(meta["version"]) == 8
    # The columns, read back the way the server reads them.
    from breamfish import habitat_hours

    read = habitat_hours.Inputs(species, meta, hourly.body).columns
    rows = list(read["cell"])
    assert rows == sorted(set(rows)) and len(rows) == hourly.facts["rows"]
    weight = built.layers["snapper_tide_weight.bin.gz"]
    assert {cell for cell in rows if weight[cell]} == {i for i in range(GRID.cells) if weight[i]}
    assert list(read["points"]) == [0, 1]  # the model's first two points; the third is left out
    for season in species.seasons:
        index = built.layers[f"snapper_index_{season}.bin.gz"]
        depth = built.layers[f"snapper_depth_{season}.bin.gz"]
        assert [index[cell] for cell in rows] == list(read[f"index_{season}"])
        assert [depth[cell] for cell in rows] == list(read[f"mixed_{season}"])
    # Each row's weight is that of the season's factors that had data there: all three,
    # or two where the bottom is not mapped.
    weights = [meta["season_weights"][n] for n in read["season_weight"]]
    assert set(weights) <= {2.0, 3.0}
    if at(*UNMAPPED) in rows:
        assert weights[rows.index(at(*UNMAPPED))] == 2.0
    # A row is there because the tide counts or because cold water can lower the cell:
    # in this bay that is the shallows, where the winter curve is under another season's.
    cold = hourly.facts["temperature"]
    assert cold["winter"] == 0 and cold["summer"] > 0 and cold["spring"] > 0
    assert at(15, 4) in rows  # 4 m deep, and no tide
    assert at(15, 28) not in rows  # 100 m deep, and no tide
    assert all(inputs.sea[cell] and not inputs.reserve[cell] for cell in rows)


def test_a_bay_with_no_tide_model_still_builds_and_the_tide_reaches_nothing(scene):
    species, inputs, _ = scene
    from dataclasses import replace

    built = build_habitat.build(species, replace(inputs, tide=None), [])
    assert not any(built.layers["snapper_tide_weight.bin.gz"])
    assert built.hourly.meta["tide_version"] is None
    assert built.hourly.facts["tide"] == 0 and built.hourly.facts["rows"] > 0


def test_written_files_are_the_ones_the_manifest_names(scene, tmp_path):
    species, _, built = scene
    out = tmp_path / "habitat"
    out.mkdir()
    (out / "left_over.bin.gz").write_bytes(b"")
    build_habitat.write(species, built, out, tmp_path / "report.md", tmp_path)
    manifest = json.loads((out / "manifest.json").read_text())
    named = dict.fromkeys(manifest["index"]["files"].values(), "uint8")
    named[manifest["reach"]["file"]] = "uint8"
    for factor in manifest["factors"]:
        files = factor["files"]
        named |= dict.fromkeys([files] if isinstance(files, str) else files.values(), "uint8")
    named |= {grid["file"]: grid["dtype"] for grid in manifest["hourly"]["grids"].values()}
    assert {p.name for p in out.glob("*.bin.gz")} == set(named)  # and the stale file is gone
    for name, dtype in named.items():
        assert len(grids.read_stored(out / name, dtype, GRID.cells)) == GRID.cells
    assert (out / manifest["reach"]["shore_points"]).exists()
    assert manifest["score"]["offset"] + manifest["score"]["scale"] * 201 == pytest.approx(1.0)
    every = manifest["factors"] + manifest["hourly"]["factors"]
    cited = {item["ref"] for factor in every for item in factor["evidence"]}
    assert cited == set(manifest["references"])
    hourly = {factor["key"]: factor for factor in manifest["hourly"]["factors"]}
    assert list(hourly) == ["tide", "wind_tide", "temperature"]
    # The methods page is given every number of the wind against the tide, each with
    # what is published about it and what was decided here.
    wind = hourly["wind_tide"]
    assert wind["counts_with"] == "tide" and 0 <= wind["lowest"] < 1
    for table in ("wind", "against", "running"):
        assert wind[table]["points"] and wind[table]["basis"] and wind[table]["judgement"]
    assert "3 December 2026" in wind["judgement"]
    assert any("three" in text.lower() for text in manifest["hourly"]["limits"])
    assert manifest["hourly"]["on_trial"] is True
    # Called what the owner asked for, and honest about what it rests on.
    assert manifest["hourly"]["label"] == "Catch forecast"
    summary = manifest["hourly"]["summary"]
    assert summary.startswith("On trial.") and "no record of catches has tested" in summary
    assert "does not give the chance of a catch as a figure" in summary
    report = (tmp_path / "report.md").read_text()
    assert "## Against the places snapper were recorded" in report
    assert "| Summer |" in report
    assert "## By the hour" in report
    assert "Wind against tide counts at the same cells" in report
    # What the server reads is written beside the species file, and reads back whole.
    assert json.loads((tmp_path / "snapper_hourly.json").read_text()) == built.hourly.meta
    assert gzip.decompress((tmp_path / "snapper_hourly.bin.gz").read_bytes()) == built.hourly.body


# --- The pieces -------------------------------------------------------------------------


def test_a_point_is_inside_a_polygon_but_not_in_its_hole():
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    hole = [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0)]
    assert build_habitat.inside([square, hole], 2, 2)
    assert not build_habitat.inside([square, hole], 5, 5)
    assert not build_habitat.inside([square, hole], 12, 5)


def test_a_reserve_given_in_degrees_marks_the_cells_whose_centres_it_holds():
    corners = [GRID.centre(at(r, c)) for r, c in ((5, 5), (5, 8), (8, 8), (8, 5))]
    ring = [list(nztm.unproject(e, n)) for e, n in corners]
    collection = {"features": [{"geometry": {"type": "Polygon", "coordinates": [ring + ring[:1]]}}]}
    marked = build_habitat.cells_inside(GRID, build_habitat.polygons_nztm(collection))
    # Centres on the outline may fall either side; the nine cells strictly inside do not.
    assert all(marked[at(r, c)] for r in (6, 7) for c in (6, 7))
    assert not marked[at(4, 6)] and not marked[at(6, 9)] and not marked[at(20, 20)]
    assert sum(marked) <= 16


def test_the_window_mean_skips_cells_that_are_not_rated():
    grid = grids.Grid(0.0, 0.0, 100.0, 4, 3)
    cells = [1.0, None, 3.0, None, None, None, None, None, 5.0, None, None, 7.0]
    out = build_habitat.window_mean(cells, grid, 1)
    assert out[0] == pytest.approx(1.0)  # itself only
    assert out[1] == pytest.approx(2.0)  # 1 and 3
    assert out[5] == pytest.approx(3.0)  # 1, 3 and 5
    assert out[7] == pytest.approx(5.0)  # 3 and 7
    assert build_habitat.window_mean([None] * 12, grid, 1) == [None] * 12


def test_stored_values_keep_two_hundred_steps_and_zero_for_nothing():
    assert build_habitat.stored is habitat.stored and build_habitat.STEPS == habitat.STEPS
    assert build_habitat.stored(None) == 0
    assert build_habitat.stored(0.0) == 1 and build_habitat.stored(1.0) == 201
    assert build_habitat.unstored(build_habitat.stored(0.615)) == pytest.approx(0.615)
    assert build_habitat.stored(1.7) == 201 and build_habitat.stored(-0.2) == 1
    assert build_habitat.stored_break(float("inf")) == build_habitat.NEVER > 201


# --- What is committed --------------------------------------------------------------------


def test_the_committed_habitat_files_are_what_the_code_builds_today():
    """Change a curve, the formula, the seabed grids, the records or the tide model's
    constants, and this fails until scripts/build_habitat.py has been run again and its
    output committed."""
    species = habitat.load_species("snapper")
    inputs = build_habitat.load_inputs(
        ROOT / "web" / "public" / "seabed", ROOT / "web" / "public" / "layers" / "reserves.geojson"
    )
    records = build_habitat.load_records(habitat.SPECIES_DIR / "snapper_records.csv")
    built = build_habitat.build(species, inputs, records)

    for name, codes in built.layers.items():
        dtype = {"B": "uint8", "H": "uint16"}[codes.typecode]
        committed = grids.read_stored(PUBLISHED / name, dtype, inputs.grid.cells)
        assert committed == array(codes.typecode, codes), f"{name} is out of date"
    assert {p.name for p in PUBLISHED.glob("*.bin.gz")} == set(built.layers)

    # What the server lays the hour over the season with, and the tide model it is tied to.
    package = habitat.SPECIES_DIR
    assert json.loads((package / "snapper_hourly.json").read_text()) == built.hourly.meta, (
        "snapper_hourly.json is out of date"
    )
    body = gzip.decompress((package / "snapper_hourly.bin.gz").read_bytes())
    assert body == built.hourly.body, "snapper_hourly.bin.gz is out of date"
    from breamfish import currents

    assert built.hourly.meta["tide_version"] == currents.Constants().meta["version"]

    committed = json.loads((PUBLISHED / "manifest.json").read_text())
    fresh = json.loads(json.dumps(built.manifest))
    committed.pop("built"), fresh.pop("built")
    assert committed == fresh, "manifest.json is out of date"
    assert json.loads((PUBLISHED / "shore.geojson").read_text()) == built.shore
