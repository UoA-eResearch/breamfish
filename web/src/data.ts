// Shapes of the two files the pipeline publishes under /data/, and of the seabed
// manifest. The Python side (src/breamfish/publish.py, scripts/build_seabed.py) is
// the source of truth.

export type Style = "boat" | "kayak" | "shore";
export type Series = (number | null)[];

export interface TideEvent {
  t: string;
  type: "high" | "low";
  h: number;
}

export interface SunDay {
  date: string;
  dawn: string;
  sunrise: string;
  sunset: string;
  dusk: string;
}

export interface Zone {
  id: string;
  name: string;
  lat: number;
  lon: number;
  wind_kn: Series;
  gust_kn: Series;
  wind_dir: Series;
  rain_mm: Series;
  cloud_pct: Series;
  air_c: Series;
  wave_m: Series;
  wave_dir: Series;
  wave_period_s: Series;
  swell_m: Series;
  swell_period_s: Series;
  sst_c: Series;
  comfort: Record<Style, number[]>;
  limit: Record<Style, string[]>;
  /** The id of the tide place that stands for this zone. */
  tide_place?: string;
  /** The best daylight hours still to come, one entry per local day. Mirrors publish.best_window. */
  window?: Record<Style, BestWindow[]>;
}

/**
 * The best run of daylight hours of one day, chosen by the pipeline (conditions.best_window).
 * from and to are there for "good" and "fair" only.
 */
export interface BestWindow {
  date: string;
  kind: "good" | "fair" | "poor" | "daylight_over" | "no_forecast";
  from?: string;
  to?: string;
  /** True: hours with the tide running. False: the tide is slack through every such hour. Null: the tide is not rated here. */
  tide?: boolean | null;
}

/**
 * The run of the tide at one named place, hour by hour. Mirrors tiderun.build. It is the
 * tide's share of the current alone, from our own model, and on trial.
 */
export interface TidePlace {
  id: string;
  name: string;
  lat: number;
  lon: number;
  /** The ordinary fastest current of a tide here, in knots. */
  usual_peak_kn: number;
  /** The bearing the flood runs to. */
  flood_deg: number;
  /** False where the tide is too weak to rate: share and state are then null and run is 0. */
  rated: boolean;
  /** The average speed over the hour. */
  speed_kn: Series;
  towards_deg: Series;
  /** Where the water went on the whole, along the flood's bearing: the ebb is negative. */
  along_kn: Series;
  /** speed_kn over usual_peak_kn. */
  share: Series;
  state: ("flood" | "ebb" | "slack" | null)[];
  /** 1 slack, 2 moving, 3 running; 0 where the place is not rated. */
  run: number[];
}

/** How the run of the tide is classed. Mirrors config.TIDE_RUN. */
export interface TideRunRule {
  slack_share: number;
  running_share: number;
  min_peak_kn: number;
}

export interface Limits {
  wind_kn: number;
  gust_kn: number;
  wave_m: number;
}

export interface Thresholds {
  styles?: Record<Style, { good: Limits; fair: Limits }>;
  tide_run?: TideRunRule;
  tide_range?: { springs_m: number; neaps_m: number };
  [key: string]: unknown;
}

export interface Conditions {
  schema: number;
  generated_at: string;
  timezone: string;
  hours: string[];
  tide: {
    port: string;
    datum: string;
    events: TideEvent[];
    height: Series;
    rate: Series;
    /** From high to low of the tide each hour is part of, and what that is called. */
    range_m?: Series;
    range_label?: ("springs" | "neaps" | "between" | null)[];
    places?: TidePlace[];
  };
  sun: SunDay[];
  zones: Zone[];
  thresholds: Thresholds;
}

/**
 * wind.json: a field of arrows over the map for each hour. Mirrors publish.build_wind.
 * u and v are the east and north parts of where the air is going. A row of the grid
 * has its own longitudes, because the weather model's cells do not line up from one
 * row to the next.
 */
export interface VectorField {
  schema: number;
  generated_at: string;
  fetched_at: string;
  /** The same hours as conditions.json. */
  hours: string[];
  unit: string;
  /** cell_km is how far apart the grid's points are. A field from our own model also says how fine the model is, and which run it came from. */
  source: { id: string; name: string; cell_km: [number, number]; model_km?: number; model?: string; cycle?: string; run_at?: string };
  grid: { nrows: number; ncols: number; lats: number[]; lons: number[][] };
  /** One list per hour, a value per grid point row by row from the north-west; null for an hour with none. */
  u: (Series | null)[];
  v: (Series | null)[];
}

export interface SourceStatus {
  id: string;
  name: string;
  ok: boolean;
  stale: boolean;
  fetched_at: string | null;
  message: string;
  /** Set on a source the site is whole without. Its trouble is listed but is not the site's. */
  optional?: boolean;
}

export interface Status {
  generated_at: string;
  ok: boolean;
  sources: SourceStatus[];
}

// --- Seabed grids ---------------------------------------------------------------
// /seabed/manifest.json, written by scripts/build_seabed.py. The grids it describes
// are read in seabed.ts.

export interface SeabedClass {
  code: number;
  key: string;
  label: string;
  /** Index into the manifest's quality list (depth sources only). */
  quality?: number;
  cells?: number;
  name?: string;
  url?: string;
  licence?: string;
}

/** value = offset + scale * stored; stored 0 means nothing here. */
export interface ScaledLayer {
  file: string;
  dtype: "uint8" | "uint16";
  scale: number;
  offset: number;
  unit: string;
  label: string;
  note?: string;
}

export interface ClassLayer {
  file: string;
  dtype: "uint8";
  label: string;
  classes: SeabedClass[];
}

export interface SeabedManifest {
  schema: number;
  built: string;
  grid: { crs: string; cell_m: number; west_e: number; north_n: number; ncols: number; nrows: number };
  /** West, south, east, north in degrees: the box the grid fits in. */
  bounds: [number, number, number, number];
  /** [longitude, latitude, easting, northing] worked out by PROJ. */
  projection_check: [number, number, number, number][];
  datum: { name: string; note: string };
  layers: {
    depth: ScaledLayer;
    depth_source: ClassLayer;
    slope: ScaledLayer;
    roughness: ScaledLayer;
    bottom: ClassLayer;
    bottom_source: ClassLayer;
    /** Written by scripts/build_relief.py; absent until that has been run. */
    fine_roughness?: ScaledLayer & { bands_m: number[]; reading: string };
  };
  quality: { code: number; key: string; label: string; detail?: string; cells: number }[];
  /** The same depth merge on a finer grid, for drawing only. */
  drawing: {
    cell_m: number;
    ncols: number;
    nrows: number;
    note: string;
    /** Stored as differences from a prediction; see loadPredicted in seabed.ts. */
    depth: Omit<ScaledLayer, "label"> & { predictor: "plane" };
    /** A depth_source code, plus past_shore on the fringe carried onto the land. */
    source: { file: string; dtype: "uint8"; past_shore: number };
    /** Codes as in layers.bottom and layers.bottom_source. */
    bottom: { file: string; dtype: "uint8" };
    bottom_source: { file: string; dtype: "uint8" };
  };
  contours: { file: string; levels_m: number[]; note: string };
  /** Shaded relief, as raster tile archives. Written by scripts/build_relief.py. */
  relief?: {
    built: string;
    note: string;
    tile_px: number;
    exaggeration: number;
    lights: { azimuth_deg: number; altitude_deg: number; weight: number }[];
    /** In the order they are drawn. */
    archives: ReliefArchive[];
  };
}

export interface ReliefArchive {
  key: string;
  /** A PMTiles archive on this site. */
  url: string;
  /** Changes when the archive does; sent with the address so no stale piece is read. */
  version: string;
  tiles: number;
  bytes: number;
  min_zoom: number;
  max_zoom: number;
  cell_m: number;
  smooth_m: number;
  name: string;
  url_source: string;
  licence: string;
}

// --- Habitat index ----------------------------------------------------------------
// /habitat/manifest.json, written by scripts/build_habitat.py from the species file
// (src/breamfish/species/snapper.toml). The grids it describes are read in habitat.ts.

export type Season = "summer" | "autumn" | "winter" | "spring";

/** [value, suitability] pairs, with straight lines between them. */
export type Curve = [number, number][];

export interface HabitatFactor {
  key: string;
  label: string;
  weight: number;
  unit?: string;
  confidence?: string;
  note?: string;
  limits?: string;
  /** A factor that changes with the season has one curve for each. */
  curve?: Record<Season, { points: Curve; basis: string; judgement: string }>;
  points?: Curve;
  basis?: string;
  judgement?: string;
  /** A factor scored by class (bottom type): suitability for each class key. */
  scores?: Record<string, number>;
  judgements?: Record<string, string>;
  class_labels?: Record<string, string>;
  evidence: { ref: string; says: string }[];
  /** The factor's suitability grid, or one for each season. */
  files: string | Record<Season, string>;
}

/**
 * A factor worked out for each hour of the forecast and laid over the season's index
 * (src/breamfish/habitat_hours.py). There are three kinds: one with a curve of its own that
 * counts where `counts` says (the tide); one that mixes two seasons' curves of a season's
 * factor by how cold the water is (`cold`); and one made of three curves multiplied
 * together, which counts wherever the factor `counts_with` names does (the wind against
 * the tide).
 */
export interface HourlyFactor {
  key: string;
  label: string;
  weight: number;
  unit?: string;
  confidence?: string;
  note?: string;
  limits?: string;
  points?: Curve;
  basis?: string;
  judgement?: string;
  /** How much the factor counts at a cell, from 0 to 1, by the usual peak of the tide there. */
  counts?: { unit: string; points: Curve; basis: string; judgement: string; within_m: number };
  /** How cold the day's water counts as, from 1 to 0, by its temperature. */
  cold?: { unit: string; points: Curve; basis: string; judgement: string };
  /** The season's factor whose curves it mixes, and the season it mixes towards. */
  of?: string;
  towards?: Season;
  /** The wind against the tide: the hourly factor it counts with, and by the same share. */
  counts_with?: string;
  /** What it gives with enough wind, dead against a running tide. Never lower. */
  lowest?: number;
  /** How much the wind counts, from 0 to 1, by its speed in knots. */
  wind?: HourlyCurve;
  /** How much it counts as against the tide, by its angle from dead against it. */
  against?: HourlyCurve;
  /** How much the tide counts as running, by the hour's net flow as a share of the usual peak. */
  running?: HourlyCurve;
  evidence: { ref: string; says: string }[];
}

/** One of the curves an hourly factor is made of, with where its numbers come from. */
export interface HourlyCurve {
  unit: string;
  points: Curve;
  basis: string;
  judgement: string;
}

/** A grid of the site's own, beside the manifest. */
export interface HabitatGrid {
  file: string;
  dtype: "uint8" | "uint16";
}

/** The "hourly" entry of /habitat/manifest.json: the catch forecast. On trial. */
export interface HabitatHourly {
  label: string;
  on_trial: boolean;
  summary: string;
  how: string;
  /** What the day files must have been made from to be laid over these grids. */
  version: string;
  tide_version: string | null;
  grids: {
    /** For each cell, 1 + which point of the tide model it takes; 0 where the tide does not count. */
    tide_point: HabitatGrid;
    /** How much the tide counts at each cell, stored like a suitability; 0 where it does not. */
    tide_weight: HabitatGrid;
  };
  cells: { tide: number; tide_in_full: number; tide_points: number; temperature: Record<Season, number> };
  factors: HourlyFactor[];
  limits: string[];
}

/** One local day of /data/habitat_hours.json. */
export interface HabitatHoursDay {
  date: string;
  file: string;
  season: Season;
  hours: string[];
  /**
   * The water temperature the day is rated on. Any state but "ok" means there was no
   * figure fit to use, and the temperature factor was left at 1.
   */
  temperature: { state: "ok" | "missing" | "out_of_range"; sst_c: number | null; hours: number; cold: number | null };
  /**
   * The forecast wind the day is rated on. "missing": too few of its hours have a wind,
   * and the wind against the tide was left at 1. "light": no wind strong enough to count
   * all day, so it is 1 without being worked out. "ok": worked out, and `made_from`
   * changes whenever the day's wind does. `hours` is how many of the day's hours had a wind.
   */
  wind: { state: "ok" | "light" | "missing"; hours: number; made_from: string | null };
}

/** /data/habitat_hours.json: the days the hourly index is published for. Written last. */
export interface HabitatHours {
  schema: number;
  generated_at: string;
  species: string;
  version: string;
  tide_version: string | null;
  on_trial: boolean;
  temperature: { what: string; range_c: [number, number] };
  /** Where the wind comes from, and how many of the forecast's cells the tidal water takes. */
  wind: { what: string; max_kn: number; cells: number };
  days: HabitatHoursDay[];
}

/**
 * One day's file, /data/habitat_<species>_<date>_<version>.json. Everything in it is a
 * stored integer in base64, read with the manifest's `score`. Cells it does not name
 * keep the season's index.
 */
export interface HabitatDay {
  schema: number;
  species: string;
  date: string;
  season: Season;
  version: string;
  hours: string[];
  /** For each hour, the index of each cell the tide counts at, in the order of the grid. */
  index: string;
  /** Where the day's water temperature lowers anything: which cells (one bit each, top bit first) and their index before the tide. */
  day: { cells: string; count: number; index: string } | null;
  /**
   * Each hourly factor. "point": for each hour, its value at each point of the tide
   * model. "day": one value for each cell of `day`. Values of null are 1 everywhere;
   * `state` says whether that is because there was nothing to work it out from.
   */
  factors: Record<string, { by: "point" | "day"; state: string; values: string | null; cold?: number | null; hours?: number; made_from?: string | null }>;
}

export interface ValidationGroup {
  source: string;
  label: string;
  season: Season | null;
  places: number;
  auc: number;
  auc_low?: number;
  auc_high?: number;
  share_in_top_two_fifths: number;
}

export interface HabitatManifest {
  schema: number;
  built: string;
  species: { key: string; name: string; scientific_name: string; applies_to: string; summary: string };
  grid: { west_e: number; north_n: number; cell_m: number; ncols: number; nrows: number };
  /** The months of each season, 1 to 12. */
  seasons: Record<Season, number[]>;
  /** value = offset + scale * stored, for the index and for every factor; stored 0 is not rated. */
  score: { dtype: "uint8"; scale: number; offset: number };
  index: { files: Record<Season, string>; how: string };
  classes: {
    labels: string[];
    /** A cell is in the class above every boundary its stored index reaches. */
    breaks_stored: Record<Season, number[]>;
    cells: Record<Season, number[]>;
    note: string;
  };
  factors: HabitatFactor[];
  references: Record<string, { citation: string; url: string; read: string }>;
  not_rated: { reserve_cells: number; note: string };
  reach: {
    file: string;
    /** The bit of the reach grid that is set where a style of fishing gets to a cell. */
    bits: Record<Style, number>;
    within_m_of_mainland_shore: Record<Style, number | null>;
    cells: Record<Style, number>;
    shore_points: string;
    note: string;
  };
  validation: {
    window_m: number;
    records: number;
    unused: { no_month: number; outside_or_no_water: number };
    groups: ValidationGroup[];
    how_to_read: string;
    cautions: string[];
  };
  limits: string[];
  /** The catch forecast, hour by hour. On trial; absent from a build without it. */
  hourly?: HabitatHourly;
}

/** currents.json: the tidal currents' lattice, and which days there are. Mirrors breamfish/currents.py. */
export interface CurrentsIndex {
  schema: number;
  generated_at: string;
  unit: string;
  /** One stored step, in knots. */
  step_kn: number;
  version: string;
  made: string;
  /** Rows north to south and columns west to east; they are not evenly spaced. */
  lats: number[];
  lons: number[];
  /** Base64: one bit a lattice point, row by row from the north-west, first point in the top bit. Set where there is water at every tide. */
  wet: string;
  points: number;
  days: { date: string; file: string; hours: string[] }[];
  source: { id: string; name: string };
  /** The named places the forecast gives the run of the tide at, and how it classes it. */
  places?: { id: string; name: string; lat: number; lon: number; usual_peak_m_s: number; flood_deg: number }[];
  tide_run?: TideRunRule;
  /** How a place's usual peak is worked out, in words. */
  usual_peak?: string;
  how?: string;
  limits?: string[];
  sources?: { label: string; url: string; licence: string }[];
  check?: {
    level_rms_m: number;
    /** A sentence on what most of that difference is, when one thing is. Empty or missing otherwise. */
    level_note?: string;
    level_held_out_rms_m: number;
    gauge: string;
    gauge_source: string;
    levels: { name: string; model_m: number; model_deg: number; gauge_m: number; gauge_deg: number }[];
    speeds: { where: string; peak_m_s: number; usual_peak_m_s: number; held_out_rms_m_s: number }[];
  };
}

/** One day of them. Base64 of signed bytes: for each hour, a value for each wet point. */
export interface CurrentsDay {
  schema: number;
  date: string;
  hours: string[];
  u: string;
  v: string;
}

/** Which passes of the satellite a boat count covers. */
export type BoatGroup = "all" | "weekend" | "weekday";

/** web/public/boats/manifest.json, written by scripts/build_boats.py. Change both sides together. */
export interface BoatsManifest {
  built: string;
  /** The GeoJSON of squares, under /boats/. Each feature has <group>_seen, <group>_boats,
      <group>_band (0 none seen, 1 to 5 by rate, -1 never clear in the group) and fixed. */
  file: string;
  made_on_cluster: string;
  square_m: number;
  first_pass: string;
  last_pass: string;
  groups: { id: BoatGroup; label: string; passes: number; boats: number; boats_per_pass: number }[];
  passes_left_out: number;
  bands: { breaks_per_100_passes: number[]; labels: string[] };
  squares: number;
  fixed_squares: number;
  check: { sample: number; certain: number; likely: number; cloud_or_rock: number; unclear: number; judged_by: string; note: string };
  source: { label: string; url: string; licence: string };
  how: string;
  limits: string[];
}

/** Which boats the count from 3 m pictures shows: those at rest, or those under way. */
export type PlanetBoatGroup = "rest" | "under_way";

/**
 * /data/boats_planet.json, written by publish.build_planet_boats from the count the
 * cluster's monthly job publishes (scripts/planet_monthly.py). Optional and on trial:
 * with no address configured on the server the file does not exist, and status.json
 * does not list "cluster_boats". Change both sides together.
 *
 * It holds where boats were when a satellite passed, never where fish are. The corners
 * of the 1 km squares are the only positions in it.
 */
export interface PlanetBoats {
  schema: 1;
  generated_at: string;
  fetched_at: string;
  /** When the cluster's job last ran. */
  made: string;
  /** After this the job has plainly stopped and the layer is not shown. */
  show_until: string;
  on_trial: boolean;
  label: string;
  square_m: number;
  first_pass: string;
  last_pass: string;
  weekend_passes: number;
  /** The stages of the tide passes are sorted into, in the order of every by_stage list. */
  stages: { id: string; label: string; passes: number }[];
  turn_hours: number;
  groups: { id: PlanetBoatGroup; label: string; boats: number; boats_per_pass: number }[];
  passes: {
    t: string;
    day: string;
    weekend: boolean;
    stage: string;
    height_m: number;
    clear: number;
    squares_seen: number;
    rest: number;
    under_way: number;
  }[];
  /** A square clear on fewer passes than this has no band. */
  min_passes: number;
  bands: { breaks_per_pass: number[]; labels: string[]; too_few: string };
  squares: {
    /** Four corners, each [longitude, latitude]. */
    ring: [number, number][];
    /** The Sentinel-2 count marks something fixed here: moorings, a rock or a buoy. */
    fixed: boolean;
    /** Passes on which the square was clear. */
    seen: number;
    rest: number;
    under_way: number;
    /** 0 seen and no boat, 1 to 5 by boats a clear pass, null too few passes to say. */
    rest_band: number | null;
    under_way_band: number | null;
    by_stage: { seen: number[]; rest: number[]; under_way: number[] };
  }[];
  fixed_squares: number;
  check: { kept: number; boats: number; not_boats: number; cannot_tell: number; days: number; judged_by: string; note: string };
  source: { name: string; licence: string };
  /** The line Planet's terms ask for beside what is made from its pictures. */
  credit: string;
  credit_url: string;
  citation: string;
  note: string;
  how: string;
  limits: string[];
}

export async function loadJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return (await response.json()) as T;
}

/**
 * /imagery/manifest.json: the satellite picture the map can show, made by hand with
 * scripts/build_imagery.py from PlanetScope pictures of one pass. On trial.
 */
export interface ImageryManifest {
  schema: 1;
  built: string;
  on_trial: boolean;
  label: string;
  /** When the picture was taken, UTC. */
  taken: string;
  /** The line Planet's terms ask for on or beside the picture; on the map whenever it shows. */
  credit: string;
  credit_url: string;
  /** How Planet's terms ask to be cited among a publication's sources. */
  citation: string;
  note: string;
  /** West, south, east, north, in degrees. */
  bounds: [number, number, number, number];
  /** The satellite's own pixel on the ground. */
  pixel_m: number;
  archive: {
    /** A PMTiles archive on this site. */
    url: string;
    /** Changes when the archive does; sent with the address so no stale piece is read. */
    version: string;
    tiles: number;
    bytes: number;
    min_zoom: number;
    max_zoom: number;
    tile_px: number;
    format: "webp";
    quality: number;
  };
  source: {
    name: string;
    instrument: string[];
    scenes: string[];
    clear_percent: number;
    sun_elevation_deg: number | null;
    licence: string;
  };
  /** How it was made; for the record, not drawn. */
  method: Record<string, unknown>;
}

/**
 * /data/aerial.json: the aerial photo the map can show, where the server has it. The
 * archive is too large to commit: scripts/build_aerial.py makes it and its manifest on the
 * cluster, and `breamfish aerial` (src/breamfish/aerial.py) fetches the archive, checks it,
 * and publishes this, the manifest's checked fields with the archive's address added.
 * Change all three together. With no file there is no aerial photo. On trial.
 */
export interface AerialManifest {
  schema: 1;
  built: string;
  on_trial: boolean;
  label: string;
  /** The first and last day the survey was flown, UTC. The source gives no day for a sheet. */
  flown: [string, string];
  /** LINZ's wording for a web application; on the map whenever the photo shows, linked to credit_url. */
  credit: string;
  credit_url: string;
  licence: string;
  /** Who licenses the photographs, as LINZ's catalogue names them. Shown beside the credit. */
  licensor: string;
  note: string;
  /** West, south, east, north, in degrees. */
  bounds: [number, number, number, number];
  /** A tile's pixel on the ground at the finest zoom. */
  pixel_m: number;
  archive: {
    /** A PMTiles archive on this site, served from the server's data directory. */
    url: string;
    file: string;
    /** The start of the SHA-256, and part of the file's name: a new build is a new address. */
    version: string;
    sha256: string;
    bytes: number;
    tiles: number;
    min_zoom: number;
    max_zoom: number;
    tile_px: number;
    format: string;
  };
  source: { name: string };
}
