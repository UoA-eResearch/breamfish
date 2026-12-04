// Boats counted in 3 m PlanetScope pictures by a monthly job on our own cluster: what the
// map draws and says of them. Every figure is as published in /data/boats_planet.json;
// nothing is worked out here but which words go round it. On trial, and credited to
// Planet wherever it shows. It is where boats were when a satellite passed, not where
// fish are.

import type { PlanetBoatGroup, PlanetBoats } from "./data";

/** The name of the source in status.json. The file is asked for only when it is listed. */
export const PLANET_BOATS_SOURCE = "cluster_boats";
export const PLANET_BOATS_URL = "/data/boats_planet.json";
/** The band given to a square that was clear on too few passes to say anything. */
export const TOO_FEW = -1;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, text = "", className = ""): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;
const day = (iso: string): string =>
  new Intl.DateTimeFormat("en-NZ", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(Date.parse(`${iso}T00:00:00Z`));

/** Whether a fetched document is one this page can draw, and is not too old to show. */
export function usable(doc: PlanetBoats | null, now = Date.now()): doc is PlanetBoats {
  if (!doc || doc.schema !== 1 || !Array.isArray(doc.squares) || !Array.isArray(doc.passes) || !doc.passes.length) return false;
  const until = Date.parse(doc.show_until);
  return Number.isFinite(until) && now < until;
}

/** The squares as GeoJSON, with the bands the map colours them by. */
export interface SquareCollection {
  type: "FeatureCollection";
  features: {
    type: "Feature";
    id: number;
    geometry: { type: "Polygon"; coordinates: [number, number][][] };
    properties: { i: number; fixed: boolean; rest_band: number; under_way_band: number };
  }[];
}

/** The squares as the map wants them. A square's number is its place in the document. */
export function squaresGeoJson(doc: PlanetBoats): SquareCollection {
  return {
    type: "FeatureCollection",
    features: doc.squares.map((square, i) => ({
      type: "Feature",
      id: i,
      geometry: { type: "Polygon", coordinates: [[...square.ring, square.ring[0]]] },
      properties: {
        i,
        fixed: square.fixed,
        rest_band: square.rest_band ?? TOO_FEW,
        under_way_band: square.under_way_band ?? TOO_FEW,
      },
    })),
  };
}

/** Planet's credit as a link, for the corner of the map and the note under the layer. */
export function creditLink(doc: PlanetBoats): HTMLAnchorElement {
  const link = el("a", doc.credit);
  link.href = doc.credit_url;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

/** What the count says about a tapped 1 km square. Every figure is as published. */
export function describeSquare(doc: PlanetBoats, index: number, methods: string): HTMLElement | null {
  const square = doc.squares[index];
  if (!square) return null;
  const box = el("div", "", "spot spot-boats");
  const head = el("p", "", "spot-depth");
  head.append(
    el("strong", `${square.rest} at rest, ${square.under_way} under way`),
    ` in ${plural(square.seen, "clear pass", "clear passes")} over this ${doc.square_m / 1000} km square`,
  );
  box.append(head);
  if (square.seen < doc.min_passes) box.append(el("p", `${doc.bands.too_few}.`, "spot-note"));
  const rows = el("dl");
  doc.stages.forEach((stage, n) => {
    const seen = square.by_stage.seen[n];
    const said = seen ? `${square.by_stage.rest[n]} at rest, ${square.by_stage.under_way[n]} under way in ${plural(seen, "pass", "passes")}` : "not seen";
    rows.append(el("dt", stage.label), el("dd", said));
  });
  box.append(rows);
  if (square.fixed) {
    box.append(el("p", "The Sentinel-2 count marks something fixed in this square: moorings, a rock or a buoy.", "spot-note"));
  }
  const link = el("a", "How this is counted");
  link.href = `${methods}#planet-boats`;
  const note = el("p", "", "spot-note");
  note.append(`On trial. PlanetScope pictures, ${day(doc.first_pass)} to ${day(doc.last_pass)}. Where boats were, not where fish are. `, link, ".");
  box.append(note);
  return box;
}

/** The words under the layer's key. */
export function describeLayer(doc: PlanetBoats, group: PlanetBoatGroup, methods: string): (Node | string)[] {
  const chosen = doc.groups.find((g) => g.id === group);
  const { check } = doc;
  const link = el("a", "How it is counted");
  link.href = `${methods}#planet-boats`;
  const passes = plural(doc.passes.length, "pass", "passes");
  return [
    `${doc.on_trial ? "On trial. " : ""}Boats ${chosen?.label.toLowerCase() ?? ""} in 3 m satellite pictures of ${passes}, ${day(doc.first_pass)} to ${day(doc.last_pass)}: ${chosen?.boats_per_pass ?? "?"} a pass. ${doc.note} Checked only by the eye of the assistant that wrote the count: ${check.boats} of ${check.kept} kept were boats. `,
    link,
    ". ",
    creditLink(doc),
    ".",
  ];
}

/** The section of the methods page. */
export function describeMethod(doc: PlanetBoats): Node[] {
  const { check } = doc;
  const intro = el("p");
  intro.append(
    el("strong", doc.on_trial ? "On trial. " : ""),
    `A third map layer shows boats counted in satellite pictures about 3 m to a pixel, from ${day(doc.first_pass)} to ${day(doc.last_pass)}, in ${doc.square_m / 1000} km squares, at rest and under way, by the stage of the tide. ${doc.note} A job on our own computer orders a few days of pictures each month and counts them; it last ran on ${day(doc.made.slice(0, 10))}.`,
  );
  const table = el("table");
  const head = el("tr");
  for (const title of ["Pass", "Tide at Marsden Point", "Clear", "Squares seen", "At rest", "Under way"]) {
    const th = el("th", title);
    th.scope = "col";
    head.append(th);
  }
  const body = el("tbody");
  const stages = new Map(doc.stages.map((s) => [s.id, s.label]));
  for (const pass of doc.passes) {
    const row = el("tr");
    const th = el("th", `${day(pass.day)}${pass.weekend ? ", weekend or holiday" : ""}`);
    th.scope = "row";
    row.append(
      th,
      el("td", `${stages.get(pass.stage) ?? pass.stage}, ${pass.height_m} m`),
      el("td", `${pass.clear}%`),
      el("td", String(pass.squares_seen)),
      el("td", String(pass.rest)),
      el("td", String(pass.under_way)),
    );
    body.append(row);
  }
  const thead = el("thead");
  thead.append(head);
  table.append(thead, body);
  const wrap = el("div", "", "doc-table");
  wrap.append(table);
  const limits = el("ul");
  limits.append(...doc.limits.map((text) => el("li", text)));
  const from = el("p");
  const small = el("small");
  small.append(creditLink(doc), `. ${doc.citation} ${doc.source.name}. ${doc.source.licence}`);
  from.append(small);
  return [
    el("h2", `${doc.label}`),
    intro,
    el("p", doc.how),
    wrap,
    el("h3", "How well it finds boats"),
    el(
      "p",
      `Of ${check.kept} spots the rules kept, ${check.boats} were boats, ${check.not_boats} were not and ${check.cannot_tell} could not be told. ${check.note} Judged by ${check.judged_by}`,
    ),
    el("h3", "What it cannot tell you"),
    limits,
    from,
  ];
}
