// The habitat index: how well each 100 m cell of the bay suits snapper, season
// by season. It is worked out in Python (src/breamfish/habitat.py, from the
// species file) and arrives here as grids; this module reads them, says what
// they hold at a cell, and paints them. It never recomputes the index, a
// factor or a class boundary.
//
// The catch forecast, which is on trial, is the same index with
// the hour's tide and the day's water temperature laid over it. The server
// works it out (src/breamfish/habitat_hours.py) and publishes a file a day;
// here an hour's values are copied over the season's grid, cell for cell.

import { loadJson, type HabitatDay, type HabitatHourly, type HabitatHours, type HabitatHoursDay, type HabitatManifest, type Season, type Style } from "./data";
import { loadGrid, paintClasses, paintSteps, pastShore, tileFrame, type Rgba } from "./paint";
import { TZ } from "./time";

const BASE = "/habitat/";

/** What the index says about one cell in one season. */
export interface HabitatPoint {
  season: Season;
  /** 1 (lowest) to 5 (highest); 0 where the cell is not rated. */
  class: number;
  label: string;
  /** Each factor's suitability from 0 to 1; null where it had no data and was left out. */
  factors: { key: string; label: string; suitability: number | null }[];
  /** Which styles of fishing are taken to reach the cell. */
  reach: Record<Style, boolean>;
  /** Set when this is the catch forecast for an hour, not the season's habitat index. */
  hourly?: {
    hour: string;
    /** The water temperature the day was rated on, in °C, or null when there was none fit to use. */
    sstC: number | null;
    factors: HourlyPart[];
  };
}

/** What one hourly factor was at a cell. */
export interface HourlyPart {
  key: string;
  label: string;
  /** From 0 to 1; null where the factor does not apply or could not be worked out. */
  suitability: number | null;
  /** Why there is no value: the tide is too weak here to count, or there was no wind or no temperature. */
  why?: "no_tide" | "no_wind" | "no_temperature" | "temperature_out_of_range";
  /** The factor counts for less than its full weight at this cell. */
  inPart?: boolean;
  /** The forecast wind is too light all day to count: the factor is 1 without being worked out. */
  light?: boolean;
}

const bytes = (text: string): Uint8Array => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

/** What a day's file was made from that can change within the day: when this changes, so has the file. */
const said = (entry: HabitatHoursDay): string =>
  `${entry.temperature.state} ${entry.temperature.cold} ${entry.wind.state} ${entry.wind.made_from}`;

/** A day's file, unpacked. */
interface Day {
  entry: HabitatHoursDay;
  /** For each hour, the stored index of each tidal cell. */
  index: Uint8Array;
  /** The cells the day's water temperature lowers, and where each is in the day's arrays. */
  dayCells: Int32Array;
  dayIndex: Uint8Array | null;
  factors: HabitatDay["factors"];
  values: Map<string, Uint8Array>;
}

/** One hour laid over its season: what is painted and tapped while it is shown. */
export interface Hour {
  hour: string;
  n: number;
  day: Day;
  cells: Uint8Array;
  painted: Uint8Array;
}

export class Habitat {
  private index = new Map<Season, { cells: Uint8Array; painted: Uint8Array }>();
  private factors = new Map<string, Promise<Uint8Array>>();
  private reach: Uint8Array | null = null;
  /** The days the hourly index is published for, or null when there are none to use. */
  private hours: HabitatHours | null = null;
  /** For each cell, 1 + its point of the tide model, and where it is among the tidal cells. */
  private tide: { point: Uint16Array; weight: Uint8Array; cells: Int32Array } | null = null;
  private tideLoading: Promise<NonNullable<Habitat["tide"]>> | null = null;
  private days = new Map<string, Promise<Day>>();
  /** The hour now laid over the season, or null while the season's own index shows. */
  private shown: Hour | null = null;

  private constructor(
    readonly manifest: HabitatManifest,
    /** 1 for each cell that is land, from the seabed grids: where paint may run under the shore. */
    private land: Uint8Array,
  ) {}

  static async load(land: Uint8Array): Promise<Habitat> {
    const manifest = await loadJson<HabitatManifest>(`${BASE}manifest.json`);
    if (manifest.schema !== 1) throw new Error(`habitat manifest schema ${manifest.schema} is not one this page reads`);
    if (manifest.grid.ncols * manifest.grid.nrows !== land.length) throw new Error("habitat grid does not match the seabed grid");
    return new Habitat(manifest, land);
  }

  private grid(file: string): Promise<Uint8Array> {
    const { ncols, nrows } = this.manifest.grid;
    return loadGrid(BASE + file, "uint8", ncols * nrows) as Promise<Uint8Array>;
  }

  /** What the manifest says of the hourly index, if this build has one. */
  get hourly(): HabitatHourly | undefined {
    return this.manifest.hourly;
  }

  /**
   * The days the server has published, or null. Days made from other grids than the ones
   * this page holds are no use: the cells would not line up, so they count as none.
   */
  setHours(hours: HabitatHours | null): void {
    const fits = hours !== null && hours.schema === 1 && this.hourly !== undefined && hours.version === this.hourly.version;
    this.hours = fits ? hours : null;
    if (!this.hours) this.shown = null;
  }

  /** The published day that holds an hour, if there is one. */
  dayOf(hour: string): HabitatHoursDay | undefined {
    return this.hours?.days.find((day) => day.hours.includes(hour));
  }

  /** The hour now laid over the season's index, as written in the published files. */
  get hourShown(): string | null {
    return this.shown?.hour ?? null;
  }

  /** The season of the hour now shown. */
  get seasonShown(): Season | null {
    return this.shown?.day.entry.season ?? null;
  }

  private loadTide(): Promise<NonNullable<Habitat["tide"]>> {
    if (this.tideLoading) return this.tideLoading;
    const { ncols, nrows } = this.manifest.grid;
    const { tide_point, tide_weight } = this.hourly!.grids;
    const loading = Promise.all([
      loadGrid(BASE + tide_point.file, tide_point.dtype, ncols * nrows) as Promise<Uint16Array>,
      loadGrid(BASE + tide_weight.file, tide_weight.dtype, ncols * nrows) as Promise<Uint8Array>,
    ]).then(([point, weight]) => {
      const cells: number[] = [];
      for (let i = 0; i < point.length; i++) if (point[i]) cells.push(i);
      this.tide = { point, weight, cells: Int32Array.from(cells) };
      return this.tide;
    });
    // A failed fetch is not kept: the next hour asked for tries again.
    loading.catch(() => {
      if (this.tideLoading === loading) this.tideLoading = null;
    });
    this.tideLoading = loading;
    return loading;
  }

  private async loadDay(entry: HabitatHoursDay): Promise<Day> {
    // The same file is made again when the day's forecast temperature or wind moves.
    const key = `${entry.file} ${said(entry)}`;
    let loading = this.days.get(key);
    if (!loading) {
      loading = Promise.all([loadJson<HabitatDay>(`/data/${entry.file}`), this.loadTide()]).then(([data, tide]) => {
        if (data.schema !== 1 || data.version !== this.hourly!.version) throw new Error(`${entry.file}: not made from these grids`);
        const index = bytes(data.index);
        if (index.length !== data.hours.length * tide.cells.length) throw new Error(`${entry.file}: wrong length`);
        const values = new Map<string, Uint8Array>();
        for (const [name, factor] of Object.entries(data.factors)) {
          if (factor.values) values.set(name, bytes(factor.values));
        }
        const dayCells: number[] = [];
        if (data.day) {
          const mask = bytes(data.day.cells);
          const cells = this.manifest.grid.ncols * this.manifest.grid.nrows;
          for (let i = 0; i < cells; i++) if (mask[i >> 3] & (0x80 >> (i & 7))) dayCells.push(i);
          if (dayCells.length !== data.day.count) throw new Error(`${entry.file}: the day's cells do not match`);
        }
        // The page's list of the day is the newer of the two: the file follows it.
        return { entry: { ...entry, hours: data.hours }, index, dayCells: Int32Array.from(dayCells), dayIndex: data.day ? bytes(data.day.index) : null, factors: data.factors, values };
      });
      this.days.set(key, loading);
      // A failed load is tried again next time it is asked for.
      loading.catch(() => this.days.delete(key));
    }
    return loading;
  }

  /**
   * An hour laid over its season's index, ready to show. Null when nothing is published
   * for the hour: the season's index is all there is. Throws if its day cannot be read.
   */
  async hourAt(hour: string): Promise<Hour | null> {
    const entry = this.dayOf(hour);
    if (!entry || !this.hourly) return null;
    const shown = this.shown;
    if (shown?.hour === hour && said(shown.day.entry) === said(entry)) return shown;
    const [day, tide] = await Promise.all([this.loadDay(entry), this.loadTide(), this.loadSeason(entry.season)]);
    const n = day.entry.hours.indexOf(hour);
    if (n < 0) return null;
    const cells = this.index.get(entry.season)!.cells.slice();
    // The day's water temperature first, then the hour's tide over it.
    if (day.dayIndex) day.dayCells.forEach((cell, k) => (cells[cell] = day.dayIndex![k]));
    const start = n * tide.cells.length;
    tide.cells.forEach((cell, k) => (cells[cell] = day.index[start + k]));
    return { hour, n, day, cells, painted: pastShore(cells, this.land, this.manifest.grid.ncols, true) };
  }

  /**
   * Paint and tap this hour from now on; null goes back to the season's own index.
   * True if that changes what is painted.
   */
  showHour(hour: Hour | null): boolean {
    const changed = this.shown !== hour;
    this.shown = hour;
    return changed;
  }

  /** The season it is now in New Zealand. */
  seasonNow(): Season {
    const month = Number(new Intl.DateTimeFormat("en-NZ", { timeZone: TZ, month: "numeric" }).format(Date.now()));
    const seasons = Object.keys(this.manifest.seasons) as Season[];
    return seasons.find((season) => this.manifest.seasons[season].includes(month)) ?? seasons[0];
  }

  /** Fetch what is needed to paint a season: its index, and reach. */
  async loadSeason(season: Season): Promise<void> {
    const [cells, reach] = await Promise.all([
      this.index.has(season) ? null : this.grid(this.manifest.index.files[season]),
      this.reach ?? this.grid(this.manifest.reach.file),
    ]);
    this.reach = reach;
    if (cells) this.index.set(season, { cells, painted: pastShore(cells, this.land, this.manifest.grid.ncols, true) });
  }

  /**
   * What the index says at a cell, with what each factor contributed. Fetches
   * the factor grids the first time it is asked. Null if the season is not
   * loaded or the cell is outside the grid.
   */
  async inspect(cell: number, season: Season, cells?: Uint8Array): Promise<HabitatPoint | null> {
    const index = this.index.get(season);
    if (!index || !this.reach || cell < 0) return null;
    const { classes, score, factors, reach } = this.manifest;
    const stored = (cells ?? index.cells)[cell];
    const cls = stored === 0 ? 0 : 1 + classes.breaks_stored[season].filter((boundary) => stored >= boundary).length;
    const parts = await Promise.all(
      factors.map(async (factor) => {
        const file = typeof factor.files === "string" ? factor.files : factor.files[season];
        if (!this.factors.has(file)) this.factors.set(file, this.grid(file));
        const value = (await this.factors.get(file)!)[cell];
        return { key: factor.key, label: factor.label, suitability: value === 0 ? null : score.offset + score.scale * value };
      }),
    );
    const reached = (style: Style) => (this.reach![cell] & reach.bits[style]) !== 0;
    return {
      season,
      class: cls,
      label: cls === 0 ? "Not rated" : classes.labels[cls - 1],
      factors: parts,
      reach: { boat: reached("boat"), kayak: reached("kayak"), shore: reached("shore") },
    };
  }

  /**
   * The same for the hour now laid over the season: the hour's index and class, the
   * season's factors, and what each hourly factor was at the cell. Null when no hour is shown.
   */
  async inspectHour(cell: number): Promise<HabitatPoint | null> {
    const shown = this.shown;
    const tide = this.tide;
    if (!shown || !tide || !this.hourly) return null;
    const { day, n } = shown;
    const point = await this.inspect(cell, day.entry.season, shown.cells);
    if (!point) return null;
    const { score } = this.manifest;
    const value = (stored: number) => score.offset + score.scale * stored;
    const full = Math.round((1 - score.offset) / score.scale);
    const parts: HourlyPart[] = [];
    for (const factor of this.hourly.factors) {
      const published = day.factors[factor.key];
      if (!published) continue;
      const part: HourlyPart = { key: factor.key, label: factor.label, suitability: null };
      const values = day.values.get(factor.key);
      if (published.by === "point") {
        const at = tide.point[cell];
        if (!at) part.why = "no_tide";
        else if (published.state === "missing") part.why = "no_wind";
        else {
          // No values: the server found the factor to be 1 at every point all day.
          part.suitability = values ? value(values[n * (values.length / day.entry.hours.length) + at - 1]) : 1;
          part.inPart = tide.weight[cell] < full;
          part.light = published.state === "light";
        }
      } else if (published.state !== "ok") {
        part.why = published.state === "out_of_range" ? "temperature_out_of_range" : "no_temperature";
      } else {
        // A cell the day's file does not name was left where its season has it: at 1.
        const k = values ? day.dayCells.indexOf(cell) : -1;
        part.suitability = k < 0 ? 1 : value(values![k]);
      }
      parts.push(part);
    }
    return { ...point, hourly: { hour: shown.hour, sstC: day.entry.temperature.state === "ok" ? day.entry.temperature.sst_c : null, factors: parts } };
  }

  /**
   * One map tile of a season's index in its five classes, or of the hour laid over it
   * when `hourly` is set and there is one. The index is drawn between cell centres, so
   * the classes meet along smooth lines, not cell edges.
   */
  paintIndex(season: Season, z: number, x: number, y: number, px: number, colour: (name: string) => Rgba, hourly = false): ImageData {
    const image = new ImageData(px, px);
    const shown = hourly ? this.shown : null;
    if (shown) season = shown.day.entry.season;
    const index = shown ?? this.index.get(season);
    if (!index) return image;
    const { grid, score, classes } = this.manifest;
    const frame = tileFrame(grid.west_e, grid.north_n, z, x, y, px);
    // A cell stored exactly at a boundary is in the class above it; half a step
    // lower keeps it there whatever the rounding.
    const steps = classes.breaks_stored[season].map((boundary) => score.offset + score.scale * (boundary - 0.5));
    const colours = classes.labels.map((_, i) => colour(`--habitat-${i + 1}`));
    const cells = { cells: index.painted, ncols: grid.ncols, nrows: grid.nrows, cellM: grid.cell_m };
    paintSteps(image.data, frame, cells, score, steps, colours);
    return image;
  }

  /** One map tile of the veil drawn over water a style of fishing does not reach. */
  paintVeil(style: Style, z: number, x: number, y: number, px: number, colour: (name: string) => Rgba): ImageData {
    const image = new ImageData(px, px);
    if (!this.reach) return image;
    const { grid, reach } = this.manifest;
    const frame = tileFrame(grid.west_e, grid.north_n, z, x, y, px);
    // Class 1 is water out of reach; land and water within reach are left clear.
    const classOf = new Uint8Array(256);
    for (let code = 1; code < 256; code++) classOf[code] = code & reach.bits[style] ? 0 : 1;
    const cells = { cells: this.reach, ncols: grid.ncols, nrows: grid.nrows, cellM: grid.cell_m };
    paintClasses(image.data, frame, cells, classOf, [undefined, colour("--veil")]);
    return image;
  }
}
