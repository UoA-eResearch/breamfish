import { createReadStream, existsSync, statSync } from "node:fs";
import { join, normalize, resolve } from "node:path";
import { defineConfig, type Connect, type Plugin } from "vite";

// In production nginx serves /data/ from the pipeline's output directory.
// For `npm run dev` and `npm run preview`, serve the local pipeline output
// instead, so the page shows real data:
//   uv run breamfish refresh        (writes ./data/published at the repo root)
const dataDir = resolve(process.env.BREAMFISH_DATA_DIR ?? "../data", "published");

// The aerial photo's archive is not committed: `breamfish aerial` fetches it into the
// data directory's aerial/, and in production nginx serves it from there at /aerial/.
// The map reads it a piece at a time, so a piece is what must be answered: 206.
const aerialDir = resolve(process.env.BREAMFISH_DATA_DIR ?? "../data", "aerial");

/** The file under a directory that a request names, or null if there is none. */
function fileUnder(dir: string, url: string | undefined): string | null {
  const name = normalize(decodeURIComponent((url ?? "/").split("?")[0])).replace(/^[/\\]+/, "");
  const file = join(dir, name);
  return file.startsWith(dir) && existsSync(file) && statSync(file).isFile() ? file : null;
}

function serveLocalData(): Plugin {
  const handler: Connect.NextHandleFunction = (req, res, next) => {
    const file = fileUnder(dataDir, req.url);
    if (!file) {
      next();
      return;
    }
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-cache");
    createReadStream(file).pipe(res);
  };
  const aerial: Connect.NextHandleFunction = (req, res, next) => {
    const file = fileUnder(aerialDir, req.url);
    if (!file) {
      // As nginx does: a missing archive is a 404, not the front page.
      res.statusCode = 404;
      res.end();
      return;
    }
    const size = statSync(file).size;
    res.setHeader("Content-Type", "application/octet-stream");
    res.setHeader("Accept-Ranges", "bytes");
    const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range ?? "");
    if (!range || (!range[1] && !range[2])) {
      res.setHeader("Content-Length", size);
      createReadStream(file).pipe(res);
      return;
    }
    // "a-b", "a-" (to the end) or "-n" (the last n bytes).
    const start = range[1] ? Number(range[1]) : Math.max(0, size - Number(range[2]));
    const end = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    if (start > end) {
      res.statusCode = 416;
      res.setHeader("Content-Range", `bytes */${size}`);
      res.end();
      return;
    }
    res.statusCode = 206;
    res.setHeader("Content-Range", `bytes ${start}-${end}/${size}`);
    res.setHeader("Content-Length", end - start + 1);
    createReadStream(file, { start, end }).pipe(res);
  };
  return {
    name: "breamfish-local-data",
    configureServer: (server) => {
      server.middlewares.use("/data", handler);
      server.middlewares.use("/aerial", aerial);
    },
    configurePreviewServer: (server) => {
      server.middlewares.use("/data", handler);
      server.middlewares.use("/aerial", aerial);
    },
  };
}

// The same policy nginx sends in production (the Puppet template
// breamfish_ssl.conf.epp). `npm run preview` applies it too, so a change that
// would be blocked on the live site is blocked here first. Keep the two in step.
const contentSecurityPolicy =
  "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; " +
  "worker-src 'self' blob:; child-src blob:; connect-src 'self'; object-src 'none'; " +
  "base-uri 'self'; frame-ancestors 'none'";

export default defineConfig({
  plugins: [serveLocalData()],
  preview: {
    headers: { "Content-Security-Policy": contentSecurityPolicy },
  },
  // The map's worker is loaded as a module, so build it as one.
  worker: { format: "es" },
  build: {
    outDir: "dist",
    // Two pages: the map, and how the habitat index is worked out.
    rollupOptions: { input: { main: "index.html", methods: "methods.html" } },
    // MapLibre is one large dependency; the default 500 kB warning is noise here.
    chunkSizeWarningLimit: 1500,
  },
});
