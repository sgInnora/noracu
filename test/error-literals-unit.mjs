// Every error text written in src/ opens with its code, says nothing to "you", names no inner mechanism, ends with the
// delivery marker if it has one, and stays within 240 characters (counting a ${…} that names a string constant of the
// same file, such as the delivery marker, at that constant's length, and any other ${…} as 12: a number, an id or a
// short name; text from outside is cut to 80 where it is put in). An uncoded message cannot
// come back: a new one fails here unless it is added to a list below with the reason it may be different.
// Reads the source only — no server, nothing on the Mac — so it runs the same under NORACU_CI=1.
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const FILES = readdirSync(join(ROOT, "src")).filter((f) => /\.(m?js)$/.test(f)).map((f) => `src/${f}`);

// texts that never reach an agent as they are: the command line of `noracu ios-setup` (a person reads it in a terminal),
// checks of the runner's own launch settings, and engine or page-script results that the server turns into a coded
// message before it answers
const NOT_AN_ANSWER = new Set([
  "src/ios-setup.js",
]);
const INNER = [
  /^bgpost\b/,                                      // bg-inject.js results; the server words them (bgWhy)
  /^token must be|^bind must be|^port must be|^xctestrun must be|^udid is not a device identifier$/, // runner launch settings
  /^window\.open threw$/, /^no document$/, /^scroll world: /,   // page scripts, caught where they are made
  /^TOOL_HINTS out of sync/,                         // a start-up self-check
  /^unknown condition /, /^could not build an accessibility point\/size value$/, /^\$\{…\} is not an executable file$/, // engine
];

function readLiteral(src, i, exprs = []) {
  const q = src[i];
  let j = i + 1, out = "";
  while (j < src.length) {
    const c = src[j];
    if (c === "\\") { out += src.slice(j, j + 2); j += 2; continue; }
    if (c === q) return [j + 1, out];
    if (q === "`" && c === "$" && src[j + 1] === "{") {
      let depth = 1, k = j + 2;
      while (k < src.length && depth > 0) {
        const d = src[k];
        if (d === "'" || d === '"' || d === "`") { k = readLiteral(src, k)[0]; continue; }
        if (d === "{") depth++; else if (d === "}") depth--;
        k++;
      }
      exprs.push(src.slice(j + 2, k - 1).trim());
      out += "${…}"; j = k; continue;
    }
    out += c; j++;
  }
  return [j, out];
}

const results = [];
let literals = 0;
// an error site: `error:`, `new Refusal(`, `throw new Error(`, and `error: someName || ` before a fallback text
const SITE = /(?:\berror:\s*(?:[A-Za-z_$][\w$.?]*\s*\|\|\s*)?|new Refusal\(\s*|\bthrow new Error\(\s*)(?=[`"'])/g;
for (const f of FILES) {
  if (NOT_AN_ANSWER.has(f)) continue;
  const src = readFileSync(join(ROOT, f), "utf8");
  // the file's string constants (the delivery markers among them), by name, for the length check
  const consts = new Map([...src.matchAll(/\bconst ([A-Z][A-Z0-9_]*) = (["'])((?:\\.|(?!\2).)*)\2;/g)].map((c) => [c[1], c[3].length]));
  let m;
  SITE.lastIndex = 0;
  while ((m = SITE.exec(src))) {
    const start = m.index + m[0].length;
    const exprs = [];
    const [end, text] = readLiteral(src, start, exprs);
    SITE.lastIndex = end;
    literals++;
    const at = `${f}:${src.slice(0, start).split("\n").length}`;
    // a structured error: the field holds the code alone (the message is another field), or a code built in code
    if (/^[a-z][a-z0-9_]*$/.test(text) || /^\$\{…\}/.test(text)) continue;
    if (INNER.some((r) => r.test(text))) continue;
    const code = (text.match(/^([a-z][a-z0-9_]*): /) || [])[1];
    const bare = text.replace(/\$\{…\}/g, "");
    const size = bare.length + exprs.reduce((n, e) => n + (consts.get(e) ?? 12), 0);
    const problems = [];
    if (!code) problems.push("does not open with a code");
    if (/\byou(?:r|rs|rself)?\b/i.test(bare)) problems.push('says "you"');
    if (/\bbgpost\b|\bTOCTOU\b|\bTTL\b|fail closed|CGWindowID|\bimctl\b(?!_)/.test(bare.replace(/^imctl_[a-z_]+: /, ""))) problems.push("names an inner mechanism");
    if (/\(delivery=/.test(text) && !/\(delivery=[a-z_]+, retry=(?:safe|unsafe|\$\{…\})\)\s*(?:\$\{…\})?$/.test(text)) problems.push("the delivery marker is not last");
    if (size > 240) problems.push(`${size} characters`);
    results.push({ at, text, problems });
  }
}
const bad = results.filter((r) => r.problems.length);
for (const r of bad) console.log(`❌ ${r.at} ${r.problems.join(", ")} :: ${r.text.slice(0, 160)}`);
console.log(`${bad.length ? "❌" : "✅"} error literals: ${results.length - bad.length}/${results.length} of the ${literals} found in src/ keep the shape`);

// The XCUITest session's structured answers — { error: "code", message: "…" } — reach an agent as
// "code: message<hint> (delivery=…, retry=…)": code, message, the code's hint and the longer marker stay within 240
const SESSION = "src/ios-session.js";
const longAnswers = [];
{
  const src = readFileSync(join(ROOT, SESSION), "utf8");
  const hints = Object.fromEntries([...src.matchAll(/^\s{4}([a-z_]+): "((?:\\.|[^"])*)",$/gm)].map((h) => [h[1], h[2].length]));
  const MARK = 1 + "(delivery=not_delivered, retry=safe)".length;
  src.split("\n").forEach((line, n) => {
    const m = line.match(/error(?:\s*===\s*|:\s*)"([a-z_]+)"[^\n]*?message:\s*"((?:\\.|[^"])*)"/);
    if (!m) return;
    const size = m[1].length + 2 + m[2].length + (/plain:\s*true/.test(line) ? 0 : hints[m[1]] || 0) + MARK;
    if (size > 240) longAnswers.push(`${SESSION}:${n + 1} ${m[1]} (${size} characters)`);
  });
}
for (const at of longAnswers) console.log(`❌ ${at}`);
console.log(`${longAnswers.length ? "❌" : "✅"} the XCUITest session's structured answers stay within 240 characters`);

// Nothing an agent reads speaks to "you" — results, hints, engine messages and descriptions included, not only the error
// literals above: they say "the person" for whoever is at the Mac. The command line's own texts (doctor, ios-setup) speak
// to the person reading the terminal and may. Comment lines and trailing comments are skipped.
const TO_PERSON = new Set(["src/doctor.js", "src/ios-setup.js"]);
const youAt = [];
// the iPhone Mirroring driver's command line prints what the phone_* tools answer
for (const f of [...FILES, "imctl/src/imctl/cli.py"]) {
  if (TO_PERSON.has(f)) continue;
  readFileSync(join(ROOT, f), "utf8").split("\n").forEach((line, n) => {
    const code = f.endsWith(".py") ? line.replace(/^\s*#.*$/, "").replace(/\s#\s.*$/, "")
      : line.replace(/^\s*(?:\/\/|\/\*|\*).*$/, "").replace(/(^|[^:])\/\/.*$/, "$1");
    if (/\byou(?:r|rs|rself)?\b/i.test(code)) youAt.push(`${f}:${n + 1}`);
  });
}
for (const at of youAt) console.log(`❌ ${at} says "you" in a text an agent reads`);
console.log(`${youAt.length ? "❌" : "✅"} no text in src/ or the Mirroring driver's command line that an agent reads says "you"${youAt.length ? ` (${youAt.length} lines)` : ""}`);
process.exit(bad.length || youAt.length || longAnswers.length ? 1 : 0);
