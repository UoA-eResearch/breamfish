// The How it works page. The comfort ratings' limits come from /data/conditions.json
// and the depth sources from the seabed manifest; the rest of this comment is the habitat
// index. What it is built from, the evidence each
// part leans on, how it tests against real records, and its limits. Every
// number and every sentence about the index comes from /habitat/manifest.json,
// which scripts/build_habitat.py writes from the species file; this page lays
// it out and works nothing out itself. The boat count below it is laid out the
// same way from /boats/manifest.json (scripts/build_boats.py), and the tidal
// currents from /data/currents.json (scripts/currents/check.py). The habitat and
// conditions index, on trial, is the manifest's "hourly" entry, with the days the
// server has published (/data/habitat_hours.json).

import "./style.css";
import { STYLES } from "./comfort";
import { loadJson, type BoatsManifest, type Conditions, type CurrentsIndex, type Curve, type HabitatFactor, type HabitatHours, type HabitatManifest, type HourlyCurve, type HourlyFactor, type PlanetBoats, type Season, type SeabedManifest, type Status, type ValidationGroup } from "./data";
import { fmtDay } from "./time";
import { PLANET_BOATS_SOURCE, PLANET_BOATS_URL, describeMethod, usable } from "./planetboats";

type Child = Node | string;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, ...children: Child[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.append(...children);
  return node;
}

/**
 * The page fills in as each file arrives, which moves what is below. Until the reader
 * scrolls, keep the section the address named in view.
 */
let readerMoved = false;
for (const event of ["wheel", "touchstart", "keydown"]) window.addEventListener(event, () => (readerMoved = true), { once: true, passive: true });
function settle(): void {
  if (readerMoved || !window.location.hash) return;
  document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
}

const capital = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);
const share = (part: number, whole: number): string => `${Math.round((100 * part) / whole)}%`;

function table(head: string[], rows: Child[][], caption = ""): HTMLElement {
  const wrap = el("div");
  wrap.className = "doc-table";
  const body = el("tbody", ...rows.map((cells) => el("tr", ...cells.map((cell, i) => (i === 0 ? el("th", cell) : el("td", cell))))));
  const t = el("table", el("thead", el("tr", ...head.map((h) => el("th", h)))), body);
  if (caption) t.prepend(el("caption", caption));
  for (const th of t.querySelectorAll("thead th")) th.setAttribute("scope", "col");
  for (const th of t.querySelectorAll("tbody th")) th.setAttribute("scope", "row");
  wrap.append(t);
  return wrap;
}

/** A curve as two rows: the value, and how well it suits (0 to 1), or whatever else `gives` names. */
function curveTable(points: Curve, unit: string, what: string, caption: string, gives = "Suits"): HTMLElement {
  const wrap = el("div");
  wrap.className = "doc-table";
  const row = (label: string, cells: string[]) => {
    const th = el("th", label);
    th.setAttribute("scope", "row");
    return el("tr", th, ...cells.map((c) => el("td", c)));
  };
  const t = el(
    "table",
    el("caption", caption),
    el(
      "tbody",
      row(`${what} (${unit})`, points.map(([value], i) => (i === points.length - 1 ? `${value} and over` : String(value)))),
      row(gives, points.map(([, suits]) => suits.toFixed(2).replace(/0$/, ""))),
    ),
  );
  wrap.append(t);
  return wrap;
}

function factorSection(factor: HabitatFactor, manifest: HabitatManifest): HTMLElement {
  const section = el("section", el("h3", factor.label));
  if (factor.confidence) section.append(el("p", el("strong", "How sure: "), factor.confidence, "."));
  const said = (label: string, text?: string) => text && section.append(el("p", el("strong", `${label} `), text.trim()));

  if (factor.curve) {
    for (const season of Object.keys(manifest.seasons) as Season[]) {
      const curve = factor.curve[season];
      section.append(curveTable(curve.points, factor.unit ?? "", factor.label, capital(season)));
      said("What is published:", curve.basis);
      said("What was decided here:", curve.judgement);
    }
  } else if (factor.points) {
    section.append(curveTable(factor.points, factor.unit ?? "", factor.label, "All year"));
    said("What is published:", factor.basis);
    said("What was decided here:", factor.judgement);
  } else if (factor.scores) {
    const keys = Object.keys(factor.scores).sort((a, b) => factor.scores![b] - factor.scores![a]);
    section.append(
      table(
        ["Bottom", "Suits", "Why"],
        keys.map((key) => [factor.class_labels?.[key] ?? key, factor.scores![key].toFixed(1), factor.judgements?.[key] ?? ""]),
      ),
    );
  }
  said("", factor.note);
  said("What this cannot show:", factor.limits);
  section.append(el("h4", "What the studies say"), evidenceList(factor.evidence, manifest));
  return section;
}

/** The studies a factor leans on, each with what it says. */
function evidenceList(evidence: { ref: string; says: string }[], manifest: HabitatManifest): HTMLElement {
  const list = el("ul");
  for (const item of evidence) {
    const ref = manifest.references[item.ref];
    const link = el("a", ref.citation);
    link.href = ref.url;
    link.target = "_blank";
    link.rel = "noopener";
    list.append(el("li", item.says, " ", el("small", link)));
  }
  return list;
}

/** One hourly factor: its curve or curves, where it counts or how cold counts, and what it rests on. */
function hourlySection(factor: HourlyFactor, manifest: HabitatManifest): HTMLElement {
  const section = el("section", el("h3", factor.label));
  if (factor.confidence) section.append(el("p", el("strong", "How sure: "), factor.confidence, "."));
  const said = (label: string, text?: string) => text && section.append(el("p", el("strong", `${label} `), text.trim()));
  if (factor.points) {
    section.append(curveTable(factor.points, factor.unit ?? "", "The hour's current", "Every hour"));
    said("What is published:", factor.basis);
    said("What was decided here:", factor.judgement);
  }
  if (factor.counts) {
    section.append(curveTable(factor.counts.points, factor.counts.unit, "Usual peak of the tide", "How much of its weight it has at a square", "Counts"));
    said("What is published:", factor.counts.basis);
    said("What was decided here:", factor.counts.judgement);
  }
  if (factor.cold) {
    section.append(curveTable(factor.cold.points, factor.cold.unit, "The day's water", `How cold it counts as: at 1 a square scores what the ${factor.towards} ${factor.of} curve gives it`, "Cold"));
    said("What is published:", factor.cold.basis);
    said("What was decided here:", factor.cold.judgement);
  }
  if (factor.wind && factor.against && factor.running && factor.lowest != null) {
    said("What is published:", factor.basis);
    said("What was decided here:", factor.judgement);
    section.append(
      el(
        "p",
        `Three things are looked up for a square and an hour, each from 0 to 1, and multiplied together: how much the wind counts by its speed, how much it counts as against the tide by its angle, and how much the tide counts as running. With all three at 1 a square scores ${factor.lowest} on this factor, its lowest. With any one of them at 0 it scores 1, which changes nothing. Between, it falls in step with the three multiplied.`,
      ),
    );
    const curves: [HourlyCurve, string, string][] = [
      [factor.wind, "The forecast wind", "How much the wind counts, by its speed"],
      [factor.against, "The wind's angle", "How much it counts as against the tide: 0 degrees is a wind from exactly where the water is going, 90 is square across it"],
      [factor.running, "The hour's net flow", "How much the tide counts as running"],
    ];
    for (const [curve, what, caption] of curves) {
      section.append(curveTable(curve.points, curve.unit, what, caption, "Counts"));
      said("What is published:", curve.basis);
      said("What was decided here:", curve.judgement);
    }
  }
  said("", factor.note);
  said("What this cannot show:", factor.limits);
  section.append(el("h4", "What the studies say"), evidenceList(factor.evidence, manifest));
  return section;
}

/** The catch forecast: the season's index with the hour laid over it. On trial. */
function renderHourly(manifest: HabitatManifest, hours: HabitatHours | null): Node[] {
  const hourly = manifest.hourly;
  if (!hourly) return [];
  const weights = hourly.factors.map((f) => `${f.label.toLowerCase()} ${f.weight}`).join(", ");
  const { cells } = hourly;
  const out: Node[] = [
    el("h2", "By the hour: the catch forecast"),
    el("p", el("strong", hourly.summary)),
    el(
      "p",
      "Choose “Catch forecast” under the snapper layer and the map follows the hour chosen in the panel. Tap the water and each of the season's factors and each of the hour's is shown as a bar.",
    ),
    el(
      "p",
      `${hourly.how} The weights are: ${weights}. So an hourly factor counts for as much as one of the season's three, a square that neither reaches keeps its season's index, and nothing here can raise a square above what its season gives it.`,
    ),
    el(
      "p",
      `The tide counts at ${cells.tide.toLocaleString("en-NZ")} of the 100 m squares, in full at ${cells.tide_in_full.toLocaleString("en-NZ")} of them: the harbour, its entrance and round the heads. Each takes the tide at the nearest of ${cells.tide_points.toLocaleString("en-NZ")} points of the site's own tide model, which is described further down this page.${hourly.factors
        .filter((f) => f.counts_with)
        .map((f) => ` ${f.label} counts at the same squares, by the same share, from the tide at the same points.`)
        .join("")}`,
    ),
  ];
  for (const factor of hourly.factors) out.push(hourlySection(factor, manifest));
  const usable = hours !== null && hours.schema === 1 && hours.version === hourly.version ? hours : null;
  if (usable) {
    const state = { ok: "", missing: "none in the forecast: left out", out_of_range: "outside the range used: left out" };
    const wind = { ok: "worked out", light: "too light all day to count", missing: "too little of it in the forecast: left out" };
    out.push(
      el("h3", "The water temperature and the wind each day is rated on"),
      el("p", `${usable.temperature.what}. A figure outside ${usable.temperature.range_c[0]} to ${usable.temperature.range_c[1]} °C is taken as a fault and left out.`),
      el(
        "p",
        `${usable.wind.what}: ${usable.wind.cells} of those cells lie over the water where the tide counts. A speed over ${usable.wind.max_kn} knots is taken as a fault. An hour with no wind at one of those cells is left at 1, and a day with too few hours of wind is left out whole.`,
      ),
      table(
        ["Day", "Sea surface", "Counts as cold", "Wind against the tide"],
        usable.days.map((day) => {
          const { sst_c, cold } = day.temperature;
          const note = state[day.temperature.state];
          const short = day.wind.state === "ok" && day.wind.hours < day.hours.length ? `, from ${day.wind.hours} of the day's ${day.hours.length} hours` : "";
          return [fmtDay(Date.parse(day.hours[0])), sst_c == null ? "none" : `${sst_c.toFixed(1)} °C`, note || (cold == null ? "" : cold.toFixed(2)), wind[day.wind.state] + short];
        }),
      ),
    );
  }
  out.push(el("h3", "What it cannot tell you"), el("ul", ...hourly.limits.map((text) => el("li", text))));
  return out;
}

function validationRow(group: ValidationGroup): Child[] {
  const interval = group.auc_low == null ? "too few to say" : `${group.auc_low.toFixed(2)} to ${group.auc_high!.toFixed(2)}`;
  return [group.label, String(group.places), group.auc.toFixed(2), interval, `${Math.round(100 * group.share_in_top_two_fifths)}%`];
}

function render(manifest: HabitatManifest): Node[] {
  const { species, classes, reach, validation } = manifest;
  const seasons = Object.keys(manifest.seasons) as Season[];
  const out: Node[] = [];

  out.push(
    el("p", el("strong", species.summary)),
    el("p", `It is for: ${species.applies_to.toLowerCase()} (`, el("em", species.scientific_name), ")."),
    el(
      "p",
      "Nobody publishes where fish are caught in this bay at a scale that would let a catch forecast be fitted or tested. So this is built the other way round: from what studies of north-east New Zealand say about where snapper live, applied to the map of the seabed. The catch forecast further down this page starts from it. Each number below is given with the study it leans on, and with what had to be decided without one.",
    ),
  );

  out.push(el("h2", "The three things it looks at"));
  out.push(
    el(
      "p",
      "Each turns something known about a 100 m square of seabed into a figure from 0 (does not suit) to 1 (suits best). Between the values in a table the figure runs in a straight line.",
    ),
  );
  for (const factor of manifest.factors) out.push(factorSection(factor, manifest));

  out.push(el("h2", "How they are put together"));
  const weights = manifest.factors.map((f) => `${f.label.toLowerCase()} ${f.weight}`).join(", ");
  out.push(
    el(
      "p",
      `${manifest.index.how} The weights are: ${weights}. A geometric mean is used so that a square is only as good as its factors together: one poor factor cannot be averaged away by two good ones. Where the bottom type is not mapped, that factor is left out for the square and the other two carry it.`,
    ),
    el("p", classes.note),
    table(
      ["Season", ...classes.labels],
      seasons.map((season) => {
        const cells = classes.cells[season];
        const all = cells.reduce((sum, n) => sum + n, 0);
        return [capital(season), ...cells.map((n) => share(n, all))];
      }),
      "Share of the rated water in each class",
    ),
  );

  out.push(el("h2", "Where it is not shown, and reach"));
  const limit = reach.within_m_of_mainland_shore;
  out.push(
    el("p", manifest.not_rated.note),
    el(
      "p",
      `When Kayak is chosen, water more than ${(limit.kayak ?? 0) / 1000} km from the mainland shore is greyed out. When Shore is chosen, everything beyond a cast (${limit.shore} m) is greyed out and the shore is drawn as a line of points, each rated by the water within reach of it. ${reach.note}`,
    ),
  );

  out.push(el("h2", "How it tests against real records"));
  const overall = validation.groups.filter((g) => g.season == null);
  out.push(
    el(
      "p",
      `The index was not built from records of snapper, so the few public ones can be used to test it. There are ${validation.records} places and times in the bay where snapper were caught for tagging, taken in a research trawl or photographed. Each is compared with the index for its own season.`,
    ),
    el("p", validation.how_to_read),
    table(["Records", "Places", "AUC", "95% interval", "In the top two fifths"], overall.map(validationRow)),
    el(
      "p",
      `${validation.unused.no_month} records give no month and ${validation.unused.outside_or_no_water} have no rated water nearby; those are not used. The figures by season are in the build report in the source repository.`,
    ),
    el("p", el("strong", "Read these with care:")),
    el("ul", ...validation.cautions.map((text) => el("li", text))),
  );

  out.push(el("h2", "What it cannot tell you"), el("ul", ...manifest.limits.map((text) => el("li", text))));

  out.push(el("h2", "The studies it is built from"));
  const sources = el("ul");
  sources.className = "doc-sources";
  for (const ref of Object.values(manifest.references).sort((a, b) => a.citation.localeCompare(b.citation))) {
    const link = el("a", ref.url.replace(/^https?:\/\//, ""));
    link.href = ref.url;
    link.target = "_blank";
    link.rel = "noopener";
    sources.append(el("li", ref.citation, " ", link, " ", el("small", `Read: ${ref.read}.`)));
  }
  out.push(sources, el("p", el("small", `Built ${manifest.built} from the seabed grids of ${(manifest as { seabed_built?: string }).seabed_built ?? "the same day"}.`)));
  return out;
}

const target = document.getElementById("methods")!;
const hourlyTarget = document.getElementById("hourly");
loadJson<HabitatManifest>("/habitat/manifest.json")
  .then(async (manifest) => {
    target.replaceChildren(...render(manifest));
    settle();
    if (!hourlyTarget || !manifest.hourly) return;
    // The days are the server's; the page says how the index is made with or without them.
    const hours = await loadJson<HabitatHours>("/data/habitat_hours.json").catch(() => null);
    hourlyTarget.replaceChildren(...renderHourly(manifest, hours));
    settle();
  })
  .catch((error) => {
    console.error(error);
    target.replaceChildren(el("p", "The habitat index could not be loaded just now. Please try again shortly."));
  });

function renderBoats(manifest: BoatsManifest): Node[] {
  const { check } = manifest;
  const link = el("a", manifest.source.label);
  link.href = manifest.source.url;
  link.target = "_blank";
  link.rel = "noopener";
  return [
    el("h2", "Boats seen from space"),
    el(
      "p",
      el("strong", "On trial. "),
      `A second map layer shows where boats were seen in pictures taken by the Sentinel-2 satellites, from ${manifest.first_pass} to ${manifest.last_pass}. It says where people take their boats, in ${manifest.square_m / 1000} km squares. It is not a count of fish, and many of the boats are going somewhere, not fishing.`,
    ),
    el("p", manifest.how),
    table(
      ["Passes", "Clear passes used", "Boats", "Boats a pass"],
      manifest.groups.map((g) => [g.label, String(g.passes), String(g.boats), String(g.boats_per_pass)]),
    ),
    el(
      "p",
      `A further ${manifest.passes_left_out} passes were left out as too rough or too broken by cloud to tell a boat from a whitecap. ${manifest.fixed_squares} squares hold something seen on most passes (moorings, rocks or buoys); they are outlined, and boats right beside those things are not counted.`,
    ),
    el("h3", "How well it finds boats"),
    el(
      "p",
      `${check.sample} of the boats it kept were picked at random and their pictures looked at: ${check.certain} were certainly boats, ${check.likely} were likely boats, ${check.cloud_or_rock} were cloud or rock, and ${check.unclear} could not be told. ${check.note} Judged by ${check.judged_by}. These ${check.sample} were not used to set the checks.`,
    ),
    el("h3", "What it cannot tell you"),
    el("ul", ...manifest.limits.map((text) => el("li", text))),
    el("p", el("small", "From: ", link, `. ${manifest.source.licence}. Built ${manifest.built}.`)),
  ];
}

const boatsTarget = document.getElementById("boats");
if (boatsTarget) {
  loadJson<BoatsManifest>("/boats/manifest.json")
    .then((manifest) => {
      boatsTarget.replaceChildren(...renderBoats(manifest));
      settle();
    })
    .catch((error) => console.error(error));
}

// Boats in 3 m pictures: only when the server publishes the count (see planetboats.ts).
const planetTarget = document.getElementById("planet-boats");
if (planetTarget) {
  loadJson<Status>("/data/status.json")
    .then((status) => (status.sources.some((source) => source.id === PLANET_BOATS_SOURCE) ? loadJson<PlanetBoats>(PLANET_BOATS_URL) : null))
    .then((doc) => {
      if (!usable(doc)) return;
      planetTarget.replaceChildren(...describeMethod(doc));
      settle();
    })
    .catch((error) => console.error(error));
}

/** The run of the tide in the forecast: the places it is given at, and how an hour is classed. */
function renderTideRun(index: CurrentsIndex): Node[] {
  const { places, tide_run: rule, usual_peak: peak } = index;
  if (!places || !rule || !peak) return [];
  const knots = (ms: number): number => (ms * 3600) / 1852;
  const pct = (share: number): string => `${Math.round(share * 100)}%`;
  return [
    el("h3", "The run of the tide in the forecast"),
    el(
      "p",
      el("strong", "On trial. "),
      "For each area the panel gives the tidal current at one named place, as a speed and as a share of that place's usual peak, so that “running” means the same in a fast channel and beside it. ",
      `The usual peak is ${peak}. An hour's current is its average from half an hour before to half an hour after. `,
      `Under ${pct(rule.slack_share)} of the usual peak the hour is slack, which is a rule of thumb from fishing here and not a measurement; from ${pct(rule.running_share)} it is running, a line drawn here. `,
      `A place whose usual peak is under ${rule.min_peak_kn} knots is not rated, because there the wind often moves the water more than the tide does.`,
    ),
    table(
      ["Place", "Usual peak", "The flood runs to", "In the forecast"],
      places.map((p) => [
        p.name,
        `${knots(p.usual_peak_m_s).toFixed(1)} kn`,
        `${p.flood_deg}°`,
        knots(p.usual_peak_m_s) >= rule.min_peak_kn ? "rated" : "too weak to rate",
      ]),
    ),
    el(
      "p",
      "The best hours named beside each day in the panel are the longest run of daylight hours rated good for comfort, or failing that fair, in which the tide at the area's place is not slack. Where the tide is not rated they are chosen on comfort alone. Nothing here has been tested against catches: that slack water fishes worse is what people who fish here say, not something this site has measured.",
    ),
  ];
}

function renderCurrents(index: CurrentsIndex): Node[] {
  const { check, limits, sources, how } = index;
  if (!check || !limits || !sources || !how) return [];
  const knots = (ms: number): string => `${((ms * 3600) / 1852).toFixed(1)} kn`;
  return [
    el("h2", "Tidal current"),
    el("p", el("strong", "On trial. "), "The moving streaks of the Tidal current layer show the current the tide makes at the hour chosen in the panel. It is predicted, not measured, and is not for navigation."),
    el("p", how),
    el("h3", "How it compares"),
    el(
      "p",
      `The level of the tide was compared with the gauge at Marsden Point (${check.gauge.replace("Marsden Point, ", "")}), which nothing in the model was fitted to. Over a year the two differ by about ${Math.round(check.level_rms_m * 100)} cm (root mean square). ${check.level_note ? `${check.level_note} ` : ""}These are the largest of the waves the tide is made of: how high each is, and how late, in degrees of its own cycle.`,
    ),
    table(
      ["Wave", "Model height", "Gauge height", "Model lag", "Gauge lag"],
      check.levels.map((r) => [r.name, `${r.model_m.toFixed(3)} m`, `${r.gauge_m.toFixed(3)} m`, `${r.model_deg.toFixed(0)}°`, `${r.gauge_deg.toFixed(0)}°`]),
    ),
    el("p", "The fastest the tide alone runs in 2026, and the fastest on an ordinary tide, flood or ebb:"),
    table(
      ["Place", "Fastest", "Ordinary tide"],
      check.speeds.map((s) => [s.where, knots(s.peak_m_s), knots(s.usual_peak_m_s)]),
    ),
    ...renderTideRun(index),
    el("h3", "What it leaves out"),
    el("ul", ...limits.map((text) => el("li", text))),
    el(
      "p",
      el(
        "small",
        "From: ",
        ...sources.flatMap((s, i): Child[] => {
          const link = el("a", s.label);
          link.href = s.url;
          link.target = "_blank";
          link.rel = "noopener";
          return [i ? "; " : "", link, ` (${s.licence})`];
        }),
        `. Built ${index.made}.`,
      ),
    ),
  ];
}

const currentsTarget = document.getElementById("currents");
if (currentsTarget) {
  loadJson<CurrentsIndex>("/data/currents.json")
    .then((index) => {
      currentsTarget.replaceChildren(...renderCurrents(index));
      settle();
    })
    .catch((error) => console.error(error));
}

/** The comfort ratings' limits, as the pipeline published them: nothing is written here. */
loadJson<Conditions>("/data/conditions.json")
  .then((conditions) => {
    const styles = conditions.thresholds.styles;
    if (!styles) return;
    const limits = (l: { wind_kn: number; gust_kn: number; wave_m: number }): string => `wind ${l.wind_kn} kn, gusts ${l.gust_kn} kn, waves ${l.wave_m} m`;
    const rows = STYLES.filter((s) => styles[s.id]).map((s) => [s.label, limits(styles[s.id]!.good), limits(styles[s.id]!.fair)]);
    document.getElementById("thresholds")?.replaceChildren(table(["", "Good, up to", "Fair, up to"], rows).firstChild!);
    const rule = conditions.thresholds.tide_run;
    const pct = (share: number): string => `${Math.round(share * 100)}%`;
    const said = document.getElementById("tide-run-rule");
    if (rule && said) {
      said.textContent =
        `An hour is slack when the current, averaged over the hour, is under ${pct(rule.slack_share)} of what that place ` +
        `usually reaches at its fastest, and running from ${pct(rule.running_share)}. Where the usual fastest is under ` +
        `${rule.min_peak_kn} knots the tide is not rated: there the wind moves the water more than the tide does.`;
    }
    settle();
  })
  .catch((error) => console.error(error));

/** The depth sources, with how much of the water each covers, and how to read rough ground. */
loadJson<SeabedManifest>("/seabed/manifest.json")
  .then((manifest) => {
    const sources = manifest.layers.depth_source.classes.filter((c) => (c.cells ?? 0) > 0);
    const sea = sources.reduce((sum, c) => sum + (c.cells ?? 0), 0);
    document.getElementById("seabed-sources")?.replaceChildren(
      ...sources.map((c) => {
        const part = (100 * (c.cells ?? 0)) / sea;
        const quality = manifest.quality[c.quality ?? 0];
        return el("li", el("strong", c.label), `, ${part < 1 ? "under 1" : part.toFixed(0)}% of the water. ${quality.label}: ${(quality.detail ?? "").replace(/\.$/, "")}.`);
      }),
    );
    const reading = manifest.layers.fine_roughness?.reading;
    const rough = document.getElementById("rough-reading");
    if (reading && rough) rough.textContent = reading;
    settle();
  })
  .catch((error) => console.error(error));
