# Troubleshooting

Configuring a client by hand, permissions, start-up, updating and uninstalling. For what a tool's error means
(`element_no_longer_valid`, `occluded`, `user_active`, `active_page_not_allowed`, …), see the
[error reference in usage.md](usage.md#error-reference).

## Configure a client by hand

GUI MCP clients (Claude Desktop, Cursor) do not inherit the shell's `PATH` shims (nvm, fnm, volta, Homebrew), so a
bare `"node"` or `"npx"` often fails with `spawn ENOENT`. Run `npx noracu doctor` in the folder where you installed
noracu: it prints the exact paths on your Mac, ready to paste. By hand, with your own paths in place of the
placeholders:

**Claude Desktop** (`~/Library/Application Support/Claude/claude_desktop_config.json`) or **Cursor**
(`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "noracu": {
      "command": "/absolute/path/to/node",
      "args": ["/absolute/path/to/noracu-folder/node_modules/noracu/src/server.mjs"],
      "env": {
        "NORACU_READ_ONLY": "1"
      }
    }
  }
}
```

**Claude Code** (the `-e` options go right after `noracu`, before `--`):

```bash
claude mcp add -s user noracu -e NORACU_READ_ONLY=1 -- \
  /absolute/path/to/node \
  /absolute/path/to/noracu-folder/node_modules/noracu/src/server.mjs
```

`NORACU_READ_ONLY=1` refuses all input on the first run; pages still load in noracu's own browser. Remove it when you want input tools, then quit the MCP client
completely (⌘Q) and reopen it.

## Permissions and start-up

| Symptom | Cause and fix |
|---|---|
| `permission_denied: Accessibility …` | Turn on **Accessibility** for what macOS counts for noracu: with Claude Desktop, the `node` in its configuration (Claude Desktop starts each server as a process of its own; if `node` is not in the list, add it with **+**, ⌘⇧G and that path); for the Claude Desktop extension, **Claude Helper (Plugin)**; with Cursor or a terminal, that app. Then quit (⌘Q) and reopen the client; `mac_status` shows the state and names what to turn on |
| `mac_screenshot` shows only the desktop picture, or comes back black | Turn on **Screen & System Audio Recording** (Screen Recording before macOS 15) for the same one, then quit and reopen the client |
| The server refuses to start on Node 18 | Install Node 20 or later and point `command` at that `node` |
| `spawn node` / `npx` `ENOENT` in a GUI client | Replace `"node"` / `"npx"` with the absolute paths `npx noracu doctor` prints |
| `ENOENT` mentioning `cliclick` | `brew install cliclick`, or set `NORACU_CLICLICK` to its path |
| `claude mcp add` fails with `Invalid environment variable format: noracu, …` | `-e` came before the server name and took the name as one more variable — put `-e NAME=value` right after `noracu` |
| `claude mcp add` says a server named `noracu` already exists | An earlier install left its entry: `claude mcp remove noracu` (add `-s user` if it was added for all your projects), then add it again; in Claude Desktop's or Cursor's JSON, change the path in `args` |
| `browser_launch` answers `browser_installing` the first time | Playwright's one-time Chromium download is under way — call it again in a minute; with `NORACU_DISABLE_AUTO_INSTALL=1`, run `npx playwright install chromium` |
| A second `browser_launch` fails while Claude Desktop has two surfaces open | Claude Desktop can start one noracu process per surface, and they share `~/.noracu/browser-profile`: keep the browser open in one surface at a time |
| Typed text comes out re-spaced ("no ra cu") | It went in as keystrokes (`mechanism: "physical"`, or a view that takes no accessibility text) while a CJK input method was on — use the default `mac_type`, or `mac_paste` |
| `phone_*` (experimental, off by default) says `imctl_unavailable: no python3 with pyobjc was found` | Install PyObjC for a `python3` (`python3 -m pip install pyobjc-framework-Quartz pyobjc-framework-Vision pyobjc-framework-Cocoa`; Homebrew's python3 is the usual choice) or set `NORACU_PYTHON` — see [iphone.md](iphone.md) |

## Update noracu

1. In the folder where you installed noracu:
   ```bash
   npm install noracu@latest
   npx noracu --version
   npx noracu doctor
   ```
2. Quit the MCP client completely (⌘Q) and reopen it, so the server restarts on the new code.
3. Same install folder and same `node`: the client configuration needs no change. If either path changed, remove the
   old entry first (in Claude Code: `claude mcp remove -s user noracu`), then add the configuration `npx noracu doctor`
   prints.
4. If Playwright's Chromium revision changed, the next `browser_launch` downloads it (with
   `NORACU_DISABLE_AUTO_INSTALL=1`, run `npx playwright install chromium`).
5. With the experimental XCUITest backend (`NORACU_PHONE_BACKEND=xcuitest`), `runner_version_mismatch` means the runner
   on the phone is from another version: rebuild it with `npx noracu ios-setup` ([iphone.md](iphone.md)).

## Uninstall noracu

1. Remove the server entry (`claude mcp remove -s user noracu`, or delete `"noracu"` from
   `claude_desktop_config.json` / `~/.cursor/mcp.json`) and restart the client. The Claude Desktop extension is
   uninstalled in Claude Desktop's Settings → Extensions.
2. In the install folder: `npm uninstall noracu`. Delete the folder itself only if it holds nothing else.
3. Optional: remove `~/.noracu` (the browser profile, and an XCUITest runner build if you made one),
   `~/Library/Caches/noracu` (the experimental Mirroring layer's screen-bounds cache), and — only if nothing else on
   this Mac uses Playwright — `~/Library/Caches/ms-playwright`.
4. Optional: in **System Settings → Privacy & Security**, under **Accessibility** and **Screen & System Audio
   Recording**, turn off what you turned on for noracu if nothing else needs it: with Claude Desktop, the `node` of its
   configuration, or **Claude Helper (Plugin)** for the extension; with Cursor or a terminal, that app.
