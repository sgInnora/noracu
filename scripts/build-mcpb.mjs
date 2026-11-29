#!/usr/bin/env node
// Builds the Claude Desktop extension: dist/noracu-<version>.mcpb (another folder: --out <dir>).
// In it: the files `npm pack` publishes, the production dependencies of package-lock.json (installed with install
// scripts off), and a manifest.json written from package.json and the server's own tools/list. It is put together
// in a new folder under the system temp folder, so no path of this checkout ends up inside. The build needs the
// network (npm ci, and the pinned packer through npx) and a git checkout (only files git tracks may ship); the
// extension itself downloads nothing — the browser layer fetches Chromium on its first launch, as the npm package does.
// Run: node scripts/build-mcpb.mjs [--out <dir>] [--keep]   (--keep leaves the staging folder for a look)
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { ICON, ICON_SOURCE, PACKER, buildManifest, bundleProblems, listTools, parseArgs, pathVariants } from "./mcpb-manifest.mjs";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const args = parseArgs(process.argv.slice(2));
if (args.error) { console.error(`build-mcpb: ${args.error} — usage: node scripts/build-mcpb.mjs [--out <dir>] [--keep]`); process.exit(2); }
const outDir = resolve(args.outDir || join(root, "dist"));
const run = (cmd, argv, cwd) => execFileSync(cmd, argv, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "inherit"] });
// everything under dir, as paths with forward slashes relative to it: regular files, and symbolic links apart
const walk = (dir, rel = "", out = { files: [], links: [] }) => {
  for (const e of readdirSync(join(dir, rel), { withFileTypes: true })) {
    const p = rel ? `${rel}/${e.name}` : e.name;
    if (e.isSymbolicLink()) out.links.push(p);
    else if (e.isDirectory()) walk(dir, p, out);
    else if (e.isFile()) out.files.push(p);
  }
  return out;
};

const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
const tracked = new Set(run("git", ["ls-files", "-z"], root).split("\0").filter(Boolean));
const stage = mkdtempSync(join(tmpdir(), "noracu-mcpb-"));
const bundle = join(stage, "bundle");
let failed = false;
try {
  // 1. what npm would publish, unpacked
  const packed = JSON.parse(run("npm", ["pack", "--ignore-scripts", "--json", "--pack-destination", stage], root))[0];
  mkdirSync(bundle);
  run("tar", ["-xzf", join(stage, packed.filename), "-C", bundle, "--strip-components", "1"], stage);
  // 2. the production dependencies, exactly as locked; the lock file itself does not go in
  copyFileSync(join(root, "package-lock.json"), join(bundle, "package-lock.json"));
  run("npm", ["ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], bundle);
  rmSync(join(bundle, "package-lock.json"));
  // 3. the tools the bundled server lists with the extension's defaults, which leave NORACU_LAYERS at mac,browser,
  // started through the bundle's own entry point as Claude Desktop starts it
  const clean = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("NORACU_")));
  const { tools } = await listTools(join(bundle, "src", "mcpb-entry.js"), clean);
  const manifest = buildManifest(pkg, tools);
  writeFileSync(join(bundle, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
  // the icon is the committed PNG rendered from assets/icon.svg, so the build needs no SVG renderer
  copyFileSync(join(root, ICON_SOURCE), join(bundle, ICON));
  // 4. the bundle checks. The home folder is looked for only when it names a user (/Users/name, /home/name): a bare
  // /root is in Playwright's own code.
  const { files, links } = walk(bundle);
  const home = homedir();
  const paths = pathVariants([stage, root, home.split("/").filter(Boolean).length >= 2 ? home : ""], realpathSync);
  const found = bundleProblems({ files, links, read: (f) => readFileSync(join(bundle, f)), paths, deps: Object.keys(pkg.dependencies || {}), tracked });
  const say = { missing: "missing from the bundle", leaked: "must not ship", links: "symbolic links", withPath: "a folder of this machine is named in" };
  for (const [k, what] of Object.entries(say)) if (found[k].length) { console.error(`build-mcpb: ${what}: ${found[k].join(", ")}`); failed = true; }
  if (failed) process.exitCode = 1;
  else {
    // 5. the pinned packer checks the manifest against its schema, then zips the folder
    run("npx", ["-y", PACKER, "validate", join(bundle, "manifest.json")], stage);
    mkdirSync(outDir, { recursive: true });
    const out = join(outDir, `${pkg.name}-${pkg.version}.mcpb`);
    rmSync(out, { force: true });
    run("npx", ["-y", PACKER, "pack", bundle, out], stage);
    const data = readFileSync(out);
    console.log(`${out}: ${(data.length / 1048576).toFixed(1)} MB, sha256 ${createHash("sha256").update(data).digest("hex")}; ${files.length} files staged, ${tools.length} tools listed with the default layers`);
  }
} finally {
  if (args.keep || failed) console.log(`staging folder kept: ${stage}`);
  else rmSync(stage, { recursive: true, force: true });
}
