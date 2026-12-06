// Reports first-load JS per prerendered route and total client JS, gzipped.
// Usage: NEXT_DIST_DIR=.next-build npx next build && node scripts/bundle-size.mjs .next-build
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";

const dist = process.argv[2] || ".next-build";
const gz = (file) => gzipSync(readFileSync(file)).length;
const kb = (bytes) => `${(bytes / 1024).toFixed(1)} kB`;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

const chunks = walk(join(dist, "static")).filter((file) => file.endsWith(".js"));
console.log(`all client JS: ${chunks.length} files, ${kb(chunks.reduce((sum, file) => sum + gz(file), 0))} gzip`);

for (const route of ["index", "checks", "candidates", "clients"]) {
  const html = readFileSync(join(dist, "server/app", `${route}.html`), "utf8");
  const scripts = [...new Set([...html.matchAll(/src="\/_next\/(static\/[^"]+\.js)"/g)].map((match) => match[1]))];
  const total = scripts.reduce((sum, src) => sum + gz(join(dist, src)), 0);
  console.log(`/${route === "index" ? "" : route}: first-load JS ${kb(total)} gzip (${scripts.length} scripts)`);
}
