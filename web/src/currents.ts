// The tidal currents the pipeline predicted, read a day at a time and handed to the
// drawing code as a field for one hour. Nothing is predicted here.

import { loadJson, type CurrentsDay, type CurrentsIndex, type VectorField } from "./data";

const bytes = (text: string): Uint8Array => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

export class Currents {
  /** The lattice index of each wet point, in the order the values come in. */
  private wet: number[] = [];
  private lons: number[][];
  private days = new Map<string, Promise<CurrentsDay>>();
  private decoded: { file: string; u: Int8Array; v: Int8Array } | null = null;

  constructor(private index: CurrentsIndex) {
    const mask = bytes(index.wet);
    const cells = index.lats.length * index.lons.length;
    for (let i = 0; i < cells; i++) if (mask[i >> 3] & (0x80 >> (i & 7))) this.wet.push(i);
    if (this.wet.length !== index.points) throw new Error("currents.json: the wet mask does not match");
    this.lons = index.lats.map(() => index.lons);
  }

  static async load(): Promise<Currents> {
    const index = await loadJson<CurrentsIndex>("/data/currents.json");
    if (index.schema !== 1) throw new Error("currents.json: unknown schema");
    return new Currents(index);
  }

  /** Is this a newer prediction, or one with other days, than that? */
  differs(other: Currents | null): boolean {
    const key = (c: Currents) => c.index.version + c.index.days.map((d) => d.date).join();
    return !other || key(this) !== key(other);
  }

  /** The current over the bay at an hour, or null where the prediction does not reach. */
  async at(hour: string): Promise<VectorField | null> {
    const day = this.index.days.find((d) => d.hours.includes(hour));
    if (!day) return null;
    if (this.decoded?.file !== day.file) {
      let loading = this.days.get(day.file);
      if (!loading) {
        loading = loadJson<CurrentsDay>(`/data/${day.file}`);
        this.days.set(day.file, loading);
        // A failed load is tried again next time it is asked for.
        loading.catch(() => this.days.delete(day.file));
      }
      const data = await loading;
      const u = new Int8Array(bytes(data.u).buffer);
      const v = new Int8Array(bytes(data.v).buffer);
      const size = data.hours.length * this.wet.length;
      if (u.length !== size || v.length !== size) throw new Error(`${day.file}: wrong length`);
      this.decoded = { file: day.file, u, v };
    }
    const { u, v } = this.decoded!;
    const { lats, lons, step_kn, source, generated_at, unit } = this.index;
    const start = day.hours.indexOf(hour) * this.wet.length;
    const spread = (values: Int8Array): (number | null)[] => {
      const out: (number | null)[] = new Array(lats.length * lons.length).fill(null);
      this.wet.forEach((cell, n) => {
        out[cell] = values[start + n] * step_kn;
      });
      return out;
    };
    return {
      schema: 1,
      generated_at,
      fetched_at: generated_at,
      hours: [hour],
      unit,
      source: { id: source.id, name: source.name, cell_km: [0, 0] },
      grid: { nrows: lats.length, ncols: lons.length, lats, lons: this.lons },
      u: [spread(u)],
      v: [spread(v)],
    };
  }
}
