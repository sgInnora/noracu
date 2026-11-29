// The error answers of the tools, as an agent reads them: `code: what happened — what to do (delivery=…, retry=…)`.
// Each answer here opens with its code, names the call to make next, ends with the delivery marker when the tool acts
// or changes a session (and only then), never addresses the person as "you", and stays within 240 characters.
// CI-safe: the servers this starts get calls that are refused before anything is opened, sent or launched.
import { spawn } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { evaluateApproval, stopFileBlocked } from "../src/approval.js";

const SERVER = fileURLToPath(new URL("../src/server.mjs", import.meta.url));
const results = [];
function check(name, cond, detail = "") {
  results.push(Boolean(cond));
  console.log(`${cond ? "✅" : "❌"} ${name}${!cond && detail ? ` | ${String(detail).slice(0, 300)}` : ""}`);
}

function startServer(env = {}) {
  const p = spawn(process.execPath, [SERVER], {
    stdio: ["pipe", "pipe", "ignore"],
    env: { ...process.env, NORACU_CI: "1", NORACU_USER_IDLE_S: "0", NORACU_LAYERS: "mac,browser", NORACU_TRACE: "", ...env },
  });
  let buf = "", id = 0;
  const pending = new Map();
  p.stdout.on("data", (d) => {
    buf += d;
    let nl;
    while ((nl = buf.indexOf("\n")) !== -1) {
      const line = buf.slice(0, nl); buf = buf.slice(nl + 1);
      if (!line.trim()) continue;
      try { const m = JSON.parse(line); if (pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } } catch { /* not a reply */ }
    }
  });
  const rpc = (method, params) => new Promise((resolve) => {
    const n = ++id;
    const t = setTimeout(() => { pending.delete(n); resolve({ timedOut: true }); }, 30000);
    pending.set(n, (m) => { clearTimeout(t); resolve(m); });
    p.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: n, method, params }) + "\n");
  });
  const call = async (name, args = {}) => {
    const r = await rpc("tools/call", { name, arguments: args });
    return { isError: Boolean(r?.result?.isError), text: String(r?.result?.content?.[0]?.text ?? (r.timedOut ? "(no answer)" : "")) };
  };
  return { call, rpc, stop: () => p.kill() };
}

const SUFFIX = /\(delivery=(?:delivered_verified|delivered_unverified|not_delivered|unknown), retry=(?:safe|unsafe)\)$/;
// the shape every error answer here keeps; acts: the tool acts or changes a session, so the marker ends the text
function shaped(text, acts) {
  const body = text.replace(/^ERROR: /, "");
  const problems = [];
  if (!text.startsWith("ERROR: ")) problems.push("not an error");
  if (!/^[a-z][a-z0-9_]*: /.test(body)) problems.push("no code");
  if (/\byou(?:r|rs)?\b/i.test(body)) problems.push('says "you"');
  if (body.length > 240) problems.push(`${body.length} characters`);
  if (acts && !SUFFIX.test(body)) problems.push("no delivery marker at the end");
  if (!acts && /\(delivery=/.test(body)) problems.push("a read with a delivery marker");
  return problems;
}

const dir = mkdtempSync(join(tmpdir(), "noracu-error-texts-"));
const stopFile = join(dir, "stop");
writeFileSync(stopFile, "");
const trace = join(dir, "trace.jsonl"), traceRo = join(dir, "trace-ro.jsonl");
const s = startServer({ NORACU_ENABLE_EVAL: "1", NORACU_TRACE: trace });
const ro = startServer({ NORACU_READ_ONLY: "1", NORACU_TRACE: traceRo });
const stopped = startServer({ NORACU_STOP_FILE: stopFile });
const blank = startServer({ NORACU_STOP_FILE: " " });
// the iPhone Mirroring layer with its driver missing: every phone tool stops before anything reaches the phone
const phone = startServer({ NORACU_LAYERS: "mac,browser,iphone", NORACU_IMCTL_DIR: join(dir, "no-driver") });
// the code the call log (NORACU_TRACE) has for the last call of a tool
const logged = (file, tool) => {
  try { return readFileSync(file, "utf8").trim().split("\n").map((l) => JSON.parse(l)).filter((l) => l.tool === tool).pop()?.code ?? null; }
  catch { return null; }
};
try {
  for (const srv of [s, ro, stopped, blank, phone]) await srv.rpc("initialize", { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "error-texts", version: "0" } });

  // no session open: one answer, with the marker on the tools that act or change the session
  const NO_BROWSER = "no_browser: no browser session is open — call browser_launch first";
  const reads = [["browser_snapshot", {}], ["browser_read", {}], ["browser_screenshot", {}]];
  const acts = [["browser_navigate", { url: "https://example.com/" }], ["browser_click", { selector: "#x" }], ["browser_fill", { selector: "#x", value: "a" }],
    ["browser_press_key", { key: "Enter" }], ["browser_type", { text: "a" }], ["browser_scroll", {}], ["browser_evaluate", { js: "1" }], ["browser_tabs", { action: "list" }]];
  for (const [tool, args] of reads) {
    const r = await s.call(tool, args);
    check(`${tool} with no session: ${NO_BROWSER}`, r.isError && r.text === `ERROR: ${NO_BROWSER}`, r.text);
  }
  for (const [tool, args] of acts) {
    const r = await s.call(tool, args);
    check(`${tool} with no session: the same, with the marker`, r.isError && r.text === `ERROR: ${NO_BROWSER} (delivery=not_delivered, retry=safe)`, r.text);
  }
  const close = await s.call("browser_close", {});
  check("browser_close with no session: no_browser, nothing to close", close.isError && /^ERROR: no_browser: no browser session is open, so there is nothing to close \(delivery=not_delivered, retry=safe\)$/.test(close.text) && !shaped(close.text, true).length, close.text);
  const closeId = await s.call("browser_close", { browser_id: "b-0000beef" });
  check("browser_close with an unknown browser_id: no_browser, and how to close the open one", closeId.isError && /^ERROR: no_browser: there is no browser session b-0000beef — call browser_close without browser_id/.test(closeId.text) && !shaped(closeId.text, true).length, closeId.text);

  // opt-in switches that are off: the switch, the call that works instead, and the person
  const chrome = await s.call("browser_launch", { chrome: true });
  check("chrome:true without NORACU_ALLOW_CHROME: policy_denied, browser_launch {} or the person", chrome.isError && /^ERROR: policy_denied: chrome:true needs NORACU_ALLOW_CHROME=1 on the server — call browser_launch \{\} for the separate browser, or stop and tell the person/.test(chrome.text) && !shaped(chrome.text, true).length, `${chrome.text} ${shaped(chrome.text, true)}`);
  const cdp = await s.call("browser_launch", { cdp_port: 9333 });
  check("cdp_port without NORACU_ALLOW_CDP: policy_denied, browser_launch {} or the person", cdp.isError && /^ERROR: policy_denied: attaching to a DevTools port needs NORACU_ALLOW_CDP=1 .*call browser_launch \{\} for the separate browser, or stop and tell the person/.test(cdp.text) && !shaped(cdp.text, true).length, `${cdp.text} ${shaped(cdp.text, true)}`);

  // read-only: the two ways into an app the person uses are refused with read_only, never "observation-only"
  for (const [what, args] of [["chrome:true", { chrome: true }], ["cdp_port", { cdp_port: 9333 }]]) {
    const r = await ro.call("browser_launch", args);
    check(`read-only: browser_launch with ${what} is read_only, with browser_launch {} as the way on`,
      r.isError && r.text.startsWith(`ERROR: read_only: browser_launch with ${what} is refused under NORACU_READ_ONLY=1 — call browser_launch {} for the separate browser, or stop and tell the person`)
        && !/observation-only/.test(r.text) && !shaped(r.text, true).length, `${r.text} ${shaped(r.text, true)}`);
  }

  // every answer above keeps the shape
  for (const [tool, args, actsHere] of [...reads.map(([t, a]) => [t, a, false]), ...acts.map(([t, a]) => [t, a, true])]) {
    const r = await s.call(tool, args);
    const p = shaped(r.text, actsHere);
    check(`${tool}: code first, no "you", within 240 characters, marker ${actsHere ? "at the end" : "absent"}`, !p.length, `${r.text} ${p}`);
  }

  // an argument error opens with invalid_args (it opened with the tool's name), the marker only on a tool that acts
  const noTarget = await s.call("mac_click", {});
  check("mac_click with no target: invalid_args first, the argument check after it, the marker", noTarget.isError && noTarget.text.startsWith("ERROR: invalid_args: mac_click: ") && !shaped(noTarget.text, true).length, `${noTarget.text} ${shaped(noTarget.text, true)}`);
  const deep = await s.call("mac_ax_state", { depth: 99 });
  check("mac_ax_state with a depth out of range: invalid_args, no marker (it only reads)", deep.isError && deep.text.startsWith("ERROR: invalid_args: mac_ax_state: ") && !shaped(deep.text, false).length, `${deep.text} ${shaped(deep.text, false)}`);
  check("the call log has invalid_args for it", logged(trace, "mac_click") === "invalid_args", logged(trace, "mac_click"));
  // a refusal the argument check gives keeps its own code, in the answer and in the call log
  const quit = await s.call("mac_key", { key: "cmd-q" });
  check("mac_key cmd-q without force: policy_denied with what it does and the safer call, logged as policy_denied",
    quit.isError && quit.text.startsWith('ERROR: policy_denied: "cmd-q" quits the frontmost app — pass force:true if that is intended') && !/nothing was sent;/.test(quit.text)
      && !shaped(quit.text, true).length && logged(trace, "mac_key") === "policy_denied", `${quit.text} ${shaped(quit.text, true)} ${logged(trace, "mac_key")}`);

  // read-only: every refusal is read_only, the person decides, and only tools that act carry the marker
  const roClick = await ro.call("mac_click", { x: 10, y: 10 });
  check("read-only: mac_click is read_only, with the marker",
    roClick.text === "ERROR: read_only: mac_click is refused under NORACU_READ_ONLY=1 — stop and tell the person if the task needs it; do not retry or work around it (delivery=not_delivered, retry=safe)", roClick.text);
  const roClip = await ro.call("mac_clipboard_read", {});
  check("read-only: mac_clipboard_read is read_only, without the marker (it only reads)",
    roClip.text === "ERROR: read_only: mac_clipboard_read is refused under NORACU_READ_ONLY=1 — stop and tell the person if the task needs it; do not retry or work around it", roClip.text);
  const roWait = await ro.call("mac_wait", { condition: "notification" });
  check('read-only: mac_wait on "notification" is read_only (it opened with "mac_wait"), logged as read_only, no marker',
    roWait.text === 'ERROR: read_only: mac_wait with condition "notification" is refused under NORACU_READ_ONLY=1 — wait on another condition, or stop and tell the person' && logged(traceRo, "mac_wait") === "read_only", `${roWait.text} ${logged(traceRo, "mac_wait")}`);
  await ro.call("browser_launch", { chrome: true });
  check("read-only: browser_launch chrome:true is logged as read_only", logged(traceRo, "browser_launch") === "read_only", logged(traceRo, "browser_launch"));

  // the stop file: the person's brake — the agent stops, tells them, and leaves the file alone
  const STOPPED = `ERROR: user_stopped: the person at the Mac stopped noracu's input (${stopFile.slice(0, 80)} exists) — stop and tell the person; do not remove that file, retry or work around it (delivery=not_delivered, retry=safe)`;
  for (const [tool, args] of [["mac_key", { key: "return" }], ["browser_click", { selector: "#x" }]]) {
    const r = await stopped.call(tool, args);
    check(`stop file: ${tool} is user_stopped, and the agent is told to leave the file alone`, r.text === STOPPED, r.text);
  }
  const blankStop = await blank.call("mac_key", { key: "return" });
  check("a blank NORACU_STOP_FILE: stop_check_error for the person, no retry", blankStop.text.startsWith("ERROR: stop_check_error: NORACU_STOP_FILE is set but blank — stop and tell the person") && !/fail closed/.test(blankStop.text) && !shaped(blankStop.text, true).length, blankStop.text);

  // app rules (src/approval.js, read in this process): the refusals the person has to lift
  delete process.env.NORACU_DENY_APPS;
  delete process.env.NORACU_APPROVAL_FILE;
  const term = evaluateApproval({ bundleId: "com.apple.Terminal", appName: "Terminal" });
  check("the default deny list: the reason names it and what the person can do", term.verdict === "deny" && term.reason === 'on the default deny list of terminals and IDEs ("com.apple.Terminal"); the person can allow it by naming it exactly in an approval file', term.reason);
  process.env.NORACU_DENY_APPS = "com.example.denied";
  const own = evaluateApproval({ bundleId: "com.example.denied", appName: "Denied" });
  check("NORACU_DENY_APPS: the reason names the person's own list", own.verdict === "deny" && own.reason === 'on NORACU_DENY_APPS ("com.example.denied")', own.reason);
  delete process.env.NORACU_DENY_APPS;
  const missing = join(dir, "missing.json");
  process.env.NORACU_APPROVAL_FILE = missing;
  const gone = evaluateApproval({ bundleId: "com.example.app", appName: "App" }).error || "";
  check("an approval file that is not there: approval_file_error for the person to fix, no retry, no \"fail closed\"",
    gone === `approval_file_error: ${missing} does not exist — stop and tell the person to fix NORACU_APPROVAL_FILE; do not retry or work around it (delivery=not_delivered, retry=safe)` && !shaped(`ERROR: ${gone}`, true).length, gone);
  const rules = join(dir, "rules.json");
  writeFileSync(rules, JSON.stringify({ ask: ["com.example.ask"], allow: ["com.example.ok"] }));
  chmodSync(rules, 0o644);
  process.env.NORACU_APPROVAL_FILE = rules;
  const loose = evaluateApproval({ bundleId: "com.example.ok", appName: "Ok" }).error || "";
  check("an approval file others can read: approval_file_insecure, its mode, for the person", loose.startsWith(`approval_file_insecure: ${rules} must be mode 0600 (it is 0644) — stop and tell the person`) && !shaped(`ERROR: ${loose}`, true).length, loose);
  chmodSync(rules, 0o600);
  const ask = evaluateApproval({ bundleId: "com.example.ask", appName: "Ask" }).reason || "";
  check('"ask": approval_required, the person decides, the agent does not edit the file',
    ask === 'approval_required: "com.example.ask" is listed under "ask" in the approval file — stop and tell the person, who decides by moving it to "allow"; do not edit the file, retry or work around it (delivery=not_delivered, retry=safe)' && !shaped(`ERROR: ${ask}`, true).length, ask);
  const unlisted = evaluateApproval({ bundleId: "com.example.new", appName: "New" }).reason || "";
  check("an app the file does not list: approval_required, the person adds it, the agent does not edit the file",
    unlisted.startsWith('approval_required: "com.example.new" is not listed in the approval file — stop and tell the person, who decides by adding it to "allow" or "deny"; do not edit the file') && !shaped(`ERROR: ${unlisted}`, true).length, unlisted);
  delete process.env.NORACU_APPROVAL_FILE;
  process.env.NORACU_STOP_FILE = stopFile;
  check("stopFileBlocked gives the same text the tools answer with", `ERROR: ${stopFileBlocked()}` === STOPPED, stopFileBlocked());
  delete process.env.NORACU_STOP_FILE;

  // iPhone Mirroring with no driver: imctl_unavailable is a refusal for the person; the code is the logged one, and no
  // inner name is in the words after it
  const DRIVER = "ERROR: imctl_unavailable: the bundled iPhone Mirroring driver is missing, or NORACU_IMCTL_DIR points to the wrong place — stop and tell the person to reinstall noracu or fix NORACU_IMCTL_DIR; do not retry";
  const tap = await phone.call("phone_tap", { x: 0.5, y: 0.5 });
  check("phone_tap with the driver missing: imctl_unavailable for the person, with the marker", tap.text === `${DRIVER} (delivery=not_delivered, retry=safe)` && !shaped(tap.text, true).length, `${tap.text} ${shaped(tap.text, true)}`);
  const status = await phone.call("phone_status", {});
  check("phone_status with the driver missing: the same, without the marker (it only reads)", status.text === DRIVER, status.text);
  const swipe = await phone.call("phone_swipe", { from: [0.5, 0.5], to: [0.5, 2] });
  check("phone_swipe out of range: invalid_args from the argument check, with the marker", swipe.text.startsWith("ERROR: invalid_args: phone_swipe: ") && !shaped(swipe.text, true).length, swipe.text);
} finally {
  for (const srv of [s, ro, stopped, blank, phone]) srv.stop();
  rmSync(dir, { recursive: true, force: true });
}

const failed = results.filter((x) => !x).length;
console.log(`\n${results.length - failed}/${results.length} passed`);
process.exit(failed ? 1 : 0);
