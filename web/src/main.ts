import "./style.css";
import { drawCharts, type ChartSet } from "./charts";
import { Currents } from "./currents";
import { comfortClass, comfortSentence, compass, STYLES } from "./comfort";
import { loadJson, type Conditions, type HabitatHours, type PlanetBoats, type SeabedManifest, type Status, type Style, type TidePlace, type VectorField, type Zone } from "./data";
import { BayMap } from "./map";
import { PLANET_BOATS_SOURCE, PLANET_BOATS_URL, usable } from "./planetboats";
import { store, stored } from "./storage";
import { ago, buildDays, fmtDay, fmtHour, fmtTime, isDaylight, localParts, type Day } from "./time";

const REFRESH_MS = 10 * 60_000;
const STALE_MS = 2 * 3_600_000;
/** A wind field fetched longer ago than this is not drawn. The pipeline will not publish one older either. */
const WIND_STALE_MS = 12 * 3_600_000;
const WIDE = window.matchMedia("(min-width: 860px)");
/**
 * Our own 1 km wind forecast is drawn wherever it has the hour, labelled as on trial until it
 * has been shown to be closer to measured wind than the public forecast. ?fine=0 hides it in this browser, ?fine=1 shows it again.
 */
const FINE_WIND = (() => {
  const asked = new URLSearchParams(window.location.search).get("fine");
  if (asked === "1") store("fineWind", "on");
  if (asked === "0") store("fineWind", "off");
  return stored("fineWind") !== "off";
})();

const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;
const esc = (text: string): string =>
  text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

interface Model {
  conditions: Conditions;
  status: Status | null;
  times: number[];
  days: Day[];
  nowIndex: number;
}

const state = {
  zoneId: stored("zone") ?? "entrance",
  style: (stored("style") ?? "boat") as Style,
  dayKey: "",
  /** The hour the readout shows when nothing is hovered. */
  pinned: 0,
  hover: null as number | null,
};

let model: Model | null = null;
let charts: ChartSet | null = null;

const panel = $("panel");
const bayMap = new BayMap($("map"), (id) => selectZone(id), renderSeabedSources);
bayMap.setStyle(state.style);
// In `npm run dev` only: a handle on the map, for moving it from the console.
if (import.meta.env.DEV) Object.assign(window, { bayMap });

// ---------------------------------------------------------------- helpers

const shortName = (name: string): string => name.split(/:| and /)[0].trim();
const zone = (): Zone => model!.conditions.zones.find((z) => z.id === state.zoneId) ?? model!.conditions.zones[0];
const day = (): Day => model!.days.find((d) => d.key === state.dayKey) ?? model!.days[0];
const num = (value: number | null | undefined, digits: number, unit: string): string =>
  value == null ? "–" : `${value.toFixed(digits)} ${unit}`;

function applyPadding(): void {
  const bar = 64;
  if (WIDE.matches) {
    bayMap.setPadding({ top: bar, right: panel.offsetWidth + 24, bottom: 24, left: 24 });
  } else {
    bayMap.setPadding({ top: bar, right: 16, bottom: panel.offsetHeight + 8, left: 16 });
  }
  document.documentElement.style.setProperty("--sheet-h", WIDE.matches ? "0px" : `${panel.offsetHeight}px`);
}

/** The tide place that stands for the chosen zone, or null when the pipeline published none. */
const tidePlace = (): TidePlace | null => model!.conditions.tide.places?.find((p) => p.id === zone().tide_place) ?? null;
/** "Off Home Point, in the channel" as it reads in the middle of a sentence. */
const inSentence = (name: string): string => name.charAt(0).toLowerCase() + name.slice(1);
const percent = (share: number): string => `${Math.round(share * 100)}%`;

const NO_WINDOW: Record<string, string> = {
  daylight_over: "Daylight over",
  poor: "Poor in daylight",
  no_forecast: "No forecast",
};

/**
 * The best run of daylight hours still to come on a day, as a short phrase. The pipeline
 * chose the hours (conditions.best_window); this only puts them into words.
 */
function bestWindow(d: Day): string {
  const found = zone().window?.[state.style]?.find((w) => w.date === d.key);
  if (!found) return "";
  if (!found.from || !found.to) return NO_WINDOW[found.kind] ?? "";
  const phrase = `${found.kind === "good" ? "Good" : "Fair"} ${fmtHour(Date.parse(found.from))} to ${fmtHour(Date.parse(found.to))}`;
  return found.tide === false ? `${phrase}, tide slack` : phrase;
}

const RUN_WORD: Record<string, string> = { flood: "flooding", ebb: "ebbing", slack: "slack" };
const RUN_CLASS: Record<number, { css: string; label: string }> = {
  3: { css: "running", label: "running" },
  2: { css: "moving", label: "moving" },
  1: { css: "slack", label: "slack" },
};

/** Whether the level is rising, falling, or at the top or bottom of the tide. */
function levelTrend(i: number): string {
  const m = model!;
  const rate = m.conditions.tide.rate[i];
  if (rate == null) return "";
  if (rate > 0.05) return "rising";
  if (rate < -0.05) return "falling";
  let nearest: { gap: number; type: string } | null = null;
  for (const event of m.conditions.tide.events) {
    const gap = Math.abs(Date.parse(event.t) - m.times[i]);
    if (!nearest || gap < nearest.gap) nearest = { gap, type: event.type };
  }
  return nearest ? `${nearest.type} water` : "";
}

// ---------------------------------------------------------------- rendering

function renderTabs(): void {
  const m = model!;
  $("zone-tabs").innerHTML = m.conditions.zones
    .map(
      (z) =>
        `<button type="button" data-zone="${esc(z.id)}" aria-pressed="${z.id === zone().id}" title="${esc(z.name)}">${esc(shortName(z.name))}</button>`,
    )
    .join("");
  $("style-tabs").innerHTML = STYLES.map(
    (s) => `<button type="button" data-style="${s.id}" aria-pressed="${s.id === state.style}">${s.label}</button>`,
  ).join("");
}

function renderReadout(): void {
  const m = model!;
  const z = zone();
  const i = state.hover ?? state.pinned;
  const value = z.comfort[state.style][i] ?? 0;
  const cls = comfortClass(value);
  const when = i === m.nowIndex ? `Now · ${fmtDay(m.times[i])}, ${fmtHour(m.times[i])}` : `${fmtDay(m.times[i])}, ${fmtHour(m.times[i])}`;
  const waveDetail = [
    z.wave_period_s[i] == null ? "" : `${z.wave_period_s[i]!.toFixed(0)} s`,
    z.wave_dir[i] == null ? "" : `from ${compass(z.wave_dir[i])}`,
  ]
    .filter(Boolean)
    .join(" ");
  const rangeLabel = m.conditions.tide.range_label?.[i];
  const stats: [string, string, string][] = [
    ["Wind", num(z.wind_kn[i], 0, "kn"), z.wind_dir[i] == null ? "" : `from ${compass(z.wind_dir[i])}`],
    ["Gusts", num(z.gust_kn[i], 0, "kn"), ""],
    ["Waves", num(z.wave_m[i], 1, "m"), waveDetail],
    ["Rain", num(z.rain_mm[i], 1, "mm"), ""],
    ["Sea", num(z.sst_c[i], 1, "°C"), ""],
    ["Tide", num(m.conditions.tide.height[i], 1, "m"), levelTrend(i)],
  ];
  if (m.conditions.tide.range_m) {
    stats.push(["Tide range", num(m.conditions.tide.range_m[i], 1, "m"), rangeLabel && rangeLabel !== "between" ? rangeLabel : ""]);
  }
  const stat = ([k, v, d]: [string, string, string]) => `<div><dt>${k}</dt><dd>${esc(v)}${d ? `<small>${esc(d)}</small>` : ""}</dd></div>`;
  // The run of the tide is at one named place, so it says which, and takes two columns to do it.
  const place = tidePlace();
  let run = "";
  if (place) {
    const share = place.share[i];
    const detail = !place.rated
      ? "The tide is weak here and is not rated"
      : share == null
        ? ""
        : `${RUN_WORD[place.state[i] ?? ""] ?? ""} · ${percent(share)} of its usual peak`;
    run = `<div class="wide"><dt>Tide run · ${esc(inSentence(place.name))} <span class="trial">on trial</span></dt>
      <dd>${esc(num(place.speed_kn[i], 1, "kn"))}<small>${esc(detail)}</small></dd></div>`;
  }
  $("readout").innerHTML = `
    <p class="readout-place">${esc(z.name)}</p>
    <p class="readout-time">${esc(when)}</p>
    <p class="rating" data-rating="${cls.css}">
      <span class="rating-symbol" aria-hidden="true">${cls.symbol}</span>
      <span>${esc(comfortSentence(value, z.limit[state.style][i] ?? "ok", state.style))}</span>
    </p>
    <dl class="stats">
      ${stats.slice(0, 6).map(stat).join("")}${run}${stats.slice(6).map(stat).join("")}
    </dl>`;
}

function renderWeek(): void {
  const m = model!;
  const values = zone().comfort[state.style];
  const place = tidePlace();
  const rated = place?.rated ? place : null;
  const ticks = `<div class="week-row week-axis" aria-hidden="true"><span></span><div class="week-cells">${[0, 6, 12, 18]
    .map((h) => `<span style="grid-column:${h + 1} / span 6">${h === 0 ? "12 am" : h === 12 ? "12 pm" : `${h % 12} ${h < 12 ? "am" : "pm"}`}</span>`)
    .join("")}</div></div>`;
  const rows = m.days
    .map((d) => {
      const cells = d.idx
        .map((i) => {
          const cls = comfortClass(values[i]);
          const night = isDaylight(m.times[i], m.days) ? "" : " night";
          const past = i < m.nowIndex ? " past" : "";
          const pinned = i === state.pinned ? " pinned" : "";
          const column = localParts(m.times[i]).hour + 1;
          const tide = rated && RUN_CLASS[rated.run[i]] ? `, tide ${RUN_CLASS[rated.run[i]].label}` : "";
          const title = `${d.label} ${fmtHour(m.times[i])}: ${cls.label}${tide}`;
          return `<i class="cell ${cls.css}${night}${past}${pinned}" data-i="${i}" style="grid-column:${column}" title="${esc(title)}"></i>`;
        })
        .join("");
      // Under the comfort bars, the run of the tide hanging down: the longer the bar, the faster.
      const runs = rated
        ? `<div class="week-run" aria-hidden="true">${d.idx
            .map((i) => {
              const past = i < m.nowIndex ? " past" : "";
              return `<i class="run ${RUN_CLASS[rated.run[i]]?.css ?? ""}${past}" data-i="${i}" style="grid-column:${localParts(m.times[i]).hour + 1}"></i>`;
            })
            .join("")}</div>`
        : "";
      return `<div class="week-row" data-day="${d.key}" aria-current="${d.key === state.dayKey}">
          <button type="button" class="week-label" data-day="${d.key}">
            <strong>${esc(d.label)}</strong><small>${esc(bestWindow(d))}</small>
          </button>
          <div class="week-bars"><div class="week-cells">${cells}</div>${runs}</div>
        </div>`;
    })
    .join("");
  const key = rated
    ? `<p class="week-key">Under each day, the tide ${esc(inSentence(rated.name))}:
        <span><i class="run running"></i>running</span> <span><i class="run moving"></i>moving</span>
        <span><i class="run slack"></i>slack</span>. On trial.</p>`
    : place
      ? `<p class="week-key">The tide is weak in this area and is not rated.</p>`
      : "";
  $("week").innerHTML = ticks + rows + key;
}

function renderDay(): void {
  const m = model!;
  const d = day();
  $("day-title").textContent = d.label === "Today" ? `Today, ${fmtDay(d.start)}` : d.label;
  const position = m.days.indexOf(d);
  $<HTMLButtonElement>("day-prev").disabled = position <= 0;
  $<HTMLButtonElement>("day-next").disabled = position >= m.days.length - 1;

  charts?.destroy();
  const place = tidePlace();
  const rated = place?.rated ? place : null;
  const slack = m.conditions.thresholds.tide_run?.slack_share ?? null;
  const run = rated && slack != null ? { place: rated, slackShare: slack } : null;
  charts = drawCharts($("charts"), m.conditions, zone(), d, m.times, Date.now(), run, (i) => {
    if (state.hover === i) return;
    state.hover = i;
    renderReadout();
    renderMarkers();
  });

  const z = zone();
  const rows = d.idx
    .map((i) => {
      const cls = comfortClass(z.comfort[state.style][i]);
      return `<tr>
        <th scope="row">${fmtHour(m.times[i])}</th>
        <td>${cls.symbol} ${cls.label}</td>
        <td>${num(z.wind_kn[i], 0, "kn")} ${compass(z.wind_dir[i])}</td>
        <td>${num(z.gust_kn[i], 0, "kn")}</td>
        <td>${num(z.wave_m[i], 1, "m")}</td>
        <td>${num(z.rain_mm[i], 1, "mm")}</td>
        <td>${num(m.conditions.tide.height[i], 1, "m")}</td>
        ${rated ? `<td>${num(rated.speed_kn[i], 1, "kn")} ${RUN_WORD[rated.state[i] ?? ""] ?? ""}</td>` : ""}
      </tr>`;
    })
    .join("");
  $("table").innerHTML = `<table>
      <thead><tr><th scope="col">Time</th><th scope="col">Rating</th><th scope="col">Wind</th><th scope="col">Gusts</th><th scope="col">Waves</th><th scope="col">Rain</th><th scope="col">Tide</th>${rated ? '<th scope="col">Tide run</th>' : ""}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function renderMarkers(): void {
  const m = model!;
  const i = state.hover ?? state.pinned;
  bayMap.setHour(m.conditions.hours[i]);
  bayMap.setZones(
    m.conditions.zones.map((z) => ({
      id: z.id,
      label: shortName(z.name),
      lat: z.lat,
      lon: z.lon,
      value: z.comfort[state.style][i] ?? 0,
    })),
    zone().id,
  );
}

function renderFreshness(): void {
  const badge = $("freshness");
  if (!model) return;
  const now = Date.now();
  const generated = Date.parse(model.conditions.generated_at);
  // A source the site is whole without is listed below, but does not mark the site as stale.
  const troubled = (model.status?.sources ?? []).filter((s) => !s.optional && (!s.ok || s.stale)).map((s) => s.name);
  const old = now - generated > STALE_MS;
  badge.dataset.state = old ? "bad" : troubled.length ? "warn" : "ok";
  // The prefix is dropped on narrow screens, where only the essentials fit.
  const prefix = old ? "Out of date · " : troubled.length ? "Partly stale · " : "Updated ";
  badge.innerHTML = `<span class="${old || troubled.length ? "" : "freshness-prefix"}">${prefix}</span>${ago(generated, now)}`;
  badge.title =
    `Last pipeline run: ${fmtDay(generated)}, ${fmtTime(generated)}` +
    (troubled.length ? `. Using older data for ${troubled.join(", ")}.` : "");

  const list = (model.status?.sources ?? [])
    .map((s) => {
      const state = !s.ok ? "unavailable" : s.stale ? "using an older copy" : "up to date";
      const fetched = s.fetched_at ? `, fetched ${ago(Date.parse(s.fetched_at), now)}` : "";
      return `<li>${esc(s.name)}${s.optional ? " (on trial)" : ""}: ${state}${fetched}</li>`;
    })
    .join("");
  $("source-status").innerHTML = list ? `<h3>Data status</h3><ul>${list}</ul>` : "";
}

function renderThresholds(): void {
  const styles = model?.conditions.thresholds.styles;
  if (!styles) return;
  const row = (s: (typeof STYLES)[number]) => {
    const t = styles[s.id];
    if (!t) return "";
    const cell = (l: { wind_kn: number; gust_kn: number; wave_m: number }) =>
      `<td>wind ${l.wind_kn} kn, gusts ${l.gust_kn} kn, waves ${l.wave_m} m</td>`;
    return `<tr><th scope="row">${s.label}</th>${cell(t.good)}${cell(t.fair)}</tr>`;
  };
  $("thresholds").innerHTML = `<table>
      <thead><tr><th scope="col"></th><th scope="col">Good, up to</th><th scope="col">Fair, up to</th></tr></thead>
      <tbody>${STYLES.map(row).join("")}</tbody>
    </table>`;

  // The same for the run of the tide: the limits are the pipeline's, so they are read, not written here.
  const rule = model?.conditions.thresholds.tide_run;
  if (rule) {
    $("tide-run-rule").textContent =
      `An hour is slack when the current, averaged over the hour, is under ${percent(rule.slack_share)} of what that place ` +
      `usually reaches at its fastest, and running from ${percent(rule.running_share)}. Where the usual fastest is under ` +
      `${rule.min_peak_kn} knots the tide is not rated: there the wind moves the water more than the tide does.`;
  }
}

/** The About panel's list of depth sources, with how much of the water each one covers. */
function renderSeabedSources(manifest: SeabedManifest): void {
  const sources = manifest.layers.depth_source.classes.filter((c) => (c.cells ?? 0) > 0);
  const sea = sources.reduce((sum, c) => sum + (c.cells ?? 0), 0);
  $("seabed-sources").innerHTML = sources
    .map((c) => {
      const share = (100 * (c.cells ?? 0)) / sea;
      const quality = manifest.quality[c.quality ?? 0];
      return `<li><strong>${esc(c.label)}</strong>, ${share < 1 ? "under 1" : share.toFixed(0)}% of the water.
        ${esc(quality.label)}: ${esc((quality.detail ?? "").replace(/\.$/, ""))}.</li>`;
    })
    .join("");
}

function renderAll(): void {
  renderTabs();
  renderReadout();
  renderWeek();
  renderDay();
  renderMarkers();
  renderFreshness();
  renderThresholds();
}

// ---------------------------------------------------------------- actions

function selectZone(id: string): void {
  if (!model || !model.conditions.zones.some((z) => z.id === id)) return;
  state.zoneId = id;
  store("zone", id);
  renderAll();
}

function selectDay(key: string, pin?: number): void {
  const m = model!;
  const d = m.days.find((x) => x.key === key);
  if (!d) return;
  state.dayKey = key;
  // Pin the chosen hour, or the hour nearest midday on a day picked by its label.
  state.pinned = pin ?? (d.idx.includes(m.nowIndex) ? m.nowIndex : d.idx[Math.min(d.idx.length - 1, Math.max(0, 12 - localParts(m.times[d.idx[0]]).hour))]);
  state.hover = null;
  renderReadout();
  renderWeek();
  renderDay();
  renderMarkers();
}

$("zone-tabs").addEventListener("click", (event) => {
  const id = (event.target as HTMLElement).closest<HTMLElement>("[data-zone]")?.dataset.zone;
  if (id) selectZone(id);
});

$("style-tabs").addEventListener("click", (event) => {
  const id = (event.target as HTMLElement).closest<HTMLElement>("[data-style]")?.dataset.style as Style | undefined;
  if (!id || !model) return;
  state.style = id;
  store("style", id);
  bayMap.setStyle(id);
  renderAll();
});

$("week").addEventListener("click", (event) => {
  const target = event.target as HTMLElement;
  const cell = target.closest<HTMLElement>("[data-i]");
  const row = target.closest<HTMLElement>("[data-day]");
  if (!row?.dataset.day) return;
  selectDay(row.dataset.day, cell ? Number(cell.dataset.i) : undefined);
});

$("day-prev").addEventListener("click", () => stepDay(-1));
$("day-next").addEventListener("click", () => stepDay(1));
function stepDay(step: number): void {
  if (!model) return;
  const next = model.days[model.days.indexOf(day()) + step];
  if (next) selectDay(next.key);
}

$("charts").addEventListener("mouseleave", () => {
  if (state.hover == null) return;
  state.hover = null;
  renderReadout();
  renderMarkers();
});

$("sheet-toggle").addEventListener("click", () => {
  const expanded = panel.classList.toggle("expanded");
  $("sheet-toggle").setAttribute("aria-expanded", String(expanded));
  window.setTimeout(() => {
    applyPadding();
    charts?.resize();
  }, 260);
});

$("about-open").addEventListener("click", () => $<HTMLDialogElement>("about").showModal());
$<HTMLDialogElement>("about").addEventListener("click", (event) => {
  if (event.target === event.currentTarget) (event.currentTarget as HTMLDialogElement).close();
});

new ResizeObserver(() => charts?.resize()).observe($("charts"));
WIDE.addEventListener("change", applyPadding);
window.addEventListener("resize", applyPadding);

// ---------------------------------------------------------------- data

async function refresh(): Promise<void> {
  try {
    const [conditions, status, wind] = await Promise.all([
      loadJson<Conditions>("/data/conditions.json"),
      loadJson<Status>("/data/status.json").catch(() => null),
      // The map draws the wind if it can. Everything else works without it.
      loadJson<VectorField>("/data/wind.json").catch(() => null),
    ]);
    const fresh = (field: VectorField | null) =>
      field !== null && field.schema === 1 && Date.now() - Date.parse(field.fetched_at) < WIND_STALE_MS;
    bayMap.setWind(fresh(wind) ? wind : null);
    // Our own finer forecast, on trial. Not fetched in a browser that has asked to hide it.
    const fine = FINE_WIND ? await loadJson<VectorField>("/data/wind_fine.json").catch(() => null) : null;
    bayMap.setFineWind(fresh(fine) ? fine : null);
    // Boats counted in 3 m pictures, on trial. Asked for only when the server says it has
    // the source; with no address configured there the file does not exist.
    const listed = status?.sources.some((source) => source.id === PLANET_BOATS_SOURCE) ?? false;
    const boats = listed ? await loadJson<PlanetBoats>(PLANET_BOATS_URL).catch(() => null) : null;
    bayMap.setPlanetBoats(usable(boats) ? boats : null);
    // Predicted tidal currents. The days themselves are fetched only if they are shown.
    bayMap.setCurrents(await Currents.load().catch(() => null));
    // The habitat index by the hour, on trial. Without it the map shows the season's index.
    bayMap.setHabitatHours(await loadJson<HabitatHours>("/data/habitat_hours.json").catch(() => null));
    const times = conditions.hours.map((h) => Date.parse(h));
    const now = Date.now();
    let nowIndex = 0;
    times.forEach((t, i) => {
      if (t <= now) nowIndex = i;
    });
    const first = model === null;
    model = { conditions, status, times, days: buildDays(conditions, times, now), nowIndex };
    if (first || !model.days.some((d) => d.key === state.dayKey)) {
      state.dayKey = localParts(times[nowIndex]).date;
      state.pinned = nowIndex;
    }
    state.pinned = Math.min(state.pinned, times.length - 1);
    panel.classList.remove("failed");
    renderAll();
  } catch (error) {
    console.error(error);
    if (!model) {
      bayMap.setPlanetBoats(null);
      panel.classList.add("failed");
      $("readout").innerHTML = `<p class="rating" data-rating="none"><span class="rating-symbol" aria-hidden="true">?</span>
        <span>Conditions are not available right now. The map still works; please try again shortly.</span></p>`;
      const badge = $("freshness");
      badge.dataset.state = "bad";
      badge.textContent = "No data";
    }
  }
}

applyPadding();
void refresh();
window.setInterval(() => void refresh(), REFRESH_MS);
window.setInterval(renderFreshness, 60_000);
