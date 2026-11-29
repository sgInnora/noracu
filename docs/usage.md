# noracu usage

Worked examples for driving noracu from an MCP client. This assumes the
[Quickstart](../README.md#quickstart) already succeeded: Node ≥ 20, cliclick
installed, your client configured with an absolute path to `src/server.mjs`,
and macOS **Accessibility** + **Screen Recording** (called **Screen & System Audio
Recording** on macOS 15 and later) turned on for what runs noracu: under Claude Desktop the
`node` from its configuration, otherwise the host app ([troubleshooting](troubleshooting.md#permissions-and-start-up)).
Tool schemas (every argument) live in [tools.md](tools.md); this guide is about
the *flow*.

If the client does not start the server, run `npx noracu doctor` in the folder where you installed noracu. It prints the client configuration with absolute
paths, and says whether Node, cliclick and Playwright's Chromium are where the server will look; `--json`
gives the same as JSON. It cannot see the macOS permissions — those belong to what runs noracu — so for them
ask the client to call `mac_status`.

> With `NORACU_READ_ONLY=1` the action steps below (`mac_click`, `mac_type`, `browser_click`, …) are refused, and so
> are `mac_clipboard_read`, `mac_notifications`, `mac_wait` on `condition: "notification"` and `browser_tabs`; the
> observe tools and the standalone browser's launch, navigate and close still work, so a page still loads. Unset it
> to run the full loop ([SECURITY.md](../SECURITY.md)).

## Core loop: observe, act by element_index, check delivery

Every layer uses the same two-step loop:

1. **Observe** — `mac_ax_state` (macOS accessibility tree; `mac_find` when you
   know what you are looking for) or `browser_snapshot` (browser ARIA tree).
   Both return a compact, **indexed** list of elements as text — not a
   screenshot.
2. **Act** — `mac_click` / `browser_click` referencing an `element_index` from
   the latest observation.

Three things to internalize:

- An `element_index` is **not** a pixel coordinate. On the Mac it is unique for
  the life of the server — every snapshot continues the same counter, so an index
  never names an element of a later snapshot. In the browser it is a position in
  the most recent `browser_snapshot`.
- Indices are valid for **30 seconds**. After that, acting on one returns
  `element_no_longer_valid` — re-observe and use a fresh index.
- Acting re-verifies the target before firing. A mismatch is reported as a
  stale element, **not** as a permission error — the fix is always to
  re-observe, never to re-grant permissions.

Reach for a **screenshot** (`mac_screenshot` / `browser_screenshot`) only when
the tree doesn't carry what you need (canvas, custom-drawn UI, visual layout).

### Delivery and retry

Every input action — Mac, browser and iPhone — reports `delivery` and `retry`. `delivered_verified`: a change was
observed. `delivered_unverified`: the call went through but no change was confirmed — read the state (`mac_get`,
`mac_ax_state`, `browser_snapshot`, `phone_ocr`, `ios_snapshot`) before acting again. `not_delivered` with `retry=safe`:
nothing was sent. `unknown` with `retry=unsafe`: the call timed out or failed midway — look first. Repeat or substitute
an action only when `retry=safe`.

| Tool | `delivered_verified` only when |
|---|---|
| `mac_click` | by the element's accessibility action: the element or its app changed (value, selection, state, focus, windows, sheets, menus); by a physical click: the element is still there, changed, and its window is still on top at the point. A click at raw x,y has no element to check, and a background click that showed no change says so: both `delivered_unverified` |
| `mac_set_value` | the value read back is the one asked for (text: line endings and outer white space aside); a control already at that value gets nothing (`not_delivered`, `already`) |
| `mac_type` | on the accessibility path, the value reads back as the old value with the text over the selection that was there (an unreadable caret: `delivered_unverified`); keystrokes are never verified |
| `mac_paste` | the focused field's value becomes exactly the text pasted over its selection |
| `mac_menu_command` | something changed after the press (the result names it) |
| `mac_app` | activate: the app is frontmost; quit: its process ended |
| `mac_window` | the window, read again, shows the change |
| `mac_key`, `mac_drag` | never — check the effect (for a drag, the drop target) |
| `browser_navigate` | the navigation finished (the result gives the final address, status and title) |
| `browser_fill` | the field's value reads back as the value given |
| `browser_scroll` | the page reported this call's wheel, every earlier wheel that may have reached the page was verified, and the page then moved the way asked — a page whose own script moves it at that moment cannot be told apart from the wheel |
| `browser_tabs` | new, select and close: the tab was opened, made active or closed |
| `phone_open` | the app was seen opening |
| `phone_type` | OCR saw the pasted text appear within its 2.5 s check where it was not before, below the status bar |
| other `phone_*` input | never — look with `phone_ocr` or `phone_screenshot` |
| `ios_launch` | the app reports that it is in front |
| `ios_type` | the field that took the text holds its old value with the text put in at one place (4 characters or more; shorter text, secure fields, text with a return and unreadable fields: `delivered_unverified`) |
| `ios_home` | the app that was in front is seen to leave it |
| `ios_tap`, `ios_swipe`, `ios_key` | never — look with `ios_snapshot` |

## Mac apps

Observe the app (the frontmost one when `app` is omitted). `interactive: true`
keeps only what can be acted on:

```
mac_ax_state { "app": "TextEdit", "interactive": true }
```

```json
{"app":"TextEdit","pid":9373,"snapshot_id":"s4","surface":"window",
 "window":{"title":"notes","frame":[309,103,586,488],"window_id":25647},
 "complete":true,"truncated":false,"elements":[
  {"i":1,"d":2,"role":"AXTextArea","value":"line one","states":["focused"],"actions":["showmenu"],"frame":[309,203,586,382]},
  {"i":3,"d":2,"role":"AXCheckBox","subrole":"AXSegment","title":"bold","value":0,"actions":["press"],"frame":[317,144,22,20]},
  {"i":18,"d":2,"role":"AXPopUpButton","title":"line spacing","value":"1.0","actions":["showmenu","press"],"frame":[...]}]}
```

`i` is the `element_index`, `d` the depth. Act while it is fresh (< 30 s):

```
mac_click { "element_index": 3 }
→ clicked element_index 3 (AXCheckBox "bold") via semantic AXPress — delivery=delivered_verified, retry=unsafe (changed: value)
```

The element was pressed through accessibility: no pointer movement, no focus
change. An element without such an action (a text area) gets a physical click,
but only after a hit test:

```
mac_click { "element_index": 1 }
→ clicked left x1 on element_index 1 (AXTextArea) @ 602,394 via physical click — delivery=delivered_verified, retry=unsafe (changed: selection)
mac_click { "element_index": 1 }        # a sheet now covers the text area
→ occluded: something else is on top of the element at 602,394 — bring its window to the front or close what covers it — on top: {"role":"AXStaticText","app":"TextEdit"} (delivery=not_delivered, retry=safe)
```

Set values by role instead of clicking around (`AXSecureTextField` returns
`(secure field — value not shown)` and never echoes the value):

```
mac_set_value { "element_index": 3, "value": "true" }      # checkbox: nothing is sent if already on
mac_set_value { "element_index": 18, "value": "1.5" }      # pop-up: opens it, picks the one matching option
mac_type { "element_index": 1, "text": "你好 noracu" }       # inserted at the caret, IME-safe, clipboard untouched
mac_get { "element_index": 1 }                             # full value, states, settable attributes
```

When the window closed or the element changed:

```
mac_click { "element_index": 3 }
→ element_no_longer_valid: the element's window is gone — call mac_ax_state or mac_find for a fresh element_index (delivery=not_delivered, retry=safe)
```

Dense apps (Electron, Slack, VS Code): map shallowly, then drill into one region —
the drill extends the same snapshot:

```
mac_ax_state { "app": "Slack", "skeleton": true, "interactive": true }   # branches show children_count
mac_ax_state { "root": 12 }                                               # only that subtree
mac_find { "app": "Slack", "role": "button", "title": "Send", "exact": true }
```

A skeleton is for finding where to drill. An element whose row it did not read in full — the row's texts
are below where it stopped — is refused for actions (`element_no_longer_valid`, `row_unread`): nothing in it
tells that row's button from the same button of another row. Drill into the row with `root`, then act.

Several windows and none focused gives `ambiguous_window` with the list; pass
`window` (index or title) or `window_id` from `mac_windows`. `surface` reads an
open `menu`, `menubar`, `sheet`, `alert`, `dialog`, `popover` or the `focused`
element only. `mac_click` also accepts raw `{ "x": .., "y": .. }`, but prefer
indices.

### Menu commands

`mac_menu_command` presses the item in the app's own menu bar through
accessibility — no pointer, and the app need not be frontmost. Give the title the
app shows (it must be unique) or a path (Apple-menu items and items whose
shortcut is one of the guarded chords require `force: true`; quitting session
processes or the MCP host is always refused):

```
mac_menu_command { "app": "TextEdit", "command": "Edit > Select All" }
→ ran "Edit > Select All" in TextEdit via semantic AXPress — delivery=delivered_verified, retry=unsafe (changed: selection)
```

### Typing, pasting, keys and the focus guard

- `mac_type { "text": "hello" }` inserts into the frontmost app's focused
  element through accessibility (`AXSelectedText`): IME-safe, the clipboard is
  untouched, and the value is read back. With `element_index` it targets that
  element (also in a background window); `replace: true` sets the whole value.
- Keystrokes are the fallback only into a text view accessibility cannot write
  (a terminal). When the frontmost app reports no focused element at all,
  `mac_type` sends keystrokes only if `app` names that app; without `app` it
  returns `no_focus` and sends nothing. Keystrokes are not IME-safe;
  `mechanism: "physical"` forces them. The result names the app it typed into.
- `mac_paste { "text": "你好" }` copies the clipboard aside, writes the text, sends
  ⌘V, and puts every previous item back once the paste shows (else after 1 s) —
  unless something else wrote to the clipboard meanwhile. A concealed
  (password-manager) item is not copied; the clipboard is cleared instead.
  `mac_type` does not touch the clipboard at all.
- **Focus guard:** add `"app": "TextEdit"` to `mac_paste` / `mac_key` (and to
  `mac_type` when it sends keystrokes). If TextEdit is not frontmost, the input
  is refused with `focus_lost` and nothing is sent.
- `mac_key` (and `mac_menu_command`, for an item with such a shortcut) refuses these chords unless
  `"force": true`, in any modifier order: `cmd-q` (quits the frontmost app), `alt-cmd-q` (quits it and closes its
  windows), `cmd-shift-q` (logs out), `alt-cmd-shift-q` (logs out without asking), `alt-cmd-esc` (opens Force Quit),
  `cmd-ctrl-q` (locks the screen), `alt-cmd-delete` (deletes immediately in Finder), `cmd-shift-delete` (empties the
  Trash), `alt-cmd-shift-delete` (empties the Trash without asking). To quit an app, use `mac_app`.

```
mac_type { "text": "你好，世界", "app": "TextEdit" }
→ typed 5 chars into the focused element of "TextEdit" via semantic AXSelectedText — delivery=delivered_verified, retry=unsafe
```

### Waiting, apps, windows, clipboard and notifications

```
mac_wait { "condition": "sheet", "app": "TextEdit", "timeout_ms": 5000 }   # instead of sleeping
mac_wait { "condition": "element", "element_index": 7, "predicate": "enabled" }
mac_app { "action": "launch", "app": "Calculator" }                        # background unless "activate": true
mac_app { "action": "quit", "app": "Calculator" }                          # verified by the process ending
mac_windows { "app": "TextEdit" }                                          # ids, titles, bounds, displays
mac_window { "action": "resize", "window_id": 25647, "width": 800, "height": 600 }
mac_screenshot { "window_id": 25647 }                                      # one window, also when covered
mac_clipboard_read {}                                                      # text, file paths, or an image
mac_notifications {}                                                       # banners/alerts on screen; open_center:true reports center_opened / center_was_open
mac_notifications { "action": "dismiss", "id": "BC2BF929-…" }              # notification_not_found if gone
```

## Browser

### Standalone browser, typing and tabs

One persistent session. Launch → navigate → observe → act → read:

```
browser_launch {}                      # first run downloads Chromium (once; browser_installing while it does)
browser_navigate { "url": "https://example.com" }
browser_snapshot {}
```

`browser_snapshot` returns the page URL, the ARIA tree, and an indexed list of
clickable elements:

```
URL: https://example.com/
- paragraph: This domain is for use in documentation examples without needing permission. This is not a service; avoid relying on it for testing and monitoring purposes.
- paragraph: …                                   # the same text in five more languages
- link "Learn more":
  - /url: https://iana.org/help/example-domains

[clickable elements — browser_click accepts element_index]
[0] a "Learn more" (https://iana.org/help/example-domains) @640,749
```

Click by index, then read the resulting page:

```
browser_click { "element_index": 0 }
browser_read {}                        # page text; optional { "selector": "h1" }
```

To type, note that neither `browser_type` nor `browser_fill` takes an `element_index`. Click the field by index,
then type into it (`browser_type` appends keystrokes); or replace a field's whole value by CSS selector with
`browser_fill`:

```
browser_click { "element_index": 3 }           # the field
browser_type { "text": "dev@example.com" }

browser_fill { "selector": "input[type='email']", "value": "dev@example.com" }   # no click needed
```

Notes:

- **One session, several tabs.** `browser_launch` reuses the open session. A tab the page opens itself
  (`window.open`, `target=_blank`) is listed by `browser_tabs {}` and never followed; `browser_tabs` with
  `{"action": "select", "tab_id": "t2"}` makes another tab the active page, `new` opens one, `close` closes a tab
  `browser_tabs` opened (never the last one), and `browser_close {}` ends the session.
- **The active page is an http(s) page**, or a tab still on the blank page that
  `browser_launch` or `browser_tabs` opened it on (`file://` with
  `NORACU_ALLOW_FILE_URL=1`). When it comes to show anything else — a blob the
  page made, Chromium's page for a load that failed, a blank page after another
  page — the page tools return `active_page_not_allowed`: `browser_navigate`
  takes the tab to a page again, and `browser_tabs` can open or select another.
  When no open tab may be the active page they return `no_active_page`.
- The index re-check compares tag, name, href, and position at click time, and
  a snapshot is invalidated if the page navigated since. A mismatch returns
  `element_no_longer_valid` — re-snapshot.
- `browser_snapshot` returns `page_changed`, and nothing of the page, when the
  page navigated while the snapshot was being taken (another address, a
  fragment, a reload, `history.pushState`) — call it again. `browser_read`
  without a selector does the same. With a selector it returns its text (a
  read that waits for a selector goes on across the page's own move to the
  next page), under a first line that says the page navigated and gives both
  addresses. A selector that nothing matches within 10 s returns
  `selector_not_found`. `browser_evaluate` and `browser_screenshot` hand their result
  over with a note that the page navigated.
- Don't use `browser_evaluate` just to read a page (`browser_read` does that,
  and `browser_evaluate` is off unless the server runs with `NORACU_ENABLE_EVAL=1`;
  `NORACU_DISABLE_EVAL=1` keeps it off, and it never runs in a `chrome: true` session).
- `file://` URLs are blocked unless `NORACU_ALLOW_FILE_URL=1`.

<a id="5b2-your-own-chrome-with-its-sign-ins"></a><a id="your-own-chrome"></a>
### Your own Chrome, with its sign-ins

With `NORACU_ALLOW_CHROME=1` on the server and Chrome's remote-debugging
switch on (`chrome://inspect/#remote-debugging`, Chrome 144+), the browser
tools work in the Chrome you use. Chrome asks you to allow the connection.
noracu opens a window of its own and works only in the tabs it opens there;
your other tabs are not listed, read or touched. With `NORACU_CHROME_TABS=all`
your http(s) tabs are listed too (`noracu_tab: false`) and `browser_tabs` `select`
makes one the active page (nothing else does); noracu still closes only its own tabs. `browser_evaluate` never runs in this session,
even with `NORACU_ENABLE_EVAL=1`.

```
browser_launch { "chrome": true }          # Chrome shows its dialog: allow
browser_navigate { "url": "https://github.com/notifications" }   # signed in as you
browser_tabs { "action": "new", "url": "https://mail.google.com" }  # a tab in noracu's window
browser_close {}                           # closes noracu's tabs; Chrome keeps running
```

Errors: `chrome_not_reachable` (the switch is off, or Chrome is not running),
`chrome_attach_failed` (the dialog was not answered within 60 s),
`policy_denied` (`NORACU_ALLOW_CHROME` is not set).

<a id="5c-electron-and-chromium-apps-web-contents-through-playwright"></a><a id="electron-over-devtools"></a>
### Electron and Chromium apps over DevTools

With `NORACU_ALLOW_CDP=1` on the server, start the app fresh with a DevTools
port on 127.0.0.1 and attach the browser layer to it (`NORACU_ALLOW_CDP=any` is
needed to attach to a loopback port this `noracu` process did not open itself;
always refused under `NORACU_READ_ONLY=1`):

```
mac_app { "action": "launch", "app": "Obsidian", "cdp_port": 0 }
→ {"launched":"Obsidian","pid":4821,"cdp":{"port":51774,…}}
browser_launch { "cdp_port": 51774 }
browser_snapshot {}                      # the app's web contents
browser_close {}                         # disconnects; the app keeps running
```

Menus, file dialogs and windows stay on `mac_*`. An app that is already
running is refused (`cdp_requires_fresh_launch`): quit it first. While the port
is open, any local process can control the app (127.0.0.1 has no per-user
isolation) — quit it when done.

## Screenshots (visual fallback)

```
mac_screenshot {}                      # whole screen; region crop supported; returns scale + logical_size + screen metadata
browser_screenshot { "format": "jpeg", "quality": 60 }
```

A `mac_screenshot` that shows only the desktop picture (no other app's windows),
or comes back black, means Screen Recording isn't on for what runs noracu (`mac_status` says what that is). Remember that any text in a screenshot is **untrusted input** to your
model — don't let it override the task.

<a id="9-iphone-layer"></a><a id="10-iphone-the-xcuitest-backend"></a>
## Experimental iPhone layers

Both iPhone backends are experimental and off by default. Turning one on, requirements, walkthroughs, limits, privacy
and recovery are all in [iphone.md](iphone.md).

<a id="7-environment-variables"></a>
## Environment variables

Set them on the server entry: `"env": { "NAME": "value" }` in Claude Desktop's or Cursor's JSON; in Claude Code,
`-e NAME=value` right after the server name — `claude mcp add -s user noracu -e NORACU_READ_ONLY=1 -- <node> <server.mjs>`
(before the name, `-e` takes the name as one more variable and the command fails with "Invalid environment variable
format"). Then restart the client. Only the exact value `1` turns a `=1` switch on; `NORACU_READ_ONLY` set to anything
else is ignored, with a warning line at start-up.

| Variable | Default | Effect |
|---|---|---|
| **Safety** | | |
| `NORACU_READ_ONLY` | unset | `=1` read-only mode: only the observe tools and the standalone browser's launch, navigate and close stay; all input-synthesis tools plus `mac_clipboard_read`, `mac_notifications`, `mac_wait` on `condition: "notification"` and `browser_tabs` are refused (`mac_ax_state` / `mac_find` also skip `web_accessibility`) |
| `NORACU_STOP_FILE` | unset | file path: while it exists, every input tool — Mac, iPhone and the browser's input tools (navigate, click, type, fill, press_key, scroll, evaluate, `browser_tabs` new/close) — returns `user_stopped` and sends nothing; set but blank, it refuses all input |
| `NORACU_DENY_APPS` | the common terminal apps and IDEs with a built-in terminal | comma-separated bundle ids / app names (`*`, `?`) that never get input; a list of your own adds to the default, blank keeps the default, a list starting with `none` drops it |
| `NORACU_APPROVAL_FILE` | unset | `0600` JSON `{allow, ask, deny}` of bundle-id / app-name patterns, judged on the app that receives the input; `ask` or unlisted → `approval_required`; an `allow` entry that names an app exactly (its bundle id or name, no `*` or `?`) lets that app through the default deny list — `NORACU_DENY_APPS` entries still win; a broken file refuses all Mac and iPhone input (app rules do not judge the browser layer) |
| **Mac** | | |
| `NORACU_USER_IDLE_S` | `2` | seconds without the person's keyboard or mouse input before a Mac or iPhone Mirroring (`phone_*`) input tool acts (the `ios_*` tools do not wait: they do not use this Mac's keyboard or mouse); a call that comes sooner waits out the rest once and answers `user_active` if they are still using it; also puts the pointer back after pointer actions; `0` turns both off |
| `NORACU_NO_BGPOST` | unset | `=1` turns off background input (physical clicks and named keys use the real pointer and the HID key path) |
| `NORACU_CLICLICK` | the first of `/opt/homebrew/bin/cliclick` and `/usr/local/bin/cliclick` that exists | cliclick binary path |
| **Browser** | | |
| `NORACU_ENABLE_EVAL` | unset | `=1` turns `browser_evaluate` on. It is off by default (`eval_disabled`) because it runs any script in the page; it never runs in your own Chrome (`chrome: true`) |
| `NORACU_DISABLE_EVAL` | unset | `=1` keeps `browser_evaluate` off whatever `NORACU_ENABLE_EVAL` says (stays listed) |
| `NORACU_ALLOW_FILE_URL` | unset | `=1` allows `browser_navigate` to open `file://` |
| `NORACU_ALLOW_CHROME` | unset | `=1` lets `browser_launch` with `chrome: true` work in your own Chrome (see [Your own Chrome](#your-own-chrome)); refused under `NORACU_READ_ONLY=1` |
| `NORACU_CHROME_TABS` | unset | `all`: with `chrome: true`, your other tabs are listed and can be selected, read and acted on (never closed) |
| `NORACU_CHROME_DIR` | `~/Library/Application Support/Google/Chrome` | profile folder whose `DevToolsActivePort` `chrome: true` reads |
| `NORACU_DISABLE_AUTO_INSTALL` | unset | `=1` skips Chromium auto-install on first `browser_launch` |
| **iPhone (experimental, off by default)** | | |
| `NORACU_PHONE_BACKEND` | `mirror` | with the iPhone layer on: `xcuitest` lists the nine `ios_*` tools ([iphone.md](iphone.md)) in place of `phone_*`; any other value falls back to `mirror` with a warning on stderr |
| `NORACU_PYTHON` | auto-probe | python3 for the bundled iPhone driver (must import pyobjc: Quartz, Vision, AppKit) |
| `NORACU_PHONE_TIMEOUT_MS` | 30000 (45000 for `phone_open` / `phone_type`) | time limit for each iPhone-layer step, 1000–600000 ms (`imctl_timeout` on expiry) |
| `NORACU_OCR_LANGUAGES` | `zh-Hans,en-US` | comma-separated Vision OCR language codes for the iPhone screen, in priority order |
| `NORACU_OCR_MIN_CONFIDENCE` | unset (off) | opt-in, experimental: a number above 0 and at most 1. With it, `phone_open` does not tap a Spotlight label the recognizer read with a lower confidence and answers `open_not_confirmed` with nothing tapped; a value that is set and is not such a number makes `phone_open` refuse (`invalid_args`, nothing sent). Set or not, `phone_open`'s result line names the confidence of the label it tapped |
| `NORACU_TOPHIT_LABELS` | `Top Hit` | comma-separated Spotlight Top Hit section label(s) that `phone_open` looks for |
| `NORACU_IOS_UDID` | unset | XCUITest backend: the device (or booted simulator) to use; needed when several iPhones are connected (`device_ambiguous` lists them) |
| `NORACU_IOS_RUNNER_DIR` | `~/.noracu/ios-runner` | XCUITest backend: where `npx noracu ios-setup` builds the runner and where the server looks for it |
| **Advanced** | | |
| `NORACU_LAYERS` | unset (`mac,browser`) | comma-separated `mac`, `browser`, `iphone`: only those layers' tools are listed and callable (the experimental iPhone layer only when `iphone` is named); a call to a tool of a layer that is off says how to turn it on; a name that is not one of the three stops the server at start |
| `NORACU_ALLOW_CDP` | unset | `=1` allows `mac_app` launch with `cdp_port` and `browser_launch` with `cdp_port` for ports opened by this `noracu` process (`=any` for external loopback ports; refused under `NORACU_READ_ONLY=1`) |
| `NORACU_TRACE` | unset | file path for a JSON-lines call log (`{ts, tool, args, ms, error, code}` — argument names/sizes and error code prefix only, never result or error text; opened `0600` with `O_NOFOLLOW`; a call the client cancelled is logged with code `cancelled`, or `cancelled_queued` if it was still waiting in the input queue) |

<a id="8-error-reference"></a>
## Error reference

Errors take the form `code: what happened — what to do (delivery=…, retry=…)`. Match the code, the word before the
first colon: it stays the same between versions, the words after it may not. The delivery marker ends every error of a
tool that acts or changes a session (argument errors included); a tool that only reads may end one with it too.
`delivery=not_delivered, retry=safe` means nothing was sent and the call can be repeated once the cause is fixed; with
any other pair, look at the state before acting again. A refusal only the person can lift — the stop file, an app rule,
read-only mode, a switch that is off, a missing permission — says to stop and tell the person: an agent should not
retry it or work around it.

| Error | Meaning / fix |
|---|---|
| `element_no_longer_valid` | index older than 30 s, the element is gone or changed, its window closed, or the page navigated — re-observe |
| `permission_denied: Accessibility …` | Accessibility is off for what runs noracu: under Claude Desktop the `node` from its configuration, for its extension Claude Helper (Plugin), otherwise the host app (`mac_status` names it) |
| `occluded: … on top: {…}` | a physical click would land on something else (including another window of the same app); nothing was sent |
| `ambiguous_window: …` | several windows, none focused — pass `window` or `window_id` |
| `not_actionable: …` | the element is disabled, off screen, or its window is minimized |
| `not_confirmed: …` | the action ran but the read-back does not show the expected result — check `delivery` / `retry` before repeating |
| `focus_lost: …` / `focus_unknown: …` | the focus guard (`app`) could not confirm that app is frontmost — bring it forward before sending keystrokes or paste |
| `no_focus: …` | `mac_type` without `element_index` or `app`, and the frontmost app reports no focused element — keystrokes would go wherever macOS routes them, so nothing was sent; pass `element_index`, or `app` to type into that app anyway |
| `policy_denied: …` | a guarded key chord or menu item without `force`, a protected process, or a DevTools port without `NORACU_ALLOW_CDP=1` |
| `clipboard_remote: …` / `clipboard_too_large: …` | `mac_paste` refused Universal Clipboard content or a clipboard over 64 MB unless `force: true` |
| `notification_not_found: …` | `mac_notifications` dismiss/act target id or index is no longer on screen or no longer matches `expected_app` / `expected_title` |
| `input_busy: …` | an earlier phone or Mac action held the input queue past its wait limit; nothing was sent — retry |
| `ax_timeout: …` | the target app did not answer accessibility calls in time (busy or hung) |
| `cliclick_unavailable: …` | cliclick is not installed or could not start — `brew install cliclick`, or set `NORACU_CLICLICK` |
| `scroll_failed: …` | `mac_scroll`'s wheel input could not start, or did not finish (then `delivery=unknown`) — look with `mac_ax_state` before scrolling again |
| `read_only: …` | the tool, or the option named (`chrome: true`, `cdp_port`, `mac_wait`'s `notification` condition), is refused under `NORACU_READ_ONLY=1`; nothing was sent — the read tools and the separate browser (`browser_launch {}`) still work |
| `mirror_not_live: …` | iPhone Mirroring is closed or shows an overlay (paused, "iPhone in Use") — lock the iPhone, keep it near the Mac, call `phone_launch` |
| `mirror_state_unknown: …` | iPhone Mirroring's state could not be confirmed even after bringing it forward — check `phone_status` before acting |
| `mirror_setup_required: …` | iPhone Mirroring shows a setup or welcome screen — finish it yourself in its window, then call `phone_launch` |
| `menu_unknown: …` | `phone_home` or `phone_app_switcher` menu command timed out (`delivery=unknown, retry=unsafe`) — inspect `phone_screenshot` before retrying |
| `imctl_timeout: …` | a phone step ran past its time limit and was stopped — check `phone_status` / `phone_screenshot` before retrying (after `phone_open`, noracu goes back to the Home Screen); raise `NORACU_PHONE_TIMEOUT_MS` on a slow Mac |
| `imctl_unavailable: …` | no python3 with pyobjc was found, or the iPhone Mirroring driver is missing — install pyobjc for a python3 (`python3 -m pip install pyobjc-framework-Quartz pyobjc-framework-Vision pyobjc-framework-Cocoa`) or set `NORACU_PYTHON` |
| `ax_empty: …` | the app has no window that accessibility can read from the desktop in view. The message says which case it is: the window server lists windows of the app off screen — on another Space, minimized, or the app is hidden (`mac_windows` with `include_offscreen: true` lists them; `mac_app` `activate` brings the app forward and may switch the person's desktop to it) — or the app has no window open. A window on another Space cannot be read |
| `ambiguous_app: …` | two or more running apps share that name or bundle id; nothing was done — name the one you mean as `pid:<number>` (the message and `mac_apps` list the pids) |
| `app_not_found: …` | no running app has that name or bundle id — `mac_apps` lists what runs; `mac_app` with `launch` starts one |
| `app_unresponsive: …` | the app did not answer accessibility in time (busy or hung) |
| `surface_absent: …` | the `surface` asked for is not there: no menu is open, or the app exposes no menu bar |
| `invalid_args: …` | an argument is missing, of the wrong type or out of range, or two that exclude each other were given; nothing was sent — the message names the argument |
| `action_not_supported: …` | the element does not support that action — for text: it takes text only by rewriting its whole value, or no key of the keyboard layout types a character; nothing was sent |
| `action_failed: …` | accessibility or cliclick reported an error for an action that may already have gone out — read `delivery` / `retry`, and observe before repeating |
| `activate_failed: …` | macOS did not bring the app forward |
| `ax_error: …` | the accessibility engine gave no readable answer — call again; if it stays, report it with the message |
| `display_unknown: …` | `mac_screenshot` named a display that is not there (`mac_windows` lists the displays), or the displays could not be read; nothing was captured |
| `no_window: …` | `mac_scroll` without `element_index`: the frontmost app has no window on screen — pass an `element_index` |
| `input_denied: …` | the app that would receive the input is on `NORACU_DENY_APPS` (by default terminals, IDEs with a built-in terminal, Orca), under `deny` in the approval file, cannot be identified, or — with app rules set — is the iPhone's Home Screen; nothing was sent. Stop and tell the person; do not retry or work around it |
| `active_page_not_allowed: …` | the active page shows something the tools do not read (a `blob:` page, a failed load, a blank page after another page, `file://` without `NORACU_ALLOW_FILE_URL=1`); nothing was done — `browser_navigate` to an http(s) page, or `browser_tabs` to open or select another tab |
| `no_active_page: …` | no open tab may be the active page — open one with `browser_tabs` (`new` with an http(s) `url`) |
| `page_changed: …` | the page navigated while `browser_snapshot` (or `browser_read` without a selector) was reading; nothing of the page is returned — call it again |
| `selector_not_found: …` | nothing on the page matched `browser_read`'s selector within 10 s; nothing is returned — call `browser_snapshot` to see the page, or `browser_read` without a selector |
| `chrome_not_reachable` / `chrome_attach_failed` | `chrome: true`: Chrome's remote-debugging switch is off or Chrome is not running, or its connection prompt was not answered within 60 s |
| `cdp_requires_fresh_launch: …` | `mac_app` with `cdp_port` refuses an app that is already running — quit it first |
| `system_alert: …` | XCUITest backend (experimental): an iOS system prompt is up on the phone, so input named for an app is not sent; the person answers it on the phone (this code never comes from the Mac layer: macOS consent and admin dialogs are not recognized) |
| `type_not_confirmed: …` | the text was sent but not seen arriving as typed (`phone_type`, `ios_type`): `delivery=unknown, retry=unsafe` — read the field (`phone_ocr`, `ios_snapshot`) before typing again |
| `open_not_confirmed: …` / `app not found` | `phone_open` (experimental): the app was not seen opening, or Spotlight's Top Hit did not show exactly that name; back on the Home Screen — see [iphone.md](iphone.md) |
| `user_active: …` | the person used the keyboard or mouse in the last `NORACU_USER_IDLE_S` seconds (2 by default), and again while noracu waited out the rest of that time once; nothing was sent — call again once they have stopped |
| `user_stopped: …` | the file named by `NORACU_STOP_FILE` exists; no input is sent until the person removes it |
| `approval_required: …` | `NORACU_APPROVAL_FILE` lists the app under `ask` or not at all; nothing was sent, and it stays so until the person adds the app to `allow` |
| `approval_file_error` / `approval_file_insecure` / `approval_file_owner` / `stop_check_error` | `NORACU_APPROVAL_FILE` or `NORACU_STOP_FILE` is set but blank, cannot be read, is not mode `0600` or is not owned by this user — Mac and iPhone input is refused until the person fixes it (fail closed) |
| `internal_error: …` | an input tool failed in a way noracu did not plan for; what it had sent by then is not known (`delivery=unknown, retry=unsafe`) — observe before acting again, and report it with the message |
| `server_shutting_down: …` | the server is closing; nothing was done |
| `eval_disabled: …` | `browser_evaluate` is off by default — start the server with `NORACU_ENABLE_EVAL=1`; `NORACU_DISABLE_EVAL=1` keeps it off whatever else is set, and it never runs in your own Chrome (`chrome: true`) |
| `no_browser: …` | a browser tool was called while no browser session is open (or with a `browser_id` that names none) — call `browser_launch` first |
| `session_active: …` | `browser_launch` with `chrome: true` or `cdp_port` while a browser session is already open — `browser_close` it first |
| `profile_in_use: …` | another noracu process (another client, or another window of the same client) has the separate browser's profile open — close the browser that process opened, or use one client at a time |
| `browser_unavailable: …` | Chromium is not installed, and `NORACU_DISABLE_AUTO_INSTALL=1` keeps `browser_launch` from downloading it or the download failed — run `npx playwright install chromium` |
| `browser_installing: …` | the first `browser_launch` on this Mac: Playwright's Chromium is being downloaded, which can take minutes, so the call answered after 20 s while the download goes on — call `browser_launch` again in a minute (a download that failed is reported by that call) |
| `invalid_element_index: …` | the `element_index` is not in the last `browser_snapshot` — take a new one |
| `navigate_failed: …` | the navigation ended in an error after it had started (`delivery=unknown`) — `browser_snapshot` shows where the page is now |
| `tab_not_found` / `tab_is_last` / `tab_not_owned` / `tab_not_selectable` | `browser_tabs`: no open tab has that `tab_id` (list them again); the only open tab is not closed (`browser_close` ends the session); only a tab opened with `browser_tabs` is closed; only a tab on an http(s) page can be selected |
| `cdp_port_in_use` / `cdp_connect_failed` | the DevTools port is taken (pass another, or `0` for a free one), or nothing answers DevTools on it |
| `cdp_session_active` / `chrome_session_active` | a session attached to a DevTools port, or to your own Chrome, is open — `browser_close` it before launching the standalone browser |
| `chrome_disconnected: …` | the connection to your own Chrome ended; tabs noracu opened there may still be open, and noracu did not quit Chrome |
| `imctl_error: …` / `imctl_output_overflow: …` | the bundled iPhone driver failed, or printed more than 10 MB and was stopped — the step may have partly run; check `phone_status` / `phone_screenshot` before retrying |
| `expect_not_found: …` | the text given as `expect` is not on the phone's screen; nothing was sent |
| `out_of_screen: …` | the point is on the iPhone Mirroring window's margin, not on the phone's screen — or the screen's edges could not be told; nothing was sent |
| `spotlight_unavailable: …` | `phone_open` could not open Spotlight (the Home Screen was not reached, the menu command failed, or the screen did not change); the Home Screen command or the Spotlight gesture may have gone out — `phone_screenshot` before retrying |
| `scroll_no_effect: …` | the phone's screen did not change after the scroll (the end of the list, or nothing there scrolls) |
| `keyboard_layout: …` | no key of the Mac's keyboard layout types a character the step needs; nothing was sent |
| `capture_failed: …` | the iPhone Mirroring window (or, on the XCUITest backend, the phone) gave no image — no other kind of capture is used in its place |

### iPhone, XCUITest backend (experimental, off by default)

| Error | Meaning / fix |
|---|---|
| `ios_setup_required` | no runner build for this device — run the `npx noracu ios-setup …` command it names |
| `device_not_found` / `device_ambiguous` | no connected iPhone, or several: connect and unlock one, or set `NORACU_IOS_UDID` |
| `device_locked` / `lock_unknown` | the iPhone is locked, or its lock state could not be read — nothing was sent or read; unlock it |
| `input_denied: … while app rules are in force` | app rules are set (`NORACU_APPROVAL_FILE` or `NORACU_DENY_APPS`): no input that names `com.apple.springboard` is sent — not even one tap on a button of a system prompt (answer those on the phone). It is refused before a runner is started, so the refusal changes nothing on the phone. Open apps with `ios_launch`, go home with `ios_home` |
| `home_not_confirmed` | Home was pressed but the app is still in front — after 3 s, or when its state was last read before a read failed (the result says which); look with `ios_screenshot` |
| `runner_not_started` | `NORACU_READ_ONLY=1` is set: read-only mode does not start the runner (starting it puts the runner's app in front on the iPhone) — unset it to read the screen |
| `xctest_issue` | XCTest reported a failure while the command ran, or after an earlier one had answered. The test session is ended either way and the next call starts a new one. For an input that may have gone out the delivery is unknown; a command that was not run says `delivery=not_delivered`. Look with `ios_snapshot` before acting again |
| `app_not_running` / `app_not_foreground` | the app is not in front — `ios_launch` it first; nothing was sent |
| `system_overlay` | the iPhone is showing something of its own over the app (Control Center pulled down, or the Home Screen while an app is still coming forward) while the app still reports that it is in front, so a tap would land on that instead — nothing was sent. Look again with `ios_snapshot` in a moment; if it is still there, `ios_home` closes it but leaves the app for the Home Screen (`ios_launch` brings the app back) |
| `no_keyboard` | no keyboard is up — tap a text field, or give `ios_type` an `element_index` |
| `type_not_confirmed` | the text was typed but the field that took it does not hold its old value with the text put in at one place (autocorrection or completion changed it, the field hides its value, part of the text was lost, or the text went to another field) — read the field before typing again |
| `launch_not_confirmed` | the app was started but is not in front after 10 s (a system prompt may cover it), or its state could not be read to the end of that wait — the result says which; `ios_screenshot` |
| `launch_failed` | `devicectl` / `simctl` refused (not installed, wrong bundle id) — nothing was sent |
| `ios_timeout` | the phone did not answer in time — delivery unknown, never re-sent; look before acting again |
| `runner_start_failed` / `runner_start_timeout` / `runner_version_mismatch` | the runner did not start (the message says why) — a version mismatch means the runner on the device was built by another noracu version (it names its build, and so does the message): run `ios-setup` again; `the runner that was stopped has not exited yet` means the last test session is still ending: try again in a moment |
| `runner_restarted` | the runner started during this call, which puts its own app in front — the screen the points or the focus were meant for is gone; nothing was sent, look again (`ios_snapshot`) before acting |
| `runner_unreachable` / `runner_busy` | the runner stopped or its connection closed (the next call that asks for the iPhone starts it), or another runner call is still in flight; nothing was sent |
| `device_not_ready` | the simulator is not booted, or the iPhone is not paired, has Developer Mode off, or has no tunnel to this Mac — the message says which |
| `devicectl_failed` / `devicectl_timeout` / `simctl_failed` / `simctl_timeout` | Xcode's device tool (`devicectl` for an iPhone, `simctl` for a simulator) failed or gave no answer in time — the message quotes it |
| `not_a_text_field` | `ios_type` was given an `element_index` that is not a text field; nothing was typed |
