# noracu

**A local MCP server that lets Claude Desktop, Claude Code, Cursor or any stdio MCP client operate macOS apps and a browser. It sends no Mac input while you use the keyboard or mouse, and it reports whether each input was delivered.**

No API key, no telemetry. The iPhone layers are experimental and off by default.
Requires Node.js 20+, and macOS 15+ for the Mac layer; the browser layer runs wherever Playwright does.
Tested on one Apple silicon Mac on macOS 27.2, plus an install-and-read test on macOS 26.7.1 ([details](docs/known-issues.md#where-it-was-tested)).

English · [简体中文](docs/README.zh-CN.md)

[![npm](https://img.shields.io/npm/v/noracu.svg)](https://www.npmjs.com/package/noracu)
[![node](https://img.shields.io/badge/node-%3E%3D20-brightgreen.svg)](https://nodejs.org)
[![license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![sgInnora/noracu MCP server](https://glama.ai/mcp/servers/sgInnora/noracu/badges/score.svg)](https://glama.ai/mcp/servers/sgInnora/noracu)

![noracu demo](https://github.com/sgInnora/noracu/releases/download/v0.3.3/noracu-demo.gif)

*In noracu's own browser profile, the agent reads a number from a local demo page and types it into a new TextEdit document; when you move the mouse, Mac input returns `user_active` and types nothing until you stop.*

## What it does

- **Mac:** 20 `mac_*` tools read and operate apps through the Accessibility API; clicks, drags and keystrokes that need the real
  pointer or keyboard use `cliclick`.
- **Browser:** 13 `browser_*` tools drive Playwright in a profile of its own, or your own Chrome when you opt in.
- **iPhone (experimental, off by default):** iPhone Mirroring (`phone_*`) or an Xcode UI-test runner on the phone (`ios_*`);
  see [docs/iphone.md](docs/iphone.md).

Observe an app or page, then act on an element by its `element_index` from that observation. The index is valid for 30 s, and noracu checks it again before acting.
Every input reports `delivered_verified`, `delivered_unverified`, `not_delivered` or `unknown`, with `retry=safe` or `retry=unsafe`.

## Quickstart

### 1. Install

In a folder you keep (noracu runs no install script):

```bash
npm install noracu
brew install cliclick   # for clicks, drags and keystrokes that need the real pointer or keyboard
npx noracu doctor       # checks this Mac and prints your client configuration
```

### 2. Configure your MCP client

Paste what `noracu doctor` printed: a `claude mcp add` command for Claude Code, or a JSON entry for Claude Desktop or Cursor, with
this Mac's absolute paths. Quit the client completely (its menu-bar icon too) and reopen it. To write the entry by hand, see
[docs/troubleshooting.md](docs/troubleshooting.md#configure-a-client-by-hand).

### 3. Grant macOS permissions

In System Settings → Privacy & Security, turn on **Accessibility** and **Screen & System Audio Recording** (macOS 27: **Device
Control and Data Access**) for what runs noracu: with Claude Desktop, the `node` in your configuration (it starts each
server as a process of its own); with Cursor, Cursor; with Claude Code, the terminal. Quit and reopen the client.
`mac_status` reports both permissions and whether `cliclick` was found, and names what to turn on when one is off.

### 4. Try it

- "Call noracu's mac_status and tell me what is missing."
- "With noracu, read the Finder window in front and list what is in it."
- "With noracu, open example.com in the browser and tell me what the page says." The first launch downloads Chromium and may
  answer `browser_installing`; ask again in a minute.

## How it behaves

- **Stale targets and covered physical clicks get nothing.** An expired or changed `element_index` returns
  `element_no_longer_valid`; a physical Mac click or drag on a covered target returns `occluded`. Nothing is sent in either case.
- **Read `retry` before repeating a call.** `retry=safe` means repeating it is safe; with `retry=unsafe` part or all of the input
  may have gone out, so observe again first.
- **The person at the Mac goes first.** If the keyboard or mouse was used in the last 2 s, `mac_*` input (and Mirroring `phone_*`
  input, experimental and off by default) waits out those 2 s once and, if you are still using them, returns `user_active` with
  nothing sent. `browser_*` and `ios_*` input do not wait. `NORACU_USER_IDLE_S=0` turns the wait off.
- **Read-only mode.** `NORACU_READ_ONLY=1` refuses all input, `browser_tabs`, and the clipboard and notification reads; standalone
  `browser_launch` and `browser_navigate` still work, so a page still loads.
- **Stop file.** While the file named by `NORACU_STOP_FILE` exists, every input tool, the browser's included, returns
  `user_stopped` and sends nothing; delete the file to resume.
- **Common terminals and IDEs are refused by default.** Input to them (terminals, and IDEs with a built-in terminal) returns
  `input_denied`; `NORACU_DENY_APPS` changes the list, and `NORACU_APPROVAL_FILE` adds allow / ask / deny rules (`approval_required`).
- **Page scripts and `file://` are off by default.** `browser_evaluate` returns `eval_disabled` unless `NORACU_ENABLE_EVAL=1`;
  `file://` pages need `NORACU_ALLOW_FILE_URL=1`.
- **One read can set a flag.** `mac_ax_state` and `mac_find` try to set `AXManualAccessibility` on Electron and Chromium apps so
  their pages show in the tree (Google Chrome refuses it); `web_accessibility: false` or read-only mode leaves it alone.
- **Local, no telemetry.** noracu makes no internet connections of its own at run time except Playwright's one-time Chromium
  download (`NORACU_DISABLE_AUTO_INSTALL=1` turns it off). Pages make their own; your MCP client sends tool results, text and
  screenshots included, to its model.

## What it does not protect against

- **Deceptive content.** Screen text, accessibility labels, OCR and pages reach your model unfiltered; noracu does not detect
  prompt injection or fake dialogs. Start with `NORACU_READ_ONLY=1` and keep your client's approval prompts on.
- **No sandbox, no screen redaction.** noracu acts with your MCP client's privileges in signed-in apps; visible secrets, codes and
  banners reach the model; macOS privacy-consent and administrator dialogs are not recognized; noracu does not restrict the host's
  own shell or file tools.
- **Actions you may not see.** Accessibility actions and background clicks do not move the pointer (`NORACU_NO_BGPOST=1` turns
  background clicks off); physical clicks in Electron and Chromium apps move the real pointer unless driven through `cdp_port`
  ([docs/usage.md](docs/usage.md#electron-over-devtools)).
- **App rules judge input only.** The deny list and the approval file do not stop `mac_app` launching, activating or quitting an
  app (a `cdp_port` launch excepted) or `mac_window` moving windows.
- **The iPhone layers (experimental, off by default).** What the phone shows (notifications, messages, codes) reaches the model;
  some iOS apps react to each Mirroring capture as to a screenshot; XCUITest needs an unlocked phone. See [docs/iphone.md](docs/iphone.md).

See [SECURITY.md](SECURITY.md) for every default and switch, the [threat model](SECURITY.md#threat-model) and private reporting;
[docs/known-issues.md](docs/known-issues.md) lists known limits.

## Non-goals

- No model inside: noracu observes and acts; your MCP client decides.
- No Windows or Linux desktop layer.
- No hosted service or account.
- No shell tool.

## Docs

- [docs/usage.md](docs/usage.md): walkthroughs, environment variables, error reference
- [docs/tools.md](docs/tools.md): every tool and argument, generated from the server
- [docs/troubleshooting.md](docs/troubleshooting.md): hand-written configuration, upgrades, permission problems
- [docs/iphone.md](docs/iphone.md): setup and limits of the experimental, off-by-default iPhone backends
- [docs/known-issues.md](docs/known-issues.md): known limits and changes not re-tested on a real machine
- [docs/apps.md](docs/apps.md): apps noracu was run against, and how to report another
- [docs/architecture.md](docs/architecture.md): how the server, the Mac engine and the drivers fit together
- [SECURITY.md](SECURITY.md): defaults, switches, threat model, private reporting

## Roadmap

Areas being considered, not commitments:

- Browser actions: `hover`, `set_value`, `wait_for`.
- Smaller Mac observations: element frames on request, shorter action lists.
- Reading an app's windows on another Space without switching to it.
- Opening Notification Center history when the menu-bar clock is not exposed to accessibility.
- iPhone Mirroring (experimental, off by default): `element_index` over OCR regions, with the text checked again before a tap.

## Maintenance

Solo-maintained, no SLA. A useful report holds the summary line of `npx noracu doctor`, the tool name and the exact steps:
[report a bug](https://github.com/sgInnora/noracu/issues/new?template=bug.yml) or
[an app or site](https://github.com/sgInnora/noracu/issues/new?template=app-report.yml); no clone needed.
Report security issues privately ([how](SECURITY.md#reporting-a-vulnerability)).

## License

MIT. See [LICENSE](LICENSE).
