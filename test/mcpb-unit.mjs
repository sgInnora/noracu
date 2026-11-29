// scripts/mcpb-manifest.mjs: the Claude Desktop extension's manifest, what its loader hands the server, and what the
// bundle may hold. CI-safe: the server of this checkout is started only to list its tools (no input, no browser);
// nothing is built or packed.
import { strict as assert } from "node:assert";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { MUST } from "../scripts/pack-rules.mjs";
import { ICON, ICON_SOURCE, MANIFEST_VERSION, buildManifest, bundleProblems, listTools, nodeRange, parseArgs, pathVariants, repoUrl, substitute } from "../scripts/mcpb-manifest.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
const server = join(root, "src", "server.mjs");
const entry = join(root, "src", "mcpb-entry.js");
// no NORACU_* setting of the shell that runs this reaches the server
const clean = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith("NORACU_")));
const names = (tools) => tools.map((t) => t.name);
const same = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
// the iPhone tools of each backend as the generated reference lists them (docs/tools.md, kept in step by gen-tools)
const reference = readFileSync(join(root, "docs", "tools.md"), "utf8");
const listedIn = (prefix) => [...reference.matchAll(new RegExp(`^\\| \`(${prefix}_[a-z0-9_]+)\` \\|`, "gm"))].map((x) => x[1]);
let passed = 0;
const check = (ok, what) => { assert.ok(ok, what); passed++; };

const m = buildManifest(pkg, (await listTools(server, clean)).tools);

check(m.manifest_version === MANIFEST_VERSION && m.name === pkg.name && m.version === pkg.version && m.description === pkg.description
  && m.author.name === pkg.author && m.license === pkg.license, "name, version, description, author and licence are package.json's");
check(repoUrl(pkg) === "https://github.com/sgInnora/noracu" && m.repository.url === repoUrl(pkg) && m.documentation.includes(`/blob/v${pkg.version}/`),
  "the repository link has no git+ and no .git; the documentation link is the one of this version's tag");
check(m.server.type === "node" && m.server.entry_point === "src/mcpb-entry.js" && MUST.includes(m.server.entry_point) && m.server.mcp_config.command === "node"
  && JSON.stringify(m.server.mcp_config.args) === JSON.stringify(["${__dirname}/src/mcpb-entry.js"]),
  "the server starts through the shipped src/mcpb-entry.js of the unpacked folder, with node");
const entryCode = readFileSync(entry, "utf8").split("\n").filter((l) => l.trim() && !l.trim().startsWith("//"));
check(entryCode.length === 1 && entryCode[0].trim() === 'import "./server.mjs";',
  `the start file does nothing but load the server: ${JSON.stringify(entryCode)}`);

const env = m.server.mcp_config.env;
check(same(Object.keys(env), ["NORACU_IOS_UDID", "NORACU_LAYERS", "NORACU_PHONE_BACKEND"]),
  `the extension sets the layers, the iPhone backend and the device, and no other variable (nothing that turns on evaluate, a DevTools port or your own Chrome): ${Object.keys(env)}`);
const refs = [...JSON.stringify(m.server.mcp_config).matchAll(/\$\{user_config\.([^}]+)\}/g)].map((x) => x[1]);
check(same(refs, Object.keys(m.user_config)) && refs.every((k) => m.user_config[k].type === "string" && typeof m.user_config[k].default === "string" && m.user_config[k].required === false),
  "every setting is a string with a default, and each is one the server config names (a ${user_config} with no value is left as text by the loader)");

// installed and left alone: the Mac and browser layers, exactly the tools the manifest lists, and a quiet start
const plain = substitute(m, {}, "/Applications/x y");
check(plain.args[0] === "/Applications/x y/src/mcpb-entry.js" && plain.env.NORACU_LAYERS === "mac,browser" && plain.env.NORACU_PHONE_BACKEND === "" && plain.env.NORACU_IOS_UDID === "",
  `the defaults as the loader puts them in: ${JSON.stringify(plain)}`);
const asInstalled = await listTools(entry, { ...clean, ...plain.env });
check(same(names(asInstalled.tools), names(m.tools)) && !m.tools.some((t) => /^(phone|ios)_/.test(t.name)) && asInstalled.version === pkg.version,
  `with the default settings the server lists the manifest's tools and no iPhone tool (${m.tools.length} listed)`);
const firstLine = (s) => String(s || "").split("\n")[0].trim();
check(m.tools.every((t, i) => t.name === asInstalled.tools[i].name && t.description === firstLine(asInstalled.tools[i].description) && t.description),
  "each tool's description in the manifest is the first line of the one the server gives");
check(asInstalled.log.includes("[noracu] ready") && !/\[noracu\] (note|warning)/.test(asInstalled.log),
  `the defaults start the server without a note or a warning: ${asInstalled.log.trim().slice(0, 300)}`);

// iphone added in the settings: every listed tool stays, and the backend's whole iPhone group comes on top
const withSettings = async (settings) => names((await listTools(server, { ...clean, ...substitute(m, settings, "/x").env })).tools);
const mirror = await withSettings({ layers: "mac,browser,iphone" });
const xcuitest = await withSettings({ layers: "mac,browser,iphone", phone_backend: "xcuitest" });
const extra = (all) => all.filter((n) => !names(m.tools).includes(n));
check(m.tools_generated === true && names(m.tools).every((n) => mirror.includes(n) && xcuitest.includes(n))
  && same(extra(mirror), listedIn("phone")) && same(extra(xcuitest), listedIn("ios")) && listedIn("phone").length && listedIn("ios").length,
  `iphone in Layers keeps the listed tools and adds the ${listedIn("phone").length} phone_* tools of docs/tools.md, with xcuitest its ${listedIn("ios").length} ios_* tools instead`);
// a setting left without a value would reach the server as text; a boolean becomes "true" or "false"
const bare = substitute({ ...m, user_config: { layers: { type: "boolean", default: true } } }, {}, "/x");
check(bare.env.NORACU_LAYERS === "true" && bare.env.NORACU_IOS_UDID === "${user_config.ios_udid}", `the loader's rules as copied: ${JSON.stringify(bare.env)}`);

check(m.compatibility.platforms.join() === "darwin" && m.compatibility.runtimes.node === nodeRange(pkg.engines)
  && nodeRange({ node: ">=20" }) === ">=20.0.0" && nodeRange({ node: ">= 22.3" }) === ">=22.3.0", "macOS only, and the Node range is package.json's written out in full");
assert.throws(() => nodeRange({ node: "^20" }), /not of the form/);
passed++;
check(new Set(names(m.tools)).size === m.tools.length && m.tools.every((t) => !t.description.includes("\n")), "the tool names are unique");

// the build's arguments
check(JSON.stringify(parseArgs([])) === JSON.stringify({ outDir: null, keep: false }) && parseArgs(["--out", "a b", "--keep"]).outDir === "a b" && parseArgs(["--keep"]).keep === true,
  "no arguments, a folder for --out, --keep");
check([["--out"], ["--out", "--keep"], ["--out", "-x"], ["--outdir", "x"], ["x"]].every((a) => parseArgs(a).error),
  "--out with nothing or a flag after it, and an argument it does not know, are errors, not folder names");
// the folders looked for, as given and as their real paths
check(same(pathVariants(["/tmp/noracu-mcpb-x", "", "/Users/someone", "/gone"], (p) => {
  if (p === "/gone") throw new Error("ENOENT");
  return p.startsWith("/tmp/") ? `/private${p}` : p;
}), ["/tmp/noracu-mcpb-x", "/private/tmp/noracu-mcpb-x", "/Users/someone", "/gone"]), "a folder is looked for under its real path too (/tmp is /private/tmp on macOS)");

// the bundle: the shipped files, node_modules and the manifest, with no folder of the building machine in them
const files = [...MUST, "manifest.json", ICON, "package.json", "node_modules/playwright/package.json", "node_modules/playwright-core/package.json"];
const tracked = new Set([...MUST, "package.json", "src/notes.md", ICON_SOURCE]);
const deps = ["playwright", "playwright-core"];
const fine = bundleProblems({ files, links: ["node_modules/.bin/playwright"], read: () => Buffer.from("{}"), paths: ["/Users/someone", ""], deps, tracked });
check(Object.values(fine).every((list) => !list.length), `a bundle of the shipped files passes (a link in node_modules/.bin is left to the packer): ${JSON.stringify(fine)}`);
const bad = bundleProblems({
  files: [...files.filter((f) => !["src/server.mjs", "manifest.json", "node_modules/playwright-core/package.json"].includes(f)), "OUTPUTS/note.md", "src/.env", "src/notes.md", "docs/scratch.md"],
  links: ["node_modules/.bin/playwright", "src/link.mjs"],
  read: (f) => Buffer.from(f === "node_modules/playwright/package.json" ? '{"x":"/Users/someone/noracu"}' : "{}"),
  paths: ["/Users/someone"], deps, tracked,
});
check(same(bad.missing, ["src/server.mjs", "node_modules/playwright-core/package.json", "manifest.json"]),
  `a missing server, dependency or manifest is reported: ${JSON.stringify(bad.missing)}`);
check(same(bundleProblems({ files: files.filter((f) => f !== ICON), read: () => Buffer.from("{}"), deps, tracked }).missing, [ICON]),
  "a bundle without its icon is reported");
const untrackedIcon = bundleProblems({ files, read: () => Buffer.from("{}"), deps, tracked: new Set([...tracked].filter((f) => f !== ICON_SOURCE)) });
check(same(untrackedIcon.leaked, [`${ICON} (${ICON_SOURCE} is not tracked)`]), `an icon whose source git does not track is reported: ${JSON.stringify(untrackedIcon.leaked)}`);
const png = readFileSync(join(root, ICON_SOURCE));
check(m.icon === ICON && png.subarray(1, 4).toString() === "PNG" && png.readUInt32BE(16) === 512 && png.readUInt32BE(20) === 512,
  "the manifest names icon.png, and assets/icon-512.png it is copied from is a 512 x 512 PNG");
// in a git checkout, git must track it (a *.png rule in .gitignore once kept it out of the commit that added it)
let isTracked = null;
try { execFileSync("git", ["-C", root, "ls-files", "--error-unmatch", ICON_SOURCE], { stdio: "ignore" }); isTracked = true; }
catch (e) { isTracked = e.code === "ENOENT" ? null : false; }
check(isTracked !== false, `git tracks ${ICON_SOURCE} (skipped where there is no git: ${isTracked === null})`);
check(same(bad.leaked, ["OUTPUTS/note.md", "src/.env", "src/notes.md", "docs/scratch.md"]),
  `internal files, a file in src/ that is not the server's code (tracked or not) and a file git does not track are reported: ${JSON.stringify(bad.leaked)}`);
check(same(bad.links, ["src/link.mjs"]) && same(bad.withPath, ["node_modules/playwright/package.json"]),
  `a symbolic link outside node_modules/.bin and a path of the building machine are reported: ${JSON.stringify([bad.links, bad.withPath])}`);

console.log(`mcpb unit: ${passed}/${passed} passed`);
