// The Claude Desktop extension (.mcpb): what its manifest says about the server, what the loader hands the server,
// and what the bundle may hold. These are the rules of scripts/build-mcpb.mjs, kept apart from it so that
// test/mcpb-unit.mjs can try them without building or packing anything.
import { spawn } from "node:child_process";
import { FORBIDDEN, MUST } from "./pack-rules.mjs";

// the manifest format: 0.3, the one the specification calls current (the packer also knows 0.4, which only adds a
// server type for uv)
// the extension's icon, at the bundle root: assets/icon-512.png, copied there by build-mcpb.mjs; like every other
// file of the bundle, its source must be one git tracks
export const ICON = "icon.png";
export const ICON_SOURCE = "assets/icon-512.png";
export const MANIFEST_VERSION = "0.3";
// the packer, pinned: another version may check the manifest differently
export const PACKER = "@anthropic-ai/mcpb@2.1.2";
// the extension directory's search words: npm's, less the names of other clients
export const MCPB_KEYWORDS = ["mcp", "mcp-server", "macos", "macos-automation", "desktop-automation", "browser-automation", "ui-automation",
  "gui-automation", "accessibility", "playwright", "computer-use", "ai-agent", "claude-desktop", "iphone", "iphone-mirroring", "xcuitest"];
// each setting of the extension and the variable the server reads it from — nothing else is set: whatever the
// npm package leaves off (browser_evaluate, a DevTools port, your own Chrome) the extension leaves off too
export const ENV_OF = { layers: "NORACU_LAYERS", phone_backend: "NORACU_PHONE_BACKEND", ios_udid: "NORACU_IOS_UDID" };

// The settings shown when the extension is installed. Every one has a default: the loader leaves a
// ${user_config.…} that has no value as it is, and the server would then get that text. They are strings that the
// server parses as it parses its environment (a layer name it does not know stops it); a boolean could not become
// NORACU_LAYERS.
export function userConfig(version) {
  return {
    layers: {
      type: "string",
      title: "Layers",
      description: "Comma-separated layers: mac, browser, iphone. The iPhone layers are experimental and off by default; add iphone to enable them. Empty uses mac,browser. An unknown name stops the server.",
      default: "mac,browser",
      required: false,
    },
    // left empty by default: a value here while the iPhone layer is off makes the server note it at every start
    phone_backend: {
      type: "string",
      title: "iPhone backend (experimental)",
      description: `Used only when Layers includes iphone; the iPhone layers are experimental and off by default. Empty or mirror uses iPhone Mirroring and needs a python3 with pyobjc. xcuitest uses a UI-test runner on an unlocked iPhone in Developer Mode or a booted iOS Simulator, and needs Xcode and \`npx noracu@${version} ios-setup\` run once in a terminal. Any other value uses mirror.`,
      default: "",
      required: false,
    },
    ios_udid: {
      type: "string",
      title: "iPhone UDID (experimental xcuitest)",
      description: "Used only with the experimental, off-by-default xcuitest backend: picks the connected iPhone or booted iOS Simulator to drive when there is more than one.",
      default: "",
      required: false,
    },
  };
}

// "git+https://github.com/o/r.git" → "https://github.com/o/r"
export function repoUrl(pkg) {
  return String(pkg.repository?.url || pkg.repository || "").replace(/^git\+/, "").replace(/\.git$/, "");
}

// ">=20" in package.json → ">=20.0.0": the manifest takes a full version
export function nodeRange(engines) {
  const m = /^>=\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?$/.exec(String(engines?.node || "").trim());
  if (!m) throw new Error(`engines.node ${JSON.stringify(engines?.node)} is not of the form >=N`);
  return `>=${m[1]}.${m[2] || 0}.${m[3] || 0}`;
}

const firstLine = (s) => String(s || "").split("\n")[0].trim();

function longDescription(pkg, repo) {
  const doc = (path) => `${repo}/blob/v${pkg.version}/${path}`;
  return [
    "noracu runs on this Mac. It operates Mac apps (macOS 15+) through the Accessibility API and a browser in a profile of its own, sends no Mac input while you use the keyboard or mouse, and reports whether each input was delivered.",
    "",
    "Clicks, drags and keystrokes that need the real pointer or keyboard use `cliclick`: `brew install cliclick`.",
    "",
    "The iPhone layers are experimental and off by default: add `iphone` to Layers in this extension's settings.",
    "",
    `[Usage](${doc("docs/usage.md")}) · [iPhone](${doc("docs/iphone.md")}) · [Security](${doc("SECURITY.md")})`,
  ].join("\n");
}

// the manifest for this package and the tools its server lists with the default settings
export function buildManifest(pkg, tools) {
  const repo = repoUrl(pkg);
  const owner = new URL(repo).pathname.split("/")[1];
  return {
    manifest_version: MANIFEST_VERSION,
    name: pkg.name,
    display_name: pkg.name,
    icon: ICON,
    version: pkg.version,
    description: pkg.description,
    long_description: longDescription(pkg, repo),
    author: { name: pkg.author, url: `https://github.com/${owner}` },
    repository: { type: "git", url: repo },
    homepage: pkg.homepage,
    documentation: `${repo}/blob/v${pkg.version}/docs/usage.md`,
    support: pkg.bugs?.url,
    license: pkg.license,
    keywords: MCPB_KEYWORDS,
    server: {
      type: "node",
      // src/server.mjs itself was turned down by Claude Desktop's installer; the .js start file loads it
      entry_point: "src/mcpb-entry.js",
      mcp_config: {
        command: "node",
        args: ["${__dirname}/src/mcpb-entry.js"],
        env: Object.fromEntries(Object.entries(ENV_OF).map(([key, name]) => [name, `\${user_config.${key}}`])),
      },
    },
    // the Mac and browser tools; the iPhone layer's come on top when it is turned on
    tools: tools.map((t) => ({ name: t.name, description: firstLine(t.description) })),
    tools_generated: true,
    compatibility: { platforms: ["darwin"], runtimes: { node: nodeRange(pkg.engines) } },
    user_config: userConfig(pkg.version),
  };
}

// What the loader hands the server: the manifest's defaults, then the user's settings (a boolean as "true" or
// "false"), put in for ${user_config.…}; ${__dirname} is the folder the extension was unpacked to. A variable with
// no value stays as it is, as the loader leaves it.
export function substitute(manifest, settings, dir) {
  const defaults = Object.entries(manifest.user_config || {}).filter(([, o]) => o.default !== undefined).map(([k, o]) => [k, o.default]);
  const vars = { __dirname: dir };
  for (const [k, v] of Object.entries({ ...Object.fromEntries(defaults), ...settings })) vars[`user_config.${k}`] = typeof v === "boolean" ? (v ? "true" : "false") : String(v);
  const put = (s) => String(s).replace(/\$\{([^}]+)\}/g, (all, name) => (Object.hasOwn(vars, name) ? vars[name] : all));
  const c = manifest.server.mcp_config;
  return { command: c.command, args: (c.args || []).map(put), env: Object.fromEntries(Object.entries(c.env || {}).map(([k, v]) => [k, put(v)])) };
}

// The bundle is what `npm pack` ships, node_modules and manifest.json. The package's must-have and must-not rules
// hold for it; besides, each of its own files must be one git tracks (an untracked note in src/ would otherwise go
// out with the folder), src/ holds only the server's .js and .mjs files, every production dependency is installed,
// no symbolic link is in it outside node_modules/.bin (which the packer leaves out), and no file names a folder of
// the machine that built it.
// files / links: paths inside the bundle (regular files / symbolic links); read(path): a file's bytes; paths: the
// folder names to look for; deps: the production dependencies; tracked: a Set of the paths git tracks
export function bundleProblems({ files, links = [], read, paths = [], deps = [], tracked }) {
  const own = files.filter((f) => !f.startsWith("node_modules/") && f !== "manifest.json" && f !== ICON);
  const needles = [...new Set(paths.filter(Boolean))].map((p) => Buffer.from(p));
  return {
    missing: [...MUST.filter((m) => !own.includes(m)), ...deps.map((d) => `node_modules/${d}/package.json`).filter((f) => !files.includes(f)),
      ...["manifest.json", ICON].filter((f) => !files.includes(f))],
    leaked: [...new Set([...files.filter((f) => FORBIDDEN.some((re) => re.test(f))),
      ...own.filter((f) => f.startsWith("src/") && !/^src\/[^/]+\.m?js$/.test(f)),
      ...own.filter((f) => !tracked.has(f)),
      ...(files.includes(ICON) && !tracked.has(ICON_SOURCE) ? [`${ICON} (${ICON_SOURCE} is not tracked)`] : [])])],
    links: links.filter((f) => !f.startsWith("node_modules/.bin/")),
    withPath: files.filter((f) => { const b = read(f); return needles.some((n) => b.includes(n)); }),
  };
}

// each folder as given and, where it differs, as its real path: os.tmpdir() can be /tmp, whose real path on macOS
// is /private/tmp, and a file that records the real path would slip past the spelling that was given
export function pathVariants(paths, realpath) {
  const out = [];
  for (const p of paths.filter(Boolean)) {
    out.push(p);
    try { const r = realpath(p); if (r && r !== p) out.push(r); } catch { /* a folder that is not there has no other spelling */ }
  }
  return [...new Set(out)];
}

// build-mcpb's arguments: [--out <dir>] [--keep]. A missing folder, or another flag where the folder should be, is
// an error rather than a folder of that name.
export function parseArgs(argv) {
  const at = argv.indexOf("--out");
  const out = at === -1 ? null : argv[at + 1];
  if (at !== -1 && (!out || out.startsWith("-"))) return { error: "--out needs a folder" };
  const unknown = argv.filter((a, i) => a !== "--out" && a !== "--keep" && !(at !== -1 && i === at + 1));
  if (unknown.length) return { error: `unknown argument: ${unknown[0]}` };
  return { outDir: out, keep: argv.includes("--keep") };
}

// initialize and tools/list against `node <server>` started with exactly this environment: { version, tools, log }
// (log: what it wrote to stderr up to its answer). A server that exits, or does not answer within the time, rejects
// instead of hanging the build or the test.
export function listTools(server, env, { timeoutMs = 15000 } = {}) {
  return new Promise((resolve, reject) => {
    const proc = spawn(process.execPath, [server], { stdio: ["pipe", "pipe", "pipe"], env });
    let buf = "", err = "", version, settled = false;
    const done = (fn, v) => { if (settled) return; settled = true; clearTimeout(timer); proc.kill(); fn(v); };
    const timer = setTimeout(() => done(reject, new Error(`the server did not answer within ${timeoutMs} ms`)), timeoutMs);
    const send = (id, method, params) => proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
    proc.stdin.on("error", () => { /* the exit says it */ });
    proc.stderr.on("data", (d) => { err = (err + d).slice(-2000); });
    proc.on("exit", (code, signal) => done(reject, new Error(`the server exited (${signal || `code ${code}`}): ${err.trim().slice(-400)}`)));
    proc.stdout.on("data", (d) => {
      buf += d;
      let nl;
      while ((nl = buf.indexOf("\n")) !== -1) {
        const line = buf.slice(0, nl); buf = buf.slice(nl + 1);
        let m;
        try { m = JSON.parse(line); } catch { continue; }
        if (m.id === 1) {
          version = m.result?.serverInfo?.version;
          if (!version) return done(reject, new Error(`initialize gave no server version: ${line.slice(0, 200)}`));
          send(2, "tools/list", {});
        } else if (m.id === 2) {
          const tools = m.result?.tools;
          if (!Array.isArray(tools) || !tools.length) return done(reject, new Error(`tools/list gave no tools: ${line.slice(0, 200)}`));
          done(resolve, { version, tools, log: err });
        }
      }
    });
    send(1, "initialize", { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "noracu-mcpb" } });
  });
}
