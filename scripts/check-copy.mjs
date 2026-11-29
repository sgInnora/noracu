#!/usr/bin/env node
// The public copy's own check: the README's size budget, and words that must not appear in what people read — a
// comparison with other tools, another vendor's product, a maintainer's name or path, a note left for review, a
// spelling the docs retired. Run from a git checkout (npm run check does). The CHANGELOG is read from its top section
// only ([Unreleased], or the version a release branch has named it): older entries record what was true when they
// shipped.
import { readFileSync, existsSync } from "node:fs";

const README_MAX = 10000, README_TOP_MAX = 3600, LINE_MAX = 300;
import { readdirSync } from "node:fs";
const svgs = (dir) => (existsSync(dir) ? readdirSync(dir).filter((f) => f.endsWith(".svg")).map((f) => `${dir}/${f}`) : []);
const FILES = ["README.md", "docs/README.zh-CN.md", "SECURITY.md", "CHANGELOG.md", "CONTRIBUTING.md", "server.json", "package.json",
  "glama.json", "docs/usage.md", "docs/troubleshooting.md", "docs/known-issues.md", "docs/apps.md", "docs/architecture.md",
  "docs/iphone.md", "docs/tools.md", "docs/ios-runner-protocol.md", ...svgs("docs"), ...svgs("assets")];
// Chinese is the Chinese README's; elsewhere it may stand only inside code (IME-safe typing examples are data) and on
// the README's language switcher
const CJK = /[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]/;
const SWITCHER = /^(?:\*\*English\*\*|English) [·|] \[简体中文\]\(docs\/README\.zh-CN\.md\)$/;
// [pattern, why]; matched per line
const BANNED = [
  [/\b(?:unlike|better than|faster than|safer than|compared (?:to|with)|the only (?:MCP|server|tool)|the first (?:MCP|server|tool)|best-in-class|industry-leading|state-of-the-art|world'?s first)\b/i, "a comparison or superlative"],
  [/\b(?:ChatGPT|OpenAI)\b/, "another vendor's product"],
  [/docs\/analysis|re-findings|\.planning\/|OUTPUTS\//, "internal material"],
  [/\/Users\/(?!alex\b|<|you\b)[\w.-]+/, "a personal path"],
  [/\[check\]/i, "a review note left in"],
  [/--doctor\b/, "the retired spelling (write: noracu doctor)"],
  [/observation[- ]only/i, "read-only mode is not observation-only (browser_launch and browser_navigate still work)"],
];
const fail = [];
const read = (f) => (existsSync(f) ? readFileSync(f, "utf8") : null);

const readme = read("README.md");
if (readme !== null) {
  const bytes = Buffer.byteLength(readme);
  if (bytes > README_MAX) fail.push(`README.md is ${bytes} bytes (at most ${README_MAX})`);
  const cut = readme.indexOf("\n## How it behaves");
  const top = cut < 0 ? readme : readme.slice(0, cut + 1);
  if (Buffer.byteLength(top) > README_TOP_MAX) fail.push(`README.md through Quickstart is ${Buffer.byteLength(top)} bytes (at most ${README_TOP_MAX})`);
}
for (const f of FILES) {
  let text = read(f);
  if (text === null) continue;
  if (f === "CHANGELOG.md") { const top = text.indexOf("\n## ["), end = top < 0 ? -1 : text.indexOf("\n## [", top + 1); text = end < 0 ? text : text.slice(0, end); }
  let fenced = false;
  text.split("\n").forEach((line, i) => {
    if (/^\s*```/.test(line)) fenced = !fenced;
    if (f !== "docs/README.zh-CN.md" && !fenced && !SWITCHER.test(line.trim()) && CJK.test(line.replace(/`[^`]*`/g, ""))) fail.push(`${f}:${i + 1}: Chinese outside the Chinese README and code — ${line.trim().slice(0, 80)}`);
    if ((f === "README.md" || f === "docs/README.zh-CN.md") && [...line].length > LINE_MAX) fail.push(`${f}:${i + 1} is ${[...line].length} characters long (at most ${LINE_MAX})`);
    for (const [re, why] of BANNED) if (re.test(line)) fail.push(`${f}:${i + 1}: ${why} — ${line.trim().slice(0, 120)}`);
  });
}
const server = read("server.json");
if (server !== null) { try { const d = JSON.parse(server).description || ""; if (d.length > 100) fail.push(`server.json description is ${d.length} characters (at most 100)`); } catch { fail.push("server.json does not parse"); } }
if (fail.length) { console.log(`check-copy: ${fail.length} problem(s)\n  ${fail.join("\n  ")}`); process.exit(1); }
console.log(`check-copy: README ${Buffer.byteLength(readme || "")} bytes; ${FILES.filter(existsSync).length} files clean`);
