# noracu on an iPhone (experimental, off by default)

Both iPhone backends are experimental and off by default. No iPhone tools are listed until `NORACU_LAYERS` includes
`iphone`; restart the MCP client after changing the server entry.

- **iPhone Mirroring (`phone_*`)** operates a real iPhone through Apple's iPhone Mirroring window. It needs macOS 15 or
  later on Apple silicon or a T2 Mac, an iPhone on iOS 18 or later with a passcode, **locked** and near the Mac, both on
  the same Apple Account with two-factor authentication (not available in the EU), and a python3 with pyobjc. It
  observes with OCR and acts at normalized 0–1 coordinates, not `element_index`.
- **XCUITest (`ios_*`)** uses a UI-test runner on the device instead of the Mirroring window. Select it with
  `NORACU_PHONE_BACKEND=xcuitest`. It needs Xcode, an Apple developer team and `npx noracu ios-setup`, and a paired
  iPhone with Developer Mode on — **unlocked** — or a booted simulator. It reads accessibility elements and acts by
  `element_index` or screen points.

**Know these limits before switching either backend on:**

- Mirroring uses the Mac's real pointer and keyboard and brings its window forward; Mac input is refused while the
  person is using them. The XCUITest backend does not use the Mac's pointer or keyboard.
- OCR can misread text or hit the wrong one of two equal labels. One tested Mirroring setup cut off the phone's right
  column and bottom row, so they could not be reached.
- Every Mirroring screen read captures the window, `expect` checks and input pre-checks included; some iOS apps react to
  each capture as to a screenshot.
- The first XCUITest call may start the runner and bring its own app forward; an input call that had to start it sends
  nothing. System prompts and overlays refuse input, and a locked phone allows neither input nor screen reads.
- Either backend returns messages, notifications and one-time codes on the phone's screen to the MCP client and its
  model.
- Under `NORACU_READ_ONLY=1`, Mirroring keeps `phone_status`, `phone_screenshot`, `phone_ocr` and `phone_find`; XCUITest
  answers `ios_status` only.

## Enable the iPhone layer

Add `iphone` to `NORACU_LAYERS` on the server entry — `"env": { "NORACU_LAYERS": "mac,browser,iphone" }`, or in Claude
Code `-e NORACU_LAYERS=mac,browser,iphone` right after the server name in `claude mcp add` (`iphone` alone gives an
entry that carries only the iPhone tools) — then quit the MCP client completely and reopen it. That lists the
Mirroring tools (`phone_*`); add `NORACU_PHONE_BACKEND=xcuitest` to list the nine `ios_*` tools in their place. The
start-up line on stderr names the layers and the backend. Begin with `NORACU_READ_ONLY=1`: what each backend still
does under it is above.

## iPhone Mirroring backend (`phone_*`)

The agent observes with OCR on the Mac (`phone_screenshot`, `phone_ocr`, `phone_find`), acts at normalized 0–1
coordinates (`phone_tap`, `phone_longpress`, `phone_swipe`, `phone_scroll`), types by pasting (`phone_type`) and opens
apps by name (`phone_open`). The phone exposes no accessibility tree to the Mac, so a tap lands where OCR placed the
text. The driver (imctl, Python, MIT) ships in `imctl/`.

### Requirements and Python setup

- **Apple's requirements** ([support.apple.com/120421](https://support.apple.com/120421)): a Mac with Apple silicon or a
  T2 chip on macOS 15 or later; an iPhone on iOS 18 or later with a passcode; both signed in to the same Apple Account
  with two-factor authentication; Bluetooth and Wi-Fi on; the Mac not sharing its internet connection or using AirPlay
  or Sidecar. **The iPhone must be locked and near the Mac** — unlocking it, or quitting iPhone Mirroring, ends the
  session. iPhone Mirroring is currently unavailable in the EU. One Mac and one iPhone at a time; camera and microphone
  are not mirrored.
- **It takes the Mac's pointer and keyboard.** iPhone Mirroring is a Mac window, so every phone input goes through the
  Mac: iPhone Mirroring comes to the front, taps and swipes move the real pointer, and `phone_type` pastes with ⌘V. Do
  not use the Mac while a phone step runs — noracu refuses while the keyboard or mouse was used within the last 2 s
  (`user_active`, nothing sent) and puts the pointer back afterwards, but the window in front changes.
- **Python:** the driver needs a python3 that imports pyobjc (Quartz, Vision, AppKit). Set `NORACU_PYTHON`, or noracu
  probes `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `python3`, `/usr/bin/python3` once, on the first
  `phone_*` call. Apple's `/usr/bin/python3` usually lacks pyobjc; Homebrew's python3 plus
  `python3 -m pip install pyobjc-framework-Quartz pyobjc-framework-Vision pyobjc-framework-Cocoa` is the common setup.
- **Unattended sessions:** in iPhone Mirroring → Settings, "Authenticate automatically" lets a session start without a
  password prompt. Trade-off: anyone who can use your unlocked Mac can then open your phone.

### Walkthrough

```
phone_status
→ {"running": true, "window": {...}, "window_id": 278508, "onscreen": true,
   "frontmost": false, "live": false, "overlay": "Connection Paused", "paused": true, "setup": false}

phone_tap {"x": 0.5, "y": 0.5}       # refused while the mirror is not live
→ ERROR: mirror_not_live: Connection Paused — call phone_launch first (delivery=not_delivered, retry=safe)

phone_launch          # brings the mirror to the front and clicks Resume
→ iPhone Mirroring ready (delivery=delivered_unverified, retry=safe)

phone_ocr             # OCR of the Mirroring window (captured by window id)
→ (0.50,0.06) 'Settings' [1.00]
  (0.18,0.31) 'FaceTime' [1.00]
  -- 2 hits

phone_find {"text": "Settings"}
→ (0.50,0.06) 'Settings' [1.00]

phone_tap {"x": 0.50, "y": 0.06}
→ tapped (0.5, 0.06) (delivery=delivered_unverified, retry=unsafe)
```

- **Mirror state.** `phone_status` reports `live` (the phone's screen is being streamed), `overlay` (the text iPhone
  Mirroring shows instead, such as "Connection Paused" or "iPhone in Use"), `paused` (that overlay offers a Resume
  button) and `setup` (a setup or welcome screen the person must finish — noracu never clicks it). Detection reads the
  window's structure and shape, not its language. While the mirror is not live, every phone input tool refuses with
  `mirror_not_live` (or `mirror_state_unknown` when the state cannot be read) without stealing focus, and `phone_ocr` /
  `phone_find` start with a warning line. The mirror pauses after inactivity; `phone_launch` brings it forward and
  clicks Resume.
- **Scrolling and swiping.** `phone_scroll {"direction": "down", "distance": 0.5}` moves the list by about half a
  window with trackpad-style scroll events; a vertical `phone_swipe` does not scroll lists in iPhone Mirroring, so keep
  swipes for gestures such as Home Screen paging. Start a page swipe in the empty strip just above the Dock (y about
  0.80): a drag that starts on an app icon picks the icon up — it can rearrange the Home Screen or make a folder.
- **Typing.** `phone_type` pastes through the clipboard with ⌘V (never echoing the text), saving every clipboard item
  first and restoring the clipboard once OCR sees the pasted text appear where it was not before, below the status bar;
  only that sighting makes the result `delivered_verified`. A text under four characters, a late paste, or
  `type_not_confirmed` leaves the typed text on the clipboard. The phone reads the Mac clipboard through Universal
  Clipboard, which learns about new content with a delay, so `phone_type` waits at least 1.5 s between writing the
  clipboard and ⌘V; it needs a Mac keyboard layout that keeps A and V where U.S. QWERTY has them (U.S., ABC and Pinyin
  do; French AZERTY and Dvorak do not — otherwise `keyboard_layout`, nothing sent). After `type_not_confirmed`, read the
  field before typing again.
- **Opening an app.** `phone_open {"app": "Calculator"}` opens Spotlight through iPhone Mirroring's own shortcut, pastes
  the name, and taps it only when Spotlight's Top Hit card shows exactly that name — or, where Spotlight shows its
  search field at the top and no Top Hit card (seen on iOS 27), only when the field completes the name as
  "<name> — Open". Web suggestions, websites and Settings rows of the same name are never tapped; otherwise it returns
  to the Home Screen and reports `app not found`. A paste can take seconds to reach the phone: when the name never shows
  up, it waits up to 15 s and reports `open_not_confirmed` (retry). OCR rarely reads a one- or two-letter name such as
  `X`, so for those it reports `open_not_confirmed` at once and taps nothing — open such an app from its Home Screen icon
  (`phone_screenshot`, then `phone_tap`). Use the name the phone shows under the icon (`拼多多`, not `Pinduoduo`); on an
  iPhone set to another language, set `NORACU_TOPHIT_LABELS` to the label the phone shows (the "— Open" completion is
  English only). The app name can stay on the Mac clipboard.
- **Home and App Switcher.** `phone_home` / `phone_app_switcher` use the iPhone Mirroring menu while the mirror is live
  (without python on English macOS; elsewhere through an imctl gesture) and report only that the command was sent.

### Known limits

- A tap goes where OCR saw the text, so repeated or misread labels can be hit wrong; `phone_open` cannot tell an app
  from a contact or website that Spotlight's Top Hit shows under the same name.
- The window has a transparent margin around the phone screen (a strip above it holds the window's own controls, and a
  thin edge runs around the rest), and iOS cancels a drag that starts or ends there. A tap or long press aimed at it is
  refused with `out_of_screen`; a swipe's points are moved just inside the screen and the result names them. The
  screen's edges are measured from one capture and remembered per window size and macOS version in
  `~/Library/Caches/noracu/phone-screen-rect.json`; a measurement taken while the pointer rests on the strip is not
  trusted, and until a clean one exists, points near the top or the sides are refused (taps) or moved inward (swipes).
- On one tested setup (iPhone 17 Pro Max on iOS 27.0.1, Mac on macOS 26.6.2) iPhone Mirroring drew the phone about 17%
  larger than its window at every View size, so the right column and bottom row were cut off and could not be reached;
  moving the window between displays, changing the main display and relaunching made no difference, and the iOS 27 /
  macOS 26 mismatch is the main suspect. Check `phone_screenshot` if taps near the edges miss.
- `phone_home` / `phone_app_switcher` return `menu_unknown` without a second gesture when the menu does not answer.
- A paste can stop after the phone's "Pasting from …" box; in a device run, a ⌘V sent about 0.5 s after the clipboard
  write once pasted the phone's own older clipboard instead (hence the 1.5 s wait).

## XCUITest backend (`ios_*`)

With the iPhone layer on, `NORACU_PHONE_BACKEND=xcuitest` lists nine `ios_*` tools in place of `phone_*`. They do not go
through iPhone Mirroring: a small UI-test bundle (the "runner" — Swift, MIT, source in `ios-runner/`) runs on the iPhone
and executes one command at a time. The agent reads the app's own accessibility elements (`ios_snapshot`) and acts on
them by `element_index` (`ios_tap`, `ios_type`), in screen points. Apps are opened by bundle id (`ios_launch`); text is
typed as keyboard input, with no clipboard.

### Requirements and one-time `noracu ios-setup`

- Xcode (the full app); an Apple developer team to sign the runner; an iPhone paired with this Mac with Developer Mode
  on — over a cable or the local network — or a booted simulator. **The iPhone must be unlocked** while these tools are
  used (the opposite of iPhone Mirroring): a locked phone gets `device_locked` — no input, and no snapshot or screenshot
  either.
- **Set-up, once per device:** `npx noracu ios-setup --team <TeamID>` builds the runner into
  `~/.noracu/ios-runner/<udid>` (add `--udid` when several iPhones are connected; a simulator needs only `--udid`). It
  is an explicit command — nothing is built on install — and the one step of this backend that goes online: Xcode signs
  the runner for your team and may create a development provisioning profile; an iPhone is registered in the team only
  with `--register-device`. After upgrading noracu, run it again when a call answers `runner_version_mismatch`.

### Walkthrough

```
ios_status                                  → device, locked?, runner built?, runner running?
ios_launch   { bundle_id: "com.apple.Preferences" }   → in front (delivered_verified)
ios_snapshot { interactive: true }          → elements: [{ i, type, label, value, frame }]
ios_type     { element_index: 12, text: "wifi" }      → verified when a field shows the text
ios_tap      { element_index: 31 }          → sent; look again
ios_snapshot                                → the new screen, new indexes
ios_home                                    → Home Screen; earlier indexes end
```

- The first call that needs the phone starts the runner (about 9 s on an iPhone 16 Pro; on a simulator about 2 s once
  it is warm, close to half a minute right after it booted). An input call that had to start it sends nothing, because
  the runner's own app comes to the front — look with `ios_snapshot` first. The server stops the runner when it exits.
- Indexes last 30 s. Before one is used the app is read again; `element_no_longer_valid` means the element moved,
  changed, or its app left the front — take a new `ios_snapshot`. `ios_home` and `ios_launch` end earlier indexes. An
  app that has just come to the front may still be filling in its rows: snapshot again after a moment.
- `bundle_id` defaults to the app of the last call (`ios_launch` sets it; `ios_home` sets it to
  `com.apple.springboard`). Coordinates (`ios_tap` x,y, `ios_swipe` from/to, element frames, the size `ios_screenshot`
  reports) are screen points.
- Scroll with `ios_swipe` (a list moves a little less than the finger); press return or delete with `ios_key`; a long
  press is `ios_tap` with `duration_ms`. `ios_type` reports `delivered_verified` only when the field that took the text
  afterwards holds what it held before with the text added in one place (four characters or more).
- `NORACU_STOP_FILE`, `NORACU_DENY_APPS` and `NORACU_APPROVAL_FILE` apply, matched on the iOS bundle id (the default deny
  list names Mac apps only, so no iOS app matches it by default). While app rules are active, input that names the
  Home Screen (`com.apple.springboard`) is refused, even if listed in `allow` — open approved apps with `ios_launch`.
  `NORACU_USER_IDLE_S` does not apply: these tools do not use the Mac's keyboard or mouse. While a system prompt is up
  on the iPhone, input named for an app is not sent (`system_alert`); the person answers it on the phone.

### Known limits

- **Control Center over an app:** the app still reports that it is in front, and a tap would land on Control Center.
  noracu refuses the input with `system_overlay` and sends nothing; `ios_home` closes it.
- **Notification Center over an app:** input is refused as `app_not_foreground`; reading the app can take 30 s and end
  in `ios_timeout`.
- **A locked iPhone asks for its passcode.** After the phone has been idle and locked, the backend answers
  `device_locked`. noracu never enters a passcode: unlock the phone yourself.
- **Text into a temporary input box** (a comment box an app shows over its page): in one app, `ios_type` with an
  `element_index` closed the box before the text arrived. Tap the field with `ios_tap`, check with `ios_snapshot` that
  the keyboard is up, then call `ios_type` without an index.
- **The clipboard:** iOS does not let an app that is not in front write the clipboard. This backend has no paste tool;
  `ios_type` types with the keyboard.
- **A paste prompt:** when an app comes to the front and reads the clipboard, iOS asks whether to allow the paste.
  While that prompt is up, every `ios_*` input answers `system_alert` and nothing is sent; `ios_screenshot` shows what
  it asks, and the person answers it on the phone (seen on an iPhone 16 Pro, 2026-11-15).
- **Checked:** a Live Activity in the Dynamic Island (a running timer) while an app is in front does not get input
  refused (iPhone 16 Pro, iOS 27.2.1, 2026-11-17).
- **Tested with:** an iPhone 16 Pro on iOS 27.2 and an iPhone 17 Pro simulator on iOS 26.5, Xcode 27.2, in the Settings
  app and on the Home Screen. On the iPhone the lock check adds about 0.8 s to every input, and to a snapshot or
  screenshot taken more than a second after the last check.

## Privacy and screen captures

- Whatever the phone shows — notifications, messages, mail, one-time codes — becomes tool output that your MCP client
  sends to its model, with either backend. Turn on a Focus, open a neutral app before you start, and begin with
  `NORACU_READ_ONLY=1`. iPhone notifications also reach the Mac once Mirroring is set up.
- With Mirroring, looking is not invisible to the phone: in a device run (iPhone 17 Pro Max on iOS 27, Mac on macOS
  27.2) LinkedIn and rednote each showed their after-screenshot share sheet one to four seconds after every capture of
  the mirror window, one more sheet per capture. Every tool that reads the screen captures it — `phone_screenshot`,
  `phone_ocr`, `phone_find`, any `expect` check, and the checks inside `phone_type`, `phone_open` and `phone_scroll` —
  and so does a phone input that first has to bring iPhone Mirroring to the front. Assume an app that logs screenshots,
  or tells the other person in a chat about them, does so on every capture (not tested).
- Under `NORACU_READ_ONLY=1` the XCUITest backend answers `ios_status` only: `ios_snapshot` / `ios_screenshot` return
  `runner_not_started`, because reading the screen needs the runner and starting it puts the runner's own app in front
  of whatever the iPhone shows.

## Errors and recovery

What each code means is in the [error reference in usage.md](usage.md#error-reference). The usual ways back:

- `mirror_not_live` / `mirror_state_unknown`: call `phone_status`, then `phone_launch` (it starts iPhone Mirroring and
  clicks Resume); lock the iPhone and keep it near the Mac. `mirror_setup_required`: the person finishes the setup or
  welcome screen in the iPhone Mirroring window — noracu never clicks through it.
- `imctl_unavailable`: install pyobjc for a python3 or set `NORACU_PYTHON` (above). `imctl_timeout`: the step may have
  partly run — look with `phone_status` / `phone_screenshot` before retrying.
- `device_locked` / `lock_unknown`: unlock the iPhone. `ios_setup_required` or `runner_version_mismatch`: run the
  `npx noracu ios-setup …` command the error names. `system_alert`: the person answers the prompt on the phone.
- After `type_not_confirmed` (either backend), read the field before typing again.

## Related references

- [usage.md](usage.md#environment-variables): the iPhone environment variables (`NORACU_PHONE_BACKEND`,
  `NORACU_PYTHON`, `NORACU_PHONE_TIMEOUT_MS`, `NORACU_OCR_LANGUAGES`, `NORACU_TOPHIT_LABELS`, `NORACU_OCR_MIN_CONFIDENCE`,
  `NORACU_IOS_UDID`, `NORACU_IOS_RUNNER_DIR`).
- [SECURITY.md](../SECURITY.md): the iPhone threats (6, 12, 18, 21–27).
- [known-issues.md](known-issues.md): what was tested and what is known and not fixed.
- [ios-runner-protocol.md](ios-runner-protocol.md): the runner's wire protocol.
