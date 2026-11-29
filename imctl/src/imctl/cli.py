"""imctl CLI — control iPhone Mirroring from the command line.

Usage:
    imctl status                    # session + window info
    imctl tap 0.5 0.5               # tap center
    imctl longpress 0.5 0.5 1.0     # long-press center for 1s
    imctl swipe 0.5 0.8 0.5 0.2     # swipe up
    imctl home                      # home gesture
    imctl app-switcher              # app switcher
    imctl scroll down 0.5           # scroll down half a screen
    imctl page left                 # next home page
    imctl type "hello world"        # type text (clipboard-based)
    imctl key return                # press a key
    imctl ocr                       # OCR the screen
    imctl find "Settings"           # find text on screen
    imctl open "Photos"             # open app via Spotlight
    imctl verify home               # run a gesture with verification
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import sys
import tempfile
import time

from . import gestures, input, pointer, screenrect, verify, vision
from .vision import CaptureError
import subprocess

from .window import WindowError, ensure_frontmost, get_overlay, get_window_info, is_frontmost

# Every phone input command starts in _require_live(), which probes
# get_overlay() first so a paused or stopped mirror refuses without stealing focus,
# then brings the mirror to the front (switching Spaces if needed and waiting for a
# real frame) before any capture or input. Module-level callables so tests can swap them.
_bring_front = ensure_frontmost
_screen_rect = verify.screen_rect  # where the phone screen sits in the window (one capture); swappable in tests
_window_info = get_window_info  # the mirror window's CGWindow record (its size keys the remembered edges); swappable in tests
_rect_file = None  # where the screen's edges are remembered (None: screenrect.cache_file()); swappable in tests
_is_front = is_frontmost
sleep = time.sleep

_MIRROR_NOT_RUNNING_LINE = (
    "mirror_not_live: iPhone Mirroring is not running — call phone_launch first"
)
_MIRROR_STATE_UNKNOWN_LINE = (
    "mirror_state_unknown: could not tell whether iPhone Mirroring is live — "
    "nothing was sent; call phone_status, and if it stays unknown, stop and tell the person"
)

# One line, one exit code for every capture failure. The pixels a check
# needed are not the phone's — report that, never guess from whatever
# another window happened to show inside the region.
_CAPTURE_FAILED_LINE = (
    "capture_failed: could not capture the iPhone Mirroring window "
    "(it may be hidden, minimized or on another Space); no image was returned"
)


# The same failure while checking --expect, before the first event
_CAPTURE_FAILED_EXPECT_LINE = (
    "capture_failed: could not capture the iPhone Mirroring window to check --expect "
    "(it may be hidden, minimized or on another Space); no image was returned, so nothing was sent"
)


# 2026-11-10: the same failure while measuring where the phone screen sits in the window, before a swipe
_CAPTURE_FAILED_EDGES_LINE = (
    "capture_failed: could not read the iPhone Mirroring window's image to find the phone screen's edges "
    "(it may be hidden, minimized or on another Space); nothing was sent"
)


# The Mac's clipboard was not put back to what it held before the paste. input.restore_failure() says which
# case it was: the clipboard was cleared and refused the write, or it was never touched because what it held
# could not be saved (another device's clipboard, or too large) — then it still holds the typed text.
def _clipboard_not_back(reason) -> str:
    if reason == "kept_text":
        return ("the Mac's clipboard was not put back: what it held before could not be saved (it came from "
                "another device, or was too large), so it still holds the typed text")
    return "the Mac's clipboard could not be put back to what it held before — it may be empty now"


def _restore_note(exc) -> str:
    """'; <what the clipboard holds>' when an error carries a restore that failed, else ''."""
    reason = getattr(exc, "restore_failed", None)
    return f"; {_clipboard_not_back(reason)}" if reason else ""


# phone_open's capture failed after it had started: the Home Screen command and Spotlight (and maybe the name and a tap)
# had gone out before it, and Spotlight may still be open — the bare capture line said none of that
_OPEN_CAPTURE_FAILED_LINE = (
    "capture_failed: could not capture the iPhone Mirroring window partway through phone_open (it may be hidden, "
    "minimized or on another Space) — the steps before it may have gone out (the Home Screen command, Spotlight, "
    "the name, a tap), and Spotlight may still be open; check phone_screenshot before retrying"
)


def _capture_failed() -> int:
    """Print the capture-failure line; exit code 7."""
    print(_CAPTURE_FAILED_LINE, file=sys.stderr)
    return 7


def _phone_screen(*, retry_untrusted: bool):
    """Where the phone screen sits in the mirror window as it is now: (rect or None, how).

    Remembered per window size and macOS version (screenrect); the window is captured only when
    nothing trusted is remembered for this size. Raises WindowError / CaptureError from that capture.
    """
    wi = _window_info()
    if not wi:
        raise WindowError("iPhone Mirroring window not found")
    return screenrect.resolve(screenrect.key(wi["w"], wi["h"]), _screen_rect,
                              retry_untrusted=retry_untrusted, path=_rect_file)


_EDGES_UNTRUSTED = ("the window's image showed no strip above the screen, as it does while the pointer rests on "
                    "the window's top edge")
_EDGES_UNREADABLE = "the window's image could not be read"


_edges_note = ""  # what a tap's result line adds when it went out with the screen's edges not known


def _refuse_off_screen(x: float, y: float, *, measure: bool) -> int | None:
    """Refuse a tap or long press aimed at the mirror window's margin (exit 2); None lets it go on.

    Called twice: first with measure=False, before the mirror is brought forward, from remembered
    edges only (a refused point then takes no focus and makes no capture); then with measure=True,
    once the mirror is live and in front, where the edges are measured if nothing is remembered.

    When the measurement cannot be trusted (the pointer resting on the strip above the screen), a
    point where the margin may be is refused as well — everything outside screenrect.fallback(): the
    top of the window and a band along its other sides. The strip above the screen holds the
    window's own controls, and a click there is a click on the Mac, not on the phone. Before a point
    is refused on an untrusted measurement made earlier, the window is measured once more. A point
    that goes out anyway says so in its result (_edges_note).

    When nothing is remembered and the window's image cannot be read at all, nothing says where the
    phone screen is: capture_failed (exit 7) and nothing is sent, as for a swipe. The same when the
    window has no record once the mirror is live: without its size the bands cannot be measured.
    """
    global _edges_note
    if measure:
        _edges_note = ""
    wi = None
    try:
        wi = _window_info()
        if not measure:
            rect = screenrect.remembered(screenrect.key(wi["w"], wi["h"]), path=_rect_file) if wi else None
            if rect is None:
                return None  # nothing remembered: decided once the mirror is live and in front
        elif not wi:
            # the live check has just seen the window and now there is no record of it: nothing says where the
            # phone screen is, and without the window's size the bands cannot be measured
            raise WindowError("iPhone Mirroring window not found")
        else:
            rect, how = _phone_screen(retry_untrusted=False)
            if rect is None and how == "not_measured":
                safe = screenrect.fallback(wi["w"], wi["h"])
                if safe is None or not screenrect.contains(safe, x, y):
                    # an earlier measurement could not be trusted and this point is where the margin may
                    # be: one more capture now, rather than a refusal on that old doubt
                    rect, how = _phone_screen(retry_untrusted=True)
    except (WindowError, CaptureError):
        if not measure:
            return None
        print(_CAPTURE_FAILED_EDGES_LINE, file=sys.stderr)
        return 7
    if rect is not None:
        if screenrect.contains(rect, x, y):
            return None
        x0, y0, x1, y1 = rect
        print(
            f"out_of_screen: ({_num(x)},{_num(y)}) is on the iPhone Mirroring window's margin, not on the "
            f"phone screen (x {x0:.3f}-{x1:.3f}, y {y0:.3f}-{y1:.3f}) — call phone_screenshot and pass 0-1 "
            f"coordinates inside the screen; nothing was sent",
            file=sys.stderr,
        )
        return 2
    safe = screenrect.fallback(wi["w"], wi["h"])
    if safe is not None and screenrect.contains(safe, x, y):
        _edges_note = (" — the phone screen's edges are not known; the point is clear of where the window's "
                       "margin may be")
        return None
    if safe is None:
        print(
            f"out_of_screen: the phone screen's edges are not known ({_EDGES_UNTRUSTED}) and the iPhone Mirroring window is too "
            f"small to have a part that is certainly clear of its margin; nothing was sent",
            file=sys.stderr,
        )
        return 2
    x0, y0, x1, y1 = safe
    print(
        f"out_of_screen: ({_num(x)},{_num(y)}) may be on the iPhone Mirroring window's margin: the phone "
        f"screen's edges are not known ({_EDGES_UNTRUSTED}), and while they are not, a point outside x {x0:.3f}-{x1:.3f}, "
        f"y {y0:.3f}-{y1:.3f} is not sent — call phone_screenshot and aim further inside; nothing was sent",
        file=sys.stderr,
    )
    return 2


def _mirror_not_live(overlay: dict) -> int:
    label = overlay.get("overlay") or "overlay shown"
    print(
        f"mirror_not_live: {label} — call phone_launch first",
        file=sys.stderr,
    )
    return 3


def _require_live() -> int | None:
    """Refuse phone input unless iPhone Mirroring is verifiably live (fail-closed).

    Probes get_overlay() first to avoid stealing focus when the mirror is paused or off:
      - reason in ("not_running", "no_window") -> mirror_not_live (exit 3), no _bring_front
      - live is False -> mirror_not_live (exit 3), no _bring_front
      - live is True  -> _bring_front(), then allow (None)
      - live is None  -> _bring_front(), sleep(0.4), probe again:
        True -> allow; False -> mirror_not_live; still None -> mirror_state_unknown (exit 3).
    """
    overlay = get_overlay()
    if overlay.get("reason") in ("not_running", "no_window"):
        print(_MIRROR_NOT_RUNNING_LINE, file=sys.stderr)
        return 3
    if overlay["live"] is False:
        return _mirror_not_live(overlay)
    if overlay["live"] is True:
        # Bringing it forward can take a Space switch; the mirror may stop being live meanwhile
        # (the iPhone was picked up) — so when it was not in front, look again afterwards
        try:
            was_front = _is_front()
        except Exception:
            was_front = False
        try:
            _bring_front()
        except (WindowError, subprocess.TimeoutExpired):
            print(_MIRROR_STATE_UNKNOWN_LINE, file=sys.stderr)
            return 3
        if was_front:
            return None
        overlay = get_overlay()
        # it quit meanwhile (or its window went): say that, as when it was not running to begin with
        if overlay.get("reason") in ("not_running", "no_window"):
            print(_MIRROR_NOT_RUNNING_LINE, file=sys.stderr)
            return 3
        if overlay["live"] is True:
            return None
        if overlay["live"] is False:
            return _mirror_not_live(overlay)
        print(_MIRROR_STATE_UNKNOWN_LINE, file=sys.stderr)
        return 3
    try:
        _bring_front()
    except (WindowError, subprocess.TimeoutExpired):
        again = get_overlay()
        if again.get("reason") in ("not_running", "no_window"):
            print(_MIRROR_NOT_RUNNING_LINE, file=sys.stderr)
            return 3
        print(_MIRROR_STATE_UNKNOWN_LINE, file=sys.stderr)
        return 3
    sleep(0.4)
    overlay = get_overlay()
    if overlay.get("reason") in ("not_running", "no_window"):
        print(_MIRROR_NOT_RUNNING_LINE, file=sys.stderr)
        return 3
    if overlay["live"] is True:
        return None
    if overlay["live"] is False:
        return _mirror_not_live(overlay)
    print(_MIRROR_STATE_UNKNOWN_LINE, file=sys.stderr)
    return 3


def _require_expect(args, read_screen=None, read_sweep=None) -> int | None:
    """Refuse input when the --expect anchor text is not on screen.

    Between two phone_* calls the iPhone foreground can change (the user
    picked up the phone, tapped a notification); the mirror cannot report
    the phone's foreground app identity, so an OCR text anchor is the
    only available guard — the iPhone-side counterpart of mac_key's app
    focus guard. Returns None when no --expect was passed or the text is
    on screen; returns exit code 5 after printing an ``expect_not_found:``
    line when it is not, in which case nothing is sent. A capture failure
    refuses the same way with ``capture_failed:`` and exit code 7 — an
    unreadable screen is not a match, so nothing is sent then either.
    """
    expect = getattr(args, "expect", None)
    if expect is None:
        return None
    if read_screen is None:
        read_screen = vision.read_screen
        if read_sweep is None:
            def read_sweep():
                return vision.read_screen(language_correction=False, sweep=True)
    try:
        hits = read_screen()
        if (read_sweep is not None and verify.is_short_text(expect)
                and not verify.screen_contains(expect, hits)):
            # A one- or two-character anchor (the app "X") can be invisible
            # to the default OCR pass; read again with the sweep before refusing.
            hits = read_sweep()
    except (WindowError, CaptureError):
        # An unreadable screen is not a match — refuse exactly like
        # expect_not_found; nothing is sent (and the line says so).
        print(_CAPTURE_FAILED_EXPECT_LINE, file=sys.stderr)
        return 7
    if verify.screen_contains(expect, hits):
        return None
    print(
        f"expect_not_found: {expect!r} is not on screen; nothing was sent",
        file=sys.stderr,
    )
    return 5


def _warn_if_not_live() -> None:
    """Print a heads-up before ocr/find output when the mirror is not live.

    The captured pixels then show the overlay (paused/connecting notice), not the phone.
    """
    overlay = get_overlay()
    if overlay["live"] is False:
        print(
            f"warning: mirror not live (overlay: {overlay['overlay'] or 'unknown'}) — "
            "the text below comes from the overlay, not the phone; call phone_launch"
        )


def _cmd_status(_args) -> int:
    print(json.dumps(gestures.status(), indent=2))
    return 0


def _cmd_tap(args) -> int:
    guard = _refuse_off_screen(args.x, args.y, measure=False)
    if guard is not None:
        return guard
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _refuse_off_screen(args.x, args.y, measure=True)
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    input.tap(args.x, args.y)
    print(f"tapped ({args.x}, {args.y}){_edges_note}")
    return 0


def _invalid_duration(exc: ValueError) -> int:
    print(f"invalid_args: {exc}; nothing was sent", file=sys.stderr)
    return 2


def _cmd_longpress(args) -> int:
    # A bad duration is refused before the mirror is brought forward
    try:
        input._check_duration(_longpress_duration(args), 0.01, 10, "long-press duration (s)")
    except ValueError as exc:
        return _invalid_duration(exc)
    guard = _refuse_off_screen(args.x, args.y, measure=False)
    if guard is not None:
        return guard
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _refuse_off_screen(args.x, args.y, measure=True)
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    duration = _longpress_duration(args)
    input.long_press(args.x, args.y, duration)
    print(f"long-pressed ({args.x}, {args.y}) for {duration}s{_edges_note}")
    return 0


def _longpress_duration(args) -> float:
    opt = getattr(args, "duration_opt", None)
    pos = getattr(args, "duration", None)
    return opt if opt is not None else pos if pos is not None else 0.8


def _cmd_swipe(args) -> int:
    try:
        input._check_duration(args.ms, *input.SWIPE_MS_RANGE, "swipe duration (ms)")
    except ValueError as exc:
        return _invalid_duration(exc)
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    asked = (args.fx, args.fy, args.tx, args.ty)
    try:
        rect, _how = _phone_screen(retry_untrusted=True)
    except (WindowError, CaptureError):
        print(_CAPTURE_FAILED_EDGES_LINE, file=sys.stderr)
        return 7
    if rect is None:
        # the capture could not tell the phone screen from the window's margin: both points are kept clear of
        # where that margin may be (the top of the window holds its own controls: a drag from there acts on the
        # window, not on the phone)
        try:
            wi = _window_info()
        except (WindowError, CaptureError):
            wi = None
        if not wi:
            # the window was there for the measurement and has no record now: nothing is sent
            print(_CAPTURE_FAILED_EDGES_LINE, file=sys.stderr)
            return 7
        safe = screenrect.fallback(wi["w"], wi["h"])
        if safe is None:
            print("out_of_screen: the phone screen's edges are not known and the iPhone Mirroring window is too small to "
                  "have a part that is certainly clear of its margin; nothing was sent", file=sys.stderr)
            return 2
        fx, fy = input.clamp_to_rect(args.fx, args.fy, safe, inset=0.0)
        tx, ty = input.clamp_to_rect(args.tx, args.ty, safe, inset=0.0)
        if _collapsed(asked, (fx, fy, tx, ty), (float(wi["w"]), float(wi["h"]))):
            return _refuse_collapsed(asked)
        input.swipe(fx, fy, tx, ty, args.ms)
        print(_swipe_line(asked, (fx, fy, tx, ty), safe, known=False))
        return 0
    fx, fy = input.clamp_to_rect(args.fx, args.fy, rect)
    tx, ty = input.clamp_to_rect(args.tx, args.ty, rect)
    if _collapsed(asked, (fx, fy, tx, ty), _window_size_pt()):
        return _refuse_collapsed(asked)
    input.swipe(fx, fy, tx, ty, args.ms)
    print(_swipe_line(asked, (fx, fy, tx, ty), rect))
    return 0


def _num(v: float) -> str:
    return f"{round(v, 3):g}"


# A swipe whose points were moved clear of the margin and that is left shorter than this (in points of the
# mirror window as it is now) is refused: iOS starts a pan only after about 10 pt, so a shorter drag lands as a
# tap or press on whatever is under it. _REF_WINDOW_PT (the 280x620 pt window measured on 2026-11-10) stands in
# only when the window's size cannot be read.
_MIN_MOVED_SWIPE_PT = 10.0
_REF_WINDOW_PT = (280.0, 620.0)


def _collapsed(asked, sent, size_pt=None) -> bool:
    """True when moving a point clear of the margin left the swipe too short to be a swipe: a press, not a
    swipe — whatever length it was asked for with (a pull-down from the margin that ends just inside the
    screen would otherwise go out as a tap at the top of the app). That covers a swipe whose two ends read
    as the same point in the result line. A swipe that was not moved goes out as it was asked."""
    moved = any(abs(p - q) > 1e-9 for p, q in zip(asked, sent))
    if not moved:
        return False
    if (_num(sent[0]), _num(sent[1])) == (_num(sent[2]), _num(sent[3])):
        return True
    w, h = size_pt if size_pt and size_pt[0] > 0 and size_pt[1] > 0 else _REF_WINDOW_PT
    return math.hypot((sent[2] - sent[0]) * w, (sent[3] - sent[1]) * h) < _MIN_MOVED_SWIPE_PT


def _window_size_pt():
    """The mirror window's size in points as it is now, or None when it cannot be read."""
    try:
        wi = _window_info()
    except (WindowError, CaptureError):
        return None
    return (float(wi["w"]), float(wi["h"])) if wi and wi.get("w") and wi.get("h") else None


def _refuse_collapsed(asked) -> int:
    print(
        f"out_of_screen: the swipe from ({_num(asked[0])},{_num(asked[1])}) to ({_num(asked[2])},{_num(asked[3])}) "
        f"starts or ends on the iPhone Mirroring window's margin, or where it may be: with its points moved "
        f"onto the phone screen it would be shorter than a swipe (under about {_MIN_MOVED_SWIPE_PT:g} pt): a press, "
        f"not a swipe — call phone_screenshot and start and end it inside the screen; nothing was sent",
        file=sys.stderr,
    )
    return 2


def _swipe_line(asked, sent, rect, known: bool = True) -> str:
    """The phone_swipe result line; names every point that was moved. ``rect`` is the phone screen, or —
    with known=False, while its edges are not known — the part of the window clear of where the margin may be."""
    line = f"swiped ({_num(sent[0])},{_num(sent[1])}) -> ({_num(sent[2])},{_num(sent[3])})"
    moved = [
        f"{name} ({_num(a[0])},{_num(a[1])})"
        for name, a, b in (("start", asked[:2], sent[:2]), ("end", asked[2:], sent[2:]))
        if any(abs(p - q) > 1e-9 for p, q in zip(a, b))
    ]
    x0, y0, x1, y1 = rect
    if not known:
        what = (f"moved the {' and '.join(moved)} clear of where the window's margin may be, into x {x0:.3f}-{x1:.3f} "
                f"y {y0:.3f}-{y1:.3f}" if moved else "both points are clear of where the window's margin may be")
        return line + (
            " (the phone screen's edges are not known: the window's image showed no strip above the "
            f"screen, as it does while the pointer rests on the window's top edge; {what}; iOS cancels a "
            "drag that starts or ends on the transparent window margin)"
        )
    if moved:
        line += (
            f" (moved the {' and '.join(moved)} inside the phone screen, x {x0:.3f}-{x1:.3f} "
            f"y {y0:.3f}-{y1:.3f}: iOS cancels a drag that starts or ends on the transparent "
            f"window margin around it)"
        )
    return line


def _cmd_home(_args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    gestures.home()
    print("home gesture sent")
    return 0


def _cmd_app_switcher(_args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    gestures.app_switcher()
    print("app switcher gesture sent")
    return 0


def _cmd_scroll(args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    try:
        moved = gestures.scroll_checked(args.direction, args.distance)
    except ValueError:
        print(
            "phone_scroll: distance is in window heights, "
            "0 < distance <= 3 (default 0.5)",
            file=sys.stderr,
        )
        return 2
    except (WindowError, CaptureError):
        return _capture_failed()
    if not moved:
        print(
            "scroll_no_effect: the screen did not change (end of the list, "
            "or the view under the cursor does not scroll)",
            file=sys.stderr,
        )
        return 4
    print(f"scrolled {args.direction} {args.distance}")
    return 0


def _cmd_page(args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    if args.direction == "left":
        gestures.page_left()
    else:
        gestures.page_right()
    print(f"paged {args.direction}")
    return 0


def _cmd_type(args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    report = {}
    try:
        typed_ok = input.type_text(args.text, replace=args.replace, report=report)
    except input.PasteFocusLost as exc:
        # 0.2.7: another app came to the front during the wait after the clipboard write;
        # ⌘V was called off rather than pulling iPhone Mirroring back to the front
        clip = (_clipboard_not_back(exc.restore_failed) if getattr(exc, "restore_failed", False)
                else "the clipboard was put back unless something else had copied meanwhile")
        sent = ("the select-all (⌘A) for replace was sent, but nothing was pasted" if args.replace
                else "nothing was sent")
        print("focus_lost: another app came to the front before ⌘V, so iPhone Mirroring was not "
              f"brought back and the paste was called off — {sent}; {clip}", file=sys.stderr)
        return 6
    if typed_ok:
        if report.get("seen", True):
            if _late_paste_probe(args.text) is None:
                # 0.2.5: one character that OCR saw appear is no proof of where it went,
                # and no license to put the clipboard back
                print(f"typed {len(args.text)} chars (one character: OCR saw it appear, which is no "
                      "proof of where it landed — check the field, which may hold the phone's own older "
                      "clipboard instead; the clipboard still holds the typed text)")
                return 0
            print(f"typed {len(args.text)} chars")
            if report.get("restore_failed"):
                # a line of its own: the first line stays the confirmed result
                print(f"note: {_clipboard_not_back(report['restore_failed'])}")
            return 0
        if _late_paste_probe(args.text) is None:
            # one character: OCR cannot read it back, only the picture changed
            print(f"typed {len(args.text)} chars (the screen changed after the paste, but "
                  "OCR cannot read this text back — check the field, which may hold the phone's own "
                  "older clipboard instead; the clipboard still holds the typed text)")
            return 0
        # the screen changed and OCR could not confirm the text for a reason
        # known now — say that one, instead of watching for a late paste that would only
        # report a rise it cannot attribute
        cause = report.get("unverifiable")
        if cause == "too_short":
            print(f"typed {len(args.text)} chars (the screen changed after the paste, but a text "
                  "of fewer than four characters, spaces and case aside, is never confirmed by "
                  "OCR — check the field, which may hold the phone's own older clipboard instead; the "
                  "clipboard still holds the typed text)")
            return 0
        if cause == "strip_only":
            print(f"typed {len(args.text)} chars (OCR saw the text appear only in the strip at the "
                  "top of the screen, where a field cannot be told from a notification banner — "
                  "check the field, which may hold the phone's own older clipboard instead; the "
                  "clipboard still holds the typed text)")
            return 0
        # device run 2026-11-06: only the picture changed (a selection highlight, a
        # results list redraw) and OCR never saw the text — watch for it like an
        # unconfirmed paste instead of reporting it typed
    count_before = report.get("count_before")
    late = _watch_late_paste(args.text, baseline=count_before)
    if late is not None:
        # The text showed up late — report it so the caller reads the field before
        # retyping. The clipboard is deliberately NOT restored here: type_text()
        # restores only under its own checks (a rise seen inside its window, the
        # minimum hold, an untouched changeCount); after the fact, leaving the
        # typed text on the clipboard is the choice that can never hand the phone
        # the user's original clipboard (possibly a password).
        # Device run 2026-11-07: a second paste of the same text into the Settings search
        # field was "seen late" while the field still showed the text once — a line repeating
        # the query can rise too — so the wording claims no landing (the server reports it
        # delivered_unverified).
        print(f"typed {len(args.text)} chars (the text showed up late, during an extra "
              f"{late:.0f}s check after the 2.5s confirmation window — OCR cannot tell whether "
              "that is the paste or a line repeating it, such as a search result: check the "
              "field before typing again; the clipboard still holds the typed text)")
        return 0
    probe = _late_paste_probe(args.text)
    watched = (f" or a further {LATE_PASTE_WATCH_S:.0f}s check"
               if probe and len(probe) >= verify.VERIFY_MIN_PROBE else
               " (a text of fewer than four characters, spaces and case aside, cannot be confirmed by OCR "
               "afterwards)")
    if args.replace and count_before:
        # The text was on screen before the paste, and a field replaced with
        # the same text shows no change at all
        advice = ("the text was already on screen before this paste, and replacing a "
                  "field with the same text shows no change — read the screen "
                  "(phone_ocr / phone_screenshot): if the field shows the text, it "
                  "holds it")
    else:
        # device run 2026-11-07/08: the phone can paste its own older clipboard when the Mac's
        # new clipboard has not reached it yet — the field may hold other text, not nothing
        advice = ("it may still land, or the phone may have pasted its own older clipboard "
                  "instead: read the screen (phone_ocr / phone_screenshot) before typing "
                  "again, or retype with replace=true")
    print(
        "type_not_confirmed: the paste did not show on screen within the 2.5s "
        f"confirmation window{watched} — {advice}; the clipboard still holds the "
        "typed text and the person's previous clipboard was not restored",
        file=sys.stderr,
    )
    return 4


# 2026-11-05 real-device: a paste reported unconfirmed after 2.5 s showed up a
# few seconds later, and the caller's retry typed the text twice ("… case … case").
# Before type_not_confirmed, keep watching — read-only, no second Cmd+V — for up to
# this long.
# On the device a paste reached the phone up to more than 10 s after Cmd+V.
LATE_PASTE_WATCH_S = 15.0  # needs two consecutive sightings ~1 s apart


def _late_paste_probe(text):
    """The OCR probe for ``text``, or None when OCR cannot confirm it (< 2 chars)."""
    return verify.text_probe(text)


def _watch_late_paste(text, *, baseline=None, read_screen=None, sleep=time.sleep,
                      clock=time.monotonic, watch_s=LATE_PASTE_WATCH_S):
    """Seconds into the watch until ``text`` showed up on screen, or None.

    Read-only: it never pastes again. ``baseline`` is type_text()'s pre-paste
    count of the text's probe; the paste counts as arrived once the count
    is above it in TWO consecutive readable frames (one OCR misread is not
    enough). Without a baseline (type_text() could not read the screen before
    the paste) the watch's own first two readable frames set it — the higher
    count, as in type_text(): text already on screen elsewhere is then never
    taken for the paste, at the price of missing a paste that landed before
    those frames (reported unconfirmed — the caller is told to read the
    screen before typing again). Text too short for a probe, or of fewer
    than verify.VERIFY_MIN_PROBE characters (never confirmed by a sighting:
    "in" is part of "Sign in"), is not watched at all (None at once). A capture failure breaks the run of
    sightings, never counts as one. ``read_screen``, ``sleep`` and
    ``clock`` are injectable for tests.
    """
    probe = _late_paste_probe(text)
    if probe is None or len(probe) < verify.VERIFY_MIN_PROBE:
        return None
    if read_screen is None:
        read_screen = vision.read_screen
    floor = baseline
    floor_reads = []  # without a baseline: the counts of the first two readable frames
    t0 = clock()
    run = 0
    # a first sighting always gets its confirming read, even past the window,
    # and that read follows after a short pause rather than the usual second
    while clock() - t0 < watch_s or run == 1:
        try:
            hits = read_screen()
        except Exception as exc:
            if not verify.is_capture_error(exc):
                raise
            hits = None
        if hits is None:
            run = 0
        else:
            seen = verify.probe_count(text, hits)
            if floor is None:
                floor_reads.append(seen)  # no pre-paste count: these frames set the floor
                if len(floor_reads) == 2:
                    floor = max(floor_reads)
            elif seen > floor:
                run += 1
                if run >= 2:
                    return clock() - t0
            else:
                run = 0
        sleep(0.4 if run == 1 else 1.0)
    return None


def _cmd_key(args) -> int:
    guard = _require_live()
    if guard is not None:
        return guard
    guard = _require_expect(args)
    if guard is not None:
        return guard
    input.press_key(args.key)
    print(f"pressed {args.key}")
    return 0


def _cmd_ocr(_args) -> int:
    _warn_if_not_live()
    try:
        hits = gestures.read_text()
    except (WindowError, CaptureError):
        return _capture_failed()
    for h in hits:
        print(h)
    print(f"-- {len(hits)} hits")
    return 0


def _cmd_find(args) -> int:
    _warn_if_not_live()
    try:
        hit = vision.find(args.text, exact=args.exact)
    except (WindowError, CaptureError):
        return _capture_failed()
    if hit is None:
        print(f"not found: {args.text!r}", file=sys.stderr)
        return 1
    print(hit)
    return 0


def _open_deadline_kwargs(now=time.time) -> dict:
    """open_app's time budget from NORACU_OPEN_DEADLINE_EPOCH, an absolute time the
    server sets well before its own timeout (counted from the spawn, so start-up
    and opening Spotlight are inside it). {} → open_app's default."""
    try:
        epoch = float(os.environ.get("NORACU_OPEN_DEADLINE_EPOCH", ""))
    except ValueError:
        return {}
    if not math.isfinite(epoch) or epoch <= 0:  # NaN, inf or nonsense
        return {}
    # already past → 0: open_app goes back to the Home Screen without clearing or typing
    return {"deadline_s": max(0.0, epoch - now())}


def _cmd_open(args) -> int:
    # a minimum that was meant to be on but cannot be read is not run without: said before anything is touched
    problem = getattr(gestures, "OCR_MIN_CONFIDENCE_PROBLEM", None)
    if problem is not None:
        print(f"invalid_args: NORACU_OCR_MIN_CONFIDENCE is set to {str(problem)[:40]!r}, which is not a number above 0 "
              f"and at most 1 — correct it or unset it; nothing was sent", file=sys.stderr)
        return 2
    guard = _require_live()
    if guard is not None:
        return guard
    # Open Spotlight here (not inside open_app) so a failure can be
    # reported as its own condition instead of a bogus "app not found".
    # Stopped from outside (SIGTERM → SystemExit): no tidy-up trip of its own. Going Home from here
    # would bring the mirror forward and send a Cmd chord while the server may be stopping (and a
    # SIGKILL 1.5 s later could leave Cmd held); after a timeout the server returns the phone to the
    # Home Screen itself through the mirror's menu (no focus change, no chord).
    return _open_and_report(args)


def _fmt_confidence(value) -> str:
    return f"{value:.2f}" if isinstance(value, (int, float)) and not isinstance(value, bool) else "?"


def _confidence_note(report: dict) -> str:
    """' (label read with confidence 0.90)' for phone_open's line; '' when open_app recorded none.
    The opt-in minimum (NORACU_OCR_MIN_CONFIDENCE) is named when it is in force."""
    conf = report.get("confidence")
    if not isinstance(conf, (int, float)) or isinstance(conf, bool):
        return ""
    floor = report.get("min_confidence")
    tail = f"; minimum {_fmt_confidence(floor)}" if floor is not None else ""
    return f" (label read with confidence {_fmt_confidence(conf)}{tail})"


def _open_and_report(args) -> int:
    tidy = {}  # open_app records whether its trip back to the Home Screen worked
    try:
        # One retry — on the device the Spotlight command was once
        # ignored right after an app closed. Each try goes Home first; when Home
        # lands back in Spotlight (iOS 27) the gate reports it open instead
        # of toggling it shut.
        if not (gestures.open_spotlight_checked()
                or gestures.open_spotlight_checked()):
            result = "spotlight_unavailable"
        else:
            result = gestures.open_app(args.app, spotlight_open=True, report=tidy,
                                       **_open_deadline_kwargs())
    except (WindowError, CaptureError):
        # The Spotlight gate and the result matching both read the
        # mirroring window's pixels; without them nothing about the
        # phone is known — refuse rather than guess. A paste called off by it put the clipboard back, or says
        # that it could not.
        if tidy.get("restore_failed"):
            print(f"{_OPEN_CAPTURE_FAILED_LINE}; {_clipboard_not_back(tidy['restore_failed'])}", file=sys.stderr)
            return 7
        print(_OPEN_CAPTURE_FAILED_LINE, file=sys.stderr)
        return 7
    if result == "opened":
        print(f"opened {args.app!r}{_confidence_note(tidy)}")
        return 0
    # every unsuccessful path ends with a trip back to the Home Screen; say so only
    # when it worked
    home_note = ("back on the Home Screen" if tidy.get("home") else
                 "could not go back to the Home Screen — Spotlight may still be open")
    # the app-not-found lines mention the Home Screen only when the trip back failed
    stuck = "" if tidy.get("home") else f"; {home_note}"
    if result == "not_found":
        print(f"app not found: {args.app!r} (Spotlight's Top Hit did not show exactly "
              f"this name — use the name the phone shows under the app icon){stuck}")
        return 1
    if result == "no_top_hit":
        if os.environ.get("NORACU_TOPHIT_LABELS", "").strip():
            print(f"app not found: {args.app!r} (Spotlight showed no Top Hit labelled "
                  f"{', '.join(repr(x) for x in gestures.TOP_HIT_LABELS)} — no app by that "
                  f"name, or NORACU_TOPHIT_LABELS does not match the iPhone's label){stuck}")
        else:
            # 2026-11-08: the top-field Spotlight shows no Top Hit header at all; there the
            # evidence is the field completing the name with "— Open"
            print(f"app not found: {args.app!r} (Spotlight showed no Top Hit, and its search "
                  "field did not complete the name with \"— Open\" — no app by that name, or "
                  "the iPhone is not set to English: phone_open reads Spotlight's \"Top Hit\" "
                  "label and \"Open\" completion; NORACU_TOPHIT_LABELS sets the Top Hit label for "
                  "another language, the \"Open\" completion is read in English only)"
                  f"{stuck}")
        return 1
    if result == "deadline":
        print(f"open_not_confirmed: ran out of time opening {args.app!r} (the Mac may be "
              f"under heavy load); {home_note}", file=sys.stderr)
        return 4
    if result == "ambiguous":
        print(f"open_not_confirmed: Spotlight's Top Hit card showed {args.app!r} at more than one "
              f"spot, so nothing was tapped; {home_note} — open it from its Home Screen icon "
              "instead (phone_screenshot, then phone_tap)", file=sys.stderr)
        return 4
    if result == "gone":
        print(f"open_not_confirmed: Spotlight's Top Hit card showed {args.app!r}, then no longer did "
              f"when it was read again, so nothing was tapped; {home_note} — try again", file=sys.stderr)
        return 4
    if result == "low_confidence":
        print(f"open_not_confirmed: Spotlight showed {args.app!r} but the label was read with "
              f"confidence {_fmt_confidence(tidy.get('confidence'))}, below "
              f"NORACU_OCR_MIN_CONFIDENCE={_fmt_confidence(tidy.get('min_confidence'))}, so "
              f"nothing was tapped; {home_note}", file=sys.stderr)
        return 4
    if result == "short_unreadable":
        print(f"open_not_confirmed: could not read {args.app!r} in Spotlight — OCR often misses a "
              "one- or two-letter name, in the Top Hit card and in the search field alike, so "
              f"nothing was tapped and the app may well be installed; {home_note} — open it from "
              "its Home Screen icon instead (phone_screenshot, then phone_tap)", file=sys.stderr)
        return 4
    if result == "not_typed":
        # 0.2.7: the paste may have put the phone's own older clipboard into the field
        # instead of the name — never claim the name was pasted
        print(f"open_not_confirmed: ⌘V was sent to Spotlight but the name {args.app!r} never "
              "showed up on the phone (a paste can take several seconds to reach the iPhone, "
              "or be lost, and the phone may have pasted its own older clipboard into the "
              "search field instead; an iPhone not set to English also needs "
              f"NORACU_TOPHIT_LABELS) — nothing was tapped; {home_note}; retry phone_open, "
              "which clears the search field first", file=sys.stderr)
        return 4
    if result == "focus_lost":
        # 0.2.7: the paste was called off because another app came to the front; no trip
        # Home either — that would pull iPhone Mirroring forward again
        print(f"focus_lost: another app came to the front before ⌘V, so iPhone Mirroring was not "
              f"brought back and {args.app!r} was not pasted or tapped — Spotlight was opened and "
              "cleared on the phone and may still be open; "
              + (_clipboard_not_back(tidy["restore_failed"]) if tidy.get("restore_failed")
                 else "the clipboard was put back unless something else had copied meanwhile")
              + "; retry phone_open", file=sys.stderr)
        return 6
    if result == "not_cleared":
        print(f"open_not_confirmed: Spotlight's search field still showed earlier text after it was "
              f"cleared twice (empty, it reads \"Search or Ask\" or \"Search\" — in English only), so {args.app!r} "
              f"was not typed after that text and nothing was tapped; {home_note}; retry phone_open",
              file=sys.stderr)
        return 4
    if result == "clipboard_changed":
        print(f"open_not_confirmed: another app or device changed the clipboard before ⌘V, so "
              f"{args.app!r} was not pasted or tapped and the new clipboard was left as it is; "
              f"{home_note}; retry phone_open", file=sys.stderr)
        return 4
    if result == "spotlight_unavailable":
        # on stderr with its code, like every other refusal: on stdout it was lost when stderr held a warning
        print("spotlight_unavailable: could not open Spotlight on the phone (could not reach the Home Screen, the menu "
              "command failed, or the screen did not change) — the Home Screen command or the Spotlight gesture may "
              "have gone out; check phone_screenshot before retrying", file=sys.stderr)
        return 1
    # "not_confirmed": the row — and possibly the Top Hit icon —
    # was tapped but the app never verifiably opened; the phone is
    # back on the Home Screen.
    print(f"open_not_confirmed: tapped {args.app!r} in Spotlight{_confidence_note(tidy)} but the app did not open; {home_note}", file=sys.stderr)
    return 4


def _cmd_verify(args) -> int:
    actions = {
        "home": gestures.home,
        "app-switcher": gestures.app_switcher,
        "page-left": gestures.page_left,
        "page-right": gestures.page_right,
    }
    if args.action not in actions:
        print(f"unknown action: {args.action}", file=sys.stderr)
        return 2
    guard = _require_live()
    if guard is not None:
        return guard
    ok = verify.verify_action(actions[args.action])
    print("screen changed: yes" if ok else "screen changed: NO (action may have been dropped)")
    return 0 if ok else 1


def _cmd_launch(_args) -> int:
    live = gestures.launch()
    if live is False:
        # Never report "ready" while the overlay is still up.
        from .window import is_setup_screen

        if is_setup_screen():
            # A welcome / setup screen is the user's to finish; nothing was clicked.
            print(
                "mirror_setup_required: iPhone Mirroring shows a setup or welcome screen — stop "
                "and tell the person to finish it (noracu never clicks through setup screens), "
                "then call phone_launch again",
                file=sys.stderr,
            )
            return 3
        print(
            "mirror_not_live: iPhone Mirroring is not live yet — paused: tell the person to lock "
            "the iPhone and keep it near the Mac; reconnecting: call phone_status in a few "
            "seconds; then phone_launch again",
            file=sys.stderr,
        )
        return 3
    print("iPhone Mirroring ready" if live else "iPhone Mirroring launched (stream state unknown)")
    return 0


def _cmd_screenshot(args) -> int:
    path = args.path
    if path is None:
        # A screenshot asked for outlives this process: an owner-only (0600)
        # file in the temp directory, unlike the OCR frames, which are
        # deleted once read.
        fd, path = tempfile.mkstemp(prefix="imctl_screenshot_", suffix=".png")
        os.close(fd)
    try:
        path = vision.capture_window(path)
    except (WindowError, CaptureError):
        if args.path is None:
            try:
                os.remove(path)  # the empty placeholder made above
            except OSError:
                pass
        return _capture_failed()
    print(path)
    return 0


def _cmd_resume(_args) -> int:
    ok = gestures.resume()
    print("resumed" if ok else "still paused (lock the iPhone, keep it near the Mac, then retry)")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="imctl",
        description="Control iPhone Mirroring on macOS from the CLI",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="show session status").set_defaults(func=_cmd_status)
    sp = sub.add_parser("screenshot", help="capture the mirroring window to PNG (by window id, works when covered)")
    sp.add_argument("path", nargs="?", default=None)
    sp.set_defaults(func=_cmd_screenshot)
    sub.add_parser("resume", help="click Resume when the session is paused").set_defaults(func=_cmd_resume)
    sub.add_parser("launch", help="ensure mirroring is running and frontmost").set_defaults(func=_cmd_launch)

    sp = sub.add_parser("tap", help="tap at normalized coords")
    sp.add_argument("x", type=float)
    sp.add_argument("y", type=float)
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_tap)

    sp = sub.add_parser("longpress", help="long-press at normalized coords")
    sp.add_argument("x", type=float)
    sp.add_argument("y", type=float)
    # positional (older callers) or --duration; argparse would let the positional's default overwrite
    # the option, so they land in separate fields and _cmd_longpress picks one
    sp.add_argument("duration", nargs="?", type=float, default=None)
    sp.add_argument("--duration", dest="duration_opt", type=float, default=None)
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_longpress)

    sp = sub.add_parser("swipe", help="swipe between two normalized points")
    sp.add_argument("fx", type=float)
    sp.add_argument("fy", type=float)
    sp.add_argument("tx", type=float)
    sp.add_argument("ty", type=float)
    sp.add_argument("--ms", type=int, default=300)
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_swipe)

    sub.add_parser("home", help="home gesture").set_defaults(func=_cmd_home)
    sub.add_parser("app-switcher", help="open app switcher").set_defaults(func=_cmd_app_switcher)

    sp = sub.add_parser("scroll", help="scroll up/down")
    sp.add_argument("direction", choices=["up", "down"])
    sp.add_argument("distance", type=float, nargs="?", default=0.5)
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_scroll)

    sp = sub.add_parser("page", help="page left/right on home screen")
    sp.add_argument("direction", choices=["left", "right"])
    sp.set_defaults(func=_cmd_page)

    sp = sub.add_parser("type", help="type text (clipboard-based, IME-safe)")
    sp.add_argument("text")
    sp.add_argument("--replace", action="store_true",
                    help="select all in the focused field first, then overwrite it")
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_type)

    sp = sub.add_parser("key", help="press a key (return/delete/up/down/left/right)")
    sp.add_argument("key")
    sp.add_argument("--expect", help="refuse to act unless this text is on screen (OCR)")
    sp.set_defaults(func=_cmd_key)

    sub.add_parser("ocr", help="OCR the screen").set_defaults(func=_cmd_ocr)

    sp = sub.add_parser("find", help="find text on screen")
    sp.add_argument("text")
    sp.add_argument("--exact", action="store_true")
    sp.set_defaults(func=_cmd_find)

    sp = sub.add_parser("open", help="open an app via Spotlight")
    sp.add_argument("app")
    sp.set_defaults(func=_cmd_open)

    sp = sub.add_parser("verify", help="run a gesture and verify the screen changed")
    sp.add_argument("action", choices=["home", "app-switcher", "page-left", "page-right"])
    sp.set_defaults(func=_cmd_verify)

    return p


def _on_sigterm(signum, _frame):
    # The server ends a call that runs past its time limit with SIGTERM. As
    # SystemExit it unwinds normally: OCR frames are deleted, and a paste
    # that never went out puts the clipboard back (type_text decides).
    raise SystemExit(128 + signum)


def _stdin_values(args) -> None:
    # type / find / open take their text as "-" to read it from stdin: text in argv is visible to every
    # local user in the process list while imctl runs
    for field in ("text", "app"):
        if getattr(args, field, None) == "-" and getattr(args, "command", None) in ("type", "find", "open"):
            setattr(args, field, sys.stdin.read())


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGTERM, _on_sigterm)
    parser = build_parser()
    args = parser.parse_args(argv)
    _stdin_values(args)
    pointer.remember()  # 0.2.7: a gesture's pointer goes back where it was (see pointer.py)
    try:
        return _run(args)
    finally:
        pointer.restore()


def _run(args) -> int:
    try:
        return args.func(args)
    except input.KeyboardLayoutMismatch as exc:
        # raised before any event was posted or the clipboard was written
        print(f"keyboard_layout: {exc} — stop and tell the person; do not retry", file=sys.stderr)
        return 2
    except input.FocusLost as exc:
        # The frontmost check failed right before an event — either
        # nothing was sent at all, or (mid-scroll) nothing further was.
        print(
            "focus_lost: iPhone Mirroring is not the frontmost app; "
            f"nothing (or nothing further) was sent{_restore_note(exc)}",
            file=sys.stderr,
        )
        return 6
    except WindowError as exc:
        # a paste called off before ⌘V put the clipboard back — or says here that it could not
        print(f"window error: {exc}{_restore_note(exc)}", file=sys.stderr)
        return 3
    except input.InputError as exc:
        print(f"input error: {exc}{_restore_note(exc)}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
