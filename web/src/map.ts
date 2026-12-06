// The map: a self-hosted OpenStreetMap basemap of the bay, the snapper habitat
// index, the seabed layers (depth, how sure the depth is, bottom type, rough
// ground, contours), boats seen from space, shaded relief where the depth was measured, the
// aerial photo of the shore, the forecast wind or the tidal current drawn moving, the no-take marine reserve, boat ramps, and one tappable
// marker per forecast zone.

import { layers, namedFlavor } from "@protomaps/basemaps";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre 6 runs its tile parsing in a separate worker module. Left alone it
// looks for that file beside the main bundle, where a bundled build has none;
// `?worker&url` makes Vite build the worker and hand back its real address.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { Protocol } from "pmtiles";
import { comfortClass } from "./comfort";
import { loadJson, type AerialManifest, type BoatGroup, type BoatsManifest, type HabitatHours, type PlanetBoatGroup, type PlanetBoats, type ReliefArchive, type Season, type Style, type VectorField } from "./data";
import { TOO_FEW, creditLink, describeSquare, squaresGeoJson } from "./planetboats";
import { compass } from "./comfort";
import type { Currents } from "./currents";
import { CURRENT_LOOK, FlowLayer, type FlowLook, WIND_LOOK } from "./flow";
import { Habitat, type HabitatPoint, type Hour, type HourlyPart } from "./habitat";
import type { Rgba } from "./paint";
import { BOTTOM_COLOUR, DEPTH_BANDS, Seabed, type Overlay, type SeabedPoint } from "./seabed";
import { store, stored } from "./storage";
import { fmtHour, fmtMonth, fmtWeekday } from "./time";

/** The study area: Bream Head to Bream Tail, out to the Hen and Chickens. */
const BAY: [[number, number], [number, number]] = [
  [174.4, -36.1],
  [174.8, -35.8],
];

/** Seabed tiles are painted in the page, under this made-up address: seabed://layer/z/x/y. */
const TILE_SCHEME = "seabed";
/** The side of a map tile in CSS pixels. Tiles are painted at the screen's own density. */
const TILE_SIZE = 256;
/** Zoomed in past this, a screen pixel is finer than the 100 m grid can fill: fetch the 20 m one. */
const DRAWING_FROM_ZOOM = 10.5;
/** How strongly the shaded relief is laid over the water: enough to read, not enough to hide a colour. */
const RELIEF_OPACITY = 0.6;

/**
 * The basemap's layers, with the sea moved underneath the land. As Protomaps
 * orders them, all water is drawn over the land; here the sea is drawn first
 * and only lakes and rivers stay on top. The seabed layers go in between, just
 * under the land (before LAND), so the basemap's own coastline trims them: no
 * blocky edge, and nothing painted over a beach.
 */
const LAND = "earth";
function basemapLayers(flavor: "light" | "dark"): maplibregl.LayerSpecification[] {
  const all = layers("basemap", namedFlavor(flavor), { lang: "en" }) as maplibregl.LayerSpecification[];
  const water = all.find((layer) => layer.id === "water");
  const land = all.findIndex((layer) => layer.id === LAND);
  if (!water || water.type !== "fill" || land < 0) return all; // a basemap arranged some other way
  const sea = { ...water, id: "sea", filter: ["all", water.filter, ["==", "kind", "ocean"]] };
  const inland = { ...water, filter: ["all", water.filter, ["!=", "kind", "ocean"]] };
  const rest = all.map((layer) => (layer === water ? inland : layer)) as maplibregl.LayerSpecification[];
  rest.splice(land, 0, sea as maplibregl.LayerSpecification);
  return rest;
}

/** The first of the basemap's own names and labels: the aerial photo goes just under it. */
function firstLabel(all: maplibregl.LayerSpecification[]): string | undefined {
  return all.find((layer) => layer.type === "symbol")?.id;
}

/**
 * What colours the water. "planet" is the boats counted in PlanetScope pictures by the
 * cluster's monthly job, offered only while the server publishes that count (planetboats.ts).
 */
type OverlayChoice = Overlay | "snapper" | "boats" | "planet" | "none";
const OVERLAYS: OverlayChoice[] = ["snapper", "boats", "planet", "depth", "quality", "bottom", "rough", "none"];
/** The picker offers four groups, each with its own row of choices. */
type WaterGroup = "snapper" | "seabed" | "boats" | "none";
const groupOf = (overlay: OverlayChoice): WaterGroup =>
  overlay === "snapper" || overlay === "none" ? overlay : overlay === "boats" || overlay === "planet" ? "boats" : "seabed";
const SEABED_VIEWS: { id: Overlay; label: string }[] = [
  { id: "depth", label: "Depth" },
  { id: "bottom", label: "Bottom" },
  { id: "rough", label: "Rough" },
  { id: "quality", label: "Certainty" },
];
/** What moves over the map: never both, as two sets of streaks cannot be told apart. */
type Streaks = "wind" | "tide" | "off";

const SEASONS: { id: Season; label: string }[] = [
  { id: "summer", label: "Summer" },
  { id: "autumn", label: "Autumn" },
  { id: "winter", label: "Winter" },
  { id: "spring", label: "Spring" },
];
/** Where the method, the evidence and the checks are set out. */
const METHODS = "/methods.html";
/** The habitat layer shows the season's index, or the hour's catch forecast (on trial). */
type HabitatBy = "season" | "hour";
const HABITAT_BY: { id: HabitatBy; label: string }[] = [
  { id: "season", label: "Season" },
  { id: "hour", label: "Catch forecast" },
];
/** An hour as the panel names it: "Sat 3 pm". */
const whenOf = (hour: string): string => `${fmtWeekday(Date.parse(hour))} ${fmtHour(Date.parse(hour))}`;
const BOAT_GROUPS: { id: BoatGroup; label: string }[] = [
  { id: "all", label: "All" },
  { id: "weekend", label: "Weekends" },
  { id: "weekday", label: "Weekdays" },
];
/** The boat layer's fill, as laid over the water. */
const BOATS_OPACITY = 0.8;

/** A small element with text, built without innerHTML so nothing needs escaping. */
function el<K extends keyof HTMLElementTagNameMap>(tag: K, text = "", className = ""): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

/** What a tap on the water says. Everything in it comes from the seabed grids as built. */
/** The key to a field of streaks: a line of each weight. */
function flowKey(look: FlowLook): HTMLElement[] {
  return look.bands.map((band, i) => {
    const item = el("li", band.label);
    const line = el("i");
    line.style.width = `${10 + i * 6}px`;
    line.style.height = `${Math.max(1.5, band.width * 1.4)}px`;
    item.prepend(line);
    return item;
  });
}

function describeSpot(point: SeabedPoint, reading = ""): HTMLElement {
  const box = el("div", "", "spot");
  const measured = point.quality.key === "measured";
  const metres = measured ? Math.abs(point.depth).toFixed(1) : Math.abs(point.depth).toFixed(0);
  const head = el("p", "", "spot-depth");
  if (point.depth < 0) {
    head.append(el("strong", "Dries at low tide"), `, about ${metres} m above the lowest tides`);
  } else {
    head.append(measured ? "" : "About ", el("strong", `${metres} m`), " deep at the lowest tides");
  }
  box.append(head);

  const rows = el("dl");
  const row = (term: string, value: string, detail = "") => {
    const dd = el("dd", value);
    if (detail) dd.append(el("small", detail));
    rows.append(el("dt", term), dd);
  };
  row("Depth from", point.source.label, `${point.quality.label}. ${point.quality.detail ?? ""}`.trim());
  row("Bottom", point.bottom.label, point.bottom.key === "unknown" ? "" : `From: ${point.bottomSource.label}`);
  if (point.slope == null || point.roughness == null) {
    row("Slope, roughness", "Not measured here", "Only where LiDAR or multibeam covers the spot.");
  } else {
    row("Slope", `${point.slope.toFixed(1)}°`);
    row("Roughness", `${point.roughness.toFixed(2)} m`, "How much the depth varies across this 100 m cell.");
  }
  if (point.roughGround != null) {
    row("Rough ground", `${point.roughGround.toFixed(2)} m`, `Over 10 m, in the roughest patches of this cell. ${reading}`.trim());
  }
  box.append(rows, el("p", "Add the tide height for the depth now. Not for navigation.", "spot-note"));
  return box;
}

/** What the habitat index says about a tapped spot, and what each factor contributed. */
function describeHabitat(point: HabitatPoint, habitat: Habitat, style: Style): HTMLElement {
  const box = el("div", "", "spot spot-habitat");
  const head = el("p", "", "spot-depth");
  const name = habitat.manifest.species.name;
  if (point.class === 0) {
    head.append(el("strong", `${name} habitat: not rated here`));
    box.append(head, el("p", "Inside a no-take reserve, or a 100 m square that is mostly land.", "spot-note"));
    return box;
  }
  const chip = el("i", "", "habitat-chip");
  chip.style.background = `var(--habitat-${point.class})`;
  const hourly = point.hourly;
  if (hourly) {
    head.append(chip, `${name} catch forecast, ${whenOf(hourly.hour)}: `, el("strong", point.label.toLowerCase()), " ", el("span", "on trial", "trial"));
  } else {
    head.append(chip, `${name} habitat, ${point.season}: `, el("strong", point.label.toLowerCase()));
  }
  box.append(head);

  const rows = el("dl");
  const bar = (suitability: number): HTMLElement => {
    const outer = el("span", "", "habitat-bar");
    outer.setAttribute("role", "img");
    outer.setAttribute("aria-label", `suits ${Math.round(suitability * 10)} out of 10`);
    outer.append(el("span"));
    (outer.firstElementChild as HTMLElement).style.width = `${Math.round(suitability * 100)}%`;
    return outer;
  };
  for (const factor of point.factors) {
    const dd = el("dd");
    if (factor.suitability == null) dd.append(el("small", "Not mapped here, so left out"));
    else dd.append(bar(factor.suitability));
    rows.append(el("dt", factor.label), dd);
  }
  // The hour's factors, each as the server published it. One with no value was left out.
  const aside: Record<NonNullable<HourlyPart["why"]>, string> = {
    no_tide: "Too little tide here to count",
    no_wind: "No wind in the forecast for this day, so left out",
    no_temperature: "No water temperature in the forecast, so left out",
    temperature_out_of_range: "The forecast's water temperature looks wrong, so left out",
  };
  let weakSaid = false;
  for (const part of hourly?.factors ?? []) {
    const dd = el("dd");
    if (part.suitability == null) {
      dd.append(el("small", part.why ? aside[part.why] : "Left out"));
    } else {
      dd.append(bar(part.suitability));
      if (part.light) dd.append(el("small", "The forecast wind is too light all day to count"));
      if (part.inPart) dd.append(el("small", weakSaid ? "Counts for less here too" : "Counts for less here: the tide is weak"));
      weakSaid ||= !!part.inPart;
      if (part.key === "temperature" && hourly?.sstC != null) dd.append(el("small", `Open bay, at the surface: ${hourly.sstC.toFixed(1)} °C in the forecast`));
    }
    rows.append(el("dt", part.label), dd);
  }
  box.append(rows);

  const limit = habitat.manifest.reach.within_m_of_mainland_shore[style];
  const note = el("p", "", "spot-note");
  if (limit != null && !point.reach[style]) {
    note.append(
      style === "shore"
        ? "Beyond a cast from the mainland shore. "
        : `More than ${limit / 1000} km from the mainland shore, taken here as beyond kayak reach. `,
    );
  }
  const link = el("a", "How this is worked out");
  link.href = hourly ? `${METHODS}#hourly` : METHODS;
  note.append(
    hourly
      ? "Where snapper are more likely to be caught this hour: the season's ranking of the bay with the tide, the wind against it and the day's water temperature laid over it. Rules of thumb, not yet tested against catches. A ranking, not a chance of a catch. "
      : "Ranked against the rest of the bay this season: where the seabed suits snapper, not what the day will do. ",
    link,
    ".",
  );
  box.append(note);
  return box;
}

/** What the boat count says about a tapped 1 km square. Every figure is as published. */
function describeBoats(props: Record<string, unknown>, manifest: BoatsManifest): HTMLElement {
  const box = el("div", "", "spot spot-boats");
  const count = (group: BoatGroup) => {
    const boats = Number(props[`${group}_boats`]);
    const seen = Number(props[`${group}_seen`]);
    return `${boats} ${boats === 1 ? "boat" : "boats"} in ${seen} clear ${seen === 1 ? "pass" : "passes"}`;
  };
  const head = el("p", "", "spot-depth");
  head.append(el("strong", count("all")), ` over this ${manifest.square_m / 1000} km square`);
  const rows = el("dl");
  for (const group of manifest.groups) {
    if (group.id === "all") continue;
    rows.append(el("dt", group.label), el("dd", count(group.id)));
  }
  box.append(head, rows);
  if (props.fixed) {
    box.append(el("p", "Something here is seen on most passes (moorings, a rock or a buoy): boats right beside it are not counted.", "spot-note"));
  }
  const link = el("a", "How this is counted");
  link.href = `${METHODS}#boats`;
  const note = el("p", "", "spot-note");
  note.append(`Sentinel-2 pictures at about 11:25, ${manifest.first_pass.slice(0, 4)} to ${manifest.last_pass.slice(0, 4)}. Where boats were, not where fish are. `, link, ".");
  box.append(note);
  return box;
}

export interface ZoneMarker {
  id: string;
  label: string;
  lat: number;
  lon: number;
  value: number;
}

export class BayMap {
  readonly map: maplibregl.Map;
  private markers = new Map<string, { marker: maplibregl.Marker; element: HTMLButtonElement }>();
  private fitted = false;
  private padding = { top: 0, right: 0, bottom: 0, left: 0 };
  /** The padding the page asked for, before room is made for the open layers box. */
  private asked = { top: 0, right: 0, bottom: 0, left: 0 };
  /** The layers box on a wide screen, which the bay is fitted beside while it is open. */
  private layersBox: HTMLDetailsElement | null = null;
  private seabed: Seabed | null = null;
  private habitat: Habitat | null = null;
  /** Boats seen from space: the manifest, and which passes are shown. */
  private boats: BoatsManifest | null = null;
  private boatGroup = (stored("boatGroup") ?? "all") as BoatGroup;
  /** Boats in 3 m pictures: the published count, which boats are shown, and Planet's credit. */
  private planet: PlanetBoats | null = null;
  private planetGroup: PlanetBoatGroup = stored("planetGroup") === "under_way" ? "under_way" : "rest";
  private planetCredit: HTMLElement | null = null;
  private overlay = (stored("overlay") ?? "snapper") as OverlayChoice;
  /** The last choice inside the Seabed and Boats groups, so picking the group again returns to it. */
  private seabedView: Overlay = SEABED_VIEWS.find((view) => view.id === this.overlay)?.id ?? "depth";
  private boatsFrom: "boats" | "planet" = this.overlay === "planet" ? "planet" : "boats";
  /** The season the habitat layer shows: the present one until another is picked. */
  private season: Season = "summer";
  /** Whether it shows the season's index, or the hour's catch forecast (on trial). */
  private habitatBy: HabitatBy = stored("habitatBy") === "hour" ? "hour" : "season";
  /** The days the hourly index is published for. They can arrive before the habitat grids do. */
  private habitatHours: HabitatHours | null = null;
  private style: Style = "boat";
  private contours = stored("contours") !== "off";
  /** The forecast wind, drawn moving over everything else. */
  private flow: FlowLayer;
  private wind = stored("wind") !== "off" && stored("current") !== "on";
  /** The tidal current, drawn the same way. Never with the wind: two sets of streaks cannot be told apart. */
  private tideFlow: FlowLayer;
  private current = stored("current") === "on";
  private currents: Currents | null = null;
  /** What became of the current for the hour shown. */
  private currentState: "loading" | "ready" | "none" = "none";
  private hour = "";
  /** The open popup's line about the current, which follows the hour. */
  private currentLine: { popup: maplibregl.Popup; line: HTMLElement; at: maplibregl.LngLat } | null = null;
  /** Shaded relief over the water, where the depth was measured. */
  private relief = stored("relief") !== "off";
  private reliefLayers: string[] = [];
  /**
   * LINZ's aerial photographs of the shore and the islands, on trial. Off until asked for:
   * it covers the water's colouring. Their archive is not part of the site's own files: the
   * server fetches it, and without it there is no such choice.
   */
  private aerial: AerialManifest | null = null;
  private picture = stored("aerial") === "on";
  /** The basemap layer the photo is put under: its first label. */
  private labels: string | undefined;
  /** The photo's credit, on the map for as long as the photo is: LINZ's licence asks for it. */
  private pictureCredit: HTMLElement | null = null;
  /** Which picture each painted source is showing now, by source id. */
  private showing = new Map<string, string>();
  private renderControl: () => void = () => {};
  /** Put away the phone's layers sheet if it is open, and say whether it was. */
  private closeLayers: () => boolean = () => false;
  /** Goes up when the tiles would come out differently, so the map asks for them again. */
  private painted = 0;
  private colours = new Map<string, Rgba>();

  constructor(
    container: HTMLElement,
    private onZone: (id: string) => void,
  ) {
    maplibregl.setWorkerUrl(workerUrl);
    maplibregl.addProtocol("pmtiles", new Protocol().tile);
    maplibregl.addProtocol(TILE_SCHEME, (request) => this.paintTile(request.url));
    const flavor = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const origin = window.location.origin;
    const basemap = basemapLayers(flavor);
    this.labels = firstLabel(basemap);

    this.map = new maplibregl.Map({
      container,
      attributionControl: false,
      center: [174.6, -35.95],
      zoom: 9.6,
      minZoom: 8,
      maxZoom: 15.5,
      maxBounds: [
        [173.9, -36.5],
        [175.3, -35.4],
      ],
      style: {
        version: 8,
        glyphs: `${origin}/fonts/{fontstack}/{range}.pbf`,
        sprite: `${origin}/sprites/${flavor}`,
        sources: {
          basemap: {
            type: "vector",
            url: `pmtiles://${origin}/tiles/breambay.pmtiles`,
            attribution:
              '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a> · ' +
              '<a href="https://protomaps.com" target="_blank" rel="noopener">Protomaps</a> · ' +
              '<a href="https://www.doc.govt.nz" target="_blank" rel="noopener">DOC</a>',
          },
        },
        layers: basemap,
      },
    });

    // A finger pinches to zoom: the buttons are for a mouse.
    if (!window.matchMedia("(pointer: coarse)").matches) {
      this.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
    }
    this.map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-left");
    // On a phone the credits start folded behind their (i), as MapLibre folds them after a drag:
    // open, they cover the strip of map the panel leaves.
    if (window.matchMedia("(max-width: 859px)").matches) {
      this.map.once("idle", () => {
        const credits = container.querySelector(".maplibregl-ctrl-attrib.maplibregl-compact-show");
        credits?.classList.remove("maplibregl-compact-show");
        credits?.removeAttribute("open");
      });
    }
    this.map.dragRotate.disable();
    this.map.touchZoomRotate.disableRotation();
    this.flow = new FlowLayer(this.map, WIND_LOOK);
    this.flow.setShown(this.wind);
    this.tideFlow = new FlowLayer(this.map, CURRENT_LOOK);
    this.tideFlow.setShown(this.current);
    this.map.on("load", () => {
      this.addOverlays();
      void this.addSeabed();
    });
  }

  /** Where the seabed layers go in the stack: under the basemap's land if it has one. */
  private get underLand(): string {
    return this.map.getLayer(LAND) ? LAND : "reserves-fill";
  }

  /** A CSS custom property from style.css as [r, g, b, a] for painting. */
  private colour = (name: string): Rgba => {
    let rgba = this.colours.get(name);
    if (!rgba) {
      const hex = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      const value = parseInt(hex.slice(1), 16);
      rgba = [(value >> 16) & 255, (value >> 8) & 255, value & 255, 255];
      this.colours.set(name, rgba);
    }
    return rgba;
  };

  /** Answer the map's request for one seabed tile with a picture of it. */
  private async paintTile(url: string): Promise<{ data: ImageBitmap }> {
    const match = /^[a-z]+:\/\/([a-z.]+)\/(\d+)\/(\d+)\/(\d+)/.exec(url);
    if (!match || !this.seabed) throw new Error(`no seabed tile at ${url}`);
    const [layer, which] = match[1].split(".");
    const [z, x, y] = match.slice(2).map(Number);
    // Two picture pixels to a CSS pixel on a dense screen, so nothing is stretched.
    const px = TILE_SIZE * (window.devicePixelRatio > 1.25 ? 2 : 1);
    let image: ImageData;
    if (layer === "snapper" || layer === "veil") {
      if (!this.habitat) throw new Error(`no habitat tile at ${url}`);
      // "snapper.hourly" is the hour the habitat index now holds, laid over its season.
      image =
        layer !== "snapper"
          ? this.habitat.paintVeil(which as Style, z, x, y, px, this.colour)
          : which === "hourly"
            ? this.habitat.paintIndex(this.season, z, x, y, px, this.colour, true)
            : this.habitat.paintIndex(which as Season, z, x, y, px, this.colour);
    } else {
      image = this.seabed.paintTile(layer as Overlay, z, x, y, px, this.colour);
    }
    return { data: await createImageBitmap(image) };
  }

  /** The address of a painted layer's tiles: "depth", "snapper.spring", "veil.kayak". */
  private tiles = (layer: string): string[] => [`${TILE_SCHEME}://${layer}/{z}/{x}/{y}?${this.painted}`];

  /**
   * Show a painted layer, adding it to the map the first time and repainting it if what
   * it shows has changed. `again` repaints it though its name is the same: the hour moved.
   */
  private paintedLayer(id: string, layer: string, opacity: number, again = false): void {
    const map = this.map;
    if (!map.getLayer(id)) {
      map.addSource(id, {
        type: "raster",
        tiles: this.tiles(layer),
        tileSize: TILE_SIZE,
        bounds: this.seabed!.manifest.bounds,
        // One level past the map's closest zoom, so the closest view is painted, not stretched.
        maxzoom: Math.ceil(map.getMaxZoom()) + 1,
      });
      // Under the shaded relief, which is under the contours, which are under the land.
      const above = this.reliefLayers[0] ?? "contours";
      map.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": opacity, "raster-fade-duration": 0 } }, above);
    } else if (again || this.showing.get(id) !== layer) {
      if (again) this.painted++;
      map.getSource<maplibregl.RasterTileSource>(id)?.setTiles(this.tiles(layer));
    }
    this.showing.set(id, layer);
    map.setLayoutProperty(id, "visibility", "visible");
  }

  /** Zoomed in, fetch the 20 m grid, then have the map paint its tiles again from it. */
  private sharpen(): void {
    if (!this.seabed || this.map.getZoom() < DRAWING_FROM_ZOOM) return;
    this.map.off("zoom", this.sharpenOnZoom);
    void this.seabed.loadDrawing().then((ready) => {
      if (!ready) return;
      this.painted++;
      for (const [id, layer] of this.showing) {
        this.map.getSource<maplibregl.RasterTileSource>(id)?.setTiles(this.tiles(layer));
      }
    });
  }

  private sharpenOnZoom = (): void => this.sharpen();

  private async addSeabed(): Promise<void> {
    try {
      this.seabed = await Seabed.load();
    } catch (error) {
      // The conditions and the rest of the map still work without the seabed layers.
      console.error(error);
      return;
    }
    try {
      this.habitat = await Habitat.load(this.seabed.land);
      this.season = this.habitat.seasonNow();
      this.habitat.setHours(this.habitatHours);
    } catch (error) {
      // The seabed layers still work without the habitat index.
      console.error(error);
    }
    try {
      this.boats = await loadJson<BoatsManifest>("/boats/manifest.json");
      if (!this.boats.groups.some((g) => g.id === this.boatGroup)) this.boatGroup = "all";
    } catch (error) {
      // Everything else works without it.
      console.error(error);
    }
    try {
      const aerial = await loadJson<AerialManifest>("/data/aerial.json");
      if (aerial.schema === 1) this.aerial = aerial;
    } catch {
      // No aerial photo on this server: that is one of the ways the site is meant to run.
    }
    if (!this.habitat && this.overlay === "snapper") this.overlay = "depth";
    if (!this.boats && this.overlay === "boats") this.overlay = "depth";
    if (!this.seabed.hasRoughGround && this.overlay === "rough") this.overlay = "depth";
    const map = this.map;
    const css = getComputedStyle(document.documentElement);
    const ink = css.getPropertyValue("--contour").trim() || "#0d366b";
    const surface = css.getPropertyValue("--surface").trim() || "#fcfcfb";
    map.addSource("contours", { type: "geojson", data: `/seabed/${this.seabed.manifest.contours.file}` });
    map.addLayer(
      {
        id: "contours",
        type: "line",
        source: "contours",
        paint: {
          "line-color": ink,
          "line-opacity": 0.55,
          "line-width": ["interpolate", ["linear"], ["zoom"], 9, 0.5, 14, 1.2],
        },
      },
      this.underLand,
    );
    map.addLayer(
      {
        id: "contours-label",
        type: "symbol",
        source: "contours",
        minzoom: 10.5,
        layout: {
          "symbol-placement": "line",
          "symbol-spacing": 320,
          "text-field": ["concat", ["to-string", ["get", "depth"]], " m"],
          "text-font": ["Noto Sans Regular"],
          "text-size": 10,
        },
        paint: { "text-color": ink, "text-halo-color": surface, "text-halo-width": 1.2 },
      },
      this.underLand,
    );
    this.addRelief(this.seabed.manifest.relief?.archives ?? []);
    // Under the zoom buttons on a wide screen; on a phone the top right is the free corner.
    const wide = window.matchMedia("(min-width: 860px)").matches;
    map.addControl(this.layerControl(this.seabed, wide), wide ? "top-left" : "top-right");
    if (this.layersBox && this.fitted) this.setPadding(this.asked, true);
    this.showSeabed();
    map.on("zoom", this.sharpenOnZoom);
    this.sharpen();
  }

  /**
   * The shaded relief: pictures of light and shadow made by scripts/build_relief.py,
   * read from archives on this site through the same protocol as the basemap. They
   * go under the contours, and every painted layer is put under them in turn.
   */
  private addRelief(archives: ReliefArchive[]): void {
    const map = this.map;
    const tileSize = this.seabed?.manifest.relief?.tile_px ?? TILE_SIZE;
    for (const archive of archives) {
      const id = `relief-${archive.key}`;
      map.addSource(id, {
        type: "raster",
        url: `pmtiles://${window.location.origin}${archive.url}?v=${archive.version}`,
        tileSize,
      });
      map.addLayer(
        {
          id,
          type: "raster",
          source: id,
          layout: { visibility: this.relief ? "visible" : "none" },
          paint: { "raster-opacity": RELIEF_OPACITY, "raster-fade-duration": 0 },
        },
        "contours",
      );
      this.reliefLayers.push(id);
    }
  }

  /**
   * The aerial photo (scripts/build_aerial.py, fetched by the server), read from an archive
   * on this site like the relief. It is drawn over the basemap's land and water and under
   * its names, so it also covers whatever colours the water; the depth contours are lifted
   * over it while it shows. It is added the first time it is asked for, so nobody who
   * leaves it off fetches any of it. Its credit is on the map for as long as it is.
   */
  private showPicture(): void {
    const map = this.map;
    const aerial = this.aerial;
    if (!aerial) return;
    if (this.picture && !map.getLayer("aerial")) {
      // The map picks a tile's zoom so that one of its pixels fills one CSS pixel. A screen
      // with two or more real pixels to each CSS pixel would then show a photograph at half
      // the detail it could. Calling the tiles half their size makes the map read one zoom
      // deeper there, so a tile's pixel meets a screen's pixel.
      const dense = window.devicePixelRatio >= 1.5 ? 2 : 1;
      map.addSource("aerial", {
        type: "raster",
        url: `pmtiles://${window.location.origin}${aerial.archive.url}?v=${aerial.archive.version}`,
        tileSize: aerial.archive.tile_px / dense,
      });
      map.addLayer({ id: "aerial", type: "raster", source: "aerial", paint: { "raster-fade-duration": 0 } }, this.labels);
    }
    if (this.picture && !this.pictureCredit) {
      // On the photo, always in view: the map's own list of credits folds away.
      const mark = el("div", "", "maplibregl-ctrl map-credit");
      const link = el("a", aerial.credit);
      link.href = aerial.credit_url;
      link.target = "_blank";
      link.rel = "noopener";
      mark.append(link);
      map.addControl({ onAdd: () => mark, onRemove: () => mark.remove() }, "bottom-left");
      this.pictureCredit = mark;
    }
    if (!map.getLayer("aerial")) return;
    map.setLayoutProperty("aerial", "visibility", this.picture ? "visible" : "none");
    if (this.pictureCredit) this.pictureCredit.hidden = !this.picture;
    // Over the photo while it shows; back under the land, which trims them, when it does not.
    for (const id of ["contours", "contours-label"]) {
      if (map.getLayer(id)) map.moveLayer(id, this.picture ? this.labels : this.underLand);
    }
  }

  /** Show the chosen layer, adding it to the map the first time it is asked for. */
  private showSeabed(): void {
    const map = this.map;
    if (!this.seabed) return;
    const hide = (id: string) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", "none");
    for (const id of OVERLAYS) {
      if (id !== this.overlay) hide(`seabed-${id}`);
    }
    if (this.overlay !== "snapper") {
      hide("seabed-veil");
      hide("shore");
    }
    if (this.overlay !== "boats") {
      hide("boats-fill");
      hide("boats-fixed");
    }
    if (this.overlay !== "planet") {
      hide("planet-fill");
      hide("planet-fixed");
    }
    if (this.planetCredit) this.planetCredit.hidden = this.overlay !== "planet" || !this.planet;
    if (this.overlay === "snapper") void this.showHabitat();
    else if (this.overlay === "boats") this.showBoats();
    else if (this.overlay === "planet") this.showPlanetBoats();
    else if (this.overlay !== "none") this.paintedLayer(`seabed-${this.overlay}`, this.overlay, 0.8);
    for (const id of ["contours", "contours-label"]) {
      map.setLayoutProperty(id, "visibility", this.contours ? "visible" : "none");
    }
    for (const id of this.reliefLayers) {
      map.setLayoutProperty(id, "visibility", this.relief ? "visible" : "none");
    }
    this.showPicture();
  }

  /**
   * Show the habitat index: for the chosen season, or, as the catch forecast, for the hour the
   * panel shows, where the server has published one (on trial). If the hour's file is
   * missing or cannot be read, the season's index is what shows. For kayak and shore
   * fishing the water out of reach is greyed, and for shore fishing the shore itself is
   * drawn as a line of points, each rated by the water a cast can reach.
   */
  private async showHabitat(): Promise<void> {
    const map = this.map;
    const habitat = this.habitat;
    const { hour, habitatBy } = this;
    let season = this.season;
    if (!habitat) return;
    let byHour: Hour | null = null;
    if (habitatBy === "hour" && hour) {
      try {
        byHour = await habitat.hourAt(hour);
      } catch (error) {
        console.error(error); // and the season's index shows
      }
    }
    try {
      if (!byHour) await habitat.loadSeason(season);
    } catch (error) {
      console.error(error);
      return;
    }
    // Another choice was made meanwhile.
    if (this.overlay !== "snapper" || this.season !== season || this.hour !== hour || this.habitatBy !== habitatBy) return;
    const moved = habitat.showHour(byHour);
    if (byHour) {
      season = habitat.seasonShown ?? season;
      this.paintedLayer("seabed-snapper", "snapper.hourly", 0.85, moved);
    } else {
      this.paintedLayer("seabed-snapper", `snapper.${season}`, 0.85);
    }
    this.renderControl();
    if (this.style === "boat") {
      if (map.getLayer("seabed-veil")) map.setLayoutProperty("seabed-veil", "visibility", "none");
    } else {
      this.paintedLayer("seabed-veil", `veil.${this.style}`, 0.78);
    }

    const colours = habitat.manifest.classes.labels.flatMap((_, i) => {
      const [r, g, b] = this.colour(`--habitat-${i + 1}`);
      return [i + 1, `rgb(${r}, ${g}, ${b})`];
    });
    const fill = ["match", ["get", season], ...colours, "rgba(0, 0, 0, 0)"] as unknown as maplibregl.ExpressionSpecification;
    if (!map.getLayer("shore")) {
      const css = getComputedStyle(document.documentElement);
      map.addSource("shore", { type: "geojson", data: `/habitat/${habitat.manifest.reach.shore_points}` });
      map.addLayer(
        {
          id: "shore",
          type: "circle",
          source: "shore",
          paint: {
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 2, 12, 4, 15, 9],
            "circle-color": fill,
            "circle-stroke-color": css.getPropertyValue("--ink").trim() || "#0b0b0b",
            "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 9, 0.3, 13, 1],
          },
        },
        "ramps",
      );
    } else {
      map.setPaintProperty("shore", "circle-color", fill);
    }
    map.setLayoutProperty("shore", "visibility", this.style === "shore" ? "visible" : "none");
  }

  /**
   * Boats seen from space, as 1 km squares coloured by how many boats were seen per 100
   * clear passes in the chosen group of passes. Squares holding something seen on most
   * passes (moorings, rocks) are outlined. Under the relief, like the painted layers.
   */
  private showBoats(): void {
    const map = this.map;
    const boats = this.boats;
    if (!boats) return;
    const colours = boats.bands.labels.flatMap((_, i) => {
      const [r, g, b] = this.colour(`--boats-${i}`);
      return [i, `rgb(${r}, ${g}, ${b})`];
    });
    const fill = ["match", ["get", `${this.boatGroup}_band`], ...colours, "rgba(0, 0, 0, 0)"] as unknown as maplibregl.ExpressionSpecification;
    if (!map.getLayer("boats-fill")) {
      const [r, g, b] = this.colour("--boats-fixed");
      map.addSource("boats", { type: "geojson", data: `/boats/${boats.file}`, attribution: boats.source.licence });
      const above = this.reliefLayers[0] ?? "contours";
      map.addLayer({ id: "boats-fill", type: "fill", source: "boats", paint: { "fill-color": fill, "fill-opacity": BOATS_OPACITY } }, above);
      map.addLayer(
        {
          id: "boats-fixed",
          type: "line",
          source: "boats",
          filter: ["==", ["get", "fixed"], true],
          paint: { "line-color": `rgb(${r}, ${g}, ${b})`, "line-width": ["interpolate", ["linear"], ["zoom"], 9, 1, 13, 2.5] },
        },
        above,
      );
    } else {
      map.setPaintProperty("boats-fill", "fill-color", fill);
    }
    map.setLayoutProperty("boats-fill", "visibility", "visible");
    map.setLayoutProperty("boats-fixed", "visibility", "visible");
  }

  /**
   * Boats in 3 m pictures, as the same 1 km squares, coloured by the boats seen for each
   * clear pass, at rest or under way. A square clear on too few passes is veiled, not
   * coloured. Planet's credit stands in the corner of the map for as long as it shows.
   */
  private showPlanetBoats(): void {
    const map = this.map;
    const doc = this.planet;
    if (!doc) return;
    const rgb = (name: string) => {
      const [r, g, b] = this.colour(name);
      return `rgb(${r}, ${g}, ${b})`;
    };
    const colours = doc.bands.labels.flatMap((_, i) => [i, rgb(`--boats-${i}`)]);
    const fill = ["match", ["get", `${this.planetGroup}_band`], TOO_FEW, rgb("--veil"), ...colours, "rgba(0, 0, 0, 0)"] as unknown as maplibregl.ExpressionSpecification;
    if (!map.getLayer("planet-fill")) {
      map.addSource("planet-boats", { type: "geojson", data: squaresGeoJson(doc) });
      const above = this.reliefLayers[0] ?? "contours";
      map.addLayer({ id: "planet-fill", type: "fill", source: "planet-boats", paint: { "fill-color": fill, "fill-opacity": BOATS_OPACITY } }, above);
      map.addLayer(
        {
          id: "planet-fixed",
          type: "line",
          source: "planet-boats",
          filter: ["==", ["get", "fixed"], true],
          paint: { "line-color": rgb("--boats-fixed"), "line-width": ["interpolate", ["linear"], ["zoom"], 9, 1, 13, 2.5] },
        },
        above,
      );
      // Beside the layer, always in view: the map's own list of credits folds away.
      const mark = el("div", "", "maplibregl-ctrl map-credit");
      mark.append(creditLink(doc));
      map.addControl({ onAdd: () => mark, onRemove: () => mark.remove() }, "bottom-left");
      this.planetCredit = mark;
    } else {
      map.setPaintProperty("planet-fill", "fill-color", fill);
    }
    map.setLayoutProperty("planet-fill", "visibility", "visible");
    map.setLayoutProperty("planet-fixed", "visibility", "visible");
    if (this.planetCredit) this.planetCredit.hidden = false;
  }

  /**
   * The count of boats in 3 m pictures, or null when the server publishes none fit to
   * show. It can arrive before or after the map is ready, and again each time the page
   * refreshes.
   */
  setPlanetBoats(doc: PlanetBoats | null): void {
    // With no count the layer cannot be the one shown. The stored choice is left alone,
    // so the layer comes back with the count.
    const dropped = !doc && this.overlay === "planet";
    if (dropped) this.overlay = this.habitat || !this.seabed ? "snapper" : "depth";
    const same = doc === this.planet || (doc !== null && this.planet !== null && doc.made === this.planet.made);
    if (same && !dropped) return;
    this.planet = doc;
    const source = this.map.getSource("planet-boats") as maplibregl.GeoJSONSource | undefined;
    if (doc && source) {
      source.setData(squaresGeoJson(doc));
      this.planetCredit?.replaceChildren(creditLink(doc));
    }
    if (this.seabed) this.showSeabed();
    this.renderControl();
  }

  /** The style of fishing chosen in the panel: it decides what the habitat layer greys out. */
  setStyle(style: Style): void {
    if (style === this.style) return;
    this.style = style;
    if (this.overlay === "snapper") this.showSeabed();
    this.renderControl();
  }

  /** The forecast wind over the map, or null when there is none fit to show. */
  setWind(field: VectorField | null): void {
    this.flow.setField(field);
    this.renderControl();
  }

  /** Our own finer forecast, for the hours it has; null to draw the public one alone. */
  setFineWind(field: VectorField | null): void {
    this.flow.setFine(field);
    this.renderControl();
  }

  /**
   * The days the catch forecast is published for, or null when there are
   * none. Like the boats, it can arrive before or after the map is ready, and again each
   * time the page refreshes.
   */
  setHabitatHours(hours: HabitatHours | null): void {
    this.habitatHours = hours;
    if (!this.habitat) return;
    this.habitat.setHours(hours);
    if (this.overlay === "snapper" && this.habitatBy === "hour") void this.showHabitat();
    this.renderControl();
  }

  /** The hour the panel is showing, as written in the published files: the wind follows it. */
  setHour(iso: string): void {
    const had = this.flow.available;
    const from = this.flow.source?.id;
    this.flow.setHour(iso);
    if (iso !== this.hour) {
      this.hour = iso;
      void this.loadCurrent();
      if (this.overlay === "snapper" && this.habitatBy === "hour" && this.seabed) void this.showHabitat();
    }
    if (had !== this.flow.available || from !== this.flow.source?.id) this.renderControl();
  }

  /** The tidal currents, or null when there are none. */
  setCurrents(currents: Currents | null): void {
    if (!currents && !this.currents) return;
    if (currents && !currents.differs(this.currents)) return;
    this.currents = currents;
    void this.loadCurrent();
    this.renderControl();
  }

  /** Fetch and draw the current for the hour shown, if it is wanted. */
  private async loadCurrent(): Promise<void> {
    const { currents, hour } = this;
    if (!this.current || !hour) return;
    const was = this.currentState;
    if (was !== "ready") this.currentState = currents ? "loading" : "none";
    let field: VectorField | null = null;
    try {
      field = currents ? await currents.at(hour) : null;
    } catch (error) {
      console.error(error);
    }
    // Another hour was chosen while this one was on its way.
    if (hour !== this.hour || currents !== this.currents) return;
    this.tideFlow.setHour(hour);
    this.tideFlow.setField(field);
    this.currentState = field ? "ready" : "none";
    this.renderControl();
    this.updateCurrentLine();
  }

  /** Keep an open popup's line about the current to the hour and the layer now shown. */
  private updateCurrentLine(): void {
    if (!this.currentLine?.popup.isOpen()) return;
    const { line, at } = this.currentLine;
    line.textContent = this.describeCurrent(at.lng, at.lat);
    line.hidden = !line.textContent;
  }

  /** The current at a place at the hour shown, in words, or "" when it is not being drawn. */
  private describeCurrent(lon: number, lat: number): string {
    const at = this.current && this.tideFlow.available ? this.tideFlow.sample(lon, lat) : null;
    if (!at) return "";
    const speed = Math.hypot(at[0], at[1]);
    if (speed < 0.05) return "Tidal current: next to none at the hour shown";
    const towards = ((Math.atan2(at[0], at[1]) * 180) / Math.PI + 360) % 360;
    return `Tidal current: ${speed.toFixed(1)} kn towards ${compass(towards)} at the hour shown`;
  }

  /**
   * The layer picker, in three groups: what colours the water (with a row of buttons for
   * the choice within it), what moves over the map, and what else is laid on. Each says in
   * a line what it shows and links to the How it works page for the rest. On a wide screen
   * it is a box under the zoom buttons; on a phone, a button that opens it as a sheet.
   */
  private layerControl(seabed: Seabed, wide: boolean): maplibregl.IControl {
    const { manifest } = seabed;
    const body = el("div", "", "layers-body");
    const key = el("ul", "", "layers-key");
    const note = el("p", "", "layers-note");
    const streakKey = el("ul", "", "layers-key layers-wind");
    const streakNote = el("p", "", "layers-note");
    const extraNote = el("p", "", "layers-note");
    /** What is showing, in a few words: the box's heading, or the phone's button. */
    const title = el("span", "", "layers-title");

    const more = (anchor: string): HTMLAnchorElement => {
      const link = el("a", "More ›");
      link.href = `${METHODS}${anchor}`;
      return link;
    };
    const trial = (): HTMLElement => el("span", "on trial", "trial");
    const swatch = (name: string, label: string, wideItem = false): HTMLElement => {
      const item = el("li", label, wideItem ? "wide" : "");
      const chip = el("i");
      chip.style.background = `var(${name})`;
      item.prepend(chip);
      return item;
    };
    const outline = (label: string): HTMLElement => {
      const item = el("li", label, "wide");
      const mark = el("i", "", "layers-outline");
      mark.style.borderColor = "var(--boats-fixed)";
      item.prepend(mark);
      return item;
    };
    /** A row of buttons for one choice: as many columns as buttons. */
    const row = <T extends string>(label: string, items: { id: T; label: string }[], pick: (id: T) => void): HTMLElement => {
      const group = el("div", "", "layers-seasons");
      group.setAttribute("role", "group");
      group.setAttribute("aria-label", label);
      for (const item of items) {
        const button = el("button", item.label);
        button.type = "button";
        button.dataset.id = item.id;
        button.addEventListener("click", () => {
          pick(item.id);
          render();
        });
        group.append(button);
      }
      return group;
    };
    const press = (group: HTMLElement, id: string): void => {
      for (const button of group.children) button.setAttribute("aria-pressed", String((button as HTMLElement).dataset.id === id));
    };
    const choose = (overlay: OverlayChoice): void => {
      this.overlay = overlay;
      store("overlay", overlay);
      const group = groupOf(overlay);
      if (group === "seabed") this.seabedView = overlay as Overlay;
      if (group === "boats") this.boatsFrom = overlay as "boats" | "planet";
      this.showSeabed();
    };

    // ------------------------------------------------ colour the water
    const water = el("fieldset", "", "layers-water");
    water.append(el("legend", "Colour the water", "layers-head"));
    const waterGroups: { id: WaterGroup; label: string }[] = [
      { id: "snapper", label: "Snapper" },
      { id: "seabed", label: "Seabed" },
      { id: "boats", label: "Boats" },
      { id: "none", label: "None" },
    ];
    const waterRows = new Map<WaterGroup, HTMLElement>();
    for (const { id, label } of waterGroups) {
      if (id === "snapper" && !this.habitat) continue;
      const input = el("input");
      input.type = "radio";
      input.name = "water";
      input.value = id;
      input.addEventListener("change", () => {
        if (id === "seabed") choose(this.seabedView === "rough" && !seabed.hasRoughGround ? "depth" : this.seabedView);
        else if (id === "boats") choose((this.boatsFrom === "planet" && this.planet) || !this.boats ? "planet" : "boats");
        else choose(id);
        render();
      });
      const line = el("label");
      line.append(input, label);
      waterRows.set(id, line);
      water.append(line);
    }
    const habitatBy = row("The season's index, or the hour's", HABITAT_BY, (id) => {
      this.habitatBy = id;
      store("habitatBy", id);
      this.showSeabed();
    });
    const seasons = row("Season", SEASONS, (id) => {
      this.season = id;
      this.showSeabed();
    });
    const views = row(
      "What about the seabed",
      SEABED_VIEWS.filter((view) => view.id !== "rough" || seabed.hasRoughGround),
      (id) => choose(id),
    );
    const from = row(
      "Which count",
      [
        { id: "boats" as const, label: "Since 2017" },
        { id: "planet" as const, label: "3 m pictures" },
      ],
      (id) => choose(id),
    );
    const passes = row("Which passes", BOAT_GROUPS, (id) => {
      this.boatGroup = id;
      store("boatGroup", id);
      this.showSeabed();
    });
    const states = row(
      "Which boats",
      [
        { id: "rest" as PlanetBoatGroup, label: "At rest" },
        { id: "under_way" as PlanetBoatGroup, label: "Under way" },
      ],
      (id) => {
        this.planetGroup = id;
        store("planetGroup", id);
        this.showSeabed();
      },
    );
    water.append(habitatBy, seasons, views, from, passes, states, key, note);

    // ------------------------------------------------ moving streaks
    const streaks = el("div", "", "layers-group");
    const streakRow = row(
      "Moving streaks",
      [
        { id: "wind" as Streaks, label: "Wind" },
        { id: "tide" as Streaks, label: "Tide" },
        { id: "off" as Streaks, label: "Off" },
      ],
      (id) => {
        this.wind = id === "wind";
        store("wind", this.wind ? "on" : "off");
        this.flow.setShown(this.wind);
        const current = id === "tide";
        this.current = current;
        store("current", current ? "on" : "off");
        this.tideFlow.setShown(current);
        if (current) void this.loadCurrent();
        else this.updateCurrentLine();
      },
    );
    streaks.append(el("p", "Moving streaks", "layers-head"), streakRow, streakKey, streakNote);

    // ------------------------------------------------ also show
    const extras = el("div", "", "layers-group");
    const check = (label: (string | Node)[], on: boolean, change: (on: boolean) => void): HTMLElement => {
      const input = el("input");
      input.type = "checkbox";
      input.checked = on;
      input.addEventListener("change", () => {
        change(input.checked);
        render();
      });
      const line = el("label");
      line.append(input, ...label);
      return line;
    };
    extras.append(
      el("p", "Also show", "layers-head"),
      check(["Depth contours"], this.contours, (on) => {
        this.contours = on;
        store("contours", on ? "on" : "off");
        this.showSeabed();
      }),
    );
    if (this.reliefLayers.length) {
      extras.append(
        check(["Seabed relief"], this.relief, (on) => {
          this.relief = on;
          store("relief", on ? "on" : "off");
          this.showSeabed();
        }),
      );
    }
    if (this.aerial) {
      extras.append(
        check(["Aerial photo ", trial()], this.picture, (on) => {
          this.picture = on;
          store("aerial", on ? "on" : "off");
          this.showPicture();
        }),
      );
    }
    extras.append(extraNote);
    body.append(water, streaks, extras);

    const render = (): void => {
      const group = groupOf(this.overlay);
      for (const input of water.querySelectorAll<HTMLInputElement>("input[name=water]")) input.checked = input.value === group;
      waterRows.get("boats")!.hidden = !this.boats && !this.planet;
      // The hour's index is offered while the server publishes one, and shown where it reaches this hour.
      const offered = this.overlay === "snapper" && !!this.habitat?.hourly && !!this.habitatHours && !!this.habitat.dayOf(this.hour);
      const hourShown = offered && this.habitatBy === "hour" ? (this.habitat?.hourShown ?? null) : null;
      habitatBy.hidden = !offered;
      press(habitatBy, this.habitatBy);
      seasons.hidden = group !== "snapper" || hourShown !== null;
      press(seasons, this.season);
      views.hidden = group !== "seabed";
      press(views, this.overlay);
      from.hidden = group !== "boats" || !this.boats || !this.planet;
      press(from, this.overlay);
      passes.hidden = this.overlay !== "boats";
      press(passes, this.boatGroup);
      states.hidden = this.overlay !== "planet" || !this.planet;
      press(states, this.planetGroup);

      const view = SEABED_VIEWS.find((v) => v.id === this.overlay);
      const boatGroup = this.boats?.groups.find((g) => g.id === this.boatGroup);
      title.textContent =
        group === "none"
          ? "Map layers"
          : group === "snapper"
            ? `Snapper: ${hourShown ? whenOf(hourShown) : this.season}`
            : group === "seabed"
              ? `Seabed: ${(view?.label ?? "").toLowerCase()}`
              : this.overlay === "planet"
                ? `Boats: ${this.planetGroup === "rest" ? "at rest" : "under way"}`
                : `Boats: ${(boatGroup?.label ?? "all").toLowerCase()}`;

      key.replaceChildren();
      if (this.overlay === "snapper" && this.habitat) {
        const { classes, reach, species } = this.habitat.manifest;
        key.append(...classes.labels.map((label, i) => swatch(`--habitat-${i + 1}`, label)).reverse());
        const limit = reach.within_m_of_mainland_shore[this.style];
        if (this.style === "kayak" && limit != null) {
          key.append(swatch("--veil", `Greyed: over ${limit / 1000} km from shore, beyond a kayak`, true));
        } else if (this.style === "shore") {
          key.append(swatch("--veil", "Greyed: beyond a cast. Dots on the shore: the water in reach", true));
        }
        note.replaceChildren(
          ...(hourShown
            ? [trial(), ` Where snapper are more likely to be caught, ${whenOf(hourShown)}: the season's ranking with the tide, the wind against it and the water temperature laid over it. A ranking, not a chance of a catch. `, more("#hourly")]
            : [
                offered && this.habitatBy === "hour" ? "The hour's forecast is not to hand, so this is the season's. " : "",
                `Where the seabed suits ${species.name.toLowerCase()} in ${this.season}, ranked within the bay. `,
                more(""),
              ]),
        );
      } else if (this.overlay === "boats" && this.boats && boatGroup) {
        const boats = this.boats;
        key.append(...boats.bands.labels.map((label, i) => swatch(`--boats-${i}`, label)).reverse(), outline("Outlined: moorings, rocks or buoys"));
        note.replaceChildren(
          trial(),
          ` Boats seen by Sentinel-2 at about 11:25 on ${boatGroup.passes} clear days since ${boats.first_pass.slice(0, 4)}. Where boats were, not where fish are. `,
          more("#boats"),
        );
      } else if (this.overlay === "planet" && this.planet) {
        const doc = this.planet;
        key.append(...doc.bands.labels.map((label, i) => swatch(`--boats-${i}`, label)).reverse(), swatch("--veil", doc.bands.too_few, true), outline("Outlined: moorings, rocks or buoys"));
        note.replaceChildren(
          trial(),
          ` Boats ${this.planetGroup === "rest" ? "at rest" : "under way"} in 3 m pictures of ${doc.passes.length} recent days. Where boats were, not where fish are. `,
          more("#planet-boats"),
        );
      } else if (this.overlay === "depth") {
        key.append(...DEPTH_BANDS.map((band, i) => swatch(`--depth-${i}`, band.label)));
        note.replaceChildren("Depth at the lowest tides. Tap the water for more. ", more("#seabed"));
      } else if (this.overlay === "quality") {
        key.append(...manifest.quality.filter((q) => q.cells > 0).map((q) => swatch(`--quality-${q.key}`, q.label, true)));
        note.replaceChildren("Where each depth comes from, and so how far to trust it. ", more("#seabed"));
      } else if (this.overlay === "bottom") {
        const seen = new Set<string>();
        for (const cls of manifest.layers.bottom.classes) {
          const name = BOTTOM_COLOUR[cls.key];
          if (!name || !cls.cells) continue;
          // Shell and gravel share a colour, so they share a line of the key.
          if (seen.has(name)) continue;
          seen.add(name);
          key.append(swatch(name, name === "--bottom-coarse" ? "Shell or gravel" : cls.label));
        }
        note.replaceChildren("From charts and a coarse habitat map. Uncoloured water is not mapped. ", more("#seabed"));
      } else if (this.overlay === "rough" && manifest.layers.fine_roughness) {
        const { bands_m: bands } = manifest.layers.fine_roughness;
        const metres = (value: number) => value.toFixed(2);
        key.append(
          swatch("--rough-0", `Under ${metres(bands[0])} m`),
          ...bands.slice(1).map((upTo, i) => swatch(`--rough-${i + 1}`, `${metres(bands[i])}–${metres(upTo)} m`)),
          swatch(`--rough-${bands.length}`, `Over ${metres(bands[bands.length - 1])} m`),
        );
        note.replaceChildren("How uneven the bottom is over 10 m, where LiDAR reached: a hint of reef. ", more("#seabed"));
      } else {
        note.replaceChildren("Tap the water for depth and bottom type.");
      }
      key.hidden = !key.childElementCount;

      press(streakRow, this.wind ? "wind" : this.current ? "tide" : "off");
      streakKey.replaceChildren();
      streakNote.hidden = !this.wind && !this.current;
      if (this.wind) {
        if (!this.flow.available) {
          streakNote.replaceChildren("No wind forecast to draw for this hour.");
        } else {
          streakKey.append(...flowKey(WIND_LOOK));
          const source = this.flow.source;
          const cell = this.flow.cellKm;
          streakNote.replaceChildren(
            ...(source?.model_km != null
              ? [trial(), ` Our own forecast for the hour in the panel, in ${source.model_km} km squares. `]
              : [`Forecast wind for the hour in the panel${cell ? `, in squares about ${Math.round(cell[0])} by ${Math.round(cell[1])} km` : ""}. `]),
            more("#wind"),
          );
        }
      } else if (this.current) {
        if (this.currentState === "ready") {
          streakKey.append(...flowKey(CURRENT_LOOK));
          streakNote.replaceChildren(trial(), " The tide's current for the hour in the panel, from our own model. Not for navigation. ", more("#currents"));
        } else {
          streakNote.replaceChildren(this.currentState === "loading" ? "Fetching the current for this day." : "No current to draw for this hour.");
        }
      }
      streakKey.hidden = !streakKey.childElementCount;

      const aerial = this.aerial;
      extraNote.hidden = !this.picture || !aerial;
      if (aerial && this.picture) {
        const [first, last] = aerial.flown.map((day) => fmtMonth(Date.parse(day)));
        extraNote.replaceChildren(`Photo flown ${first} to ${last}: the shore and islands only. `, more("#photo"));
      }
    };

    // ------------------------------------------------ where it sits
    if (wide) {
      const box = el("details", "", "maplibregl-ctrl layers");
      // Open, with its key showing, only where there is room beside the zone markers.
      const roomy = window.matchMedia("(min-width: 1200px)");
      box.open = roomy.matches;
      const summary = el("summary");
      summary.append(title);
      box.append(summary, body);
      // Where it covers the map, a tap on the map puts it away.
      this.map.on("click", () => {
        if (!roomy.matches) box.open = false;
      });
      // Where it stays open, the bay is fitted beside it rather than under it.
      box.addEventListener("toggle", () => {
        if (roomy.matches && this.fitted) this.setPadding(this.asked);
      });
      this.layersBox = roomy.matches ? box : null;
      this.renderControl = render;
      render();
      return { onAdd: () => box, onRemove: () => box.remove() };
    }

    const button = el("button", "", "maplibregl-ctrl layers-button");
    button.type = "button";
    button.setAttribute("aria-controls", "layers-sheet");
    button.setAttribute("aria-expanded", "false");
    const icon = el("span", "", "layers-icon");
    icon.setAttribute("aria-hidden", "true");
    button.append(icon, title);
    const sheet = el("section", "", "layers-sheet");
    sheet.id = "layers-sheet";
    sheet.setAttribute("aria-label", "Map layers");
    sheet.hidden = true;
    const head = el("div", "", "layers-sheet-head");
    const close = el("button", "×", "layers-close");
    close.type = "button";
    close.setAttribute("aria-label", "Close the map layers");
    head.append(el("h2", "Map layers"), close);
    sheet.append(head, body);
    document.body.append(sheet);
    const show = (open: boolean): void => {
      sheet.hidden = !open;
      button.setAttribute("aria-expanded", String(open));
      if (open) close.focus({ preventScroll: true });
    };
    button.addEventListener("click", () => show(sheet.hidden));
    close.addEventListener("click", () => {
      show(false);
      button.focus({ preventScroll: true });
    });
    // A tap on the map while the sheet is open only puts it away: the popup handler asks.
    this.closeLayers = () => {
      if (sheet.hidden) return false;
      show(false);
      return true;
    };
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !sheet.hidden) show(false);
    });
    this.renderControl = render;
    render();
    return { onAdd: () => button, onRemove: () => button.remove() };
  }

  private addOverlays(): void {
    const css = getComputedStyle(document.documentElement);
    const poor = css.getPropertyValue("--poor").trim() || "#d03b3b";
    const surface = css.getPropertyValue("--surface").trim() || "#fcfcfb";
    const ink = css.getPropertyValue("--ink").trim() || "#0b0b0b";
    const map = this.map;

    map.addSource("reserves", { type: "geojson", data: "/layers/reserves.geojson" });
    map.addLayer({
      id: "reserves-fill",
      type: "fill",
      source: "reserves",
      paint: { "fill-color": poor, "fill-opacity": 0.28 },
    });
    map.addLayer({
      id: "reserves-line",
      type: "line",
      source: "reserves",
      paint: { "line-color": poor, "line-width": 2 },
    });
    map.addLayer({
      id: "reserves-label",
      type: "symbol",
      source: "reserves",
      minzoom: 10.5,
      layout: {
        "text-field": "No-take reserve",
        "text-font": ["Noto Sans Medium"],
        "text-size": 11,
        "text-offset": [0, 1.2],
      },
      paint: { "text-color": ink, "text-halo-color": surface, "text-halo-width": 1.5 },
    });

    map.addSource("ramps", { type: "geojson", data: "/layers/ramps.geojson" });
    map.addLayer({
      id: "ramps",
      type: "circle",
      source: "ramps",
      minzoom: 9.5,
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 9.5, 2.5, 13, 5],
        "circle-color": surface,
        "circle-stroke-color": ink,
        "circle-stroke-width": 1.5,
      },
    });

    // One tap, one popup: a boat ramp if that is what was tapped, otherwise what is
    // known about the seabed there, with the reserve rule first inside the reserve.
    map.on("click", (event) => {
      if (this.closeLayers()) return;
      const hits = map.queryRenderedFeatures(event.point, { layers: ["ramps", "reserves-fill"] });
      const named = (layer: string) => hits.find((f) => f.layer.id === layer)?.properties?.name as string | undefined;
      // Open the popup towards the middle of the map that is not under the panel, and
      // fix that side, so it does not flip over while reveal() slides the map.
      const { top, bottom } = this.padding;
      const middle = (top + map.getContainer().clientHeight - bottom) / 2;
      const anchor = event.point.y > middle ? "bottom" : "top";
      const popup = new maplibregl.Popup({ closeButton: false, maxWidth: "280px", anchor }).setLngLat(event.lngLat);
      const ramp = named("ramps");
      if (ramp !== undefined) {
        popup.setText(`${ramp} (from OpenStreetMap; check access before you tow)`).addTo(map);
        return;
      }
      const reserve = named("reserves-fill");
      // The seabed is read only where the map shows water: a tap on the land says nothing.
      const drawn = map.getLayer(LAND) ? map.queryRenderedFeatures(event.point, { layers: [LAND, "water"] }) : [];
      const onLand = drawn.length > 0 && !drawn.some((f) => f.layer.id === "water");
      const spot = onLand ? null : this.seabed?.inspect(event.lngLat.lng, event.lngLat.lat);
      if (reserve === undefined && !spot) return;
      const content = el("div");
      if (reserve !== undefined) {
        content.append(el("p", `${reserve}: no-take. All fishing is prohibited here.`, "spot-rule"));
      }
      const habitat = this.overlay === "snapper" ? this.habitat : null;
      const rating = el("div");
      if (spot && this.overlay === "boats" && this.boats && map.getLayer("boats-fill")) {
        const square = map.queryRenderedFeatures(event.point, { layers: ["boats-fill"] })[0];
        if (square?.properties) content.append(describeBoats(square.properties, this.boats));
      }
      if (spot && this.overlay === "planet" && this.planet && map.getLayer("planet-fill")) {
        const square = map.queryRenderedFeatures(event.point, { layers: ["planet-fill"] })[0];
        const said = square?.properties ? describeSquare(this.planet, Number(square.properties.i), METHODS) : null;
        if (said) content.append(said);
      }
      const line = el("p", "", "spot-current");
      this.currentLine = { popup, line, at: event.lngLat };
      if (!onLand) content.append(line);
      if (spot) content.append(rating, describeSpot(spot, this.seabed?.manifest.layers.fine_roughness?.reading));
      popup.setDOMContent(content).addTo(map);
      this.updateCurrentLine();
      // Once it has been laid out, so its real size and place are known.
      requestAnimationFrame(() => this.reveal(popup));
      if (spot && habitat && this.seabed) {
        const cell = this.seabed.cellAt(event.lngLat.lng, event.lngLat.lat);
        const asked = this.habitatBy === "hour" && habitat.hourShown ? habitat.inspectHour(cell) : habitat.inspect(cell, this.season);
        void asked.then((point) => {
          if (!point || !popup.isOpen()) return;
          rating.append(describeHabitat(point, habitat, this.style));
          requestAnimationFrame(() => this.reveal(popup));
        });
      }
    });
    map.on("mouseenter", "ramps", () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", "ramps", () => (map.getCanvas().style.cursor = ""));
  }

  /** Shift the map just far enough that a popup is not hidden under the panel or the top bar.
      In one step: an eased move can be cut short by the next camera change. */
  private reveal(popup: maplibregl.Popup): void {
    const box = popup.getElement()?.getBoundingClientRect();
    if (!box) return;
    const view = this.map.getContainer().getBoundingClientRect();
    const { right, bottom, left } = this.padding;
    // Nor under the phone's Layers button, which hangs below the top bar.
    const button = this.map.getContainer().querySelector(".layers-button")?.getBoundingClientRect();
    const top = Math.max(this.padding.top, button ? button.bottom - view.top + 8 : 0);
    const dx = Math.max(0, box.right - (view.right - right)) || Math.min(0, box.left - (view.left + left));
    const dy = Math.max(0, box.bottom - (view.bottom - bottom)) || Math.min(0, box.top - (view.top + top));
    if (dx || dy) this.map.panBy([dx, dy], { duration: 0 });
  }

  /** Keep the bay centred in the part of the map the panel does not cover. */
  setPadding(asked: { top: number; right: number; bottom: number; left: number }, refit = false): void {
    this.asked = asked;
    const box = this.layersBox;
    const beside = box?.open && box.isConnected ? box.getBoundingClientRect().right + 16 : 0;
    const padding = { ...asked, left: Math.max(asked.left, beside) };
    this.padding = padding;
    if (this.fitted && !refit) {
      this.map.easeTo({ padding, duration: 250 });
      // The move can push an open popup under the top bar or the panel: bring it back.
      this.map.once("moveend", () => {
        const popup = this.currentLine?.popup;
        if (popup?.isOpen()) this.reveal(popup);
      });
      return;
    }
    this.fitted = true;
    this.map.fitBounds(BAY, { padding, animate: false });
  }

  setZones(zones: ZoneMarker[], selectedId: string): void {
    for (const zone of zones) {
      let entry = this.markers.get(zone.id);
      if (!entry) {
        const element = document.createElement("button");
        element.type = "button";
        element.className = "zone-marker";
        element.addEventListener("click", (event) => {
          event.stopPropagation();
          this.onZone(zone.id);
        });
        const marker = new maplibregl.Marker({ element, anchor: "center" })
          .setLngLat([zone.lon, zone.lat])
          .addTo(this.map);
        entry = { marker, element };
        this.markers.set(zone.id, entry);
      }
      const cls = comfortClass(zone.value);
      entry.element.dataset.rating = cls.css;
      entry.element.setAttribute("aria-pressed", String(zone.id === selectedId));
      entry.element.setAttribute("aria-label", `${zone.label}: ${cls.label}. Show conditions.`);
      entry.element.innerHTML = `<span class="zone-symbol" aria-hidden="true">${cls.symbol}</span><span class="zone-label">${zone.label}</span>`;
    }
  }
}
