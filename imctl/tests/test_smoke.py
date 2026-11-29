"""Smoke tests — no iPhone required.

These validate argument parsing, window math, and the ease curve.
They do NOT synthesize input events (that requires a live mirroring
session and Accessibility permissions).
"""

import math
import subprocess
import sys

sys.path.insert(0, "src")

from imctl.window import WindowBounds, parse_overlay
from imctl.input import _ease_in_out
from imctl.cli import build_parser
from imctl import cli as _cli_under_test

# 2026-11-10: no test reads the real mirror window or the real remembered-edges file.
# 2026-11-11: a tap with no window record is refused, so by default the tests see a
# 280x620 pt mirror window whose phone screen is where a device run measured it, remembered in a
# throwaway file. The tests of the phone-screen check set the window, the measurement and the file
# themselves (_phone_window below).
import atexit as _atexit
import os as _os
import shutil as _shutil
import tempfile as _tempfile

_default_rect_dir = _tempfile.mkdtemp(prefix="imctl-rect-default-")
_atexit.register(_shutil.rmtree, _default_rect_dir, True)
_cli_under_test._window_info = lambda: {"id": 1, "x": 0, "y": 0, "w": 280, "h": 620, "onscreen": True}
_cli_under_test._screen_rect = lambda: (0.0286, 0.0613, 0.9714, 0.9871)
_cli_under_test._rect_file = _os.path.join(_default_rect_dir, "noracu", "phone-screen-rect.json")


def test_denormalize():
    b = WindowBounds(x=100, y=200, width=300, height=600)
    assert b.denormalize(0, 0) == (100, 200)
    assert b.denormalize(1, 1) == (399, 799)  # the window's last point, not one past its edge
    assert b.denormalize(0.5, 0.5) == (250, 500)
    try:
        b.denormalize(1.5, 0.5)
        assert False, "should reject out-of-range"
    except ValueError:
        pass


def test_center():
    b = WindowBounds(x=0, y=0, width=326, height=720)
    assert b.center == (163, 360)


def test_ease_curve():
    assert _ease_in_out(0.0) == 0.0
    assert _ease_in_out(1.0) == 1.0
    assert abs(_ease_in_out(0.5) - 0.5) < 1e-9
    # monotonic non-decreasing
    prev = 0.0
    for i in range(1, 101):
        v = _ease_in_out(i / 100)
        assert v >= prev - 1e-12
        prev = v


def test_parser_builds():
    p = build_parser()
    args = p.parse_args(["tap", "0.5", "0.5"])
    assert args.command == "tap" and args.x == 0.5
    args = p.parse_args(["swipe", "0.5", "0.8", "0.5", "0.2", "--ms", "250"])
    assert args.ms == 250
    args = p.parse_args(["type", "hello world"])
    assert args.text == "hello world"


def test_parse_overlay():
    # live: group 1 has no children (script returns an empty string)
    assert parse_overlay("") == {"live": True, "overlay": None, "buttons": 0}
    # paused: image + static text + button under group 1
    raw = "image\t\nstatic text\tConnection Paused\nbutton\t\n"
    assert parse_overlay(raw) == {
        "live": False,
        "overlay": "Connection Paused",
        "buttons": 1,
    }
    # transitional: only a static text (e.g. "Connecting to iPhone …"), no button
    raw = "static text\tConnecting to iPhone\n"
    assert parse_overlay(raw) == {
        "live": False,
        "overlay": "Connecting to iPhone",
        "buttons": 0,
    }
    # unknown states: no window / no group / unparseable output
    assert parse_overlay("NO_WINDOW") == {"live": None, "overlay": None, "buttons": 0}
    assert parse_overlay("NO_GROUP") == {"live": None, "overlay": None, "buttons": 0}
    assert parse_overlay("garbage without tabs") == {
        "live": None,
        "overlay": None,
        "buttons": 0,
    }
    # multiple static texts are joined with " / "
    raw = "static text\tOne\nstatic text\tTwo\n"
    assert parse_overlay(raw) == {"live": False, "overlay": "One / Two", "buttons": 0}


def test_choose_app_hit():
    from imctl.gestures import choose_app_hit
    from imctl.vision import OCRHit

    def hit(text, ny, nx=0.5, confidence=0.9):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=confidence)

    # Every candidate must sit inside the Top Hit card — below the
    # header, at most TOP_HIT_CARD_SPAN under it. TOP is that header here
    # (0.26 → the card reaches 0.41).
    TOP = hit("Top Hit", 0.26)

    # ① the typed query echoes in the bottom search field (ny≈0.95) —
    #    only a result row above it (ny<0.88) counts
    hits = [TOP, hit("Calculator", 0.95), hit("Calculator", 0.30)]
    assert choose_app_hit(hits, "Calculator").ny == 0.30
    #    The name at two spots inside the card → none is chosen,
    #    and the caller is told why
    split = []
    hits = [TOP, hit("Calculator", 0.95), hit("Calculator", 0.30), hit("Calculator", 0.40)]
    assert choose_app_hit(hits, "Calculator", split) is None and split == [True]
    assert choose_app_hit(hits, "Calculator") is None  # no list given: still none
    #    side by side at the same height is two spots too
    split = []
    assert choose_app_hit([TOP, hit("Calculator", 0.30, nx=0.2), hit("Calculator", 0.30, nx=0.7)],
                          "Calculator", split) is None and split == [True]
    #    the same label read twice (within SAME_SPOT_EPS) is one label: the topmost stands
    split = []
    twice = [TOP, hit("Calculator", 0.31, nx=0.51), hit("Calculator", 0.30, nx=0.50)]
    assert choose_app_hit(twice, "Calculator", split).ny == 0.30 and split == []
    #    a second label of the same name OUTSIDE the card does not split it (the card's geometry)
    split = []
    assert choose_app_hit([TOP, hit("Calculator", 0.30), hit("Calculator", 0.50)],
                          "Calculator", split).ny == 0.30 and split == []
    # ② only the search field matches → nothing to tap
    assert choose_app_hit([TOP, hit("Calculator", 0.95)], "Calculator") is None
    # ③ case and surrounding whitespace don't matter
    assert choose_app_hit([TOP, hit(" calculator ", 0.40)], "Calculator").ny == 0.40
    assert choose_app_hit([TOP, hit("Calculator", 0.40)], "  CALCULATOR ").ny == 0.40
    # ④ partial matches are not the app
    assert choose_app_hit([TOP, hit("Calculator Pro", 0.30)], "Calculator") is None
    # no hits at all
    assert choose_app_hit([], "Calculator") is None


def test_choose_app_hit_top_hit_card_only():
    """Only an exact label INSIDE the Top Hit card is a candidate.

    The fixture is the 2026-11-05 14:23 real-device Spotlight frame for
    the query "Pinduoduo" (positions from the 660×1440 screenshot): the
    app's own Top Hit label reads 拼多多, a Chrome suggestion row reads
    "Pinduoduo", and the Settings section has a 拼多多 deep-link row.
    0.1.3 picked the suggestion row, tapped it and reported "opened".
    """
    from imctl.gestures import TOP_HIT_CARD_SPAN, choose_app_hit
    from imctl.vision import OCRHit

    P = lambda t, x, y: OCRHit(text=t, nx=x / 660, ny=y / 1440, confidence=1.0)
    frame = [P("Top Hit", 75, 194), P("拼多多", 111, 347), P("Suggestions", 102, 424),
             P("Pinduoduo", 156, 488), P("Settings", 81, 564), P("拼多多", 185, 643),
             P("Apps", 175, 674), P("Pinduoduo", 190, 1194)]
    # the suggestion row of the same name is never the app
    assert choose_app_hit(frame, "Pinduoduo") is None
    # the app's own label inside the card is
    assert round(choose_app_hit(frame, "拼多多").ny, 3) == round(347 / 1440, 3)
    # if the in-card label is missed, the Settings deep link is NOT a fallback
    no_label = [h for h in frame if not (h.text == "拼多多" and h.ny < 0.3)]
    assert choose_app_hit(no_label, "拼多多") is None
    # no "Top Hit" header at all → nothing qualifies
    assert choose_app_hit([h for h in frame if h.text != "Top Hit"], "拼多多") is None

    # the card edge is inclusive; just past it is outside
    def hit(text, ny):
        return OCRHit(text=text, nx=0.2, ny=ny, confidence=0.9)
    head = hit("Top Hit", 0.20)
    assert choose_app_hit([head, hit("Notes", 0.20 + TOP_HIT_CARD_SPAN)], "Notes") is not None
    assert choose_app_hit([head, hit("Notes", 0.20 + TOP_HIT_CARD_SPAN + 0.01)], "Notes") is None
    # a label level with or above the header is not inside the card
    assert choose_app_hit([head, hit("Notes", 0.20)], "Notes") is None
    assert choose_app_hit([head, hit("Notes", 0.15)], "Notes") is None


def test_ocr_default_languages_chinese_first():
    """Chinese first — English-first OCR returned no Chinese at all."""
    import inspect

    from imctl import vision

    assert vision.DEFAULT_OCR_LANGUAGES == ("zh-Hans", "en-US")
    for fn in (vision.ocr, vision.ocr_sweep):
        assert inspect.signature(fn).parameters["languages"].default == vision.OCR_LANGUAGES
    # NORACU_OCR_LANGUAGES override: comma-separated, blanks ignored, empty → default
    assert vision._ocr_languages(None) == ("zh-Hans", "en-US")
    assert vision._ocr_languages("") == ("zh-Hans", "en-US")
    assert vision._ocr_languages(" , ") == ("zh-Hans", "en-US")
    assert vision._ocr_languages("zh-Hant, en-US") == ("zh-Hant", "en-US")
    assert vision._ocr_languages("en-US") == ("en-US",)


def test_find_app_hit():
    from imctl.gestures import find_app_hit
    from imctl.vision import OCRHit

    def hit(text, ny, nx=0.5, confidence=0.9):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=confidence)

    sleeps = []

    def fake_sleep(s):
        sleeps.append(s)

    def make_read(screens):
        """read_screen stub: returns each screen once, records its calls.

        A second read beyond the scripted screens raises IndexError,
        so an over-read fails the test loudly.
        """
        calls = []

        def read():
            calls.append(1)
            return screens[len(calls) - 1]

        read.calls = calls
        return read

    TOP = hit("Top Hit", 0.26)  # Rows count only inside the Top Hit card

    # ① first read already has the row → returned at once, no sleep
    sleeps.clear()
    read = make_read([[TOP, hit("Calculator", 0.30)]])
    assert find_app_hit(read, "Calculator", sleep=fake_sleep).ny == 0.30
    assert len(read.calls) == 1 and sleeps == []

    # ② first read empty, second has the row → exactly one 1.0s sleep
    sleeps.clear()
    read = make_read([[], [TOP, hit("Calculator", 0.40)]])
    assert find_app_hit(read, "Calculator", sleep=fake_sleep).ny == 0.40
    assert len(read.calls) == 2 and sleeps == [1.0]

    # ③ only the bottom search field echoes the query (ny=0.95) →
    #    None after two reads, one sleep between them
    sleeps.clear()
    read = make_read([[TOP, hit("Calculator", 0.95)], [TOP, hit("Calculator", 0.95)]])
    assert find_app_hit(read, "Calculator", sleep=fake_sleep) is None
    assert len(read.calls) == 2 and sleeps == [1.0]

    # ④ attempts=1 → a single read, no sleep even on a miss
    sleeps.clear()
    read = make_read([[]])
    assert find_app_hit(read, "Calculator", attempts=1, sleep=fake_sleep) is None
    assert len(read.calls) == 1 and sleeps == []


def test_short_app_names():
    from imctl.gestures import choose_app_hit, find_app_hit
    from imctl.vision import OCRHit

    def hit(text, ny, nx=0.5, confidence=0.9):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=confidence)

    # ① the one-letter app "X": every label OCR actually returns for
    #    it matches after _norm_label — still an EXACT match, never a
    #    substring/prefix one.
    TOP = hit("Top Hit", 0.26)  # Rows count only inside the Top Hit card
    for label in ("X", "x", "×", "X.", "Ｘ"):
        assert choose_app_hit([TOP, hit(label, 0.30)], "X").ny == 0.30, label
    # apps whose names merely contain or start with "x" don't match
    for other in ("Xcode", "X Corp", "Box"):
        assert choose_app_hit([TOP, hit(other, 0.30)], "X") is None, other
    # the search field echoing "X" at the bottom still doesn't count
    assert choose_app_hit([TOP, hit("X", 0.95)], "X") is None
    # Matching rows at two spots inside the card (0.30 and 0.40; 0.50 is
    # outside it) → none is tapped
    hits = [TOP, hit("X", 0.50), hit("×", 0.30), hit("X.", 0.40)]
    assert choose_app_hit(hits, "X") is None
    # one spot in the card plus one outside → the in-card label
    assert choose_app_hit([TOP, hit("X", 0.50), hit("×", 0.30)], "X").ny == 0.30

    # ② find_app_hit: short names get a second, language-correction-off
    #    read in the same pass when the default read misses.
    sleeps = []

    def fake_sleep(s):
        sleeps.append(s)

    def make_read(screens):
        """read_screen stub: returns each scripted screen once and
        records the language_correction value of each call ("default"
        when the kwarg is absent). A read beyond the script raises
        IndexError so an over-read fails the test loudly."""
        calls = []

        def read(**kwargs):
            calls.append(kwargs.get("language_correction", "default"))
            return screens[len(calls) - 1]

        read.calls = calls
        return read

    # first read (correction on) misses, second (correction off) has
    # the row → hit, exactly those two calls, no sleep
    sleeps.clear()
    read = make_read([[], [TOP, hit("×", 0.30)]])
    assert find_app_hit(read, "X", sleep=fake_sleep).ny == 0.30
    assert read.calls == ["default", False] and sleeps == []

    # long names: read_screen never receives language_correction=False
    # and the read/sleep sequence matches the original behavior
    sleeps.clear()
    read = make_read([[], [TOP, hit("Settings", 0.40)]])
    assert find_app_hit(read, "Settings", sleep=fake_sleep).ny == 0.40
    assert read.calls == ["default", "default"] and sleeps == [1.0]


def test_mean_abs_diff():
    from imctl.verify import mean_abs_diff

    # identical buffers → 0.0
    assert mean_abs_diff(b"\x00\x10\x20", b"\x00\x10\x20") == 0.0
    # |0-10| + |10-10| + |20-0| = 30 over 3 bytes → 10.0
    assert mean_abs_diff(bytes([0, 10, 20]), bytes([10, 10, 0])) == 10.0
    # different lengths or empty → ValueError
    for a, b in [(b"\x00", b"\x00\x00"), (b"\x00\x00", b"\x00"), (b"", b""), (b"", b"\x00")]:
        try:
            mean_abs_diff(a, b)
            assert False, "should raise ValueError"
        except ValueError:
            pass


def test_open_spotlight_checked():
    from imctl.gestures import SPOTLIGHT_MIN_DIFF, open_spotlight_checked

    def run(frames, opener_result, home_result=True, settle_s=1.0, home_settle_s=0.8):
        """Drive open_spotlight_checked with fake luma/sleep/opener/home.

        ``frames`` is the scripted sequence of luma captures; an extra
        call pops past the end and raises IndexError, failing loudly.
        ``order`` records the interleaving of home/luma/opener calls so
        tests can assert home ran exactly once, before the first luma.
        """
        sleeps, order = [], []

        def luma():
            order.append("luma")
            return frames.pop(0)

        def opener():
            order.append("opener")
            return opener_result

        def home():
            order.append("home")
            return home_result

        ok = open_spotlight_checked(
            settle_s, luma=luma, sleep=sleeps.append, opener=opener,
            home=home, home_settle_s=home_settle_s, read_screen=lambda: [],
        )
        return ok, sleeps, order

    def frame(total_diff, size=100):
        """A ``size``-byte frame whose mean-abs diff vs all-zeros is
        total_diff/size. ``total_diff`` is spread as evenly as possible
        across the bytes (divmod), so the threshold-edge frames below
        track SPOTLIGHT_MIN_DIFF instead of hard-coding 6.0.
        """
        q, r = divmod(total_diff, size)
        return bytes([q + 1] * r + [q] * (size - r))

    # Home itself brought up a Top Hit card (none before it): Spotlight is open with
    # the previous query — no luma, no toggle
    from imctl.vision import CaptureError, OCRHit
    CARD = [OCRHit(text="Top Hit", nx=0.1, ny=0.14, confidence=1.0)]
    calls = []
    reads = [[], CARD]
    ok = open_spotlight_checked(1.0, luma=lambda: calls.append("luma"), sleep=lambda s: None,
                                opener=lambda: calls.append("opener"), home=lambda: True,
                                read_screen=lambda: reads.pop(0))
    assert ok is True and calls == [] and reads == []
    #    a card that was already there before Home (another app's, Home ignored), or a
    #    "Top Hit" line low in the window, is no proof: the old gate runs
    for screens, left in (([CARD, CARD], 1),   # a card before Home: no second read needed
                          ([[], [OCRHit(text="Top Hit", nx=0.1, ny=0.6, confidence=1.0)]], 0)):
        frames3 = [b"\x00" * 100, bytes([200] * 100)]
        ok = open_spotlight_checked(1.0, luma=lambda: frames3.pop(0), sleep=lambda s: None,
                                    opener=lambda: True, home=lambda: True,
                                    read_screen=lambda: screens.pop(0))
        assert ok is True and frames3 == [] and len(screens) == left

    def unreadable():
        raise CaptureError("blank frame")
    frames2 = [b"\x00" * 100, bytes([200] * 100)]
    ok = open_spotlight_checked(1.0, luma=lambda: frames2.pop(0), sleep=lambda s: None,
                                opener=lambda: True, home=lambda: True, read_screen=unreadable)
    assert ok is True and frames2 == []

    # ⓪ home fails → False; nothing else happens at all (no sleep, no
    # luma, no opener — an extra scripted frame would raise IndexError)
    ok, sleeps, order = run([], False, home_result=False)
    assert ok is False and sleeps == [] and order == ["home"]

    # ① opener fails → False; only the home settle sleep, luma read
    # exactly once (before), home exactly once and before that luma
    ok, sleeps, order = run([b"\x00" * 10], False)
    assert ok is False and sleeps == [0.8]
    assert order == ["home", "luma", "opener"]
    assert order.count("home") == 1 and order.index("home") < order.index("luma")

    # ② identical frames → False; full sleep sequence [home_settle_s, settle_s]
    ok, sleeps, order = run([b"\x0a" * 10, b"\x0a" * 10], True, settle_s=0.5, home_settle_s=0.25)
    assert ok is False and sleeps == [0.25, 0.5]
    assert order == ["home", "luma", "opener", "luma"]
    assert order.count("home") == 1 and order.index("home") < order.index("luma")

    # ③ diff far above the threshold (all 0 → all 50) → True
    ok, sleeps, order = run([b"\x00" * 10, b"\x32" * 10], True)
    assert ok is True and sleeps == [0.8, 1.0]
    assert order == ["home", "luma", "opener", "luma"]

    # ④ diff just below the threshold → False (frames derived from the
    # constant: mean (round(T*100)-1)/100 < T)
    below = frame(round(SPOTLIGHT_MIN_DIFF * 100) - 1)
    ok, sleeps, order = run([b"\x00" * 100, below], True)
    assert ok is False and sleeps == [0.8, 1.0]
    assert order == ["home", "luma", "opener", "luma"]

    # the pass edge is inclusive: exactly SPOTLIGHT_MIN_DIFF → True
    exact = frame(round(SPOTLIGHT_MIN_DIFF * 100))
    ok, sleeps, order = run([b"\x00" * 100, exact], True)
    assert ok is True and sleeps == [0.8, 1.0]
    assert order == ["home", "luma", "opener", "luma"]


def test_open_app_confirm():
    """open_app confirms the app actually opened before reporting it.

    Fully injected — no phone, no clipboard, no real taps: read_screen,
    luma, sleep, tap, home, clear_text and type_text are all fakes. The
    threshold-edge luma frames are derived from OPEN_MIN_DIFF, never hard-coded. Positions mirror the 2026-11-03 real-device
    retest: the Top Hit card label at (0.18, 0.27), its icon 0.052 above.
    """
    import contextlib
    import io
    from types import SimpleNamespace

    from imctl.gestures import (OPEN_MIN_DIFF, SPOTLIGHT_ICON_ABOVE_LABEL,
                                open_app)
    from imctl.vision import CaptureError, OCRHit
    from imctl import cli

    def hit(text, ny, nx=0.5, confidence=0.9):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=confidence)

    def frame(total_diff, size=100):
        """A ``size``-byte frame whose mean-abs diff vs all-zeros is
        total_diff/size (the threshold-edge frames below track
        OPEN_MIN_DIFF instead of hard-coding 12.0)."""
        q, r = divmod(total_diff, size)
        return bytes([q + 1] * r + [q] * (size - r))

    ZEROS = b"\x00" * 100
    OPENED = frame(round(OPEN_MIN_DIFF * 100))        # diff == OPEN_MIN_DIFF
    UNCHANGED = frame(round(OPEN_MIN_DIFF * 100) - 1)  # just below it

    LABEL = hit("X", 0.27, nx=0.18)          # the Top Hit card label
    HEADER = hit("Top Hit", 0.16, nx=0.18)   # the card header above it
    ICON = (0.18, 0.27 - SPOTLIGHT_ICON_ABOVE_LABEL)

    def run(name="X", screens=(), lumas=(), spotlight_open=True):
        """Drive open_app with every collaborator faked.

        ``screens`` / ``lumas`` script the OCR reads and luma captures
        (an Exception instance in a script raises instead of returning);
        a read beyond the script raises IndexError, so an over-read
        fails the test loudly. Returns (result, taps, homes, sleeps,
        typed, cleared)."""
        taps, homes, sleeps, typed, cleared = [], [], [], [], []

        def read(**kwargs):
            item = screens.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        def luma():
            item = lumas.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        def tap(nx, ny):
            taps.append((nx, ny))

        def home():
            homes.append(1)
            return True

        result = open_app(
            name, spotlight_open=spotlight_open, read_screen=read,
            luma=luma, sleep=sleeps.append, tap=tap, home=home,
            clear_text=lambda: cleared.append(1),
            type_text=typed.append)
        return result, taps, homes, sleeps, typed, cleared

    # ① the label tap opens the app: frame diff ≥ OPEN_MIN_DIFF and the
    #    "Top Hit" header is gone → "opened", exactly ONE tap, at the
    #    label; nothing else happens (no home, no icon tap)
    # The reads before the tap must show the Top Hit header — only a
    # label inside that card is a candidate (CARD = header + label).
    CARD = [HEADER, LABEL]
    res, taps, homes, sleeps, typed, cleared = run(
        screens=[CARD, CARD, []], lumas=[ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.18, 0.27)]
    assert homes == [] and typed == ["X"] and cleared == [1]
    assert sleeps == [0.3, 1.5, 0.5, 1.0]

    # ② the label tap does nothing, the hit sits inside the Top Hit card
    #    (header above, < 0.15 away) → second tap at the icon position,
    #    confirmed → "opened"
    res, taps, homes, sleeps, *_ = run(
        screens=[CARD, CARD, [HEADER, LABEL], []],
        lumas=[ZEROS, UNCHANGED, ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.18, 0.27), ICON]
    assert homes == []
    assert sleeps == [0.3, 1.5, 0.5, 1.0, 1.0]

    # ③ the label tap does nothing and the read AFTER that tap does not
    #    show the hit inside the Top Hit card → NO second tap, back on
    #    the Home Screen, "not_confirmed". Three ways to be outside the
    #    card in that read: no header at all, the header below the hit,
    #    or the header too far above (> TOP_HIT_CARD_SPAN away).
    for after in ([LABEL],                                 # no header
                  [LABEL, hit("Top Hit", 0.35, nx=0.18)],  # header below
                  [hit("Top Hit", 0.05, nx=0.18), LABEL]):  # > span above
        res, taps, homes, *_ = run(
            screens=[CARD, CARD, after], lumas=[ZEROS, UNCHANGED])
        assert res == "not_confirmed"
        assert taps == [(0.18, 0.27)]  # the label tap only
        assert homes == [1]

    # ④ both taps do nothing → back on the Home Screen, "not_confirmed",
    #    exactly two taps (label, then icon)
    res, taps, homes, *_ = run(
        screens=[CARD, CARD, [HEADER, LABEL], [HEADER, LABEL]],
        lumas=[ZEROS, UNCHANGED, ZEROS, UNCHANGED])
    assert res == "not_confirmed"
    assert taps == [(0.18, 0.27), ICON]
    assert homes == [1]

    # ⑤ stability: the row moved between the two reads → the SECOND
    #    position is tapped (the third read agrees → it stands). Both
    #    positions stay inside the Top Hit card (header 0.16, span 0.15).
    moved = hit("X", 0.29, nx=0.30)
    res, taps, *_ = run(
        screens=[CARD, [HEADER, moved], [HEADER, moved], []],
        lumas=[ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.30, 0.29)]

    #    …and when the third read moves again, the LAST one wins
    moved2 = hit("X", 0.30, nx=0.35)
    res, taps, *_ = run(
        screens=[CARD, [HEADER, moved], [HEADER, moved2], []],
        lumas=[ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.35, 0.30)]

    #    …and when the third read no longer shows the name, nothing is tapped: the second position is
    #    old by then (the results were still moving), and another app opened there would be reported
    #    as the one asked for
    res, taps, homes, *_ = run(
        screens=[CARD, [HEADER, moved], [HEADER], []], lumas=[ZEROS, OPENED])
    assert res == "gone" and taps == [] and homes == [1], (res, taps, homes)

    #    A "moved" row OUTSIDE the card (a suggestion row of the same
    #    name) is no candidate at all — the first, in-card hit stands
    stray = hit("X", 0.40, nx=0.30)
    res, taps, *_ = run(
        screens=[CARD, [HEADER, stray], CARD, []], lumas=[ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.18, 0.27)]
    #    …but only once the card shows the name again: when one more read still does not, nothing
    #    is tapped — the first position is old by then (the row may have moved away, and a tap on
    #    whatever is there now could open another app)
    res, taps, homes, *_ = run(
        screens=[CARD, [HEADER, stray], [HEADER, stray]], lumas=[])
    assert res == "gone" and taps == [] and homes == [1], (res, taps, homes)

    # ⑥ a capture failure after the hit is found → "not_confirmed", no
    #    additional taps (the icon tap never happens)
    boom = CaptureError("could not capture the iPhone Mirroring window by id")
    res, taps, homes, *_ = run(
        screens=[CARD, CARD], lumas=[ZEROS, boom])
    assert res == "not_confirmed"
    assert taps == [(0.18, 0.27)]  # the label tap only — never the icon
    assert homes == [1]

    #    …also when the stability read itself fails: nothing is tapped
    res, taps, homes, *_ = run(screens=[CARD, boom], lumas=[])
    assert res == "not_confirmed"
    assert taps == []
    assert homes == [1]

    # ⑦ no row ever matches → "not_found", back on the Home Screen,
    #    nothing tapped (a long name whose query the search field shows: exactly
    #    two find_app_hit reads — with the name in the field, no late reads)
    ECHO_P = hit("Photos", 0.93)
    res, taps, homes, sleeps, *_ = run(
        name="Photos", screens=[[ECHO_P], [ECHO_P]], lumas=[])
    assert res == "no_top_hit"  # No read showed a Top Hit header at all
    assert taps == [] and homes == [1]
    assert sleeps == [0.3, 1.5, 1.0]  # find_app_hit's between-passes delay
    #    a Top Hit card that never shows exactly this name → not_found
    res, taps, homes, *_ = run(
        name="Photos", screens=[[HEADER, hit("Photo Booth", 0.27), ECHO_P]] * 2, lumas=[])
    assert res == "not_found" and taps == [] and homes == [1]
    #    Every read shows the name at two spots in the card →
    #    "ambiguous", nothing tapped, back on the Home Screen
    TWO = [HEADER, hit("Photos", 0.22), hit("Photos", 0.28), ECHO_P]
    res, taps, homes, *_ = run(name="Photos", screens=[list(TWO), list(TWO)], lumas=[])
    assert res == "ambiguous" and taps == [] and homes == [1]
    #    …also when only the stability re-read splits: no tap at all
    res, taps, homes, *_ = run(
        name="Photos", screens=[[HEADER, hit("Photos", 0.22), ECHO_P], list(TWO)], lumas=[])
    assert res == "ambiguous" and taps == [] and homes == [1]

    # ⑧ ③ re-locates the label in the post-tap read; when that read
    #    shows the label somewhere else in the card, the icon above the NEW
    #    position is tapped, not one computed from the stale first read
    shifted = hit("X", 0.30, nx=0.25)
    res, taps, *_ = run(
        screens=[CARD, CARD, [HEADER, shifted], []],
        lumas=[ZEROS, UNCHANGED, ZEROS, OPENED])
    assert res == "opened"
    assert taps == [(0.18, 0.27), (0.25, 0.30 - SPOTLIGHT_ICON_ABOVE_LABEL)]

    # ⑨ the time budget — once spent, no further pass and no tap;
    #    back on the Home Screen, "deadline"
    t = [0.0]

    def slow_read(**kwargs):
        t[0] += 20.0  # every read takes 20 s
        return []

    homes = []
    res = open_app("Photos", spotlight_open=True, read_screen=slow_read,
                   luma=lambda: ZEROS, sleep=lambda s: None,
                   tap=lambda x, y: (_ for _ in ()).throw(AssertionError("no tap")),
                   home=lambda: homes.append(1) or True,
                   clear_text=lambda: None, type_text=lambda text: True,
                   clock=lambda: t[0], deadline_s=30.0)
    assert res == "deadline" and homes == [1]
    #    …and before the one more read that is made when the card stops showing the name
    t[0] = 0.0
    FOUND_P = [HEADER, hit("Photos", 0.27), ECHO_P]
    GONE_P = [HEADER, hit("Photo Booth", 0.27), ECHO_P]
    phase, after = [0], []

    def moving_read(**kwargs):
        if phase[0] == 0:
            return list(FOUND_P)
        after.append(1)
        if len(after) == 1:
            t[0] += 40.0  # the re-read that no longer shows the name takes the call past its budget
        return list(GONE_P)

    homes = []
    res = open_app("Photos", spotlight_open=True, read_screen=moving_read,
                   luma=lambda: ZEROS, sleep=lambda s: phase.__setitem__(0, 1) if s == 0.5 else None,
                   tap=lambda x, y: (_ for _ in ()).throw(AssertionError("no tap")),
                   home=lambda: homes.append(1) or True,
                   clear_text=lambda: None, type_text=lambda text: True,
                   clock=lambda: t[0], deadline_s=30.0)
    assert res == "deadline" and homes == [1] and len(after) == 1, (res, homes, len(after))
    #    the budget is checked before EVERY read, not only between
    #    passes — a short name's second read takes it past 30 s, so no third read
    t[0] = 0.0
    reads_x = []

    def slow_read_x(**kwargs):
        reads_x.append(kwargs)
        t[0] += 20.0
        return []

    homes = []
    res = open_app("X", spotlight_open=True, read_screen=slow_read_x,
                   luma=lambda: ZEROS, sleep=lambda s: None,
                   tap=lambda x, y: (_ for _ in ()).throw(AssertionError("no tap")),
                   home=lambda: homes.append(1) or True,
                   clear_text=lambda: None, type_text=lambda text: True,
                   clock=lambda: t[0], deadline_s=30.0)
    assert res == "deadline" and homes == [1] and len(reads_x) == 2
    #    a hit found but the budget already spent → no tap either
    t[0] = 0.0

    def late_hit(**kwargs):
        t[0] += 31.0
        return CARD

    homes = []
    res = open_app("X", spotlight_open=True, read_screen=late_hit,
                   luma=lambda: ZEROS, sleep=lambda s: None,
                   tap=lambda x, y: (_ for _ in ()).throw(AssertionError("no tap")),
                   home=lambda: homes.append(1) or True,
                   clear_text=lambda: None, type_text=lambda text: True,
                   clock=lambda: t[0], deadline_s=30.0)
    assert res == "deadline" and homes == [1]

    # ── CLI mapping: _cmd_open turns the result strings into lines and
    #    exit codes (spotlight gate + open_app both mocked; no phone) ──
    p = build_parser()
    real_live, real_gestures = cli._require_live, cli.gestures
    cli._require_live = lambda: None
    try:
        # the Spotlight gate fails → its own line, exit 1 (unchanged)
        cli.gestures = SimpleNamespace(open_spotlight_checked=lambda: False)
        args = p.parse_args(["open", "X"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert cli._cmd_open(args) == 1
        assert err.getvalue().startswith("spotlight_unavailable: ") and out.getvalue() == "", (out.getvalue(), err.getvalue())

        # result → (exact line, exit code); not_confirmed goes to stderr
        for result, code, line, to_stderr in (
            ("opened", 0, "opened 'X'", False),
            ("not_found", 1, "app not found: 'X' (Spotlight's Top Hit did not show "
             "exactly this name — use the name the phone shows under the app icon)", False),
            ("no_top_hit", 1, "app not found: 'X' (Spotlight showed no Top Hit, and its search "
             "field did not complete the name with \"— Open\" — no app by that name, or the "
             "iPhone is not set to English: phone_open reads Spotlight's \"Top Hit\" label and "
             "\"Open\" completion; NORACU_TOPHIT_LABELS sets the Top Hit label for another "
             "language, the \"Open\" completion is read in English only)", False),
            ("deadline", 4, "open_not_confirmed: ran out of time opening 'X' (the Mac "
             "may be under heavy load); back on the Home Screen", True),
            ("not_confirmed", 4,
             "open_not_confirmed: tapped 'X' in Spotlight but the app "
             "did not open; back on the Home Screen", True),
            ("not_typed", 4,
             "open_not_confirmed: ⌘V was sent to Spotlight but the name 'X' never showed "
             "up on the phone (a paste can take several seconds to reach the iPhone, or be "
             "lost, and the phone may have pasted its own older clipboard into the search "
             "field instead; an iPhone not set to English also needs NORACU_TOPHIT_LABELS) — "
             "nothing was tapped; back on the Home Screen; retry phone_open, which clears the "
             "search field first", True),
            ("short_unreadable", 4,
             "open_not_confirmed: could not read 'X' in Spotlight — OCR often misses a one- or "
             "two-letter name, in the Top Hit card and in the search field alike, so nothing was "
             "tapped and the app may well be installed; back on the Home Screen — open it from "
             "its Home Screen icon instead (phone_screenshot, then phone_tap)", True),
            ("ambiguous", 4,
             "open_not_confirmed: Spotlight's Top Hit card showed 'X' at more than one spot, so "
             "nothing was tapped; back on the Home Screen — open it from its Home Screen icon "
             "instead (phone_screenshot, then phone_tap)", True),
            ("gone", 4,
             "open_not_confirmed: Spotlight's Top Hit card showed 'X', then no longer did when it "
             "was read again, so nothing was tapped; back on the Home Screen — try again", True),
            # 0.2.7: the paste was called off (another app in front / the clipboard changed)
            ("focus_lost", 6,
             "focus_lost: another app came to the front before ⌘V, so iPhone Mirroring was not "
             "brought back and 'X' was not pasted or tapped — Spotlight was opened and cleared on "
             "the phone and may still be open; the clipboard was put back unless something else "
             "had copied meanwhile; retry phone_open", True),
            ("clipboard_changed", 4,
             "open_not_confirmed: another app or device changed the clipboard before ⌘V, so 'X' "
             "was not pasted or tapped and the new clipboard was left as it is; back on the Home "
             "Screen; retry phone_open", True),
            # the search field still held text after two clears: nothing typed after it
            ("not_cleared", 4,
             "open_not_confirmed: Spotlight's search field still showed earlier text after it was "
             "cleared twice (empty, it reads \"Search or Ask\" or \"Search\" — in English only), so 'X' was not "
             "typed after that text and nothing was tapped; back on the Home Screen; retry phone_open", True),
        ):
            cli.gestures = SimpleNamespace(
                open_spotlight_checked=lambda: True,
                open_app=lambda name, spotlight_open=True, report=None, **kw:
                    (report.update(home=True) if report is not None else None) or result)
            args = p.parse_args(["open", "X"])
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                assert cli._cmd_open(args) == code
            assert (err.getvalue() if to_stderr else out.getvalue()).strip() == line

        # the trip back to the Home Screen failed: the message must not claim it
        for result, code in (("deadline", 4), ("not_confirmed", 4), ("not_typed", 4),
                             ("short_unreadable", 4), ("ambiguous", 4), ("gone", 4), ("not_found", 1),
                             ("no_top_hit", 1), ("not_cleared", 4)):
            cli.gestures = SimpleNamespace(
                open_spotlight_checked=lambda: True,
                open_app=lambda name, spotlight_open=True, report=None, **kw:
                    report.update(home=False) or result)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                assert cli._cmd_open(p.parse_args(["open", "X"])) == code
            text = out.getvalue() + err.getvalue()
            assert "could not go back to the Home Screen — Spotlight may still be open" in text
            assert "back on the Home Screen" not in text
    finally:
        cli._require_live = real_live
        cli.gestures = real_gestures


def test_type_text_confirm():
    """type_text flow with an injected pasteboard/chord/clock — no real input.

    Covers the invariant and its later tightening: the return
    value (``landed``) and the clipboard restore (``restore_ok``)
    are separate judgments — only OCR seeing the pasted text
    licenses a restore, never the frame diff alone — and an error
    before Cmd+V restores the user's clipboard while an error after
    Cmd+V never does.
    """
    import imctl.input as input_module
    from imctl.input import _VK_A, _VK_V, type_text
    from imctl.verify import screen_shows_text

    class FakePasteboard:
        """Records writes; models NSPasteboard changeCount semantics
        (clearContents bumps the count once; setString/setData do not)."""

        def __init__(self, log, data=b"orig", count=7):
            self._log = log
            self.data = data
            self.count = count

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self._log.append(("pb", "clear"))
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            self._log.append(("pb", "setString", s))
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            if getattr(self, "refuse", False):
                self._log.append(("pb", "setData refused"))
                return False
            self._log.append(("pb", "setData", d))
            self.data = d

    state = {}  # fakes of the last run(), for asserting on runs that raise

    def run(text="hello world", *, replace=False, polls=(), ocr=False,
            bump_on_poll=False, before_check=None, raise_on_poll=None,
            hud=None, refuse_restore=False, report=None):
        """Drive type_text with fakes; returns (ok, pb, events, v_elapsed,
        ocr_calls). ``hud`` scripts hud_check() (None: not injected; an
        Exception instance raises); its calls land in state["hud_calls"].

        ``polls`` scripts the return values of changed() (an exhausted
        script reads as False). ``bump_on_poll`` makes each poll bump
        the pasteboard's changeCount first, simulating another app
        touching the clipboard between our write and the restore.
        ``before_check`` replaces the injected before_check (used to
        raise before Cmd+V). ``raise_on_poll`` makes changed() raise
        RuntimeError on that 0-based poll instead of returning (used
        to raise after Cmd+V). ``v_elapsed`` is the fake-clock time
        from the Cmd+V chord to the return (None when Cmd+V never
        went out); ``ocr_calls`` counts ocr_check() invocations.
        """
        events = []
        pb = FakePasteboard(events)
        pb.refuse = refuse_restore
        now = [1000.0]
        v_at = [None]
        ocr_calls = []

        def chord(keycode, before_key=None):
            if before_key is not None:
                before_key()
            events.append(("chord", keycode))
            if keycode == _VK_V:
                v_at[0] = now[0]

        def sleep(s):
            events.append(("sleep", s))
            now[0] += s

        def clock():
            return now[0]

        script = list(polls)
        poll_no = [0]

        def scripted_before_check():
            def changed():
                if bump_on_poll:
                    pb.count += 1
                if raise_on_poll is not None and poll_no[0] == raise_on_poll:
                    raise RuntimeError("changed() exploded")
                ret = script.pop(0) if script else False
                poll_no[0] += 1
                return ret

            return changed

        def ocr_check():
            ocr_calls.append(1)
            return ocr

        hud_calls = []

        def hud_check():
            hud_calls.append(1)
            if isinstance(hud, Exception):
                raise hud
            return hud

        state["pb"], state["events"], state["hud_calls"] = pb, events, hud_calls
        ok = type_text(text, replace=replace, pasteboard=pb, chord=chord,
                       before_check=before_check or scripted_before_check,
                       ocr_check=ocr_check,
                       hud_check=None if hud is None else hud_check,
                       sleep=sleep, clock=clock, report=report)
        v_elapsed = None if v_at[0] is None else now[0] - v_at[0]
        return ok, pb, events, v_elapsed, len(ocr_calls)

    def chords(events):
        return [e[1] for e in events if e[0] == "chord"]

    def pb_ops(events):
        return [e[1] for e in events if e[0] == "pb"]

    def sleep_after_v(events):
        v = next(i for i, e in enumerate(events) if e == ("chord", _VK_V))
        return sum(e[1] for e in events[v + 1:] if e[0] == "sleep")

    # type_text calls ensure_frontmost() directly (no injection point in
    # its signature), so the module attribute is swapped for a no-op —
    # the test must never run osascript or touch the real clipboard.
    frontmost_calls = []
    real_frontmost = input_module.ensure_frontmost
    input_module.ensure_frontmost = lambda: frontmost_calls.append(1)
    try:
        # ① frame diff confirms AND OCR sees the text → True; only ⌘V;
        # the clipboard is restored to the original data; ≥ min_hold_s of
        # sleep after ⌘V; exactly one OCR probe.
        ok, pb, events, _, ocr_calls = run(polls=[True], ocr=True)
        assert ok is True
        assert chords(events) == [_VK_V]
        assert pb_ops(events) == ["clear", "setString", "clear", "setData"]
        assert pb.data == b"orig" and pb.count == 9
        assert sleep_after_v(events) >= 0.3
        assert ocr_calls == 1

        # the same, but the pasteboard refuses to take the original back: the paste still counts, and the
        # report says that the clipboard was not put back; a restore that worked says nothing
        told = {}
        ok, pb, events, _, _ = run(polls=[True], ocr=True, refuse_restore=True, report=told)
        assert ok is True and told.get("restore_failed") == "may_be_empty", told
        assert pb_ops(events) == ["clear", "setString", "clear", "setData refused"]
        told = {}
        ok, pb, events, _, _ = run(polls=[True], ocr=True, report=told)
        assert ok is True and "restore_failed" not in told, told

        # an error before ⌘V while the pasteboard refuses the restore: the error itself carries it
        def boom():
            raise RuntimeError("before the paste")
        try:
            run(before_check=boom, refuse_restore=True)
            raise AssertionError("the error must go on")
        except RuntimeError as exc:
            assert getattr(exc, "restore_failed", False) == "may_be_empty", exc

        # ①b frame diff confirms but OCR never sees the text (short or
        # cropped text) → still True (the paste landed), but NO restore:
        # the clipboard keeps the typed text, so a late asynchronous
        # read can only ever repeat it.
        ok, pb, events, _, ocr_calls = run(polls=[True], ocr=False)
        assert ok is True
        assert pb_ops(events) == ["clear", "setString"]
        assert pb.data == b"hello world" and pb.count == 8
        assert ocr_calls == 1

        # ①c frame diff fires, OCR does not see the text, and the
        # phone shows its "Pasting from …" progress box: the box was the
        # change, the paste is still on its way → False, no restore (the
        # clipboard keeps the typed text); the box is looked for once.
        from imctl.vision import CaptureError
        ok, pb, events, _, ocr_calls = run(polls=[True], ocr=False, hud=True)
        assert ok is False
        assert pb_ops(events) == ["clear", "setString"]
        assert pb.data == b"hello world" and pb.count == 8
        assert ocr_calls == 1 and state["hud_calls"] == [1]
        #    no progress box → landed, as in ①b; a capture failure while
        #    looking tells nothing and keeps that verdict
        ok, pb, events, _, _ = run(polls=[True], ocr=False, hud=False)
        assert ok is True and pb.data == b"hello world"
        assert state["hud_calls"] == [1]
        ok, pb, events, _, _ = run(polls=[True], ocr=False,
                                   hud=CaptureError("blank"))
        assert ok is True and pb.data == b"hello world"
        #    any other error from the look propagates, and after ⌘V the
        #    clipboard is never restored
        try:
            run(polls=[True], ocr=False, hud=RuntimeError("ocr exploded"))
        except RuntimeError:
            pass
        else:
            raise AssertionError("a non-capture error from hud_check must propagate")
        assert state["pb"].data == b"hello world"
        #    OCR saw the text, or the frame diff never fired: no look at all
        for polls, seen in (([True], True), ([False], True), ([False], False)):
            run(polls=polls, ocr=seen, hud=True)
            assert state["hud_calls"] == []

        # ② frame diff never fires, OCR confirms → True, restored; the
        # fallback OCR probe doubles as the restore license — called
        # once, its result reused.
        ok, pb, events, _, ocr_calls = run(polls=[False], ocr=True)
        assert ok is True
        assert chords(events) == [_VK_V]
        assert pb_ops(events) == ["clear", "setString", "clear", "setData"]
        assert pb.data == b"orig"
        assert ocr_calls == 1

        # ③ neither check confirms → False; the clipboard still holds
        # the typed text (no restore writes); fake-clock time from ⌘V
        # stays within timeout_s + one poll.
        ok, pb, events, v_elapsed, ocr_calls = run(polls=[False], ocr=False)
        assert ok is False
        assert pb_ops(events) == ["clear", "setString"]
        assert pb.data == b"hello world"
        assert v_elapsed <= 2.5 + 0.15
        assert ocr_calls == 1

        # ④ replace=True → ⌘A then ⌘V, and ⌘A precedes the clipboard write.
        ok, pb, events, _, _ = run(replace=True, polls=[True], ocr=True)
        assert ok is True
        assert chords(events) == [_VK_A, _VK_V]
        a_idx = events.index(("chord", _VK_A))
        first_write = next(i for i, e in enumerate(events) if e[0] == "pb")
        assert a_idx < first_write

        # ⑤ OCR sees the text, but someone else changed the pasteboard
        # meanwhile → no restore (existing changeCount rule).
        ok, pb, events, _, _ = run(polls=[True], bump_on_poll=True, ocr=True)
        assert ok is True
        assert pb_ops(events) == ["clear", "setString"]
        assert pb.data == b"hello world"

        # ⑥ before_check raises BEFORE Cmd+V (e.g. the baseline grab
        # fails) → the exception propagates; the phone never received
        # a paste, so the user's clipboard is restored; no ⌘V was ever
        # sent.
        def exploding_before_check():
            raise RuntimeError("baseline grab failed")

        try:
            run(before_check=exploding_before_check)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "baseline grab failed" in str(exc)
        pb, events = state["pb"], state["events"]
        assert chords(events) == []
        assert pb_ops(events) == ["clear", "setString", "clear", "setData"]
        assert pb.data == b"orig" and pb.count == 9

        # ⑦ changed() raises AFTER Cmd+V → the exception propagates and
        # the clipboard is NOT restored: the phone may still read the
        # pasteboard asynchronously.
        try:
            run(raise_on_poll=0)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "changed() exploded" in str(exc)
        pb, events = state["pb"], state["events"]
        assert chords(events) == [_VK_V]
        assert pb_ops(events) == ["clear", "setString"]
        assert pb.data == b"hello world" and pb.count == 8

        # ⑧ screen_shows_text: probe normalization (case, whitespace,
        # NFKC), the 12-char probe cap, and single-character text.
        from types import SimpleNamespace

        def hits(*texts):
            return [SimpleNamespace(text=t) for t in texts]

        assert screen_shows_text("Hello  World", lambda: hits("search: HELLO world")) is True
        assert screen_shows_text("Ｈｅｌｌｏ", lambda: hits("hello!")) is True  # NFKC folds full-width
        assert screen_shows_text("abcdefghijklmnop", lambda: hits("…abcdefghijkl…")) is True  # probe capped at 12
        assert screen_shows_text("abcdefghijklmnop", lambda: hits("…ghijklmnop…")) is False
        assert screen_shows_text("hello world", lambda: hits("goodbye")) is False
        assert screen_shows_text("x", lambda: hits("xxx")) is False  # probe < 2 chars
        assert screen_shows_text("hello", lambda: []) is False

        assert len(frontmost_calls) == 18  # one per run() above, never the real one
    finally:
        input_module.ensure_frontmost = real_frontmost


def test_scroll_steps():
    from imctl.input import scroll_steps
    d = scroll_steps(-432, 24)
    assert len(d) == 24 and sum(d) == -432
    assert all(-19 <= x <= -17 for x in d)
    assert sum(scroll_steps(100.4, 7)) == 100 and len(scroll_steps(10, 2)) == 4


def test_scroll_checked():
    from imctl.gestures import SCROLL_MIN_DIFF, scroll_checked

    def frame(total_diff, size=100):
        """A ``size``-byte frame whose mean-abs diff vs all-zeros is
        total_diff/size, spread as evenly as possible (divmod), so the
        threshold-edge frames below track SCROLL_MIN_DIFF instead of
        hard-coding 2.0 (same trick as test_open_spotlight_checked).
        """
        q, r = divmod(total_diff, size)
        return bytes([q + 1] * r + [q] * (size - r))

    def run(frames, direction="down", distance=0.5):
        """Drive scroll_checked with scripted luma frames; returns
        (ok, calls, sleeps). An extra luma call pops past the end of
        the script and raises IndexError, failing loudly.
        """
        calls, sleeps = [], []
        script = list(frames)

        def luma():
            return script.pop(0)

        def scroller(d, dist):
            calls.append((d, dist))

        ok = scroll_checked(direction, distance, luma=luma, scroller=scroller,
                             sleep=sleeps.append, settle_s=0.6)
        return ok, calls, sleeps

    zeros = bytes(100)

    # ① diff at the threshold (pass edge is inclusive) → True; the
    # scroller got (direction, distance); sleep sequence == [settle_s]
    ok, calls, sleeps = run([zeros, frame(round(SCROLL_MIN_DIFF * 100))])
    assert ok is True
    assert calls == [("down", 0.5)]
    assert sleeps == [0.6]

    # direction/distance pass through to the scroller untouched
    ok, calls, sleeps = run([zeros, frame(round(SCROLL_MIN_DIFF * 100))], "up", 1.5)
    assert ok is True and calls == [("up", 1.5)] and sleeps == [0.6]

    # ② one byte below the threshold → False
    ok, calls, sleeps = run([zeros, frame(round(SCROLL_MIN_DIFF * 100) - 1)])
    assert ok is False
    assert calls == [("down", 0.5)] and sleeps == [0.6]

    # ③ invalid distance → ValueError before any capture or event.
    # luma/scroller/sleep raise AssertionError (not ValueError) when
    # called, so a missing check fails the test instead of passing it.
    def boom(*_a):
        raise AssertionError("validation must reject before any call")

    for bad in (0, -1, 3.01, float("nan"), 600):
        try:
            scroll_checked("down", bad, luma=boom, scroller=boom, sleep=boom)
            assert False, f"distance={bad!r} should raise ValueError"
        except ValueError:
            pass

    # ④ invalid direction → ValueError, nothing runs
    try:
        scroll_checked("left", 0.5, luma=boom, scroller=boom, sleep=boom)
        assert False, "direction='left' should raise ValueError"
    except ValueError:
        pass


def test_expect_guard():
    """--expect refuses input unless the anchor text is on screen."""
    import contextlib
    import io
    from types import SimpleNamespace

    from imctl import cli
    from imctl.verify import screen_contains

    def hits(*texts):
        return [SimpleNamespace(text=t) for t in texts]

    # ── screen_contains: both sides are NFKC + lowercase + collapsed ──
    assert screen_contains("Replying to", hits("Replying to")) is True
    assert screen_contains("replying to", hits("REPLYING TO")) is True  # case
    assert screen_contains("Ｒｅｐｌｙｉｎｇ ｔｏ", hits("Replying to")) is True  # NFKC full-width
    assert screen_contains("Replying  to", hits("Replying\tto")) is True  # whitespace runs
    # a phrase split across two OCR fragments still matches
    assert screen_contains("Replying to", hits("Replying", "to")) is True
    assert screen_contains("Replying to", hits("Replying", "from")) is False
    # empty (or whitespace-only) expect never matches
    assert screen_contains("", hits("anything")) is False
    assert screen_contains("   ", hits("anything")) is False

    # ── _require_expect ──
    p = build_parser()

    # no --expect → None, and the screen is never read
    reads = []

    def read_screen():
        reads.append(1)
        return hits("Home Screen")

    args = p.parse_args(["tap", "0.5", "0.5"])
    assert cli._require_expect(args, read_screen=read_screen) is None
    assert reads == []

    # --expect and the text is on screen → None
    args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Replying to"])
    assert cli._require_expect(args, read_screen=lambda: hits("Replying", "to")) is None

    # --expect and the text is absent → 5 + expect_not_found on stderr
    args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Replying to"])
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert cli._require_expect(args, read_screen=lambda: hits("Home Screen")) == 5
    assert "expect_not_found:" in err.getvalue()

    # ── guard failure blocks the input that follows it ──
    # Chosen approach: run the real _cmd_tap with its collaborators patched
    # (_require_live → allow, cli.input → recorder, cli.vision → OCR source)
    # so the production code path — guard before input — is what gets tested;
    # no events are synthesized. (The alternative, extracting a separate
    # guard+action helper, would test a copy of the wiring instead.)
    sent = []

    class InputRecorder:
        def tap(self, x, y):
            sent.append(("tap", x, y))

    real_live, real_input, real_vision = cli._require_live, cli.input, cli.vision
    cli._require_live = lambda: None
    cli.input = InputRecorder()
    cli.vision = SimpleNamespace(read_screen=lambda: hits("Home Screen"))
    try:
        # anchor absent → exit 5 and input.tap is never called
        args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Replying to"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_tap(args) == 5
        assert sent == []
        assert "expect_not_found:" in err.getvalue()

        # anchor on screen → the tap goes through
        args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Home Screen"])
        assert cli._cmd_tap(args) == 0
        assert sent == [("tap", 0.5, 0.5)]
    finally:
        cli._require_live = real_live
        cli.input = real_input
        cli.vision = real_vision

    # ── argparse: phone_type's free text after `--` is never an option ──
    args = p.parse_args(["type", "--", "--replace"])
    assert args.text == "--replace" and args.replace is False
    args = p.parse_args(["type", "--replace", "--expect", "Home Screen", "--", "--replace"])
    assert args.text == "--replace" and args.replace is True
    assert args.expect == "Home Screen"


def test_capture_integrity():
    """A capture only ever returns the mirroring window's own pixels.

    capture_window never falls back to a screen region and raises
    CaptureError after one retry; window_luma refuses offscreen windows
    and blank frames; type_text counts capture failures as
    "unconfirmed"; the expect guard refuses with capture_failed and
    sends nothing. Everything is injected — no screencapture subprocess,
    no CGWindowListCreateImage, no app activation, no real clipboard.
    """
    import contextlib
    import io
    import os
    import shutil
    import subprocess
    import tempfile
    from types import SimpleNamespace

    import imctl.input as input_module
    import imctl.verify as verify
    import imctl.vision as vision
    from imctl import cli
    from imctl.input import _VK_V, type_text
    from imctl.verify import is_capture_error
    from imctl.vision import CaptureError
    from imctl.window import WindowError

    # ── is_capture_error: the predicate ──
    assert is_capture_error(WindowError("no window")) is True
    assert is_capture_error(CaptureError("no pixels")) is True
    assert is_capture_error(RuntimeError("unrelated")) is False
    assert is_capture_error(ValueError("unrelated")) is False

    # ── capture_window: window id only, one retry, then CaptureError ──
    real_run, real_info = vision._run, vision.get_window_info
    tmpdir = tempfile.mkdtemp(prefix="imctl_test_f25_")
    try:
        path = os.path.join(tmpdir, "win.png")

        def drive(results, infos=None):
            """Run capture_window with a scripted _run (True = a non-empty
            PNG appears at `path`, False = the attempt fails); returns
            (value-or-exception, recorded argv list). A scripted _run call
            past the end of `results` raises IndexError, failing loudly."""
            cmds = []

            def fake_run(argv, **_kw):
                cmds.append(list(argv))
                ok = results.pop(0)
                if ok:
                    with open(path, "wb") as f:
                        f.write(b"png")
                return SimpleNamespace(returncode=0 if ok else 1)

            vision._run = fake_run
            vision.get_window_info = (
                infos if infos is not None
                else (lambda: {"id": 4242, "onscreen": True})
            )
            try:
                return vision.capture_window(path), cmds
            except CaptureError as exc:
                return exc, cmds
            finally:
                if os.path.exists(path):
                    os.unlink(path)

        # first attempt fails, retry succeeds → the path; exactly two
        # screencapture calls, both by window id — no -R anywhere.
        value, cmds = drive([False, True])
        assert value == path
        assert cmds == [["screencapture", "-x", "-o", "-l", "4242", path]] * 2
        assert not [a for cmd in cmds for a in cmd if str(a).startswith("-R")]

        # both attempts fail → CaptureError, still no -R
        value, cmds = drive([False, False])
        assert isinstance(value, CaptureError)
        assert len(cmds) == 2
        assert not [a for cmd in cmds for a in cmd if str(a).startswith("-R")]

        # window id unresolvable on both looks → CaptureError, and
        # screencapture is never even invoked
        value, cmds = drive([], infos=lambda: None)
        assert isinstance(value, CaptureError)
        assert cmds == []

        # the retry re-resolves the window id: unavailable, then there
        looks = [None, {"id": 77, "onscreen": True}]
        value, cmds = drive([True], infos=lambda: looks.pop(0))
        assert value == path
        assert cmds == [["screencapture", "-x", "-o", "-l", "77", path]]

        # a window that is there but not on screen (minimized, hidden, on another Space) still answers a
        # capture by id — with the picture it had when it went away. Nothing is captured; the error says why.
        value, cmds = drive([], infos=lambda: {"id": 4242, "onscreen": False})
        assert isinstance(value, CaptureError) and "not on screen" in str(value), value
        assert cmds == []

        # back on screen between the two looks (un-minimizing): the retry captures it
        looks = [{"id": 77, "onscreen": False}, {"id": 77, "onscreen": True}]
        value, cmds = drive([True], infos=lambda: looks.pop(0))
        assert value == path
        assert cmds == [["screencapture", "-x", "-o", "-l", "77", path]]

        # a hung or missing screencapture is a failed attempt, not a
        # crash: retry once, then CaptureError — still no -R
        hung_cmds = []

        def raising_run(argv, **_kw):
            hung_cmds.append(list(argv))
            raise subprocess.TimeoutExpired(argv[0], 10)

        vision._run = raising_run
        vision.get_window_info = lambda: {"id": 4242, "onscreen": True}
        try:
            vision.capture_window(path)
            assert False, "a hung screencapture must raise CaptureError"
        except CaptureError:
            pass
        assert len(hung_cmds) == 2
        assert not [a for cmd in hung_cmds for a in cmd if str(a).startswith("-R")]
    finally:
        vision._run = real_run
        vision.get_window_info = real_info
        shutil.rmtree(tmpdir, ignore_errors=True)

    # ── window_luma: offscreen and blank frames are WindowErrors ──
    real_v_info, real_cg_img = verify.get_window_info, verify._capture_window_image
    try:
        def boom(*_a, **_k):
            raise AssertionError("no capture may happen for an offscreen window")

        verify.get_window_info = lambda: {"id": 4242, "onscreen": False}
        verify._capture_window_image = boom
        try:
            verify.window_luma()
            assert False, "an offscreen window must raise WindowError"
        except WindowError:
            pass

        def gray_image(levels):
            """A real in-memory CGImage with the given 8-bit gray rows —
            bitmap work only, no screen is involved."""
            import Quartz
            h, w = len(levels), len(levels[0])
            buf = bytearray(b for row in levels for b in row)
            ctx = Quartz.CGBitmapContextCreate(
                buf, w, h, 8, w,
                Quartz.CGColorSpaceCreateDeviceGray(),
                Quartz.kCGImageAlphaNone,
            )
            return Quartz.CGBitmapContextCreateImage(ctx)

        verify.get_window_info = lambda: {"id": 4242, "onscreen": True}

        # a single-gray-level frame (blank/transparent window) → WindowError
        verify._capture_window_image = lambda _wid: gray_image([[128] * 8] * 8)
        try:
            verify.window_luma()
            assert False, "a blank frame must raise WindowError"
        except WindowError:
            pass

        # a content frame still passes: full-size bytes come back and the
        # spread is what the image drew (not blank)
        rows = [[(x * 32) % 256 for x in range(8)] for _ in range(8)]
        verify._capture_window_image = lambda _wid: gray_image(rows)
        luma = verify.window_luma()
        assert len(luma) == 36 * 78
        assert max(luma) - min(luma) >= 4
    finally:
        verify.get_window_info = real_v_info
        verify._capture_window_image = real_cg_img

    # ── type_text: capture failures are "unconfirmed", never success ──
    class FakePasteboard:
        """Records writes; models NSPasteboard changeCount semantics
        (clearContents bumps the count once; setString/setData do not)."""

        def __init__(self):
            self.data = b"orig"
            self.count = 7

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    events = []
    pb = FakePasteboard()
    now = [1000.0]

    def chord(keycode, before_key=None):
        if before_key is not None:
            before_key()
        events.append(("chord", keycode))

    def sleep(s):
        now[0] += s

    def clock():
        return now[0]

    def before_check():
        def changed():
            events.append(("changed",))
            raise WindowError("the mirroring window is not on screen")

        return changed

    def ocr_check():
        events.append(("ocr",))
        raise CaptureError("could not capture the iPhone Mirroring window by id")

    real_frontmost = input_module.ensure_frontmost
    input_module.ensure_frontmost = lambda: None
    try:
        ok = type_text("capture me", pasteboard=pb, chord=chord,
                       before_check=before_check, ocr_check=ocr_check,
                       sleep=sleep, clock=clock)
        assert ok is False
        # only the ⌘V chord went out; every poll failed to capture and
        # counted as "no change"; the OCR probe failed to capture and
        # counted as "not seen"
        assert [e for e in events if e[0] == "chord"] == [("chord", _VK_V)]
        assert events.count(("changed",)) >= 1
        assert events.count(("ocr",)) == 1
        # the clipboard still holds the typed text — never restored
        assert pb.data == b"capture me"
        assert pb.count == 8
    finally:
        input_module.ensure_frontmost = real_frontmost

    # ── _require_expect: a capture failure refuses with capture_failed ──
    p = build_parser()

    def read_screen_boom(*_a, **_k):
        raise CaptureError("could not capture the iPhone Mirroring window by id")

    args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Replying to"])
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert cli._require_expect(args, read_screen=read_screen_boom) == 7
    assert "capture_failed:" in err.getvalue()
    assert "no image was returned" in err.getvalue()

    # and the input behind the guard is never called (same patching
    # approach as test_expect_guard: real _cmd_tap / _cmd_screenshot
    # code paths, faked collaborators, no events synthesized)
    sent = []

    class InputRecorder:
        def tap(self, x, y):
            sent.append((x, y))

    real_live, real_input, real_vision = cli._require_live, cli.input, cli.vision
    cli._require_live = lambda: None
    cli.input = InputRecorder()
    cli.vision = SimpleNamespace(read_screen=read_screen_boom,
                                capture_window=read_screen_boom)
    try:
        args = p.parse_args(["tap", "0.5", "0.5", "--expect", "Replying to"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_tap(args) == 7
        assert sent == []
        assert "capture_failed:" in err.getvalue()

        args = p.parse_args(["screenshot"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_screenshot(args) == 7
        assert "capture_failed:" in err.getvalue()

        # the remaining capturing subcommands take the same exit-7 path:
        # ocr / find (read_screen family), scroll (luma), open (spotlight
        # gate + result matching) — all with injected collaborators
        real_warn, real_gestures = cli._warn_if_not_live, cli.gestures
        cli._warn_if_not_live = lambda: None
        cli.gestures = SimpleNamespace(read_text=read_screen_boom)
        try:
            args = p.parse_args(["ocr"])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert cli._cmd_ocr(args) == 7
            assert "capture_failed:" in err.getvalue()
        finally:
            cli._warn_if_not_live = real_warn
            cli.gestures = real_gestures

        cli.vision = SimpleNamespace(find=read_screen_boom)
        try:
            args = p.parse_args(["find", "Settings"])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert cli._cmd_find(args) == 7
            assert "capture_failed:" in err.getvalue()
        finally:
            cli.vision = real_vision

        cli.gestures = SimpleNamespace(
            scroll_checked=lambda *_a, **_k: (_ for _ in ()).throw(
                WindowError("the mirroring window is not on screen")),
            open_spotlight_checked=lambda: (_ for _ in ()).throw(
                CaptureError("could not capture the iPhone Mirroring window by id")),
        )
        try:
            args = p.parse_args(["scroll", "down", "0.5"])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert cli._cmd_scroll(args) == 7
            assert "capture_failed:" in err.getvalue()

            args = p.parse_args(["open", "Photos"])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert cli._cmd_open(args) == 7
            assert "capture_failed:" in err.getvalue()
        finally:
            cli.gestures = real_gestures
    finally:
        cli._require_live = real_live
        cli.input = real_input
        cli.vision = real_vision


def test_focus_guard():
    """Every input event is preceded by a frontmost check; focus loss sends nothing.

    _focus_check, the event senders, ensure_frontmost and sleep are all
    patched with recorders — no osascript, no CGEventPost, no real
    clipboard. FocusLost must escape before ANY event is recorded.
    """
    import contextlib
    import io
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl import cli
    from imctl.input import (
        FocusLost, _VK_V, _cmd_chord, clear_text, long_press, press_key,
        scroll_trackpad, swipe, tap, type_text,
    )
    from imctl.window import WindowBounds

    bounds = WindowBounds(0, 0, 100, 100)
    events = []     # every posted event, in order
    focus = [True]  # scripted frontmost answer for _focus_check
    flip_at = [None]  # event count at which the user switches apps

    def note(ev):
        events.append(ev)
        if flip_at[0] is not None and len(events) >= flip_at[0]:
            focus[0] = False

    saved = {}

    def patch(name, value):
        saved[name] = getattr(input_module, name)
        setattr(input_module, name, value)

    patch("_focus_check", lambda: focus[0])
    patch("ensure_frontmost", lambda: None)
    patch("get_bounds", lambda: bounds)
    patch("_source", lambda: "src")
    patch("_mouse_event", lambda kind, x, y, source: note(("mouse", kind)))
    patch("_key_event", lambda keycode, down, source: note(("key", keycode, down)))
    patch("_scroll_event", lambda source, delta, x=None, y=None, phase=None:
          note(("scroll", delta, phase)))
    patch("CGEventCreateKeyboardEvent", lambda src, code, down: ("kb", code, down))
    patch("CGEventSetFlags", lambda event, flags: None)
    patch("CGEventPost", lambda tap, event: note(("post", event)))
    patch("time", SimpleNamespace(sleep=lambda s: None))

    try:
        # ── focus already lost → every sender refuses before ANY event ──
        focus[0] = False
        for call in (
            lambda: tap(0.5, 0.5),
            lambda: long_press(0.5, 0.5),
            lambda: swipe(0.5, 0.8, 0.5, 0.2),
            lambda: scroll_trackpad(-500),
            lambda: press_key("return"),
            clear_text,
            lambda: _cmd_chord(_VK_V),
        ):
            events.clear()
            try:
                call()
                raise AssertionError("expected FocusLost")
            except FocusLost:
                pass
            assert events == [], f"events leaked: {events}"

        # sanity: with focus held the guard must not block the normal path
        focus[0] = True
        events.clear()
        tap(0.5, 0.5)
        assert len(events) == 2  # mouse-down + mouse-up

        # ── scroll_trackpad: re-check every 6 events, close phase 1 with phase 4 ──
        # The user switches away once 6 events have gone out; the next scheduled
        # check drops the remaining deltas and finally: posts only the 0-px phase-4 end.
        events.clear()
        focus[0] = True
        flip_at[0] = 6
        try:
            scroll_trackpad(-500)
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
        assert len(events) == 7, events
        assert events[0][0] == "mouse"  # the positioning move
        assert all(e[0] == "scroll" and e[1] != 0 for e in events[1:6])
        assert events[6] == ("scroll", 0, 4)
        flip_at[0] = None

        # ── clear_text: focus lost between Cmd+A and Delete ──
        # The Cmd+A chord completes (4 posts), the Delete never goes out.
        events.clear()
        focus[0] = True
        flip_at[0] = 4
        try:
            clear_text()
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
        posts = [e for e in events if e[0] == "post"]
        assert len(posts) == 4  # Cmd chord: Cmd down, A down, A up, Cmd up
        assert not [e for e in events if e[0] == "key"]  # no Delete
        flip_at[0] = None

        # ── type_text: focus lost BEFORE Cmd+V ──
        # The exception branch restores the user's clipboard (sent
        # is still False) and no Cmd+V was ever recorded.
        class FakePasteboard:
            """Models NSPasteboard changeCount semantics (clearContents bumps
            the count once; setString/setData do not)."""

            def __init__(self):
                self.data = b"orig"
                self.count = 7
                self.ops = []

            def dataForType_(self, _t):
                return self.data

            def changeCount(self):
                return self.count

            def clearContents(self):
                self.ops.append("clear")
                self.count += 1
                self.data = None

            def setString_forType_(self, s, _t):
                self.ops.append("setString")
                self.data = s.encode()

            def setData_forType_(self, d, _t):
                self.ops.append("setData")
                self.data = d

        def guarded_chord(keycode, before_key=None):
            # exactly what the real _cmd_chord does
            input_module._require_focus()
            if before_key is not None:
                before_key()
            events.append(("chord", keycode))

        now = [1000.0]

        def fake_sleep(s):
            now[0] += s

        pb = FakePasteboard()
        events.clear()
        focus[0] = False
        try:
            type_text("hello world", pasteboard=pb, chord=guarded_chord,
                      before_check=lambda: (lambda: True),
                      ocr_check=lambda: True,
                      sleep=fake_sleep, clock=lambda: now[0])
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
        assert ("chord", _VK_V) not in events
        assert pb.ops == ["clear", "setString", "clear", "setData"]
        assert pb.data == b"orig" and pb.count == 9

        # ── type_text: focus lost AFTER Cmd+V (during polling) ──
        # The paste is already out; the run finishes —
        # OCR confirms, the clipboard is restored, True is returned.
        pb = FakePasteboard()
        events.clear()
        focus[0] = True

        def chord_then_lose_focus(keycode, before_key=None):
            if before_key is not None:
                before_key()
            events.append(("chord", keycode))
            if keycode == _VK_V:
                focus[0] = False  # the user switches away mid-poll

        ok = type_text("hello world", pasteboard=pb, chord=chord_then_lose_focus,
                       before_check=lambda: (lambda: True),
                       ocr_check=lambda: True,
                       sleep=fake_sleep, clock=lambda: now[0])
        assert ok is True
        assert [e for e in events if e[0] == "chord"] == [("chord", _VK_V)]
        assert pb.ops == ["clear", "setString", "clear", "setData"]
        assert pb.data == b"orig"
    finally:
        for name, value in saved.items():
            setattr(input_module, name, value)

    # ── cli: FocusLost → exit 6 with the focus_lost: line ──
    real_live = cli._require_live
    real_tap = input_module.tap
    cli._require_live = lambda: None

    def refusing_tap(x, y):
        raise FocusLost("iPhone Mirroring is not the frontmost app")

    input_module.tap = refusing_tap
    try:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli.main(["tap", "0.5", "0.5"]) == 6
        assert "focus_lost:" in err.getvalue()
        assert "nothing (or nothing further) was sent" in err.getvalue()
    finally:
        cli._require_live = real_live
        input_module.tap = real_tap


def test_overlay_hover_controls():
    """The window's own hover controls are not an overlay (device capture, 2026-11-04)."""
    from imctl.window import is_paused, parse_overlay_ex

    # pointer near the top of the window: close / minimize / zoom + toolbar group — still live
    hover_live = ("button\t\tAXCloseButton\t\nbutton\t\tAXMinimizeButton\t\n"
                  "button\t\tAXZoomButton\t\ngroup\t\tAXHostingView\tbutton,button,\n\n")
    assert parse_overlay_ex(hover_live) == ({"live": True, "overlay": None, "buttons": 0}, True)
    assert parse_overlay(hover_live) == {"live": True, "overlay": None, "buttons": 0}
    assert is_paused(parse_overlay(hover_live)) is False
    # an empty group while hovering is not the toolbar (it holds no buttons): it may be an overlay that has not
    # drawn its content yet — not live, so no input goes out (seen on a device, 2026-11-17)
    hover_empty = "button\t\tAXCloseButton\t\ngroup\t\tAXHostingView\t\n"
    assert parse_overlay_ex(hover_empty) == ({"live": False, "overlay": None, "buttons": 0}, True)
    # hovering over a real paused overlay: window controls ignored, the overlay still found
    hover_paused = ("button\t\tAXCloseButton\t\nbutton\t\tAXMinimizeButton\t\n"
                    "button\t\tAXZoomButton\t\nimage\t\t\t\n"
                    "static text\tConnection Paused\t\t\nbutton\tResume\t\t\n")
    assert parse_overlay_ex(hover_paused) == (
        {"live": False, "overlay": "Connection Paused", "buttons": 1}, True)
    # no window controls: rules unchanged — any child, even a button-only group, means not live
    # the hover toolbar is one group: a second group of buttons, or a second empty one, is not it
    hover_two = "button\t\tAXCloseButton\t\ngroup\t\tAXHostingView\tbutton,button,\ngroup\t\tAXHostingView\tbutton,\n"
    assert parse_overlay_ex(hover_two) == ({"live": False, "overlay": None, "buttons": 0}, True)
    hover_two_empty = "button\t\tAXCloseButton\t\ngroup\t\tAXHostingView\t\ngroup\t\tAXHostingView\t\n"
    assert parse_overlay_ex(hover_two_empty)[0]["live"] is False
    no_hover_group = "group\t\tAXHostingView\tbutton,button,\n"
    assert parse_overlay_ex(no_hover_group) == (
        {"live": False, "overlay": None, "buttons": 0}, False)
    # four-field lines without window controls read like the two-field form
    paused4 = "image\t\t\t\nstatic text\tConnection Paused\t\t\nbutton\t\t\t\n"
    assert parse_overlay(paused4) == {"live": False, "overlay": "Connection Paused", "buttons": 1}


def test_scripts_pick_the_phone_window():
    """Device run 2026-11-07: the IME candidate bar (AXDialog, 397x28) is System Events' window 1
    while the phone's keyboard composes; the bounds / overlay / Resume scripts read the first
    AXStandardWindow instead, and keep window 1 only as the fallback."""
    import os
    import shutil
    import tempfile

    from imctl import window

    for name in ("_GET_BOUNDS_SCRIPT", "_OVERLAY_SCRIPT", "_CLICK_RESUME_SCRIPT"):
        s = getattr(window, name)
        assert window._PICK_WINDOW in s and window._PICK_HANDLER in s, name
        assert "window 1" not in s, name  # the fallback is index 1 through pickWindow
        # device run 2026-11-08: never a stored reference (`contents of` a window resolves BY NAME
        # and failed during a connection blip); every use goes through the index
        assert "contents of cand" not in s and " mw" not in s, name
        assert "window mi" in s, name
        if shutil.which("osacompile"):  # syntax only, nothing runs
            out = os.path.join(tempfile.mkdtemp(), "s.scpt")
            r = subprocess.run(["osacompile", "-o", out, "-e", s], capture_output=True, text=True)
            assert r.returncode == 0, (name, r.stderr)


def test_pick_window_prefers_the_phone_shaped_one():
    """Review 2026-11-17: a near-square standard window of iPhone Mirroring (settings, welcome) listed ahead of
    the phone is not read as the mirror; with no standard window shaped like a phone the first standard window
    is, and with none at all window 1 (as before)."""
    import shutil

    from imctl import window

    h = window._PICK_HANDLER
    # the same thresholds as is_phone_shaped
    assert f"shortSide >= {window.PHONE_MIN_SHORT_SIDE} and longSide >= {window.PHONE_MIN_ASPECT} * shortSide" in h
    if not shutil.which("osascript"):
        return

    def pick(cands):
        lit = "{" + ", ".join('{"%s", %d, %d}' % c for c in cands) + "}"
        r = subprocess.run(["osascript", "-e", h + "\nreturn pickWindow(" + lit + ")"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return int(r.stdout.strip())

    assert pick([("AXStandardWindow", 800, 520), ("AXStandardWindow", 329, 727)]) == 2
    assert pick([("AXStandardWindow", 640, 600), ("AXStandardWindow", 727, 329)]) == 2  # a phone app in landscape
    assert pick([("AXDialog", 397, 28), ("AXStandardWindow", 329, 727)]) == 2
    assert pick([("AXDialog", 397, 28), ("AXStandardWindow", 800, 520)]) == 2  # no phone shape: first standard
    assert pick([("AXStandardWindow", 800, 520), ("AXStandardWindow", 100, 300)]) == 1  # too narrow for a phone
    assert pick([("AXDialog", 397, 28)]) == 1
    assert pick([]) == 1


def test_a_single_character_is_not_seen_in_the_banner_strip():
    """A one-character paste is confirmed by the same new position in two reads; a hit in the banner strip at
    the top of the screen (a notification can carry the character) is no sighting, as it is not for a longer
    text."""
    from imctl import verify
    from imctl.vision import OCRHit

    def H(nx, ny, t):
        return OCRHit(text=t, nx=nx, ny=ny, confidence=0.9)

    before = [H(0.2, 0.5, "Notes")]
    banner = [H(0.4, 0.06, "x"), H(0.2, 0.5, "Notes")]
    assert verify.new_text_positions("x", before, banner) == []
    seen = verify.RepeatedSighting("x", before)
    assert not seen.add(banner) and not seen.add(banner)   # twice in the strip: still no evidence
    field = [H(0.5, 0.42, "x"), H(0.2, 0.5, "Notes")]
    assert verify.new_text_positions("x", before, field) == [(0.5, 0.42)]
    seen = verify.RepeatedSighting("x", before)
    assert not seen.add(field) and seen.add(field)


def test_a_moved_swipe_is_measured_in_the_window_it_is_sent_to():
    """A swipe moved clear of the margin and left shorter than about 10 pt is refused as a press. The length is
    measured in the mirror window's own size, not in the 280x620 pt window it was first measured on."""
    from imctl import cli

    asked = (0.5, 0.03, 0.5, 0.06)
    sent = (0.5, 0.045, 0.5, 0.06)      # the start moved down: 0.015 of the window's height left
    assert not cli._collapsed(asked, sent, (560.0, 1240.0))   # 18.6 pt in a window twice as large: a swipe
    assert cli._collapsed(asked, sent, (280.0, 620.0))        # 9.3 pt: a press
    assert cli._collapsed(asked, sent, None) == cli._collapsed(asked, sent, cli._REF_WINDOW_PT)  # size unknown


def test_a_mirror_that_quit_while_brought_forward_is_reported_not_running():
    """Live and not in front, brought forward — and gone at the second look: the answer says iPhone Mirroring is
    not running, as it does when it was not running to begin with, not that its state is unknown. Nothing is
    sent either way."""
    import contextlib
    import io

    from imctl import cli

    saved = {n: getattr(cli, n) for n in ("_is_front", "_bring_front", "get_overlay")}
    overlays = [{"live": True, "overlay": None, "buttons": 0},
                {"live": None, "overlay": None, "buttons": 0, "reason": "not_running"}]
    cli._is_front = lambda: False
    cli._bring_front = lambda: None
    cli.get_overlay = lambda: overlays.pop(0)
    try:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._require_live() == 3
        assert err.getvalue().strip() == cli._MIRROR_NOT_RUNNING_LINE, err.getvalue()
    finally:
        for n, v in saved.items():
            setattr(cli, n, v)


def test_phone_open_capture_failure_says_steps_may_have_gone_out():
    """phone_open whose capture fails after it started (the Spotlight gate, the result read) says that the steps
    before it may have gone out and Spotlight may still be open — not only that no image came back."""
    import contextlib
    import io
    from types import SimpleNamespace

    from imctl import cli
    from imctl.vision import CaptureError

    def boom():
        raise CaptureError("blank frame")

    real = (cli._require_live, cli.gestures)
    cli._require_live = lambda: None
    cli.gestures = SimpleNamespace(open_spotlight_checked=boom)
    try:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._open_and_report(SimpleNamespace(app="Maps")) == 7
        line = err.getvalue()
        assert line.startswith("capture_failed: ") and "may have gone out" in line and "phone_screenshot" in line, line
    finally:
        cli._require_live, cli.gestures = real


def test_find_prefers_the_label_that_reads_exactly_the_text():
    """phone_find "X" is the app X, not the "Xcode" listed above it: a hit that reads exactly the text comes
    first; one that only contains it stands in when there is none — also after the sweep for a short text."""
    from imctl import vision
    from imctl.vision import OCRHit

    def H(t, y):
        return OCRHit(text=t, nx=0.5, ny=y, confidence=0.9)

    real = (vision.ocr, vision.ocr_sweep, vision.capture_window, vision.discard_frame)
    vision.capture_window = lambda: "/nonexistent/frame.png"
    vision.discard_frame = lambda p: None
    try:
        vision.ocr = lambda path, **kw: [H("Xcode", 0.3), H("X", 0.6)]
        vision.ocr_sweep = lambda path, **kw: []
        assert vision.find("X").ny == 0.6
        vision.ocr = lambda path, **kw: [H("Xcode", 0.3)]
        vision.ocr_sweep = lambda path, **kw: [H("X", 0.7)]
        assert vision.find("X").ny == 0.7
        vision.ocr_sweep = lambda path, **kw: []
        assert vision.find("X").text == "Xcode"  # no exact hit anywhere: the one that contains it, as before
        vision.ocr = lambda path, **kw: [H("Open Settings", 0.2), H("Settings", 0.4)]
        assert vision.find("Settings").ny == 0.4
        assert vision.find("Settings", exact=True).ny == 0.4
    finally:
        vision.ocr, vision.ocr_sweep, vision.capture_window, vision.discard_frame = real


def test_capture_hash_reads_the_window_in_memory():
    """imctl verify fingerprints the mirror window from its own pixels in memory: no temp file paths (it used
    two from tempfile.mktemp) and no screencapture of the screen region the window covers."""
    import hashlib
    import tempfile

    from imctl import verify
    from imctl.window import WindowBounds

    def boom(*a, **k):
        raise AssertionError("no temp file and no subprocess")

    real = (verify.get_bounds, verify.window_luma, tempfile.mktemp, subprocess.run)
    seen = []
    verify.get_bounds = lambda: WindowBounds(x=0, y=0, width=326, height=720)
    verify.window_luma = lambda size=(36, 78): seen.append(size) or b"frame"
    tempfile.mktemp = boom
    subprocess.run = boom
    try:
        st = verify.capture_hash()
    finally:
        verify.get_bounds, verify.window_luma, tempfile.mktemp, subprocess.run = real
    assert st.md5 == hashlib.md5(b"frame").hexdigest() and (st.width, st.height) == (326, 720) and seen, (st, seen)


def test_get_bounds_retries_one_transient_failure():
    """Device run 2026-11-08 03:44: a single -1728 from System Events is retried once (a read,
    nothing sent); two failures in a row still raise WindowError."""
    import time as time_module

    from imctl import window
    from imctl.window import WindowError

    real = (window._run_osascript, time_module.sleep)
    calls = []

    def flaky(answers):
        def run(script, strip=True, timeout=10):
            calls.append(script)
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return run

    try:
        slept = []
        time_module.sleep = slept.append
        window._run_osascript = flaky([WindowError("osascript failed: -1728"), "2001,143,294,651"])
        b = window.get_bounds()
        assert (b.x, b.y, b.width, b.height) == (2001, 143, 294, 651) and len(calls) == 2
        assert slept == [0.3], slept  # one short pause, then the second read
        calls.clear()
        window._run_osascript = flaky([WindowError("-1728"), WindowError("-1728")])
        try:
            window.get_bounds()
            assert False, "two failures must raise"
        except WindowError:
            pass
        assert len(calls) == 2
    finally:
        window._run_osascript, time_module.sleep = real


def test_type_text_settles_before_cmd_v():
    """Device run 2026-11-07/08: a Cmd+V that reaches the phone before Universal Clipboard has
    announced the new content pastes the phone's own older clipboard. type_text waits
    PASTE_SETTLE_S between its write and Cmd+V; the changeCount guard still runs right before
    the chord, so a copy made during the wait means nothing is sent."""
    import imctl.input as input_module
    from imctl.input import PASTE_SETTLE_S, _VK_A, _VK_V, ClipboardChanged, type_text

    class PB:
        def __init__(self, log):
            self.log, self.count, self.data = log, 5, b"user"

        def dataForType_(self, _t):  # no types(): saved as a text-only stand-in
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.log.append(("pb", "clear"))
            self.count += 1

        def setString_forType_(self, s, _t):
            self.log.append(("pb", "set", s))
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.log.append(("pb", "setData", d))
            self.data = d

    def run(*, settle=None, replace=False, copy_during_settle=False, log=None):
        log, now = ([] if log is None else log), [0.0]
        pb = PB(log)

        def sleep(s):
            log.append(("sleep", s))
            now[0] += s
            if copy_during_settle and s >= 1.0:
                pb.count += 1  # another app copies while we wait

        def chord(keycode, before_key=None):
            if before_key is not None:
                before_key()
            log.append(("chord", keycode))

        kw = {} if settle is None else {"settle_s": settle}
        ok = type_text("hello world", replace=replace, pasteboard=pb, chord=chord,
                       before_check=lambda: (lambda: True), ocr_check=lambda: True,
                       hud_check=lambda: False, sleep=sleep, clock=lambda: now[0], **kw)
        return ok, log, pb

    real = input_module.ensure_frontmost
    input_module.ensure_frontmost = lambda: None
    try:
        assert PASTE_SETTLE_S >= 1.0
        ok, log, pb = run()
        assert ok is True
        w = log.index(("pb", "set", "hello world"))
        v = log.index(("chord", _VK_V))
        between = [e[1] for e in log[w + 1:v] if e[0] == "sleep"]
        assert between == [PASTE_SETTLE_S], between
        assert ("pb", "setData", b"user") in log[v:], log  # seen on screen: the restore runs
        # a caller-chosen wait is used as is; zero still leaves the old 0.05 s floor
        ok, log, _ = run(settle=3.0)
        w, v = log.index(("pb", "set", "hello world")), log.index(("chord", _VK_V))
        assert [e[1] for e in log[w + 1:v] if e[0] == "sleep"] == [3.0]
        ok, log, _ = run(settle=0)
        w, v = log.index(("pb", "set", "hello world")), log.index(("chord", _VK_V))
        assert [e[1] for e in log[w + 1:v] if e[0] == "sleep"] == [0.05]
        # replace: Cmd+A still goes out before the write, so the wait never sits between them
        ok, log, _ = run(replace=True)
        assert log.index(("chord", _VK_A)) < log.index(("pb", "set", "hello world"))
        # a copy during the wait: ClipboardChanged before Cmd+V, nothing pasted, and the other
        # app's newer clipboard is left alone (no restore over it)
        log = []
        try:
            run(copy_during_settle=True, log=log)
            assert False, "a clipboard change during the wait must stop the paste"
        except ClipboardChanged as exc:
            assert "⌘A" not in str(exc), str(exc)
        assert ("chord", _VK_V) not in log, log
        assert not [e for e in log if e[:2] == ("pb", "setData")], log  # no restore over it
        # with replace, Cmd+A went out before the refusal: the message says so
        try:
            run(replace=True, copy_during_settle=True)
            assert False, "a clipboard change during the wait must stop the paste"
        except ClipboardChanged as exc:
            assert "nothing was typed (⌘A had already selected the field's text)" in str(exc), str(exc)
    finally:
        input_module.ensure_frontmost = real


def test_type_text_reads_the_baseline_after_the_wait():
    """0.2.7: the pre-paste OCR count (the restore license's baseline) is read after the
    clipboard write and the PASTE_SETTLE_S wait, right before Cmd+V. Text that shows up during the
    wait — here the same query appearing in a suggestion — is part of the baseline, so it cannot
    pass for the paste and license a restore."""
    from imctl import input as input_module, vision
    from imctl.input import PASTE_SETTLE_S, _VK_V, type_text
    from imctl.vision import OCRHit

    text = "iPhone 17 Pro Max case"
    log, now, waited = [], [0.0], [False]

    class PB:
        def __init__(self):
            self.data, self.count = b"orig", 3

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1

        def setString_forType_(self, s, _t):
            log.append(("write",))
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            log.append(("restore",))
            self.data = d

    def sleep(s):
        log.append(("sleep", s))
        now[0] += s
        if s == PASTE_SETTLE_S:
            waited[0] = True

    def read(**_kw):
        log.append(("read",))
        # the text is on screen (a suggestion) from the end of the wait on, and the paste adds nothing
        return [OCRHit(text=text, nx=0.5, ny=0.4, confidence=0.9)] if waited[0] else []

    def chord(keycode, before_key=None):
        if before_key is not None:
            before_key()
        log.append(("chord", keycode))

    real_read, real_front = vision.read_screen, input_module.ensure_frontmost
    vision.read_screen, input_module.ensure_frontmost = read, (lambda: None)
    try:
        pb, report = PB(), {}
        ok = type_text(text, pasteboard=pb, chord=chord, before_check=lambda: (lambda: False),
                       sleep=sleep, clock=lambda: now[0], report=report)
    finally:
        vision.read_screen, input_module.ensure_frontmost = real_read, real_front
    w = log.index(("write",))
    settle = log.index(("sleep", PASTE_SETTLE_S))
    first_read = log.index(("read",))
    v = log.index(("chord", _VK_V))
    assert w < settle < first_read < v, log
    assert report["count_before"] == 1  # the suggestion is in the baseline
    assert ok is False and ("restore",) not in log and pb.data == text.encode()  # no rise, no restore


def test_paste_chord_never_reactivates_the_mirror():
    """0.2.7: type_text's Cmd+V comes after a wait of at least PASTE_SETTLE_S. If
    another app came to the front meanwhile, the chord must not pull iPhone Mirroring back (the
    paste and the user's next keystrokes would go to the phone): FocusLost, nothing posted, and
    the user's clipboard goes back. The pre-wait Cmd+A (replace) still activates as before."""
    from imctl import input as input_module
    from imctl.input import FocusLost, _VK_A, _VK_V, type_text

    # _cmd_chord itself: activate=False never calls ensure_frontmost and refuses without focus
    calls = []
    saved = (input_module.ensure_frontmost, input_module._focus_check, input_module._layout_check,
             input_module.CGEventPost)
    input_module.ensure_frontmost = lambda: calls.append("activate")
    input_module._focus_check = lambda: False
    input_module._layout_check = lambda k: {9: "v", 0: "a"}.get(k)
    input_module.CGEventPost = lambda *a: calls.append("post")
    try:
        try:
            input_module._cmd_chord(_VK_V, activate=False)
            assert False, "no focus must raise FocusLost"
        except FocusLost:
            pass
        assert calls == [], calls
    finally:
        (input_module.ensure_frontmost, input_module._focus_check, input_module._layout_check,
         input_module.CGEventPost) = saved

    # the focus lost between Cmd down and the key: Cmd is let go, no key goes out, FocusLost
    posted, answers = [], [True, False]
    saved = (input_module.ensure_frontmost, input_module._focus_check, input_module._layout_check,
             input_module.CGEventPost, input_module.CGEventCreateKeyboardEvent, input_module.CGEventSetFlags,
             input_module._source)
    input_module.ensure_frontmost = lambda: None
    input_module._focus_check = lambda: answers.pop(0)
    input_module._layout_check = lambda k: {9: "v", 0: "a"}.get(k)
    input_module.CGEventCreateKeyboardEvent = lambda src, code, down: (code, down)
    input_module.CGEventSetFlags = lambda e, f: None
    input_module.CGEventPost = lambda tap, e: posted.append(e)
    input_module._source = lambda: None
    try:
        try:
            input_module._cmd_chord(_VK_V, activate=False)
            assert False, "focus lost after Cmd down must raise FocusLost"
        except FocusLost:
            pass
        assert posted == [(input_module._VK_COMMAND, True), (input_module._VK_COMMAND, False)], posted
    finally:
        (input_module.ensure_frontmost, input_module._focus_check, input_module._layout_check,
         input_module.CGEventPost, input_module.CGEventCreateKeyboardEvent, input_module.CGEventSetFlags,
         input_module._source) = saved

    # type_text's default chords: Cmd+A activates, Cmd+V does not; focus lost → clipboard restored
    class PB:
        def __init__(self):
            self.data, self.count = b"user", 5

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    seen = []

    def fake_chord(keycode, before_key=None, activate=True):
        seen.append((keycode, activate))
        if keycode == _VK_V and not activate:
            raise FocusLost("iPhone Mirroring is not the frontmost app")
        if before_key is not None:
            before_key()

    real_chord, real_front, real_focus = (input_module._cmd_chord, input_module.ensure_frontmost,
                                          input_module._focus_check)
    # the check right after the wait sees the mirror in front; it is lost by the time of Cmd+V
    input_module._cmd_chord, input_module.ensure_frontmost = fake_chord, (lambda: None)
    input_module._focus_check = lambda: True
    try:
        pb = PB()
        try:
            type_text("hello world", replace=True, pasteboard=pb,
                      before_check=lambda: (lambda: True), ocr_check=lambda: True,
                      hud_check=lambda: False, sleep=lambda s: None, clock=lambda: 0.0)
            assert False, "focus lost before Cmd+V must raise"
        except FocusLost as exc:
            assert isinstance(exc, input_module.PasteFocusLost)  # the CLI says the paste was called off
    finally:
        input_module._cmd_chord, input_module.ensure_frontmost = real_chord, real_front
        input_module._focus_check = real_focus
    assert seen == [(_VK_A, True), (_VK_V, False)], seen
    assert pb.data == b"user"  # nothing pasted: the user's clipboard is back


def test_paste_called_off_is_reported_as_such():
    """0.2.7: when type_text calls ⌘V off because another app came to the front
    (PasteFocusLost), phone_type says nothing was sent (the server maps that to not_delivered,
    retry=safe) — or, with replace, that the select-all went out but nothing was pasted; and
    open_app reports focus_lost WITHOUT a trip Home (that would pull the mirror forward again),
    while a clipboard change before ⌘V tidies up as usual."""
    import argparse
    import contextlib
    import io

    from imctl import cli
    from imctl import input as input_module
    from imctl.gestures import open_app
    from imctl.input import ClipboardChanged, PasteFocusLost

    real = (cli._require_live, cli._require_expect, input_module.type_text)
    cli._require_live = lambda: None
    cli._require_expect = lambda args: None

    def boom(*a, **kw):
        raise PasteFocusLost("iPhone Mirroring is not the frontmost app")

    input_module.type_text = boom
    try:
        for replace, phrase in ((False, "nothing was sent;"),
                                (True, "the select-all (⌘A) for replace was sent, but nothing was pasted")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli._cmd_type(argparse.Namespace(text="hello world", replace=replace, expect=None))
            assert rc == 6 and err.getvalue().startswith("focus_lost: another app came to the front before ⌘V")
            assert phrase in err.getvalue(), err.getvalue()
            assert ("nothing was sent" in err.getvalue()) is (not replace)
    finally:
        cli._require_live, cli._require_expect, input_module.type_text = real

    homes = []

    def run(exc):
        def typer(_name):
            raise exc
        return open_app("Notes", spotlight_open=True, read_screen=lambda **k: [], luma=lambda: b"\x00",
                        sleep=lambda s: None, tap=lambda x, y: (_ for _ in ()).throw(AssertionError("no tap")),
                        home=lambda: homes.append(1) or True, clear_text=lambda: None, type_text=typer)

    real_focus = input_module._focus_check
    try:
        input_module._focus_check = lambda: True
        assert run(PasteFocusLost("x")) == "focus_lost" and homes == []  # no trip Home
        assert run(ClipboardChanged("x")) == "clipboard_changed" and homes == [1]
        # the clipboard changed AND the user moved away: no trip Home either
        input_module._focus_check = lambda: False
        assert run(ClipboardChanged("x")) == "focus_lost" and homes == [1]
    finally:
        input_module._focus_check = real_focus


def test_paste_hud_split_across_hits():
    """0.2.7: OCR can split the "Pasting from …" box into two hits; joined, it still
    counts as the box (fail-closed: it only ever blocks a restore). One hit as before."""
    from imctl.verify import shows_paste_hud
    from imctl.vision import OCRHit

    def hit(t, y):
        return OCRHit(text=t, nx=0.5, ny=y, confidence=0.9)

    assert shows_paste_hud([hit("Pasting from M5pro…", 0.5)])
    assert shows_paste_hud([hit("Pasting", 0.5), hit("from M5pro…", 0.53)])
    assert not shows_paste_hud([hit("Pasting", 0.2), hit("Notes", 0.3), hit("from home", 0.6)])
    assert not shows_paste_hud([hit("Search", 0.1), hit("Notes", 0.3)])

    # The reading order comes from row buckets: two words of one line on either side of a bucket
    # edge come out swapped, or with another hit between them — it is still the box.
    def at(t, x, y):
        return OCRHit(text=t, nx=x, ny=y, confidence=0.9)

    assert shows_paste_hud([at("from M5pro…", 0.55, 0.494), at("Pasting", 0.40, 0.496)])
    assert shows_paste_hud([at("from M5pro…", 0.55, 0.494), at("Cancel", 0.20, 0.50), at("Pasting", 0.40, 0.496)])
    assert not shows_paste_hud([at("from home", 0.55, 0.30), at("Pasting", 0.40, 0.60)])
    # two hits at the two ends of one line are not the box (the word "Pasting" that was typed, and a
    # "from …" somewhere else on that line)
    assert not shows_paste_hud([at("from the list", 0.95, 0.494), at("Pasting", 0.05, 0.496)])


def test_open_app_top_field_layout():
    """2026-11-08 device run (iOS 27, "Search or Ask"): Spotlight drew its search field at the TOP,
    showed the query completed as "Calculator — Open" (OCR: "Calculator -Open") and NO "Top Hit"
    header; the app's label sat under the field at ny 0.28, a Settings row of the same name at 0.49.
    phone_open (0.2.6 too) reported the name as never typed. The hits below are that device read.
    Only a field that completes the EXACT name with "Open" makes the block under it a candidate;
    the field line itself, other completions and lower rows never are."""
    from imctl.gestures import (_field_echo, _spotlight_up, _tap_and_confirm_open, choose_app_hit,
                                find_app_hit, open_app, open_spotlight_checked, OPEN_MIN_DIFF)
    from imctl.vision import OCRHit

    def H(nx, ny, t):
        return OCRHit(text=t, nx=nx, ny=ny, confidence=0.9)

    after_paste = [H(0.32, 0.12, "Calculator -Open"), H(0.19, 0.18, "SUNDAY"), H(0.19, 0.28, "Calculator"),
                   H(0.17, 0.32, "Chrome"), H(0.54, 0.36, "3.1 GPA is a B Letter Grade or 83-8..."),
                   H(0.17, 0.45, "Settings"), H(0.33, 0.49, "Calculator"), H(0.28, 0.51, "Apps"),
                   H(0.14, 0.57, "Tips"), H(0.56, 0.68, "Get started with Calculator on iPhone")]
    empty = [H(0.27, 0.12, "Search or Ask"), H(0.19, 0.18, "SUNDAY"), H(0.28, 0.33, "Calendar")]

    hit = choose_app_hit(after_paste, "Calculator")
    assert hit is not None and (hit.nx, hit.ny) == (0.19, 0.28)  # the block under the field, not Settings
    assert _field_echo(after_paste, "Calculator") and not _field_echo(empty, "Calculator")
    assert _spotlight_up(after_paste) and _spotlight_up(empty)
    assert not _spotlight_up([H(0.5, 0.5, "0"), H(0.2, 0.9, "AC")])  # an app's own screen
    # the field split by OCR into the query and the completion: still read, still not a candidate
    split = [H(0.2, 0.12, "Calculator"), H(0.45, 0.121, "— Open")] + after_paste[1:]
    hit = choose_app_hit(split, "Calculator")
    assert hit is not None and hit.ny == 0.28
    # OCR's other spacing of the completion (seen on the device as "zq7pdcan- Ask Siri") and an
    # en dash read the same; a hyphen inside a name is not a completion
    for field in ("Calculator- Open", "Calculator – Open", "Calculator—Open "):
        hit = choose_app_hit([H(0.32, 0.12, field)] + after_paste[1:], "Calculator")
        assert (hit is not None) is (field != "Calculator—Open "), field
    assert _field_echo([H(0.3, 0.12, "Wi-Fi")], "Wi-Fi")
    # another completion, no completion, or another query: nothing is chosen
    for field in ("Calculator — Website", "Calculator", "Calc -Open", "Calculators -Open"):
        assert choose_app_hit([H(0.32, 0.12, field)] + after_paste[1:], "Calculator") is None, field
    # no field at all (and no Top Hit header): nothing, as before
    assert choose_app_hit(after_paste[1:], "Calculator") is None
    # two labels of the name at different spots in the block: none is tapped
    amb = []
    two = after_paste[:3] + [H(0.42, 0.28, "Calculator")] + after_paste[3:]
    assert choose_app_hit(two, "Calculator", amb) is None and amb == [True]
    # the label just below the block (a section row) is outside it
    assert choose_app_hit([after_paste[0], H(0.2, 0.36, "Calculator")], "Calculator") is None
    # a first section header that carries the app's own name (Chrome's results under "Chrome", at
    # field + 0.20 as measured) is never a candidate, with or without the app's label above it
    chrome = [H(0.3, 0.12, "Chrome -Open"), H(0.19, 0.28, "Chrome"), H(0.17, 0.32, "Chrome"),
              H(0.5, 0.36, "Chrome result row")]
    hit = choose_app_hit(chrome, "Chrome")
    assert hit is not None and hit.ny == 0.28
    assert choose_app_hit([chrome[0], chrome[2], chrome[3]], "Chrome") is None
    # the Home Screen showing through above the label band (the widget's "SUNDAY" at field + 0.06)
    assert choose_app_hit([H(0.3, 0.12, "SUNDAY -Open"), H(0.19, 0.18, "SUNDAY")], "SUNDAY") is None
    # only "Search or Ask" or an "Open" completion (of this name, when given) says Spotlight is up:
    # a notification banner in the top strip that reads "X - Y" is no evidence
    banner = [H(0.4, 0.05, "Mail - New message from Alice"), H(0.5, 0.5, "0")]
    assert not _spotlight_up(banner)
    # without a name, an "Open" completion needs that query's label under it:
    # a banner reading "Calendar - Open" alone is not Spotlight; the field + label structure is
    assert not _spotlight_up([H(0.4, 0.06, "Calendar - Open"), H(0.3, 0.5, "Notes")])
    assert _spotlight_up([H(0.3, 0.12, "Clock -Open"), H(0.19, 0.28, "Clock")])
    assert not _spotlight_up([H(0.3, 0.12, "Clock -Open"), H(0.19, 0.33, "Clock")])
    assert _spotlight_up(after_paste, "Calculator") and not _spotlight_up(after_paste, "Clock")
    # a letter of the query misread in the field: Spotlight is still up (taking it for gone reported an app as
    # opened while Spotlight still showed)
    misread = [H(0.32, 0.12, "Calcu1ator -Open")] + after_paste[1:]
    assert _spotlight_up(misread, "Calculator") and not _spotlight_up(misread, "Clock")
    assert find_app_hit(lambda **kw: after_paste, "Calculator", sleep=lambda s: None).ny == 0.28

    # a tap that left Spotlight up (the field still completes the name) did not open the app
    lumas = iter([b"\x00" * 10, bytes([int(OPEN_MIN_DIFF) + 1] * 10)])
    opened, _ = _tap_and_confirm_open(0.19, 0.23, luma=lambda: next(lumas), sleep=lambda s: None,
                                      tap=lambda x, y: None, read_screen=lambda: after_paste)
    assert opened is False

    # In this layout: Home landed back in Spotlight (the field with its completion) — reported
    # open, no Spotlight toggle sent (it would close it and the paste would go to the Home Screen)
    reads = iter([[H(0.5, 0.5, "0")], after_paste])
    toggles = []
    assert open_spotlight_checked(luma=lambda: b"\x00", sleep=lambda s: None,
                                  opener=lambda: toggles.append(1) or True, home=lambda: True,
                                  read_screen=lambda: next(reads)) is True
    assert toggles == []

    # end to end with injected screens: typed, chosen, tapped, opened
    # find_app_hit's read, the re-read before the tap, then the app's own screen after it
    screens = [after_paste, after_paste, [H(0.5, 0.5, "0"), H(0.2, 0.9, "AC")]]
    lumas = iter([b"\x00" * 10, bytes([int(OPEN_MIN_DIFF) + 1] * 10)])
    taps = []
    res = open_app("Calculator", spotlight_open=True, read_screen=lambda **kw: screens.pop(0),
                   luma=lambda: next(lumas), sleep=lambda s: None, tap=lambda x, y: taps.append((x, y)),
                   home=lambda: True, clear_text=lambda: None, type_text=lambda t: True)
    assert res == "opened" and taps == [(0.19, 0.28)] and screens == []


def test_type_text_checks_right_after_the_wait():
    """0.2.7: right after the clipboard wait, before any screen read,
    a clipboard change raises ClipboardChanged and a lost focus raises PasteFocusLost (default
    chord) — no reads, no Cmd+V; and a capture failure of the "before" frame while the mirror is no
    longer in front (another Space came forward) is PasteFocusLost too, not a window error."""
    from imctl import input as input_module, verify
    from imctl.input import ClipboardChanged, PasteFocusLost, type_text
    from imctl.vision import CaptureError

    class PB:
        def __init__(self):
            self.data, self.count = b"user", 5

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    calls = []
    real = (input_module._cmd_chord, input_module.ensure_frontmost, input_module._focus_check)
    input_module.ensure_frontmost = lambda: None
    input_module._cmd_chord = lambda k, before_key=None, activate=True: calls.append(("chord", k))

    def run(*, focus_after_wait, copy_in_wait=False, before_check=None):
        pb = PB()
        focus = iter(focus_after_wait)
        input_module._focus_check = lambda: next(focus)

        def sleep(s):
            if s >= 1.0 and copy_in_wait:
                pb.count += 1

        before = before_check or (lambda: (calls.append("before"), (lambda: True))[1])
        return pb, (lambda: type_text("hello world", pasteboard=pb, before_check=before,
                                      ocr_check=lambda: (calls.append("ocr"), True)[1],
                                      hud_check=lambda: False, sleep=sleep, clock=lambda: 0.0))
    try:
        # both a copy and a lost focus: PasteFocusLost wins (the user moved away)
        for copy, focus, exc in ((True, [True], ClipboardChanged), (False, [False], PasteFocusLost),
                                 (True, [False], PasteFocusLost)):
            calls.clear()
            pb, go = run(focus_after_wait=focus, copy_in_wait=copy)
            try:
                go()
                assert False, "must raise"
            except exc:
                pass
            assert calls == [], calls  # no frame, no read, no chord
            assert pb.data == (b"hello world" if copy else b"user")  # their copy kept / ours undone
            if copy and exc is PasteFocusLost:
                pass  # the other app's copy is never overwritten by a restore

        def lost_window():
            raise CaptureError("the mirroring window is not on screen")
        calls.clear()
        pb, go = run(focus_after_wait=[True, False], before_check=lost_window)
        try:
            go()
            assert False, "must raise"
        except PasteFocusLost:
            pass
        assert calls == [] and pb.data == b"user"
        # the same capture failure with the mirror still in front stays a capture error
        pb, go = run(focus_after_wait=[True, True], before_check=lost_window)
        try:
            go()
            assert False, "must raise"
        except PasteFocusLost:
            assert False, "not a focus loss"
        except Exception as e:
            assert verify.is_capture_error(e)
    finally:
        input_module._cmd_chord, input_module.ensure_frontmost, input_module._focus_check = real


def test_resume_never_clicks_window_controls():
    """resume() moves the pointer off first and clicks only a lone overlay button;
    launch() / phone_launch never report ready while the overlay is up."""
    import contextlib
    import io
    import time as time_module

    from imctl import cli, gestures, window

    saved = {}

    def patch(mod, name, value):
        if (mod, name) not in saved:
            saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    moves, scripts, snaps, clicks, after = [], [], [], [], []

    def fake_osa(script, strip=True):
        scripts.append(script)
        return clicks.pop(0)

    paused = {"live": False, "overlay": "Connection Paused", "buttons": 1}
    live = {"live": True, "overlay": None, "buttons": 0}
    try:
        patch(time_module, "sleep", lambda s: None)
        patch(window, "_move_pointer_off_window", lambda: moves.append(1) or True)
        patch(window, "overlay_snapshot", lambda: snaps.pop(0))
        patch(window, "_run_osascript", fake_osa)
        patch(window, "get_overlay",
              lambda: after.pop(0) if after else {"live": False, "overlay": None, "buttons": 1})
        # The mirror window is phone-shaped (measured 329×727 on macOS 27.2)
        PHONE = window.WindowBounds(x=0, y=0, width=329, height=727)
        bounds = {"b": PHONE}
        patch(window, "get_bounds", lambda: bounds["b"])

        # hover over a paused overlay: pointer moved off, state re-read, lone button clicked
        snaps[:] = [(paused, True), (paused, False)]
        clicks[:] = ["CLICKED"]
        after[:] = [live]
        assert window.resume() is True
        assert moves == [1] and scripts == [window._CLICK_RESUME_SCRIPT]

        # already live, no hover: no move, no click
        moves.clear(); scripts.clear()
        snaps[:] = [(live, False)]
        assert window.resume() is True
        assert moves == [] and scripts == []

        # several overlay buttons: never click
        snaps[:] = [({"live": False, "overlay": None, "buttons": 3}, False)]
        assert window.resume() is False and scripts == []

        # unknown state: never click
        snaps[:] = [({"live": None, "overlay": None, "buttons": 0}, False)]
        assert window.resume() is False and scripts == []

        # the click script found no lone button (SKIP): not resumed
        snaps[:] = [(paused, False)]
        clicks[:] = ["SKIP"]
        assert window.resume() is False and scripts == [window._CLICK_RESUME_SCRIPT]

        # One button in a window that is NOT phone-shaped (the macOS 27
        # first-run welcome screen: 640×660) → never clicked
        scripts.clear()
        welcome = {"live": False, "overlay": "iPhone on Your Mac / Stay up to date", "buttons": 1}
        bounds["b"] = window.WindowBounds(x=0, y=0, width=640, height=660)
        snaps[:] = [(welcome, False)]
        assert window.resume() is False and scripts == []
        assert window.is_setup_screen(welcome) is True
        assert window.is_phone_shaped() is False
        #    …but a landscape mirror (an app that rotates) is phone-shaped too:
        #    its paused overlay IS resumed
        bounds["b"] = window.WindowBounds(x=0, y=0, width=727, height=329)
        assert window.is_phone_shaped() is True
        snaps[:] = [(paused, False)]
        clicks[:] = ["CLICKED"]
        after[:] = [live]
        assert window.resume() is True and scripts == [window._CLICK_RESUME_SCRIPT]
        scripts.clear()
        #    …and bounds that cannot be read mean no click
        def no_bounds():
            raise window.WindowError("no window")
        patch(window, "get_bounds", no_bounds)
        snaps[:] = [(paused, False)]
        assert window.resume() is False and scripts == []
        assert window.is_phone_shaped() is None and window.is_setup_screen(paused) is False
        patch(window, "get_bounds", lambda: bounds["b"])
        bounds["b"] = PHONE
        assert window.is_setup_screen(paused) is False
        assert window.is_setup_screen(live) is False

        # launch() returns the stream state instead of dropping resume()'s answer
        patch(gestures, "ensure_running", lambda: None)
        patch(window, "ensure_frontmost", lambda: None)
        patch(window, "resume", lambda: False)
        patch(window, "get_overlay", lambda: {"live": False, "overlay": None, "buttons": 1})
        assert gestures.launch() is False
        patch(window, "get_overlay", lambda: {"live": None, "overlay": None, "buttons": 0})
        assert gestures.launch() is None
        patch(window, "resume", lambda: True)
        assert gestures.launch() is True

        # phone_launch: mirror_not_live + exit 3 when still paused; ready only when live
        patch(gestures, "launch", lambda: False)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_launch(None) == 3
        assert "mirror_not_live:" in err.getvalue()
        #    A setup / welcome screen → mirror_setup_required (still exit 3),
        #    and the message never tells the user to lock the iPhone
        bounds["b"] = window.WindowBounds(x=0, y=0, width=640, height=660)
        patch(window, "get_overlay", lambda: {"live": False, "overlay": "iPhone on Your Mac", "buttons": 1})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_launch(None) == 3
        assert err.getvalue().startswith("mirror_setup_required:")
        assert "lock the iPhone" not in err.getvalue()
        bounds["b"] = PHONE
        for state, text in ((True, "iPhone Mirroring ready"), (None, "stream state unknown")):
            patch(gestures, "launch", lambda s=state: s)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert cli._cmd_launch(None) == 0
            assert text in out.getvalue()
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)


def test_is_frontmost_fresh():
    """Every is_frontmost() call asks System Events again — no in-process snapshot."""
    import subprocess as sp

    import imctl.input as input_module
    from imctl import window

    real = window._run_osascript
    answers = ["true", "false", "true"]
    calls = []

    def fake(script, strip=True):
        calls.append(script)
        return answers.pop(0)

    def failing(script, strip=True):
        raise window.WindowError("osascript failed")

    def slow(script, strip=True):
        raise sp.TimeoutExpired(cmd="osascript", timeout=10)

    try:
        window._run_osascript = fake
        assert [window.is_frontmost() for _ in range(3)] == [True, False, True]
        assert calls == [window._FRONTMOST_SCRIPT] * 3
        window._run_osascript = failing
        assert window.is_frontmost() is False
        window._run_osascript = slow
        assert window.is_frontmost() is False
        # the frontmost check before every input event consults exactly this function
        assert input_module._focus_check is window.is_frontmost
    finally:
        window._run_osascript = real


def test_sweep_ocr_helpers():
    """De-duplication behind ocr_sweep() and the short-text helpers."""
    from imctl.verify import is_short_text, new_text_occurrences
    from imctl.vision import SWEEP_MIN_TEXT_HEIGHTS, OCRHit, dedupe_hits

    assert SWEEP_MIN_TEXT_HEIGHTS and all(0 < h < 0.1 for h in SWEEP_MIN_TEXT_HEIGHTS)
    # same text within eps collapses to the most confident reading
    a = OCRHit(text="X", nx=0.45, ny=0.50, confidence=0.6)
    b = OCRHit(text="X", nx=0.451, ny=0.505, confidence=0.9)
    c = OCRHit(text="Notes", nx=0.45, ny=0.50, confidence=0.9)
    kept = dedupe_hits([a, b, c])
    assert len(kept) == 2 and b in kept and c in kept
    # new_text_occurrences: exact readings of "X" (look-alikes too, never
    # "Xcode" / "Box") at positions where no "X" was before
    after = [OCRHit(t, 0.1 * i, 0.5, 1.0)
             for i, t in enumerate(("X", "x", "×", "X.", "Ｘ", "Xcode", "Box"))]
    assert new_text_occurrences("X", [], after) == 5
    assert new_text_occurrences("X", after, after) == 0
    old = [OCRHit("X", 0.19, 0.27, 1.0)]       # a Siri-suggestion label (device, 2026-11-04)
    moved = [OCRHit("X", 0.18, 0.38, 1.0)]     # the result row for the query, elsewhere
    assert new_text_occurrences("X", old, old + moved) == 1
    assert new_text_occurrences("X", old, [OCRHit("X", 0.20, 0.28, 1.0)]) == 0  # within eps
    assert new_text_occurrences("", [], after) == 0
    for t in ("X", "ok", " X "):
        assert is_short_text(t), t
    for t in ("abc", "", "   "):
        assert not is_short_text(t), t
    assert is_short_text("X", limit=1) and not is_short_text("ok", limit=1)


def test_short_names_sweep_pass():
    """A short name both default reads miss gets a sweep read; the
    expect guard does the same for a short anchor; long ones never do."""
    import argparse
    import contextlib
    import io

    from imctl import cli
    from imctl.gestures import find_app_hit
    from imctl.vision import OCRHit

    def hit(text, ny, nx=0.5):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=0.9)

    def make_read(screens):
        calls = []

        def read(**kwargs):
            calls.append((kwargs.get("language_correction", "default"),
                          kwargs.get("sweep", False) or kwargs.get("also_sweep", False)))
            return screens[len(calls) - 1]

        read.calls = calls
        return read

    TOP = hit("Top Hit", 0.26)  # Rows count only inside the Top Hit card
    read = make_read([[], [], [TOP, hit("X", 0.30)]])
    assert find_app_hit(read, "X", sleep=lambda s: None).ny == 0.30
    assert read.calls == [("default", False), (False, False), (False, True)]
    # long names: never a sweep read
    read = make_read([[], [TOP, hit("Settings", 0.40)]])
    assert find_app_hit(read, "Settings", sleep=lambda s: None).ny == 0.40
    assert all(not sweep for _, sweep in read.calls)

    sweep_calls = []

    def read_sweep(screen):
        def read():
            sweep_calls.append(1)
            return screen
        return read

    args = argparse.Namespace(expect="X")
    # the default read misses the one-letter anchor, the sweep finds it: allowed
    assert cli._require_expect(args, read_screen=lambda: [hit("Notes", 0.5)],
                               read_sweep=read_sweep([hit("X", 0.5)])) is None
    assert sweep_calls == [1]
    # found by the default read: no sweep read at all
    sweep_calls.clear()
    assert cli._require_expect(args, read_screen=lambda: [hit("X", 0.5)],
                               read_sweep=read_sweep([])) is None
    assert sweep_calls == []
    # missing in both: refused, nothing sent
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert cli._require_expect(args, read_screen=lambda: [],
                                   read_sweep=read_sweep([])) == 5
    assert "expect_not_found:" in err.getvalue()
    # a long anchor never triggers the sweep read
    sweep_calls.clear()
    with contextlib.redirect_stderr(io.StringIO()):
        assert cli._require_expect(argparse.Namespace(expect="Replying to"),
                                   read_screen=lambda: [],
                                   read_sweep=read_sweep([hit("Replying to", .5)])) == 5
    assert sweep_calls == []


def test_type_single_char_restore():
    """Typing one character counts as seen only when the SAME
    new position shows up in two separate sweep reads against a baseline read
    on a still screen. Even then the
    clipboard is never put back — it keeps the typed text in every case."""
    import imctl.input as input_module
    from imctl import verify, vision
    from imctl.input import type_text
    from imctl.vision import OCRHit

    class Pasteboard:
        def __init__(self):
            self.data, self.count = b"orig", 7

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    def X(nx, ny=0.5):
        return OCRHit(text="X", nx=nx, ny=ny, confidence=1.0)

    saved = {}

    def patch(mod, name, value):
        if (mod, name) not in saved:
            saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    def run(sweep_reads, still=True):
        # two equal frames (the screen holds still), the Cmd+V baseline, then
        # every later frame differs; or a screen that never holds still
        frames = [b"\x00" * 8] * 3
        flip = [0]

        def luma():
            if not still:
                flip[0] ^= 1
                return bytes([255 * flip[0]]) * 8
            return frames.pop(0) if frames else b"\xff" * 8

        reads = list(sweep_reads)

        def read_screen(language_correction=True, sweep=False):
            assert sweep and language_correction is False
            r = reads.pop(0) if reads else [X(0.2)]
            if isinstance(r, Exception):
                raise r
            return r

        patch(verify, "window_luma", luma)
        patch(vision, "read_screen", read_screen)
        now = [0.0]

        def sleep(s):
            now[0] += s

        pb = Pasteboard()
        report = {}
        ok = type_text("X", pasteboard=pb, chord=lambda k, before_key=None: before_key and before_key(), sleep=sleep,
                       clock=lambda: now[0], report=report)
        run.seen = report.get("seen")
        return ok, pb, reads

    try:
        patch(input_module, "ensure_frontmost", lambda: None)
        # one "X" before (an app label); the pasted one shows up elsewhere, in
        # two separate reads at the same spot: seen — but never restored
        ok, pb, left = run([[X(0.2)], [X(0.2), X(0.6)], [X(0.2), X(0.6)]])
        assert ok and run.seen is True and pb.data == b"X" and left == []
        # only later reads show it (mid-transition frame, echo blinking)
        ok, pb, left = run([[X(0.2)], [X(0.2)], [X(0.2), X(0.18, 0.38)],
                            [X(0.2), X(0.18, 0.38)]])
        assert ok and run.seen is True and pb.data == b"X" and left == []
        # seen once only (a banner, a flaky read): not seen, never restored
        ok, pb, left = run([[X(0.2)], [X(0.2), X(0.6)], [X(0.2)]])
        assert ok and run.seen is False and pb.data == b"X" and left == []
        # two reads, two different spots (a list still moving): not seen, never restored
        ok, pb, left = run([[X(0.2)], [X(0.2), X(0.6)], [X(0.2), X(0.7)]])
        assert ok and run.seen is False and pb.data == b"X" and left == []
        # nothing new for 4 s: landed, but the clipboard keeps the typed text
        ok, pb, left = run([[X(0.2)], [X(0.2)], [X(0.2)]])
        assert ok and pb.data == b"X" and left == []
        # the baseline sweep read could not capture: never restored; the only
        # further read is the look for the paste-progress box (a sweep)
        ok, pb, left = run([verify.WindowError("blank"), [X(0.2), X(0.6)]])
        assert ok and pb.data == b"X" and len(left) == 0
        # the screen never held still: no baseline read, no restore; again only
        # the look reads the screen
        ok, pb, left = run([[X(0.2)], [X(0.2), X(0.6)], [X(0.2), X(0.6)]], still=False)
        assert ok and pb.data == b"X" and len(left) == 2
        # the phone shows its "Pasting from …" box after the frame diff
        # fired and nothing new was seen: the paste is still on its way → False,
        # never restored
        box = [OCRHit(text="Pasting from “M5pro”…", nx=0.5, ny=0.47, confidence=1.0)]
        ok, pb, left = run([verify.WindowError("blank"), box])
        assert ok is False and pb.data == b"X" and left == []
        #    the character at a new spot in two reads that also show the box (an
        #    earlier paste still in flight): no evidence, never restored
        ok, pb, left = run([[X(0.2)], [X(0.2), X(0.6)] + box, [X(0.2), X(0.6)] + box])
        assert ok and pb.data == b"X" and left == []
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)


def test_frames_private_and_deleted():
    """Mirror frames go to an owner-only directory and are deleted once read;
    find() looks for a short text the default pass misses with the sweep."""
    import os
    import stat
    import tempfile
    from types import SimpleNamespace

    from imctl import vision
    from imctl.vision import CaptureError, OCRError, OCRHit

    real = (vision._run, vision.get_window_info, vision.ocr, vision.ocr_sweep)
    frames, sweeps = [], []

    def fake_run(argv, **_kw):
        with open(argv[-1], "wb") as f:
            f.write(b"png")
        frames.append(argv[-1])
        return SimpleNamespace(returncode=0)

    def fake_sweep(path, **_kw):
        sweeps.append(path)
        return [OCRHit("X", 0.45, 0.5, 1.0)]

    caller_dir = tempfile.mkdtemp(prefix="imctl_test_frames_")
    try:
        vision._run = fake_run
        vision.get_window_info = lambda: {"id": 4242, "onscreen": True}
        vision.ocr = lambda path, **_kw: []
        vision.ocr_sweep = fake_sweep

        assert vision.read_screen() == []
        private = os.path.dirname(frames[-1])
        assert stat.S_IMODE(os.stat(private).st_mode) == 0o700
        assert not os.path.exists(frames[-1])  # deleted once read
        assert vision.read_screen(sweep=True)[0].text == "X"
        assert not os.path.exists(frames[-1])

        def boom(path, **_kw):
            raise OCRError("decode failed")

        vision.ocr = boom
        try:
            vision.read_screen()
            assert False, "the OCR error must propagate"
        except OCRError:
            pass
        assert not os.path.exists(frames[-1])  # deleted on errors too
        vision.ocr = lambda path, **_kw: []

        # find(): the default pass misses "X", the sweep finds it; frame deleted
        sweeps.clear()
        hit = vision.find("X")
        assert hit is not None and hit.text == "X" and len(sweeps) == 1
        assert not os.path.exists(frames[-1])
        # a long text never triggers the sweep
        sweeps.clear()
        assert vision.find("Settings") is None and sweeps == []
        # a caller's own image is read, never deleted
        own = os.path.join(caller_dir, "mine.png")
        with open(own, "wb") as f:
            f.write(b"png")
        assert vision.find("X", image_path=own) is not None and os.path.exists(own)

        # a failed capture leaves no file behind
        vision._run = lambda argv, **_kw: SimpleNamespace(returncode=1)
        left = set(os.listdir(private))
        try:
            vision.capture_window()
            assert False, "a failed capture must raise CaptureError"
        except CaptureError:
            pass
        assert set(os.listdir(private)) == left
    finally:
        vision._run, vision.get_window_info, vision.ocr, vision.ocr_sweep = real
        for name in os.listdir(caller_dir):
            os.unlink(os.path.join(caller_dir, name))
        os.rmdir(caller_dir)


def test_open_app_short_rows_and_deferred_restore():
    """2026-11-04 device stress run: short names re-read with the
    sweep too, so a missed top row is not mistaken for a moved row; a
    one-character paste the checks did not see is restored later, only on
    evidence; the Spotlight gate gets exactly one retry."""
    import argparse
    import contextlib
    import io
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl import cli, gestures, verify, vision
    from imctl.gestures import OPEN_MIN_DIFF, open_app
    from imctl.input import PendingRestore, type_text
    from imctl.vision import OCRHit

    def hit(text, ny, nx=0.18):
        return OCRHit(text=text, nx=nx, ny=ny, confidence=0.9)

    TOP = hit("X", 0.27)          # the Top Hit label
    SUGG = hit("X", 0.386)        # the Chrome web suggestion below it
    ZEROS = b"\x00" * 100
    OPENED = bytes([int(OPEN_MIN_DIFF) + 1] * 100)

    def run(name, screens):
        calls, taps = [], []

        def read(**kwargs):
            calls.append(kwargs)
            return screens.pop(0)

        lumas = [ZEROS, OPENED]
        res = open_app(name, spotlight_open=True, read_screen=read,
                       luma=lambda: lumas.pop(0), sleep=lambda s: None,
                       tap=lambda x, y: taps.append((x, y)), home=lambda: True,
                       clear_text=lambda: None, type_text=lambda t: True)
        return res, calls, taps

    HEADER = hit("Top Hit", 0.16)  # The Top Hit card header above TOP

    # The stability re-read of a short name also sweeps; it sees both
    # rows, the top one stays the target
    res, calls, taps = run("X", [[HEADER, TOP], [HEADER, TOP, SUGG], []])
    assert res == "opened" and taps == [(0.18, 0.27)]
    assert calls[1] == {"also_sweep": True}
    # long names keep the plain re-read
    res, calls, taps = run("Photos", [[HEADER, hit("Photos", 0.27)],
                                      [HEADER, hit("Photos", 0.27)], []])
    assert res == "opened" and calls[1] == {}
    # When only the Chrome suggestion row of the same name is read (the
    # Top Hit label missed in every pass), nothing is tapped. A short name reports
    # short_unreadable, not not_found: OCR misses one-letter labels, and on the
    # 2026-11-06 device run "X" was installed (a long name still gets not_found)
    res, calls, taps = run("X", [[HEADER, SUGG, hit("X", 0.93)]] * 9)  # the field shows "X"
    assert res == "short_unreadable" and taps == []

    class Pasteboard:
        def __init__(self):
            self.data, self.count = b"orig", 7

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    def written(*texts):
        pb = Pasteboard()
        for t in texts:
            pb.clearContents()
            pb.setString_forType_(t, "public.utf8-plain-text")
        return pb

    def X(nx, ny=0.5):
        return OCRHit(text="X", nx=nx, ny=ny, confidence=1.0)

    # PendingRestore on its own — restores once its evidence confirms
    pb = written("X")
    pr = PendingRestore(pb, b"orig", 7, verify.RepeatedSighting("X", [X(0.2)]).add,
                        sent_at=0.0, clock=lambda: 10.0)
    assert pr.offer([X(0.2)]) is False and pb.data == b"X"   # nothing new
    assert pr.offer([X(0.6)]) is False and pb.data == b"X"   # seen once
    assert pr.offer([X(0.7)]) is False and pb.data == b"X"   # another spot
    assert pr.offer([X(0.6)]) is True and pb.data == b"orig"  # same spot again
    assert pr.done and pr.offer([X(0.6)]) is False
    # something else wrote the pasteboard meanwhile: never restored
    pb = written("X", "a later copy")
    pr = PendingRestore(pb, b"orig", 7, lambda hits: True, sent_at=0.0, clock=lambda: 10.0)
    pr.offer([])
    assert pr.offer([]) is False and pb.data == b"a later copy" and pr.done
    # never before min_hold_s after Cmd+V
    pb, t = written("X"), [0.1]
    pr = PendingRestore(pb, b"orig", 7, lambda hits: True, sent_at=0.0,
                        clock=lambda: t[0], min_hold_s=0.3)
    assert pr.offer([]) is False and pr.offer([]) is False and not pr.done
    t[0] = 0.5
    assert pr.offer([]) is True and pb.data == b"orig"

    # RepeatedSighting / new_text_positions on their own
    ev = verify.RepeatedSighting("X", [X(0.2)])
    assert verify.new_text_positions("X", [X(0.2)], [X(0.2), X(0.6), X(0.21)]) == [(0.6, 0.5)]
    assert ev.add([X(0.6)]) is False and ev.add([X(0.62)]) is True   # within eps
    assert verify.RepeatedSighting("X", []).add([X(0.6), X(0.6)]) is False  # one read

    # type_text hands none over any more — not for a
    # single character, not for a longer text; the clipboard keeps the typed text
    saved = {}

    def patch(mod, name, value):
        saved.setdefault((mod, name), getattr(mod, name))
        setattr(mod, name, value)

    try:
        patch(input_module, "ensure_frontmost", lambda: None)
        frames = [b"\x00" * 8] * 3   # still, still, Cmd+V baseline; then changed
        patch(verify, "window_luma", lambda: frames.pop(0) if frames else b"\xff" * 8)
        patch(vision, "read_screen", lambda language_correction=True, sweep=False: [X(0.2)])
        now = [0.0]

        def sleep(s):
            now[0] += s

        pb, pending = Pasteboard(), []
        assert type_text("X", pasteboard=pb, chord=lambda k, before_key=None: before_key and before_key(), sleep=sleep,
                         clock=lambda: now[0], pending=pending)
        assert pb.data == b"X" and pending == []

        frames[:] = [b"\x00" * 8] * 3
        patch(vision, "read_screen", lambda language_correction=True, sweep=False: [])
        pb, pending = Pasteboard(), []
        type_text("abc", pasteboard=pb, chord=lambda k, before_key=None: before_key and before_key(), sleep=sleep,
                  clock=lambda: now[0], pending=pending)
        assert pending == [] and pb.data == b"abc"

        # open_app offers every read it makes to what type_text handed over
        offers = []

        class Pending:
            def offer(self, hits):
                offers.append(hits)

        typed_kw = {}

        def fake_type(text, pending=None, **kw):
            typed_kw.update(kw)
            pending.append(Pending())
            return True

        patch(gestures.inp, "type_text", fake_type)
        screens, lumas = [[HEADER, TOP], [HEADER, TOP, SUGG], []], [ZEROS, OPENED]
        res = open_app("X", spotlight_open=True,
                       read_screen=lambda **kw: screens.pop(0),
                       luma=lambda: lumas.pop(0), sleep=lambda s: None,
                       tap=lambda x, y: None, home=lambda: True,
                       clear_text=lambda: None)
        assert res == "opened" and len(offers) == 3
        assert typed_kw == {"restore": False}  # open_app never restores the clipboard
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)

    # The CLI's Spotlight gate is retried exactly once
    real_live, real_gestures = cli._require_live, cli.gestures
    cli._require_live = lambda: None
    try:
        gate = []

        def flaky():
            gate.append(1)
            return len(gate) == 2

        cli.gestures = SimpleNamespace(open_spotlight_checked=flaky,
                                       open_app=lambda name, spotlight_open=True, **kw: "opened")
        with contextlib.redirect_stdout(io.StringIO()):
            assert cli._cmd_open(argparse.Namespace(app="X")) == 0
        assert len(gate) == 2
        gate.clear()
        cli.gestures = SimpleNamespace(open_spotlight_checked=lambda: gate.append(1) or False)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_open(argparse.Namespace(app="X")) == 1
        assert len(gate) == 2 and err.getvalue().startswith("spotlight_unavailable: ")
    finally:
        cli._require_live, cli.gestures = real_live, real_gestures


def test_clipboard_race_and_late_paste():
    """Nothing is pasted when something else wrote the pasteboard after
    type_text's own write (another app, Universal Clipboard), and their
    content is left alone; the pre-paste read runs after that write and
    the wait (0.2.7). open_app gives a paste type_text did not
    see a third pass."""
    import imctl.input as input_module
    from imctl import verify, vision
    from imctl.gestures import OPEN_MIN_DIFF, open_app
    from imctl.input import ClipboardChanged, type_text
    from imctl.vision import OCRHit

    log = []

    class Pasteboard:
        def __init__(self, remote):
            self.data, self.count, self.remote = b"orig", 7, remote

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            log.append("clear")
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            log.append("write")
            self.data = s.encode()
            if self.remote:  # another device's copy lands right after ours
                self.count += 1
                self.data = b"from another device"

        def setData_forType_(self, d, _t):
            self.data = d

    saved = {}

    def patch(mod, name, value):
        saved.setdefault((mod, name), getattr(mod, name))
        setattr(mod, name, value)

    try:
        patch(input_module, "ensure_frontmost", lambda: None)
        patch(verify, "window_luma", lambda: b"\x00" * 8)

        def read(language_correction=True, sweep=False):
            log.append("sweep")
            return []

        patch(vision, "read_screen", read)
        for text in ("X", "hello"):
            log.clear()
            chords, pb = [], Pasteboard(remote=True)
            try:
                type_text(text, pasteboard=pb,
                          chord=lambda k, before_key=None: (before_key and before_key(),
                                                            chords.append(k)),
                          sleep=lambda s: None, clock=lambda: 0.0)
                assert False, "a changed clipboard must stop the paste"
            except ClipboardChanged:
                pass
            assert chords == [] and pb.data == b"from another device"
            # 0.2.7: the copy that landed during the wait is caught right after it, before
            # any screen read (the pre-paste reads come after the wait); last_check would
            # stop the paste too
            assert "write" in log and "sweep" not in log
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)

    # An unseen paste gets a third find pass; a seen one keeps two.
    # The reads that find the row show the Top Hit header above it.
    HEADER = OCRHit(text="Top Hit", nx=0.18, ny=0.16, confidence=0.9)
    LABEL = OCRHit(text="X", nx=0.18, ny=0.27, confidence=0.9)
    TOP = [HEADER, LABEL]  # one OCR read of the Top Hit card
    OPENED = bytes([int(OPEN_MIN_DIFF) + 1] * 100)

    def run(typed, screens):
        lumas, homes = [b"\x00" * 100, OPENED], []
        res = open_app("X", spotlight_open=True,
                       read_screen=lambda **kw: screens.pop(0),
                       luma=lambda: lumas.pop(0), sleep=lambda s: None,
                       tap=lambda x, y: None, home=lambda: homes.append(1) or True,
                       clear_text=lambda: None, type_text=lambda t: typed)
        return res, screens, homes

    # passes 1 and 2 read nothing (3 reads each for a short name); pass 3 finds it
    res, left, homes = run(False, [[]] * 6 + [TOP, TOP, []])
    assert res == "opened" and left == [] and homes == []
    #    A paste type_text took as seen, while the search field does not show the
    #    name yet, gets the late reads too (a clear that landed late can fake the change)
    res, left, homes = run(True, [[]] * 6 + [TOP, TOP, []])
    assert res == "opened" and left == [] and homes == []

    # An unseen paste may reach the phone more than 10 s later — keep reading, one pass
    # a second, for up to OPEN_LATE_PASTE_S (fake clock: only the sleeps move it)
    from imctl.gestures import OPEN_LATE_PASTE_S
    SHOPEE = [HEADER, OCRHit(text="Shopee", nx=0.18, ny=0.27, confidence=0.9)]
    OTHER = [HEADER, OCRHit(text="Shopee Partner", nx=0.18, ny=0.27, confidence=0.9)]

    def run_late(screens, deadline_s=None):
        now, lumas, homes = [0.0], [b"\x00" * 100, OPENED], []

        def sleep(s):
            now[0] += s
        res = open_app("Shopee", spotlight_open=True,
                       read_screen=lambda **kw: screens.pop(0),
                       luma=lambda: lumas.pop(0), sleep=sleep,
                       tap=lambda x, y: None, home=lambda: homes.append(1) or True,
                       clear_text=lambda: None, type_text=lambda t: False,
                       clock=lambda: now[0], deadline_s=deadline_s)
        return res, screens, homes, now[0]

    #    the paste shows up on the 9th read (~8 s on) → still opened
    res, left, homes, _ = run_late([[]] * 8 + [SHOPEE, SHOPEE, []])
    assert res == "opened" and left == [] and homes == []
    #    nothing ever: reads stop at the time limit, not before → not_typed (the name may
    #    never have reached the phone: no evidence the app is missing)
    screens = [[]] * 30
    res, left, homes, t = run_late(screens)
    assert res == "not_typed" and homes == [1]
    assert len(screens) == 30 - int(OPEN_LATE_PASTE_S) and t >= OPEN_LATE_PASTE_S
    #    the search field shows the name (the paste is in) and the Top Hit card lacks it:
    #    one more pass, then stop → not_found
    ECHO = OCRHit(text="Shopee", nx=0.3, ny=0.93, confidence=0.9)
    res, left, homes, t = run_late([[], OTHER + [ECHO], OTHER + [ECHO]] + [OTHER] * 10)
    assert res == "not_found" and len(left) == 10 and homes == [1]
    #    a Top Hit card but never the name in the field (e.g. the previous query's card):
    #    no early stop — read to the time limit → not_typed
    res, left, homes, t = run_late([OTHER] * 30)
    assert res == "not_typed" and t >= OPEN_LATE_PASTE_S and homes == [1]
    #    the name in the field but no Top Hit header the reader knows (another language):
    #    no_top_hit, which points at NORACU_TOPHIT_LABELS
    res, left, homes, t = run_late([[ECHO], [ECHO]] + [[ECHO]] * 10)
    assert res == "no_top_hit" and len(left) == 10 and homes == [1]
    #    the echo shows up on the last read before the time limit: the confirming pass still
    #    runs past the limit (within the open budget) and finds the Top Hit
    n_before = int(OPEN_LATE_PASTE_S) - 1
    res, left, homes, t = run_late([[]] * n_before + [[ECHO], SHOPEE, SHOPEE, []], deadline_s=60.0)
    assert res == "opened" and left == [] and homes == []
    #    … but never past the open budget
    res, left, homes, t = run_late([[]] * n_before + [[ECHO], SHOPEE, SHOPEE, []],
                                   deadline_s=1.8 + OPEN_LATE_PASTE_S - 0.5)
    assert res == "deadline" and homes == [1]
    #    the field echo: exact, bottom zone only, a "Q" for the magnifier glyph tolerated
    from imctl.gestures import _field_echo
    assert _field_echo([ECHO], "shopee") and _field_echo([OCRHit(text="Q Shopee", nx=0.3,
                                                                  ny=0.93, confidence=0.9)], "Shopee")
    assert not _field_echo([OCRHit(text="Shopee", nx=0.3, ny=0.5, confidence=0.9)], "Shopee")
    assert not _field_echo([OCRHit(text="Q Search", nx=0.3, ny=0.93, confidence=0.9)], "Shopee")
    assert not _field_echo([OCRHit(text="Shopee Partner", nx=0.3, ny=0.93, confidence=0.9)], "Shopee")
    assert _field_echo([OCRHit(text="Q.拼多多", nx=0.3, ny=0.93, confidence=0.9)], "拼多多")  # seen on the device
    assert _field_echo([OCRHit(text="Q: QQ", nx=0.3, ny=0.93, confidence=0.9)], "QQ")
    #    the open budget still wins over the late-paste wait
    res, left, homes, _ = run_late([[]] * 30, deadline_s=5.0)
    assert res == "deadline" and homes == [1]

    # 2026-11-06 device run (iOS 27): the field also floats at ny ≈ 0.82, and OCR slips a letter
    def at(text, ny):
        return OCRHit(text=text, nx=0.33, ny=ny, confidence=0.9)
    assert _field_echo([at("Q Shopee", 0.821)], "Shopee")           # the floating field
    assert not _field_echo([at("Shopee", 0.70)], "Shopee")            # above the field zone
    assert _field_echo([at("Q Zaxwv Nonexistent", 0.821)], "Zqxwv Nonexistent")   # q → a
    assert _field_echo([at("Q Zqxw Nonexistent", 0.821)], "Zqxwv Nonexistent")    # v dropped
    assert not _field_echo([at("Q Zaxw Nonexistant", 0.821)], "Zqxwv Nonexistent")  # three slips
    assert _field_echo([at("Q Shopce", 0.93)], "Shopee")               # one slip from 6 letters
    assert not _field_echo([at("Q Shapey", 0.93)], "Shopee")           # two slips: no
    assert not _field_echo([at("Notas", 0.93)], "Notes")               # under 6 letters: exact only
    assert not _field_echo([at("Y", 0.823)], "X") and _field_echo([at("X", 0.823)], "X")
    assert not _field_echo([at("Q Search", 0.821)], "Shopee")          # the empty field's placeholder
    #    a long name the Top Hit card lacks, echoed in the floating field: one more pass → not_found,
    #    long before the late-paste limit (this was "not_typed" after ~15 s on the device)
    FLOAT = at("Q Shopee", 0.821)
    res, left, homes, t = run_late([[], OTHER + [FLOAT], OTHER + [FLOAT]] + [OTHER] * 10)
    assert res == "not_found" and len(left) == 10 and homes == [1] and t < 5

    # short names: no long wait for an echo OCR almost never reads — a short late window with at
    # least one full pass (the third find pass above still finds the row there), then "short_unreadable"
    from imctl.gestures import OPEN_LATE_SHORT_S

    def run_short(typed, screens, deadline_s=None):
        now, homes, reads = [0.0], [], [0]

        def sleep(s):
            now[0] += s

        def read(**kw):
            reads[0] += 1
            return screens.pop(0) if screens else [HEADER]
        res = open_app("X", spotlight_open=True, read_screen=read,
                       luma=lambda: b"\x00" * 100, sleep=sleep,
                       tap=lambda x, y: None, home=lambda: homes.append(1) or True,
                       clear_text=lambda: None, type_text=lambda t: typed,
                       clock=lambda: now[0], deadline_s=deadline_s)
        return res, homes, now[0], reads[0]

    for typed in (True, False):
        res, homes, t, reads = run_short(typed, [], deadline_s=30.0)
        assert res == "short_unreadable" and homes == [1], (typed, res)
        assert t <= 0.3 + 1.5 + 1.0 + OPEN_LATE_SHORT_S + 1.0, t     # never the 15 s late window
        assert reads >= 3                                                  # ≥ one full short pass
    #    the budget still wins: out of time → deadline, not short_unreadable
    res, homes, _, _ = run_short(True, [], deadline_s=2.0)
    assert res == "deadline" and homes == [1]
    #    long names keep the full late window (unchanged)
    assert OPEN_LATE_SHORT_S < OPEN_LATE_PASTE_S


def test_screenshot_default_path_and_sigterm():
    """Review follow-ups: a screenshot taken without a path outlives the
    process as an owner-only file (unlike OCR frames); a failed one leaves
    nothing behind; SIGTERM becomes SystemExit so cleanup runs."""
    import argparse
    import contextlib
    import io
    import os
    import signal
    import stat
    from types import SimpleNamespace

    from imctl import cli
    from imctl.vision import CaptureError

    real_vision, real_mkstemp = cli.vision, cli.tempfile.mkstemp
    real_handler = signal.getsignal(signal.SIGTERM)
    made = []

    def recording_mkstemp(*a, **k):
        fd, path = real_mkstemp(*a, **k)
        made.append(path)
        return fd, path

    def capture(path=None):
        assert path is not None
        with open(path, "wb") as f:
            f.write(b"png")
        return path

    def boom(path=None):
        raise CaptureError("could not capture the iPhone Mirroring window by id")

    try:
        cli.tempfile.mkstemp = recording_mkstemp
        cli.vision = SimpleNamespace(capture_window=capture)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_screenshot(argparse.Namespace(path=None)) == 0
        path = out.getvalue().strip()
        assert path == made[-1] and os.path.exists(path)
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        os.unlink(path)

        cli.vision = SimpleNamespace(capture_window=boom)
        with contextlib.redirect_stderr(io.StringIO()):
            assert cli._cmd_screenshot(argparse.Namespace(path=None)) == 7
        assert not os.path.exists(made[-1])  # the empty placeholder is gone

        try:
            cli._on_sigterm(signal.SIGTERM, None)
            assert False, "SIGTERM must become SystemExit"
        except SystemExit as exc:
            assert exc.code == 128 + signal.SIGTERM
        cli.vision = SimpleNamespace(capture_window=capture)
        target = made[-1] + ".main.png"
        with contextlib.redirect_stdout(io.StringIO()):
            assert cli.main(["screenshot", target]) == 0
        assert signal.getsignal(signal.SIGTERM) is cli._on_sigterm
        os.unlink(target)
    finally:
        cli.vision, cli.tempfile.mkstemp = real_vision, real_mkstemp
        signal.signal(signal.SIGTERM, real_handler)


def test_bring_front_waits_for_a_frame():
    """Activating the mirror waits for a real frame; input commands
    bring it to the front before any other check."""
    import time as time_module

    from imctl import cli, verify, window

    saved = {}

    def patch(mod, name, value):
        if (mod, name) not in saved:
            saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    answers, frames, activations = [], [], []

    def luma():
        r = frames.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    try:
        patch(window, "_run_osascript", lambda script, strip=True, timeout=10: answers.pop(0))
        patch(window.subprocess, "run", lambda *a, **k: activations.append(1))
        patch(time_module, "sleep", lambda s: None)
        patch(verify, "window_luma", luma)
        # already frontmost: return at once — no activation, no frame wait
        answers[:] = ["true"]
        window.ensure_frontmost()
        assert activations == [] and answers == []
        # had to activate: two transition frames refused, then a real one
        answers[:] = ["false", "true"]
        frames[:] = [window.WindowError("blank"), window.WindowError("off"), b"\x01\x02"]
        window.ensure_frontmost()
        assert activations == [1] and frames == []
        # activation that does not take still raises
        answers[:] = ["false", "false"]
        try:
            window.ensure_frontmost()
            raise AssertionError("expected WindowError")
        except window.WindowError:
            pass
        # _require_live probes get_overlay first, then brings a live mirror to the front
        order = []
        patch(cli, "_is_front", lambda: True)  # already in front: no second probe
        patch(cli, "_bring_front", lambda: order.append("front"))
        patch(cli, "get_overlay",
              lambda: order.append("overlay") or {"live": True, "overlay": None, "buttons": 0})
        assert cli._require_live() is None and order == ["overlay", "front"]
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)




def test_watch_late_paste_and_type_messages():
    """A paste unconfirmed at 2.5 s is watched (read-only) a little longer.

    Seen later → "typed … (the text showed up late …)", exit 0, no second paste; never
    seen → type_not_confirmed that tells the caller to read the screen before
    retyping; a capture failure during the watch is "not seen", never "seen".
    """
    import argparse
    import contextlib
    import io

    from imctl import cli
    from imctl.vision import CaptureError, OCRHit

    def hits(*texts):
        return [OCRHit(text=t, nx=0.5, ny=0.1 + i * 0.05, confidence=0.9)
                for i, t in enumerate(texts)]

    now = [0.0]

    def sleep(s):
        now[0] += s

    def clock():
        return now[0]

    # type_text's pre-paste count (0 here) is the baseline; the text counts once it is
    # seen in TWO consecutive frames — first seen on the third read → confirmed on the 4th
    screens = [hits("Search"), hits("Search"), hits("iPhone 17 Pro Max case"),
               hits("iPhone 17 Pro Max case")]
    now[0] = 0.0
    late = cli._watch_late_paste("iPhone 17 Pro Max case", baseline=0,
                                 read_screen=lambda: screens.pop(0), sleep=sleep, clock=clock)
    assert late == 2.4 and screens == []  # the confirming read follows 0.4 s after the first

    #    a paste that already shows on the watch's FIRST frame is not swallowed
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=0, read_screen=lambda: hits("hello"),
                                 sleep=sleep, clock=clock) == 0.4

    #    a first sighting at the very end still gets its confirming read
    screens_end = [hits("x"), hits("hello"), hits("hello")]
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=0, read_screen=lambda: screens_end.pop(0),
                                 sleep=sleep, clock=clock, watch_s=1.2) == 1.4

    # never seen → None after the watch window, no read beyond it
    reads = []
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=0,
                                 read_screen=lambda: reads.append(1) or hits("x"),
                                 sleep=sleep, clock=clock, watch_s=3.0) is None
    assert len(reads) == 3

    #    one OCR blip is not enough: seen, not seen, seen, not seen … → None
    blips = [hits("hello"), hits("x")] * 6
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=0, read_screen=lambda: blips.pop(0),
                                 sleep=sleep, clock=clock, watch_s=8.0) is None

    # The words of the phone's "Pasting from …" box never count as the text ("pro"
    #    is in "M5pro"); once the box is gone and the text shows twice, it counts
    box = "Pasting from “M5pro”…"
    seq = [hits(box), hits(box), hits(box), hits("M5pro"), hits("M5pro")]
    now[0] = 0.0
    late = cli._watch_late_paste("M5pro", baseline=0, read_screen=lambda: seq.pop(0),
                                 sleep=sleep, clock=clock)
    assert round(late, 6) == 3.4 and seq == []

    # With type_text's pre-paste count as the baseline, text that was already
    # on screen (count 1 before the paste) only counts once it occurs MORE often
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=1, read_screen=lambda: hits("say hello"),
                                 sleep=sleep, clock=clock) is None
    screens2 = [hits("say hello"), hits("say hello", "hello"), hits("say hello", "hello")]
    now[0] = 0.0
    assert cli._watch_late_paste("hello", baseline=1, read_screen=lambda: screens2.pop(0),
                                 sleep=sleep, clock=clock) == 1.4

    # no pre-paste count (type_text could not read the screen): the watch's first readable
    # frame is the floor, so text already on screen is never taken for the paste …
    now[0] = 0.0
    assert cli._watch_late_paste("hello", read_screen=lambda: hits("say hello"),
                                 sleep=sleep, clock=clock) is None
    now[0] = 0.0
    assert cli._watch_late_paste("hello", read_screen=lambda: hits("hello"),
                                 sleep=sleep, clock=clock) is None
    #    … but a paste that shows up after those frames still counts (two sightings); the
    #    floor is the higher count of the first two readable frames, and an unreadable frame
    #    is not one of them
    seq3 = [CaptureError("blank"), hits("say hello"), hits("say hello"),
            hits("say hello", "hello"), hits("say hello", "hello")]

    def reads3():
        item = seq3.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    now[0] = 0.0
    assert round(cli._watch_late_paste("hello", read_screen=reads3, sleep=sleep,
                                       clock=clock), 6) == 3.4 and seq3 == []
    #    one floor frame under-counting (an occurrence missed) cannot fake a rise
    seq4 = [hits("x"), hits("say hello"), hits("say hello"), hits("say hello")] + [hits("say hello")] * 20

    def reads4():
        return seq4.pop(0)
    now[0] = 0.0
    assert cli._watch_late_paste("hello", read_screen=reads4, sleep=sleep, clock=clock) is None

    # capture failures are "not seen" and break the run; other errors propagate
    def flaky():
        raise CaptureError("could not capture the iPhone Mirroring window by id")
    now[0] = 0.0
    assert cli._watch_late_paste("hello", read_screen=flaky, sleep=sleep, clock=clock,
                                 watch_s=2.0) is None
    seq = [hits("hello"), CaptureError("blank frame"), hits("hello"), hits("hello")]

    def broken_run():
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    now[0] = 0.0
    assert round(cli._watch_late_paste("hello", baseline=0, read_screen=broken_run,
                                       sleep=sleep, clock=clock), 6) == 1.8
    def broken():
        raise RuntimeError("boom")
    now[0] = 0.0
    try:
        cli._watch_late_paste("hello", read_screen=broken, sleep=sleep, clock=clock)
        assert False, "a non-capture error must propagate"
    except RuntimeError:
        pass

    # one-character text is not watched at all: None at once, no read, no wait
    now[0] = 0.0
    assert cli._watch_late_paste("X", read_screen=lambda: 1 / 0, sleep=sleep,
                                 clock=clock) is None
    assert now[0] == 0.0

    # _cmd_type wiring: unconfirmed + seen late → exit 0, "showed up late"
    real = (cli._require_live, cli._require_expect, cli.input.type_text, cli._watch_late_paste)
    try:
        cli._require_live = lambda: None
        cli._require_expect = lambda args: None
        seen_baseline = []

        def unconfirmed(text, replace=False, report=None):
            report["count_before"] = 1  # type_text reports its pre-paste count
            return False
        cli.input.type_text = unconfirmed
        args = argparse.Namespace(text="hello world", replace=False, expect=None)
        cli._watch_late_paste = lambda text, baseline=None, **k: seen_baseline.append(baseline) or 2.0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_type(args) == 0
        assert "showed up late" in out.getvalue() and "extra 2s check" in out.getvalue()
        #    never seen → exit 4 with the read-before-retyping advice
        assert seen_baseline == [1]  # the watch got type_text's baseline
        cli._watch_late_paste = lambda text, baseline=None, **k: None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_type(args) == 4
        msg = err.getvalue()
        assert msg.startswith("type_not_confirmed:") and "before typing again" in msg
        assert "replace=true" in msg and "a further 15s check" in msg
        #    replace=true over text that was already on screen: say why nothing changed
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_type(argparse.Namespace(text="hello world", replace=True,
                                                    expect=None)) == 4
        assert "already on screen before this paste" in err.getvalue()
        assert "retype with replace=true" not in err.getvalue()
        #    landed but not seen for a known reason → that reason, exit 0, no late watch
        watched = []
        cli._watch_late_paste = lambda text, baseline=None, **k: watched.append(text) or 3.0
        for cause, phrase in (("too_short", "never confirmed by OCR"),
                              ("strip_only", "cannot be told from a notification banner")):
            def landed_unseen(text, replace=False, report=None, cause=cause):
                report.update(count_before=0, seen=False, unverifiable=cause)
                return True
            cli.input.type_text = landed_unseen
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert cli._cmd_type(argparse.Namespace(text="ok ok", replace=False, expect=None)) == 0
            assert out.getvalue().startswith("typed 5 chars (") and phrase in out.getvalue(), out.getvalue()
            assert "the clipboard still holds the typed text" in out.getvalue()
        assert watched == []
        cli.input.type_text = unconfirmed
        cli._watch_late_paste = lambda text, baseline=None, **k: None
        #    one character: the message does not claim a watch that never ran
        args1 = argparse.Namespace(text="X", replace=False, expect=None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_type(args1) == 4
        assert "cannot be confirmed by OCR afterwards" in err.getvalue()
        assert "further" not in err.getvalue()
    finally:
        (cli._require_live, cli._require_expect, cli.input.type_text,
         cli._watch_late_paste) = real


def test_status_reports_setup_screen():
    """status() says setup=true (and paused=false) for a welcome screen."""
    from imctl import gestures, window

    saved = {}

    def patch(mod, name, value):
        if (mod, name) not in saved:
            saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    try:
        patch(window, "is_running", lambda: True)
        patch(window, "get_window_info", lambda: {"id": 546, "onscreen": True})
        patch(window, "is_frontmost", lambda: True)
        welcome = {"live": False, "overlay": "iPhone on Your Mac", "buttons": 1}
        paused = {"live": False, "overlay": "Connection Paused", "buttons": 1}
        for overlay, b, setup, paused_flag in (
                (welcome, window.WindowBounds(x=0, y=0, width=640, height=660), True, False),
                (paused, window.WindowBounds(x=0, y=0, width=329, height=727), False, True)):
            patch(window, "get_overlay", lambda o=overlay: o)
            patch(window, "get_bounds", lambda bb=b: bb)
            patch(gestures, "get_bounds", lambda bb=b: bb)
            info = gestures.status()
            assert info["setup"] is setup and info["paused"] is paused_flag, info
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)


def test_open_deadline_from_env():
    """The server passes an absolute deadline, NORACU_OPEN_DEADLINE_EPOCH."""
    import os

    from imctl import cli

    saved = os.environ.get("NORACU_OPEN_DEADLINE_EPOCH")
    try:
        now = lambda: 1000.0
        for raw, want in (("1038", {"deadline_s": 38.0}), ("1002.5", {"deadline_s": 2.5}),
                          ("999", {"deadline_s": 0.0}),   # already past → no budget at all
                          ("", {}), ("abc", {}), ("nan", {}), ("0", {}), ("-3", {})):
            os.environ["NORACU_OPEN_DEADLINE_EPOCH"] = raw
            assert cli._open_deadline_kwargs(now=now) == want, raw
        del os.environ["NORACU_OPEN_DEADLINE_EPOCH"]
        assert cli._open_deadline_kwargs(now=now) == {}
    finally:
        if saved is None:
            os.environ.pop("NORACU_OPEN_DEADLINE_EPOCH", None)
        else:
            os.environ["NORACU_OPEN_DEADLINE_EPOCH"] = saved


def test_open_stopped_goes_home():
    """A SIGTERM (SystemExit) during open propagates without a Home trip of its own (that trip
    brought the mirror forward and sent a Cmd chord while the server may be stopping; after a timeout
    the server returns the phone to the Home Screen through the mirror's menu)."""
    import argparse
    from types import SimpleNamespace

    from imctl import cli

    homes = []

    def stopped(name, spotlight_open=True, **kw):
        raise SystemExit(143)

    real_live, real_gestures = cli._require_live, cli.gestures
    try:
        cli._require_live = lambda: None
        cli.gestures = SimpleNamespace(open_spotlight_checked=lambda: True, open_app=stopped,
                                       home_via_menu=lambda: homes.append(1) or True)
        try:
            cli._cmd_open(argparse.Namespace(app="Shopee"))
            assert False, "SystemExit must propagate"
        except SystemExit:
            pass
        assert homes == []
    finally:
        cli._require_live, cli.gestures = real_live, real_gestures


def test_tophit_labels():
    """NORACU_TOPHIT_LABELS supplies the Top Hit label of a non-English iPhone."""
    from imctl import gestures
    from imctl.vision import OCRHit

    assert gestures._tophit_labels(None) == ("top hit",)
    assert gestures._tophit_labels(" , ") == ("top hit",)
    assert gestures._tophit_labels("Top Hit, 最佳搜索结果") == ("top hit", "最佳搜索结果")
    saved = gestures.TOP_HIT_LABELS
    try:
        gestures.TOP_HIT_LABELS = gestures._tophit_labels("最佳搜索结果")
        frame = [OCRHit(text="最佳搜索结果", nx=0.2, ny=0.14, confidence=1.0),
                 OCRHit(text="拼多多", nx=0.17, ny=0.24, confidence=1.0)]
        assert gestures.choose_app_hit(frame, "拼多多").ny == 0.24
        # the English label no longer counts once a custom list is set
        eng = [OCRHit(text="Top Hit", nx=0.2, ny=0.14, confidence=1.0), frame[1]]
        assert gestures.choose_app_hit(eng, "拼多多") is None
    finally:
        gestures.TOP_HIT_LABELS = saved


def test_phone_shape_rules():
    """Elongated (≥ 1.7:1) either way is phone-shaped; near-square
    or a wide dialog is not; degenerate bounds say nothing."""
    from imctl import window

    B = window.WindowBounds
    assert window.is_phone_shaped(B(x=0, y=0, width=329, height=727)) is True   # portrait mirror
    assert window.is_phone_shaped(B(x=0, y=0, width=727, height=329)) is True   # landscape mirror
    assert window.is_phone_shaped(B(x=0, y=0, width=640, height=660)) is False  # welcome screen
    assert window.is_phone_shaped(B(x=0, y=0, width=400, height=680)) is True   # exactly 1.7
    assert window.is_phone_shaped(B(x=0, y=0, width=400, height=679)) is False
    assert window.is_phone_shaped(B(x=0, y=0, width=750, height=1334)) is True  # iPhone SE 16:9
    assert window.is_phone_shaped(B(x=0, y=0, width=800, height=520)) is False  # a wide dialog
    assert window.is_phone_shaped(B(x=0, y=0, width=397, height=28)) is False   # the keyboard's candidate bar
    assert window.is_phone_shaped(B(x=0, y=0, width=271, height=601)) is True   # the smallest mirror seen
    assert window.is_phone_shaped(B(x=0, y=0, width=0, height=660)) is None
    assert window.is_phone_shaped(B(x=0, y=0, width=640, height=0)) is None
    off = {"live": False, "overlay": "x", "buttons": 1}
    assert window.is_setup_screen(off, B(x=0, y=0, width=640, height=660)) is True
    assert window.is_setup_screen(off, B(x=0, y=0, width=0, height=0)) is False
    assert window.is_setup_screen({"live": True, "overlay": None, "buttons": 0},
                                  B(x=0, y=0, width=640, height=660)) is False
    assert window.is_setup_screen({"live": None, "overlay": None, "buttons": 0},
                                  B(x=0, y=0, width=640, height=660)) is False


def test_type_text_restore_needs_a_rise():
    """For text of 2+ characters the default OCR check counts the text before
    the paste (the higher of two reads) and licenses a restore only on a RISE over
    that count, seen in two reads.

    Text already on screen (e.g. a search-history chip with the same query) used to
    license an immediate restore; a paste read late by the phone could then paste
    the user's ORIGINAL clipboard. Fully injected: pasteboard, chord, clock, frame
    diff and the screen reads.
    """
    from imctl import input as input_module, verify, vision
    from imctl.input import type_text
    from imctl.vision import CaptureError, OCRHit

    class Pasteboard:
        def __init__(self):
            self.data, self.count = b"orig", 7

        def dataForType_(self, _t):
            return self.data

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1
            self.data = None

        def setString_forType_(self, s, _t):
            self.data = s.encode()

        def setData_forType_(self, d, _t):
            self.data = d

    def hits(*texts, top=0.3):
        # below the banner strip unless top says otherwise (0.2.5: sightings in the top strip never confirm)
        return [OCRHit(text=t, nx=0.5, ny=top + i * 0.05, confidence=0.9) for i, t in enumerate(texts)]

    def run(screens, *, frame_changes=False, restore=True, text="iPhone 17 Pro Max case"):
        """screens: what each vision.read_screen() call returns (an Exception raises)."""
        now = [0.0]
        reads = []

        def read(**kwargs):
            item = screens.pop(0)
            reads.append(kwargs)
            if isinstance(item, Exception):
                raise item
            return item

        real_read, real_front = vision.read_screen, input_module.ensure_frontmost
        vision.read_screen = read
        input_module.ensure_frontmost = lambda: None
        try:
            pb, report = Pasteboard(), {}
            ok = type_text(text, pasteboard=pb,
                           chord=lambda k, before_key=None: before_key and before_key(),
                           before_check=lambda: (lambda: frame_changes),
                           sleep=lambda s: now.__setitem__(0, now[0] + s),
                           clock=lambda: now[0], report=report, restore=restore)
        finally:
            vision.read_screen, input_module.ensure_frontmost = real_read, real_front
        return ok, pb, report, reads

    chip = "iPhone 17 Pro Max case"           # the same text, already on screen
    # ① already on screen before (count 1 in both pre-reads), still 1 after, no frame
    #    change: not confirmed, and the user's clipboard is NOT restored (it keeps the text)
    screens = [hits(chip), hits(chip), hits(chip)]
    ok, pb, report, reads = run(screens)
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 1}
    assert screens == []  # two pre-reads; the first post-read already shows no rise
    #    …same, but the frame changed: landed, yet still no restore (no rise)
    ok, pb, report, _ = run([hits(chip), hits(chip), hits(chip)], frame_changes=True)
    assert ok is True and pb.data == chip.encode()
    # ② 0 before → 1 after, in two post-reads: the paste is seen → confirmed and restored
    screens = [hits("Search"), hits("Search"), hits(chip), hits(chip)]
    ok, pb, report, _ = run(screens)
    assert ok is True and pb.data == b"orig" and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 0}
    assert screens == []
    #    1 before → 2 after: a rise over the chip → restored
    ok, pb, _, _ = run([hits(chip), hits(chip), hits(chip, chip), hits(chip, chip)])
    assert ok is True and pb.data == b"orig"
    # 0.2.5: the count rises only because a notification banner at the top carries
    #    the text → no sighting where a field can be → not confirmed, and the clipboard is NOT restored
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits(chip, top=0.08), hits(chip, top=0.08)])
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 0}
    # the frame diff saw the paste and OCR saw the text only in that strip → landed,
    #    not seen, and the report says why (cli words it instead of watching for a late paste)
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits(chip, top=0.08), hits(chip, top=0.08)], frame_changes=True)
    assert ok is True and pb.data == chip.encode() and report["seen"] is False and report["unverifiable"] == "strip_only", report
    #    the text was already in the strip before (a banner) and nothing new showed: no cause given
    ok, pb, report, _ = run([hits(chip, top=0.08), hits(chip, top=0.08), hits(chip, top=0.08)], frame_changes=True)
    assert ok is True and report["seen"] is False and "unverifiable" not in report, report
    #    two or three characters are never confirmed: the frame diff's paste is reported too_short
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits("ok"), hits("ok")], text="ok", frame_changes=True)
    assert ok is True and pb.data == b"ok" and report["seen"] is False and report["unverifiable"] == "too_short", report
    #    a paste OCR confirmed carries no cause
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits(chip), hits(chip)], frame_changes=True)
    assert ok is True and report["seen"] is True and "unverifiable" not in report, report
    assert verify.strip_spots(chip, hits(chip, top=0.08)) == [(0.5, 0.08)] and verify.strip_spots(chip, hits(chip)) == []
    assert verify.strip_spots("ok", hits("ok", top=0.08)) == []
    # ③ a pre-paste read fails: count unknown → OCR never licenses a restore
    ok, pb, report, _ = run([CaptureError("blank"), hits(chip)])
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": None}
    ok, pb, report, _ = run([hits(chip), CaptureError("blank"), hits(chip)])
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": None}
    ok, pb, report, _ = run([CaptureError("blank"), hits(chip)], frame_changes=True)
    assert ok is True and pb.data == chip.encode()
    # ④ one pre-read misses the chip (a redraw): the count is the higher one, so the
    #    chip alone after the paste is no rise → no restore
    ok, pb, report, _ = run([hits("Search"), hits(chip), hits(chip)])
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 1}
    # ⑤ a rise in only one post-read (an OCR blip) licenses nothing
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits(chip), hits("Search")])
    assert ok is False and pb.data == chip.encode() and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 0}
    # ⑥ restore=False (open_app): a confirmed paste still never gives the clipboard back
    ok, pb, _, _ = run([hits("Search"), hits("Search"), hits(chip), hits(chip)], restore=False)
    assert ok is True and pb.data == chip.encode()
    # ⑦ the phone's "Pasting from …" box: its words never count as the text ("pro"
    #    is in "M5pro"), and while it shows nothing licenses a restore — a paste is still
    #    on its way and could fetch the restored clipboard
    box = "Pasting from “M5pro”…"
    ok, pb, report, _ = run([hits("Search"), hits("Search"), hits(box), hits(box)], text="pro")
    assert ok is False and pb.data == b"pro" and {k: v for k, v in report.items() if k not in ("seen", "spots_before", "unverifiable")} == {"count_before": 0}
    #    the text itself rises while a box still shows (an earlier paste in flight): no restore
    ok, pb, _, _ = run([hits("Search"), hits("Search"), hits(chip, box), hits(chip, box)],
                       frame_changes=True)
    assert ok is True and pb.data == chip.encode()
    assert verify.probe_count("pro", hits(box)) == 0
    assert verify.probe_count("pro", hits("pro", box)) == 1
    #    the box read as two hits: its words still never count as the text
    assert verify.probe_count("pro", hits("Pasting", "from “M5pro”…")) == 0
    assert verify.probe_count("pro", hits("pro", "Pasting", "from “M5pro”…")) == 1
    # the probe helpers
    assert verify.text_probe("X") is None and verify.text_probe("ab") == "ab"
    assert verify.probe_count("hello", hits("say hello", "hello")) == 2
    assert verify.probe_count("X", hits("X")) is None


def test_paste_hud_probe():
    """The phone's "Pasting from …" progress box is recognized in one OCR hit
    (any case, spacing or quotes around the Mac's name), or (0.2.7) split over
    two consecutive hits; nothing else counts."""
    from imctl import verify
    from imctl.vision import OCRHit

    def hits(*texts):
        return [OCRHit(text=t, nx=0.5, ny=0.4 + i * 0.05, confidence=0.9) for i, t in enumerate(texts)]

    assert verify.shows_paste_hud(hits("Pasting from “M5pro”..."))
    assert verify.shows_paste_hud(hits("Suggestions", "PASTING  FROM M5pro…", "Cancel"))
    assert verify.shows_paste_hud(["Pasting from x"])  # plain strings work too
    assert not verify.shows_paste_hud(hits("Cut", "Copy", "Paste", "noracu test 123"))
    # 0.2.7: a box OCR split over two consecutive hits still counts (fail-closed);
    # hits further apart are never joined
    assert verify.shows_paste_hud(hits("Pasting", "from M5pro"))
    assert not verify.shows_paste_hud(hits("Pasting", "Cancel", "from M5pro"))
    assert not verify.shows_paste_hud([])


def test_open_budget_spent_before_typing():
    """With the budget already spent, open_app neither clears nor types."""
    from imctl.gestures import open_app

    t = [100.0]
    calls = []
    res = open_app("Shopee", spotlight_open=True, read_screen=lambda **kw: [],
                   luma=lambda: b"\x00" * 10, sleep=lambda s: None,
                   tap=lambda x, y: calls.append("tap"),
                   home=lambda: calls.append("home") or True,
                   clear_text=lambda: calls.append("clear"),
                   type_text=lambda text: calls.append("type") or True,
                   clock=lambda: t[0], deadline_s=-1.0)
    assert res == "deadline" and calls == ["home"]
    # the caller learns whether the trip back to the Home Screen worked
    for went_home in (True, False):
        rep = {}
        res = open_app("Shopee", spotlight_open=True, read_screen=lambda **kw: [],
                       luma=lambda: b"\x00" * 10, sleep=lambda s: None,
                       tap=lambda x, y: None, home=lambda: went_home,
                       clear_text=lambda: None, type_text=lambda text: True,
                       clock=lambda: t[0], deadline_s=-1.0, report=rep)
        assert res == "deadline" and rep == {"home": went_home}


def test_open_app_keeps_the_clipboard():
    """open_app's paste never gives the clipboard back (type_text restore=False)."""
    from imctl import gestures

    seen = {}
    real = gestures.inp.type_text
    try:
        gestures.inp.type_text = lambda text, **kw: seen.update(kw) or True
        res = gestures.open_app("Shopee", spotlight_open=True, read_screen=lambda **kw: [],
                                luma=lambda: b"\x00" * 10, sleep=lambda s: None,
                                tap=lambda x, y: None, home=lambda: True,
                                clear_text=lambda: None, deadline_s=None)
    finally:
        gestures.inp.type_text = real
    assert res == "not_typed" and seen.get("restore") is False  # the field never showed it


def test_home_via_menu_uses_short_timeouts():
    """The tidy-up Home bounds every osascript run — bringing the mirror to the front
    included — to TIDY_OSASCRIPT_TIMEOUT_S, and a frontmost check that times out falls
    through to the menu click instead of raising."""
    import subprocess

    from imctl import gestures

    seen = []
    real = (gestures._run_osascript, gestures.ensure_frontmost, gestures._view_menu_shortcut,
            gestures.inp._cmd_chord)
    try:
        def fake(script, args=None, timeout=10):
            seen.append(timeout)
            raise gestures.GestureError("no menu")
        gestures._run_osascript = fake
        gestures.ensure_frontmost = lambda timeout=10: seen.append(timeout)
        assert gestures.home_via_menu() is False
        assert len(seen) == 3  # shortcut read, frontmost, menu click
        assert all(x == gestures.TIDY_OSASCRIPT_TIMEOUT_S for x in seen)
        assert gestures.TIDY_OSASCRIPT_TIMEOUT_S <= 4.0

        front = []

        def flaky_front(timeout=10):
            front.append(timeout)
            if len(front) == 1:
                raise subprocess.TimeoutExpired(cmd="osascript", timeout=timeout)

        def no_chord(keycode):
            raise AssertionError("no chord after a failed frontmost check")
        gestures._view_menu_shortcut = lambda item, timeout=10: ("1", 0)
        gestures.inp._cmd_chord = no_chord
        gestures.ensure_frontmost = flaky_front
        gestures._run_osascript = lambda script, args=None, timeout=10: ""
        assert gestures.home_via_menu() is True
        assert front == [gestures.TIDY_OSASCRIPT_TIMEOUT_S] * 2
    finally:
        (gestures._run_osascript, gestures.ensure_frontmost, gestures._view_menu_shortcut,
         gestures.inp._cmd_chord) = real


def test_no_top_hit_message_with_custom_labels():
    """With NORACU_TOPHIT_LABELS set, the message names those labels."""
    import argparse
    import contextlib
    import io
    import os
    from types import SimpleNamespace

    from imctl import cli

    saved_env = os.environ.get("NORACU_TOPHIT_LABELS")
    real_live, real_gestures = cli._require_live, cli.gestures
    try:
        os.environ["NORACU_TOPHIT_LABELS"] = "最佳搜索结果"
        cli._require_live = lambda: None
        cli.gestures = SimpleNamespace(open_spotlight_checked=lambda: True,
                                       open_app=lambda name, spotlight_open=True, **kw: "no_top_hit",
                                       TOP_HIT_LABELS=("最佳搜索结果",),
                                       home_via_menu=lambda: True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_open(argparse.Namespace(app="拼多多")) == 1
        assert "'最佳搜索结果'" in out.getvalue() and "not set to English" not in out.getvalue()
    finally:
        if saved_env is None:
            os.environ.pop("NORACU_TOPHIT_LABELS", None)
        else:
            os.environ["NORACU_TOPHIT_LABELS"] = saved_env
        cli._require_live, cli.gestures = real_live, real_gestures


def test_type_text_restores_every_clipboard_item():
    """The user's clipboard goes back whole (every item and type);
    a concealed or transient item is never copied — the clipboard is
    cleared instead; Universal Clipboard content is not read and the
    clipboard keeps the typed text. Restores still need the on-screen
    evidence (injected here as ocr_check → True)."""
    import imctl.input as input_module
    from imctl.input import type_text

    class Item:
        def __init__(self, rec):
            self.rec = dict(rec)

        def types(self):
            return list(self.rec)

        def dataForType_(self, t):
            return self.rec.get(t)

        def setData_forType_(self, d, t):
            self.rec[t] = d

    class RichPasteboard:
        """Item-level fake of NSPasteboard: types() is the first item's."""

        def __init__(self, items, extra_types=()):
            self.items = [Item(r) for r in items]
            self.extra = list(extra_types)
            self.count = 7
            self.reads = 0

        def types(self):
            first = self.items[0].types() if self.items else []
            return first + self.extra

        def pasteboardItems(self):
            self.reads += 1
            return list(self.items)

        def dataForType_(self, t):
            return self.items[0].rec.get(t) if self.items else None

        def changeCount(self):
            return self.count

        def clearContents(self):
            self.count += 1
            self.items, self.extra = [], []

        def setString_forType_(self, s, t):
            self.items = [Item({t: s.encode()})]

        def setData_forType_(self, d, t):
            self.items = [Item({t: d})]

        def writeObjects_(self, objs):
            self.items = list(objs)
            return True

    def drive(pb):
        now = [1000.0]

        def chord(keycode, before_key=None):
            if before_key is not None:
                before_key()

        def sleep(s):
            now[0] += s

        def before_check():
            return lambda: True

        return type_text("hi there", pasteboard=pb, chord=chord, before_check=before_check,
                         ocr_check=lambda: True, hud_check=lambda: False,
                         sleep=sleep, clock=lambda: now[0])

    real_frontmost, real_new_item = input_module.ensure_frontmost, input_module._new_item
    input_module.ensure_frontmost = lambda: None
    input_module._new_item = lambda: Item({})
    try:
        # two items with several types each: all of it comes back
        orig = [{"public.utf8-plain-text": b"a", "public.html": b"<b>a</b>"}, {"public.file-url": b"file:///x"}]
        pb = RichPasteboard(orig)
        assert drive(pb) is True
        assert [i.rec for i in pb.items] == orig

        # a password manager's concealed item: never copied, cleared afterwards
        pb = RichPasteboard([{"public.utf8-plain-text": b"s3cret", "org.nspasteboard.ConcealedType": b""}])
        assert drive(pb) is True
        assert pb.items == []  # its items' types were read (to find the mark), never their data

        # A concealed mark on the SECOND item (types() shows only the first item's)
        pb = RichPasteboard([{"public.utf8-plain-text": b"x"}, {"public.utf8-plain-text": b"s3cret", "org.nspasteboard.ConcealedType": b""}])
        assert drive(pb) is True
        assert pb.items == []

        # Universal Clipboard: not read, and the clipboard keeps the typed text
        pb = RichPasteboard([{"public.utf8-plain-text": b"from phone"}], extra_types=["com.apple.is-remote-clipboard"])
        assert drive(pb) is True
        assert pb.reads == 0
        assert [i.rec for i in pb.items] == [{"public.utf8-plain-text": b"hi there"}]

        # A copy that lands while the clipboard is being saved is not overwritten
        class RacingPasteboard(RichPasteboard):
            def pasteboardItems(self):
                self.count += 1  # another app writes during the save
                return super().pasteboardItems()

        from imctl.input import ClipboardChanged
        pb = RacingPasteboard([{"public.utf8-plain-text": b"theirs"}])
        try:
            drive(pb)
            raise AssertionError("expected ClipboardChanged")
        except ClipboardChanged:
            pass
        assert [i.rec for i in pb.items] == [{"public.utf8-plain-text": b"theirs"}]
    finally:
        input_module.ensure_frontmost, input_module._new_item = real_frontmost, real_new_item


def test_iphone_gates_t06():
    """Fail-closed _require_live without needless focus theft,
    _cmd_home / _cmd_app_switcher gated by _require_live, app_switcher + input
    down/up release in finally:, and `--` before free-text CLI positionals."""
    import contextlib
    import io
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl import cli, gestures, window
    from imctl.input import (
        FocusLost, _VK_COMMAND, _VK_DELETE, _VK_RETURN, _VK_V,
        _cmd_chord, clear_text, kCGEventLeftMouseDown, kCGEventLeftMouseDragged,
        kCGEventLeftMouseUp, long_press, press_key, swipe, tap,
    )
    from imctl.window import WindowBounds, WindowError

    saved = {}

    def patch(mod, name, value):
        if (mod, name) not in saved:
            saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    try:
        # ── 1. _require_live ──
        fronts, sleeps, overlays = [], [], []
        patch(cli, "_is_front", lambda: True)  # the re-probe after a Space switch is tested separately
        patch(cli, "_bring_front", lambda: fronts.append(1))
        patch(cli, "sleep", lambda s: sleeps.append(s))
        patch(cli, "get_overlay", lambda: overlays.pop(0))

        # live False → 3 and _bring_front never called
        overlays[:] = [{"live": False, "overlay": "Connection Paused", "buttons": 1}]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._require_live() == 3
        assert fronts == [] and sleeps == []
        assert "mirror_not_live: Connection Paused" in err.getvalue()

        # live True → None and _bring_front called
        overlays[:] = [{"live": True, "overlay": None, "buttons": 0}]
        assert cli._require_live() is None
        assert fronts == [1] and sleeps == []

        # None then True → _bring_front, sleep 0.4 s, probe again → None
        fronts.clear(); sleeps.clear()
        overlays[:] = [
            {"live": None, "overlay": None, "buttons": 0},
            {"live": True, "overlay": None, "buttons": 0},
        ]
        assert cli._require_live() is None
        assert fronts == [1] and sleeps == [0.4] and overlays == []

        # None then False → 3 with mirror_not_live
        fronts.clear(); sleeps.clear()
        overlays[:] = [
            {"live": None, "overlay": None, "buttons": 0},
            {"live": False, "overlay": "iPhone in Use", "buttons": 0},
        ]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._require_live() == 3
        assert fronts == [1] and sleeps == [0.4]
        assert "mirror_not_live: iPhone in Use" in err.getvalue()

        # None then None → 3 with mirror_state_unknown on stderr
        fronts.clear(); sleeps.clear()
        overlays[:] = [
            {"live": None, "overlay": None, "buttons": 0},
            {"live": None, "overlay": None, "buttons": 0},
        ]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._require_live() == 3
        assert fronts == [1] and sleeps == [0.4]
        assert err.getvalue().strip().startswith("mirror_state_unknown:")
        assert "nothing was sent; call phone_status" in err.getvalue()

        # not running / no window at all → mirror_not_live without _bring_front
        for reason in ("not_running", "no_window"):
            fronts.clear(); sleeps.clear()
            overlays[:] = [{"live": None, "overlay": None, "buttons": 0, "reason": reason}]
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert cli._require_live() == 3
            assert fronts == [] and sleeps == []
            assert (err.getvalue().strip()
                    == "mirror_not_live: iPhone Mirroring is not running — call phone_launch first")

        # overlay_snapshot marks not_running / no_window only when no window exists anywhere
        patch(window, "_run_osascript", lambda *a, **k: (_ for _ in ()).throw(WindowError("no proc")))
        patch(window, "is_running", lambda: False)
        assert window.overlay_snapshot()[0].get("reason") == "not_running"
        patch(window, "is_running", lambda: True)
        assert "reason" not in window.overlay_snapshot()[0]
        patch(window, "_run_osascript", lambda *a, **k: "NO_WINDOW")
        patch(window, "get_window_info", lambda: None)
        assert window.overlay_snapshot()[0].get("reason") == "no_window"
        patch(window, "get_window_info", lambda: {"id": 9, "onscreen": False})
        assert "reason" not in window.overlay_snapshot()[0]

        # ── 2. _cmd_home & _cmd_app_switcher call _require_live() first ──
        gest_calls = []
        patch(cli, "gestures", SimpleNamespace(
            home=lambda: gest_calls.append("home"),
            app_switcher=lambda: gest_calls.append("app-switcher"),
        ))
        overlays[:] = [{"live": False, "overlay": "Connection Paused", "buttons": 1}]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_home(None) == 3
        assert gest_calls == []

        overlays[:] = [{"live": False, "overlay": "Connection Paused", "buttons": 1}]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_app_switcher(None) == 3
        assert gest_calls == []

        overlays[:] = [{"live": True, "overlay": None, "buttons": 0}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_app_switcher(None) == 0
        assert gest_calls == ["app-switcher"]
        assert "sent" in out.getvalue() and "opened" not in out.getvalue()
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)
        saved.clear()

    # ── 3. gestures.app_switcher + input down/up finally: release audit ──
    bounds = WindowBounds(0, 0, 100, 100)
    kinds = []
    focus = [True]
    drag_count = [0]
    fail_on_drag = [None]

    def fake_post(_tap, event):
        kind = event[0]
        kinds.append(kind)
        if kind == kCGEventLeftMouseDragged:
            drag_count[0] += 1
            if fail_on_drag[0] is not None and drag_count[0] == fail_on_drag[0]:
                raise RuntimeError("boom on 3rd drag")

    try:
        patch(gestures, "ensure_frontmost", lambda: None)
        patch(gestures, "get_bounds", lambda: bounds)
        patch(gestures, "time", SimpleNamespace(sleep=lambda _s: None))
        patch(input_module, "ensure_frontmost", lambda: None)
        patch(input_module, "get_bounds", lambda: bounds)
        patch(input_module, "_focus_check", lambda: focus[0])
        patch(input_module, "_source", lambda: "src")
        patch(input_module, "CGEventCreateMouseEvent", lambda src, kind, pos, btn: (kind, pos))
        patch(input_module, "CGEventPost", fake_post)
        patch(input_module, "time", SimpleNamespace(sleep=lambda _s: None))

        # CGEventPost raises on the 3rd drag event → mouse-up still posted
        fail_on_drag[0] = 3
        try:
            gestures.app_switcher()
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "3rd drag" in str(exc)
        assert kinds == [
            kCGEventLeftMouseDown,
            kCGEventLeftMouseDragged,
            kCGEventLeftMouseDragged,
            kCGEventLeftMouseDragged,
            kCGEventLeftMouseUp,
        ], kinds

        # _require_focus raising → nothing posted at all
        kinds.clear(); drag_count[0] = 0; fail_on_drag[0] = None
        focus[0] = False
        try:
            gestures.app_switcher()
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
        assert kinds == []

        # SIGTERM (SystemExit) during sleep still posts the matching release event
        focus[0] = True
        recorded = []
        patch(input_module, "CGEventCreateKeyboardEvent", lambda src, code, down: ("kb", code, down))
        patch(input_module, "CGEventSetFlags", lambda event, flags: None)
        patch(input_module, "CGEventPost", lambda _tap, ev: recorded.append(ev))

        def sigterm_sleep(_s):
            raise SystemExit(143)

        patch(input_module, "time", SimpleNamespace(sleep=sigterm_sleep))

        for fn, expected in (
            (lambda: tap(0.5, 0.5), [kCGEventLeftMouseDown, kCGEventLeftMouseUp]),
            (lambda: long_press(0.5, 0.5), [kCGEventLeftMouseDown, kCGEventLeftMouseUp]),
            (lambda: swipe(0.5, 0.8, 0.5, 0.2), [kCGEventLeftMouseDown, kCGEventLeftMouseUp]),
        ):
            recorded.clear()
            try:
                fn()
                raise AssertionError("expected SystemExit")
            except SystemExit:
                pass
            assert [e[0] for e in recorded] == expected, recorded

        recorded.clear()
        try:
            press_key("return")
            raise AssertionError("expected SystemExit")
        except SystemExit:
            pass
        assert recorded == [("kb", _VK_RETURN, True), ("kb", _VK_RETURN, False)]

        # _cmd_chord interrupted after key-down releases both the key and Command
        sleeps_left = [1]

        def stop_on_second_sleep(_s):
            if sleeps_left[0] == 0:
                raise SystemExit(143)
            sleeps_left[0] -= 1

        patch(input_module, "time", SimpleNamespace(sleep=stop_on_second_sleep))
        recorded.clear()
        try:
            _cmd_chord(_VK_V)
            raise AssertionError("expected SystemExit")
        except SystemExit:
            pass
        assert recorded == [
            ("kb", _VK_COMMAND, True),
            ("kb", _VK_V, True),
            ("kb", _VK_V, False),
            ("kb", _VK_COMMAND, False),
        ], recorded

        # clear_text interrupted during Delete hold still releases Delete
        sleeps_left[0] = 4  # 3 sleeps in Cmd+A + 1 sleep between Cmd+A and Delete
        recorded.clear()
        try:
            clear_text()
            raise AssertionError("expected SystemExit")
        except SystemExit:
            pass
        assert recorded[-2:] == [("kb", _VK_DELETE, True), ("kb", _VK_DELETE, False)], recorded
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)
        saved.clear()

    # ── 4. argparse accepts `--` before free-text positionals ──
    p = build_parser()
    a = p.parse_args(["find", "--", "--exact"])
    assert a.text == "--exact" and a.exact is False
    a = p.parse_args(["open", "--", "-DashApp"])
    assert a.app == "-DashApp"
    a = p.parse_args(["key", "--expect", "Home", "--", "return"])
    assert a.expect == "Home" and a.key == "return"
    assert p.parse_args(["longpress", "0.5", "0.5", "1.2"]).duration == 1.2
    assert cli._longpress_duration(p.parse_args(["longpress", "0.5", "0.5", "--duration", "1.5"])) == 1.5



def test_live_recheck_stdin_and_durations():
    """_require_live looks again after a Space switch; "-" reads type/find/open text from stdin;
    an invalid long-press / swipe duration sends no event at all."""
    import io
    import sys as _sys

    from imctl import cli
    import imctl.input as inp

    saved = (cli.get_overlay, cli._bring_front, cli._is_front, cli.sleep)
    try:
        seq = iter([{"live": True, "overlay": None}, {"live": False, "overlay": "Connection Paused"}])
        cli.get_overlay = lambda: next(seq)
        cli._is_front = lambda: False
        cli._bring_front = lambda: None
        cli.sleep = lambda s: None
        assert cli._require_live() == 3  # live before the switch, paused after it → refused

        cli.get_overlay = lambda: {"live": True, "overlay": None}
        cli._is_front = lambda: True
        brought = []
        cli._bring_front = lambda: brought.append(1)
        assert cli._require_live() is None and brought == [1]  # already in front: no second probe needed
    finally:
        cli.get_overlay, cli._bring_front, cli._is_front, cli.sleep = saved

    p = cli.build_parser()
    args = p.parse_args(["type", "--", "-"])
    real_stdin = _sys.stdin
    try:
        _sys.stdin = io.StringIO("s3cret text")
        cli._stdin_values(args)
    finally:
        _sys.stdin = real_stdin
    assert args.text == "s3cret text"

    posted = []
    real = (inp._mouse_event, inp.ensure_frontmost, inp.get_bounds)
    try:
        inp._mouse_event = lambda *a: posted.append(a[0])
        inp.ensure_frontmost = lambda *a, **k: None
        for bad in (-1, float("nan"), float("inf"), 0):
            try:
                inp.long_press(0.5, 0.5, bad)
                raise AssertionError("expected ValueError")
            except ValueError:
                pass
            try:
                inp.swipe(0.5, 0.8, 0.5, 0.2, duration_ms=bad)
                raise AssertionError("expected ValueError")
            except ValueError:
                pass
        assert posted == []
    finally:
        inp._mouse_event, inp.ensure_frontmost, inp.get_bounds = real


def test_duration_before_focus_expect_tokens_and_capture_line():
    """A bad long-press / swipe duration is refused before the mirror is brought forward (exit 2,
    "nothing was sent"); bool is not a duration; an --expect value that starts with "-" survives as one
    --expect=… token; a capture failure while checking --expect says nothing was sent."""
    import io
    import sys as _sys

    from imctl import cli
    import imctl.input as inp

    called = []
    saved = (cli._require_live, cli._require_expect)
    real_err = _sys.stderr
    try:
        cli._require_live = lambda: called.append("live")
        cli._require_expect = lambda a: called.append("expect")
        _sys.stderr = io.StringIO()
        p = cli.build_parser()
        assert cli._cmd_longpress(p.parse_args(["longpress", "0.5", "0.5", "0"])) == 2
        assert cli._cmd_swipe(p.parse_args(["swipe", "0.5", "0.8", "0.5", "0.2", "--ms", "10"])) == 2
        err = _sys.stderr.getvalue()
    finally:
        cli._require_live, cli._require_expect = saved
        _sys.stderr = real_err
    assert called == [] and err.count("invalid_args:") == 2 and "nothing was sent" in err

    try:
        inp._check_duration(True, 0.01, 10, "x")
        raise AssertionError("bool accepted as a duration")
    except ValueError:
        pass

    args = cli.build_parser().parse_args(["key", "--expect=--replace", "--", "return"])
    assert args.expect == "--replace"
    args = cli.build_parser().parse_args(["tap", "0.5", "0.5", "--expect=-h"])
    assert args.expect == "-h"

    def boom():
        raise cli.CaptureError("no pixels")
    real_err = _sys.stderr
    try:
        _sys.stderr = io.StringIO()
        ns = cli.build_parser().parse_args(["tap", "0.5", "0.5", "--expect=Settings"])
        assert cli._require_expect(ns, read_screen=boom, read_sweep=boom) == 7
        line = _sys.stderr.getvalue()
    finally:
        _sys.stderr = real_err
    assert line.startswith("capture_failed:") and "nothing was sent" in line


def test_device_run_frame_diff_alone_is_not_typed():
    """Device run 2026-11-06 (macOS 27.2, iOS 27): type_text confirmed a paste by the frame
    diff alone while the field never got the text. type_text now reports whether OCR saw
    the text; _cmd_type watches for it (multi-character text) or says it cannot read it
    back (one character), and never prints a bare "typed" without a sighting."""
    import argparse
    import contextlib
    import io

    from imctl import cli
    import imctl.input as inp

    # type_text: frame diff fired, OCR did not see the text, no paste box → True, seen False
    class PB:
        def __init__(self):
            self.n = 0
        def changeCount(self):
            return self.n
        def pasteboardItems(self):
            return []
        def types(self):
            return []
        def clearContents(self):
            self.n += 1
        def setString_forType_(self, s, t):
            pass
    real = (inp.ensure_frontmost, inp.save_pasteboard)
    try:
        inp.ensure_frontmost = lambda *a, **k: None
        inp.save_pasteboard = lambda pb: ("remote", None)
        report = {}
        ok = inp.type_text("hello world", pasteboard=PB(), chord=lambda vk, before_key=None: before_key and before_key(),
                           before_check=lambda: (lambda: True), ocr_check=lambda: False, hud_check=lambda: False,
                           sleep=lambda s: None, report=report)
        assert ok is True and report.get("seen") is False
        report = {}
        ok = inp.type_text("hello world", pasteboard=PB(), chord=lambda vk, before_key=None: before_key and before_key(),
                           before_check=lambda: (lambda: True), ocr_check=lambda: True, hud_check=lambda: False,
                           sleep=lambda s: None, report=report)
        assert ok is True and report.get("seen") is True
    finally:
        inp.ensure_frontmost, inp.save_pasteboard = real

    real = (cli._require_live, cli._require_expect, cli.input.type_text, cli._watch_late_paste)
    try:
        cli._require_live = lambda: None
        cli._require_expect = lambda args: None

        def frame_only(text, replace=False, report=None):
            report["count_before"] = 0
            report["seen"] = False
            return True
        cli.input.type_text = frame_only
        watched = []
        cli._watch_late_paste = lambda text, baseline=None, **k: watched.append(baseline) or None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert cli._cmd_type(argparse.Namespace(text="测试文本", replace=True, expect=None)) == 4
        assert watched == [0] and err.getvalue().startswith("type_not_confirmed:")
        cli._watch_late_paste = lambda text, baseline=None, **k: 3.0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_type(argparse.Namespace(text="测试文本", replace=True, expect=None)) == 0
        assert "showed up late" in out.getvalue()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli._cmd_type(argparse.Namespace(text="X", replace=False, expect=None)) == 0
        assert "OCR cannot read this text back" in out.getvalue()
    finally:
        (cli._require_live, cli._require_expect, cli.input.type_text,
         cli._watch_late_paste) = real


def test_page_swipes_start_above_the_dock():
    """A Home Screen page swipe must not start on an icon row.

    iPhone Mirroring delivers a mouse drag as pointer input; one that starts on an app
    icon picks the icon up (device run 2026-11-07: two folders made by page swipes at
    mid-height). Page swipes start in the strip above the Dock and stay level in it.
    """
    from imctl import gestures
    seen = []
    real = gestures.inp.swipe
    try:
        gestures.inp.swipe = lambda fx, fy, tx, ty, duration_ms=300: seen.append((fx, fy, tx, ty))
        gestures.page_left()
        gestures.page_right()
    finally:
        gestures.inp.swipe = real
    assert seen == [(0.9, 0.8, 0.1, 0.8), (0.1, 0.8, 0.9, 0.8)], seen
    assert all(0.78 <= fy <= 0.83 and fy == ty for _, fy, _, ty in seen)



def test_short_text_never_confirmed_by_a_sighting():
    """The word "in" showing up inside a new "Sign in" line is no sighting of the typed text;
    a text of four or more characters at a new spot below the banner strip still is."""
    from imctl import verify
    from imctl.vision import OCRHit
    assert verify.probe_spots("in", [OCRHit(text="Sign in", nx=0.5, ny=0.7, confidence=1.0)]) == []
    assert not verify.has_new_spot([], verify.probe_spots("in", [OCRHit(text="Sign in", nx=0.5, ny=0.7, confidence=1.0)]))
    assert verify.has_new_spot([], verify.probe_spots("hello", [OCRHit(text="hello", nx=0.5, ny=0.7, confidence=1.0)]))
    # Counterexample 2: the text was at (0.50,0.50) before; after, (0.50,0.54) and the banner strip
    before = [(0.50, 0.50)]
    after = verify.probe_spots("payload", [OCRHit(text="payload", nx=0.50, ny=0.54, confidence=1.0),
                                          OCRHit(text="payload", nx=0.50, ny=0.08, confidence=1.0)])
    assert after == [(0.50, 0.54)] and verify.has_new_spot(before, after)  # 0.04 apart: a new spot
    assert not verify.has_new_spot(before, [(0.50, 0.52)])                 # within 0.03: the same spot


def test_keyboard_layout_guard():
    """A ⌘ chord whose ANSI key types another character in the Mac's keyboard
    layout (AZERTY: ⌘A from key code 0 would be ⌘Q; Dvorak: ⌘V from key code 9 would be ⌘K) is
    refused before any event is posted or the clipboard is touched; QWERTY-style layouts and an
    unreadable layout send the chord as before. imctl prints keyboard_layout: … and exits 2."""
    import contextlib
    import io
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl import cli
    from imctl.input import (
        KeyboardLayoutMismatch, _VK_A, _VK_V, _cmd_chord, check_chord_layout, clear_text, type_text,
    )

    AZERTY = {0: "q", 9: "v", 20: '"'}
    DVORAK = {0: "a", 9: "k", 20: "3"}
    QWERTY = {0: "a", 9: "v", 20: "3"}
    layout = [AZERTY]
    events = []
    saved = {}

    def patch(mod, name, value):
        saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, value)

    class TouchLog:
        """A pasteboard that records every call: type_text must not touch it when it refuses."""

        def __init__(self):
            self.calls = []

        def __getattr__(self, name):
            def call(*a, **k):
                self.calls.append(name)
                return 0
            return call

    patch(input_module, "_layout_check", lambda code: layout[0].get(code))
    patch(input_module, "_focus_check", lambda: True)
    patch(input_module, "ensure_frontmost", lambda: events.append("front"))
    patch(input_module, "_source", lambda: "src")
    patch(input_module, "CGEventCreateKeyboardEvent", lambda src, code, down: ("kb", code, down))
    patch(input_module, "CGEventSetFlags", lambda event, flags: None)
    patch(input_module, "CGEventPost", lambda tap, event: events.append(("post", event)))
    patch(input_module, "_key_event", lambda keycode, down, source: events.append(("key", keycode, down)))
    patch(input_module, "time", SimpleNamespace(sleep=lambda s: None))

    def typing(pb, replace):
        return lambda: type_text("hello", replace=replace, pasteboard=pb,
                                 chord=lambda *a, **k: events.append("chord"),
                                 before_check=lambda: (lambda: True), ocr_check=lambda: True,
                                 hud_check=lambda: False, sleep=lambda s: None)

    try:
        # AZERTY: every path that sends ⌘A refuses before anything happens
        pb = TouchLog()
        for call in (lambda: _cmd_chord(_VK_A), clear_text, typing(pb, True)):
            try:
                call()
            except KeyboardLayoutMismatch as exc:
                assert '"q"' in str(exc) and "⌘A" in str(exc) and "nothing was sent" in str(exc), str(exc)
            else:
                raise AssertionError("AZERTY ⌘A was not refused")
        assert events == [] and pb.calls == [], (events, pb.calls)
        check_chord_layout(_VK_V)  # AZERTY keeps V where QWERTY has it

        # Dvorak: ⌘V would arrive as ⌘K — refused before the clipboard is saved or written
        layout[0] = DVORAK
        pb = TouchLog()
        try:
            typing(pb, False)()
        except KeyboardLayoutMismatch as exc:
            assert '"k"' in str(exc) and "⌘V" in str(exc), str(exc)
        else:
            raise AssertionError("Dvorak ⌘V was not refused")
        assert events == [] and pb.calls == [], (events, pb.calls)

        # QWERTY-style layout, and a layout that cannot be read: the chord goes out as before
        for table in (QWERTY, {}):
            layout[0] = table
            events.clear()
            _cmd_chord(_VK_A)
            posts = [e[1] for e in events if isinstance(e, tuple) and e[0] == "post"]
            assert posts == [("kb", 55, True), ("kb", 0, True), ("kb", 0, False), ("kb", 55, False)], posts

        # cli: the refusal is one keyboard_layout line on stderr, exit 2 (the server maps it to not_delivered)
        layout[0] = AZERTY
        patch(cli, "_require_live", lambda: None)
        patch(cli, "_require_expect", lambda args: None)

        def refuse(text, **kw):
            input_module.check_chord_layout(_VK_A)
            raise AssertionError("not refused")

        patch(input_module, "type_text", refuse)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["type", "--replace", "hello"])
        assert rc == 2 and err.getvalue().startswith("keyboard_layout: ") and "nothing was sent" in err.getvalue(), (rc, err.getvalue())
    finally:
        for (mod, name), value in saved.items():
            setattr(mod, name, value)

def test_pointer_goes_back_after_a_gesture():
    """0.2.7 (a shared Mac): the CLI puts the pointer back where it was after a command that moved it —
    only while it is still where noracu's last event left it — and NORACU_USER_IDLE_S=0 turns it off."""
    import contextlib
    import io
    import os
    import time as time_module

    from imctl import cli, pointer

    saved_env = os.environ.get("NORACU_USER_IDLE_S")
    real = (pointer._where, pointer._warp, time_module.sleep)
    at = [(10.0, 20.0)]
    warps = []
    try:
        pointer._where = lambda: at[0]
        pointer._warp = warps.append
        time_module.sleep = lambda s: None

        for raw, on in [(None, True), ("", True), ("2", True), ("0.5", True), ("abc", True), ("-1", True),
                        ("0", False), ("0.0", False), ("00", False)]:
            if raw is None:
                os.environ.pop("NORACU_USER_IDLE_S", None)
            else:
                os.environ["NORACU_USER_IDLE_S"] = raw
            assert pointer.enabled() is on, (raw, on)
        os.environ.pop("NORACU_USER_IDLE_S", None)

        # a tap: the pointer went to the mirror and is still there -> back home
        pointer.remember(); at[0] = (500.0, 600.0); pointer.moved_to(500, 600)
        assert pointer.restore() is True and warps == [(10.0, 20.0)], warps
        # someone moved the mouse after noracu's last event -> left where they put it
        warps.clear(); at[0] = (10.0, 20.0)
        pointer.remember(); pointer.moved_to(500, 600); at[0] = (800.0, 90.0)
        assert pointer.restore() is False and warps == []
        # moved during the 0.1 s wait before the warp -> left where they put it
        at[0] = (10.0, 20.0)
        pointer.remember(); at[0] = (500.0, 600.0); pointer.moved_to(500, 600)
        time_module.sleep = lambda s: at.__setitem__(0, (650.0, 70.0))
        assert pointer.restore() is False and warps == []
        time_module.sleep = lambda s: None
        # a command that posted no mouse event (type, key, ocr) -> nothing to put back
        pointer.remember()
        assert pointer.restore() is False and warps == []
        # turned off -> never warps
        os.environ["NORACU_USER_IDLE_S"] = "0"
        pointer.remember(); at[0] = (500.0, 600.0); pointer.moved_to(500, 600)
        assert pointer.restore() is False and warps == []
        os.environ.pop("NORACU_USER_IDLE_S", None)

        # cli.main restores even when the command fails part way (focus lost mid-gesture)
        at[0] = (10.0, 20.0)

        def gesture_then_focus_lost(args):
            at[0] = (300.0, 300.0)
            pointer.moved_to(300, 300)
            from imctl import input as input_module
            raise input_module.FocusLost("iPhone Mirroring is not the frontmost app")

        status = cli._cmd_status
        try:
            cli._cmd_status = gesture_then_focus_lost  # build_parser() looks the handler up when main runs
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                rc = cli.main(["status"])
        finally:
            cli._cmd_status = status
        assert rc == 6 and warps == [(10.0, 20.0)], (rc, warps)
    finally:
        pointer._where, pointer._warp, time_module.sleep = real
        if saved_env is None:
            os.environ.pop("NORACU_USER_IDLE_S", None)
        else:
            os.environ["NORACU_USER_IDLE_S"] = saved_env



def test_screen_rect_from_alpha():
    # 2026-11-10: the phone screen inside the mirror window is the opaque area of its alpha map
    from imctl.verify import screen_rect_from_alpha
    from imctl.window import WindowError
    w, h = 20, 40
    a = bytearray(w * h)
    for y in range(4, 39):
        for x in range(2, 18):
            a[y * w + x] = 255
    for x, y in ((2, 4), (17, 4), (2, 38), (17, 38)):  # rounded corners do not move the edges
        a[y * w + x] = 0
    assert screen_rect_from_alpha(bytes(a), w, h) == (0.1, 0.1, 0.9, 0.975)
    try:
        screen_rect_from_alpha(bytes(w * h), w, h)
        assert False, "a fully transparent frame must not give a screen"
    except WindowError:
        pass
    try:
        screen_rect_from_alpha(b"\xff" * 10, w, h)
        assert False, "a map of the wrong size must be refused"
    except ValueError:
        pass


def test_clamp_to_rect():
    from imctl.input import clamp_to_rect
    rect = (0.0286, 0.0613, 0.9714, 0.9871)  # device run 2026-11-10
    assert clamp_to_rect(0.5, 0.12, rect) == (0.5, 0.12)  # inside: unchanged
    x, y = clamp_to_rect(0.5, 0.03, rect)  # above the screen: onto its top edge, 0.01 inside
    assert x == 0.5 and abs(y - 0.0713) < 1e-9, (x, y)
    x, y = clamp_to_rect(0.0, 0.995, rect)
    assert abs(x - 0.0386) < 1e-9 and abs(y - 0.9771) < 1e-9, (x, y)
    try:
        clamp_to_rect(0.5, 0.5, (0.4, 0.4, 0.41, 0.9))
        assert False, "a screen narrower than twice the inset must be refused"
    except ValueError:
        pass


def _phone_window(rect=None, rect_error=None, window=(280, 620), rect_file=None):
    """Context manager: swap the live/expect guards, the window record, the edge measurement, the
    remembered-edges file and the gestures. Yields (sent, measured): what would have been sent and
    one item per capture the measurement made."""
    import contextlib
    import os
    import shutil
    import tempfile
    from imctl import cli

    @contextlib.contextmanager
    def swapped():
        sent, measured = [], []
        tmp = None
        path = rect_file
        if path is None:
            tmp = tempfile.mkdtemp(prefix="imctl-rect-")
            path = os.path.join(tmp, "noracu", "phone-screen-rect.json")
        real = (cli._require_live, cli._require_expect, cli._screen_rect, cli._window_info, cli._rect_file,
                cli.input.swipe, cli.input.tap, cli.input.long_press)

        def fake_rect():
            measured.append(1)
            if rect_error is not None:
                raise rect_error
            return rect

        cli._require_live = lambda: None
        cli._require_expect = lambda args, **kw: None
        cli._screen_rect = fake_rect
        cli._window_info = lambda: {"id": 1, "x": 0, "y": 0, "w": window[0], "h": window[1], "onscreen": True}
        cli._rect_file = path
        cli.input.swipe = lambda *a: sent.append(("swipe",) + a)
        cli.input.tap = lambda *a: sent.append(("tap",) + a)
        cli.input.long_press = lambda *a: sent.append(("long_press",) + a)
        try:
            yield sent, measured
        finally:
            (cli._require_live, cli._require_expect, cli._screen_rect, cli._window_info, cli._rect_file,
             cli.input.swipe, cli.input.tap, cli.input.long_press) = real
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)

    return swapped()


def _run_cli(argv):
    """Run one parsed imctl command in this process; returns (exit code, stdout, stderr)."""
    import contextlib
    import io

    out, err = io.StringIO(), io.StringIO()
    args = build_parser().parse_args(argv)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = args.func(args)
    return rc, out.getvalue(), err.getvalue()


def _run_swipe(argv, rect=None, rect_error=None):
    """Run one swipe against a 280x620 window with nothing remembered; sent holds (fx, fy, tx, ty, ms)."""
    with _phone_window(rect, rect_error) as (sent, _measured):
        rc, out, err = _run_cli(argv)
        return rc, [g[1:] for g in sent], out, err


def test_swipe_moves_points_inside_the_phone_screen():
    rect = (0.0286, 0.0613, 0.9714, 0.9871)
    # end above the screen (the 2026-11-10 App Switcher swipe that did nothing): moved and named
    rc, sent, out, _ = _run_swipe(["swipe", "0.5", "0.55", "0.5", "0.03", "--ms", "300"], rect)
    assert rc == 0 and len(sent) == 1, (rc, sent)
    fx, fy, tx, ty, ms = sent[0]
    assert (fx, fy) == (0.5, 0.55) and tx == 0.5 and abs(ty - 0.0713) < 1e-9 and ms == 300, sent
    assert out.startswith("swiped (0.5,0.55) -> (0.5,0.071)") and "moved the end (0.5,0.03)" in out, out
    # both points inside: sent as asked, no note
    rc, sent, out, _ = _run_swipe(["swipe", "0.5", "0.55", "0.5", "0.12"], rect)
    assert rc == 0 and sent[0][:4] == (0.5, 0.55, 0.5, 0.12) and "moved" not in out, (sent, out)
    # both points outside, on different sides: both moved and named
    rc, sent, out, _ = _run_swipe(["swipe", "0.5", "0.999", "0.5", "0.0"], rect)
    assert rc == 0 and "moved the start (0.5,0.999) and end (0.5,0)" in out, out
    # both points on the margin at the same side (a sheet dragged from its grabber past the bottom edge): moved
    # inside they would be one point — a press, not a swipe — so nothing is sent
    rc, sent, out, err = _run_swipe(["swipe", "0.5", "0.999", "0.5", "1.0"], rect)
    assert rc == 2 and sent == [] and out == "" and err.startswith("out_of_screen: the swipe from (0.5,0.999) to (0.5,1) starts or ends on"), (rc, sent, err)
    assert "nothing was sent" in err, err
    # one point on the margin and the other where that one is moved to: one point again — and the refusal
    # does not say that both were on the margin
    rc, sent, _out, err = _run_swipe(["swipe", "0.5", "0.01", "0.5", "0.0713"], rect)
    assert rc == 2 and sent == [] and err.startswith("out_of_screen: the swipe from (0.5,0.01) to (0.5,0.071) starts or ends on"), (rc, sent, err)
    assert "both points" not in err and "a press, not a swipe" in err, err
    # two points almost on top of each other on the margin: moved inside they are one point — refused as
    # well, not sent as a press on the phone screen
    rc, sent, out, err = _run_swipe(["swipe", "0.5", "0.01", "0.5004", "0.01"], rect)
    assert rc == 2 and sent == [] and out == "" and err.startswith("out_of_screen: the swipe from (0.5,0.01) to (0.5,0.01) starts or ends on"), (rc, sent, err)
    # a pull-down from the margin that ends just inside the screen: moved, it is about 2 pt long — iOS would
    # take it as a tap at the top of the app, so it is refused
    rc, sent, out, err = _run_swipe(["swipe", "0.5", "0.01", "0.5", "0.075"], rect)
    assert rc == 2 and sent == [] and out == "" and "a press, not a swipe" in err and "nothing was sent" in err, (rc, sent, err)
    # moved, but still a real swipe (about 18 pt): it goes out, and the line names the moved point
    rc, sent, out, _ = _run_swipe(["swipe", "0.5", "0.01", "0.5", "0.1"], rect)
    assert rc == 0 and len(sent) == 1 and abs(sent[0][1] - 0.0713) < 1e-9 and "moved the start (0.5,0.01)" in out, (rc, sent, out)
    # the same swipe on the phone screen was not moved: it goes out as it was asked
    rc, sent, out, _ = _run_swipe(["swipe", "0.5", "0.5", "0.5004", "0.5"], rect)
    assert rc == 0 and sent[0][:4] == (0.5, 0.5, 0.5004, 0.5) and "moved" not in out, (rc, sent, out)
    # with the edges not known: the same
    rc, sent, _out, err = _run_swipe(["swipe", "0.5", "0.01", "0.5", "0.05"], (0.0, 0.0, 1.0, 1.0))
    assert rc == 2 and sent == [] and err.startswith("out_of_screen: the swipe from (0.5,0.01) to (0.5,0.05) starts or ends on"), (rc, sent, err)
    rc, sent, _out, err = _run_swipe(["swipe", "0.5", "0.01", "0.5004", "0.01"], (0.0, 0.0, 1.0, 1.0))
    assert rc == 2 and sent == [] and err.startswith("out_of_screen: the swipe from"), (rc, sent, err)


def test_swipe_refused_when_the_screen_cannot_be_measured():
    from imctl.window import WindowError
    rc, sent, _, err = _run_swipe(["swipe", "0.5", "0.55", "0.5", "0.12"],
                                  rect_error=WindowError("could not read the mirroring window's image"))
    assert rc == 7 and sent == [] and err.startswith("capture_failed:") and "nothing was sent" in err, (rc, sent, err)


DEVICE_RECT = (0.0286, 0.0613, 0.9714, 0.9871)  # device run 2026-11-10, 280x620 pt window on macOS 27.2


def test_screenrect_trusts_only_a_measurement_with_the_strip_above_the_screen():
    from imctl import screenrect
    assert screenrect.trusted(DEVICE_RECT)
    assert screenrect.trusted((0.0, 0.05, 1.0, 1.0))  # a strip above and no side edges: still told apart
    # the pointer resting on the strip above the screen: the capture reads as the whole window
    assert not screenrect.trusted((0.0, 0.0, 1.0, 1.0))
    assert not screenrect.trusted((0.0286, 0.0, 0.9714, 0.9871))  # side edges but no strip above
    assert not screenrect.trusted((0.0286, 0.4, 0.9714, 0.9871))  # a "strip" taller than a quarter of the window
    assert not screenrect.trusted((0.4, 0.06, 0.6, 0.98))  # a screen narrower than half the window
    for junk in (None, "x", (0.1, 0.1, 0.9), (0.1, 0.1, 0.9, float("nan")), (0.9, 0.06, 0.1, 0.98)):
        assert not screenrect.trusted(junk), junk
    assert screenrect.contains(DEVICE_RECT, 0.5, 0.0613) and screenrect.contains(DEVICE_RECT, 0.9714, 0.9871)
    assert not screenrect.contains(DEVICE_RECT, 0.5, 0.03) and not screenrect.contains(DEVICE_RECT, 0.99, 0.5)
    assert screenrect.key(280.0, 620.4).startswith("280x620@")


def test_screenrect_measures_once_per_window_size_and_remembers():
    import json
    import os
    import tempfile
    from imctl import screenrect

    d = tempfile.mkdtemp(prefix="imctl-rect-")
    path = os.path.join(d, "sub", "phone-screen-rect.json")
    calls = []

    def measure(value=DEVICE_RECT):
        calls.append(1)
        return value

    try:
        # nothing remembered: one capture, then remembered (the folder is made on the way)
        assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=True, now=1000, path=path) == (DEVICE_RECT, "measured")
        assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=True, now=2000, path=path) == (DEVICE_RECT, "remembered")
        assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=False, now=3000, path=path) == (DEVICE_RECT, "remembered")
        assert screenrect.remembered("280x620@27.2", path=path) == DEVICE_RECT and screenrect.remembered("1x1@27.2", path=path) is None
        assert len(calls) == 1, calls
        # another window size, or the same size after a macOS update, is measured for itself
        assert screenrect.resolve("326x720@27.2", measure, retry_untrusted=True, now=3000, path=path)[1] == "measured"
        assert screenrect.resolve("280x620@27.3", measure, retry_untrusted=True, now=3000, path=path)[1] == "measured"
        assert len(calls) == 3, calls
        saved = json.loads(open(path, encoding="utf-8").read())
        assert saved["version"] == 1 and saved["sizes"]["280x620@27.2"] == {"rect": list(DEVICE_RECT), "measured_at": 1000}, saved

        # an untrusted measurement is never remembered as edges
        whole = lambda: measure((0.0, 0.0, 1.0, 1.0))
        assert screenrect.resolve("400x880@27.2", whole, retry_untrusted=True, now=5000, path=path) == (None, "untrusted")
        assert json.loads(open(path, encoding="utf-8").read())["sizes"]["400x880@27.2"] == {"untrusted_at": 5000}
        assert screenrect.remembered("400x880@27.2", path=path) is None
        # a swipe measures again at once; a tap waits out UNTRUSTED_TTL_S first
        n = len(calls)
        assert screenrect.resolve("400x880@27.2", whole, retry_untrusted=False, now=5100, path=path) == (None, "not_measured")
        assert len(calls) == n
        assert screenrect.resolve("400x880@27.2", whole, retry_untrusted=True, now=5100, path=path) == (None, "untrusted")
        assert screenrect.resolve("400x880@27.2", whole, retry_untrusted=False,
                                  now=5100 + screenrect.UNTRUSTED_TTL_S, path=path) == (None, "untrusted")
        assert len(calls) == n + 2, calls
        # a later trusted measurement replaces the untrusted mark
        assert screenrect.resolve("400x880@27.2", measure, retry_untrusted=True, now=9000, path=path) == (DEVICE_RECT, "measured")
        assert screenrect.resolve("400x880@27.2", whole, retry_untrusted=False, now=9001, path=path) == (DEVICE_RECT, "remembered")

        # a file that is not ours, or holds untrustworthy edges, is ignored: measured again and rewritten
        for bad in ("not json", json.dumps({"version": 99, "sizes": {}}), json.dumps([1, 2]),
                    json.dumps({"version": 1, "sizes": {"280x620@27.2": {"rect": [0, 0, 1, 1], "measured_at": 1}}}),
                    json.dumps({"version": 1, "sizes": {"280x620@27.2": "x"}})):
            open(path, "w", encoding="utf-8").write(bad)
            assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=True, now=1, path=path) == (DEVICE_RECT, "measured"), bad
        # a capture failure passes through and leaves the file alone
        before = open(path, encoding="utf-8").read()

        def boom():
            raise RuntimeError("no image")

        try:
            screenrect.resolve("999x999@27.2", boom, retry_untrusted=True, now=1, path=path)
            assert False, "the measurement's own error must reach the caller"
        except RuntimeError:
            pass
        assert open(path, encoding="utf-8").read() == before
        # a file that cannot be written (its folder is a file) only costs the next capture
        blocked = os.path.join(d, "plain-file")
        open(blocked, "w").close()
        nowhere = os.path.join(blocked, "phone-screen-rect.json")
        assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=True, now=1, path=nowhere) == (DEVICE_RECT, "measured")
        assert screenrect.resolve("280x620@27.2", measure, retry_untrusted=True, now=2, path=nowhere) == (DEVICE_RECT, "measured")
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def test_swipe_captures_the_window_once_per_size():
    # 2026-11-10: phone apps treat every capture of the mirror window as a screenshot, so the edges are
    # measured once and remembered, not before each swipe
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="imctl-rect-")
    path = os.path.join(d, "phone-screen-rect.json")
    try:
        with _phone_window(DEVICE_RECT, rect_file=path) as (sent, measured):
            for _ in range(3):
                rc, out, _ = _run_cli(["swipe", "0.5", "0.55", "0.5", "0.03"])
                assert rc == 0 and "moved the end (0.5,0.03)" in out, out
            assert len(measured) == 1 and len(sent) == 3, (measured, sent)
        # the same file serves the next process; a resized window is measured for itself
        with _phone_window(DEVICE_RECT, rect_file=path) as (sent, measured):
            assert _run_cli(["swipe", "0.5", "0.55", "0.5", "0.03"])[0] == 0 and measured == []
        with _phone_window(DEVICE_RECT, window=(326, 720), rect_file=path) as (sent, measured):
            assert _run_cli(["swipe", "0.5", "0.55", "0.5", "0.03"])[0] == 0 and len(measured) == 1
        # remembered edges need no capture, so a window whose image cannot be read still swipes
        from imctl.window import WindowError
        with _phone_window(rect_error=WindowError("no image"), rect_file=path) as (sent, measured):
            rc, out, _ = _run_cli(["swipe", "0.5", "0.55", "0.5", "0.03"])
            assert rc == 0 and measured == [] and len(sent) == 1 and "moved the end" in out, (rc, out)
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def test_swipe_keeps_clear_of_the_possible_margin_when_the_edges_cannot_be_trusted():
    # the pointer resting on the strip above the screen: the capture reads as the whole window
    with _phone_window((0.0, 0.0, 1.0, 1.0)) as (sent, measured):
        rc, out, _ = _run_cli(["swipe", "0.5", "0.55", "0.5", "0.03", "--ms", "300"])
        assert rc == 0 and sent == [("swipe", 0.5, 0.55, 0.5, 0.08, 300)], (rc, sent)
        assert out.startswith("swiped (0.5,0.55) -> (0.5,0.08) (the phone screen's edges are not known"), out
        assert "moved the end (0.5,0.03) clear of where the window's margin may be, into x 0.043-0.957 y 0.080-0.980" in out, out
        assert "iOS cancels a drag" in out, out
        # not remembered: the next swipe measures again; points already clear of the band go as asked
        rc, out, _ = _run_cli(["swipe", "0.5", "0.55", "0.5", "0.12"])
        assert len(measured) == 2 and sent[1][1:5] == (0.5, 0.55, 0.5, 0.12), (measured, sent)
        assert "both points are clear of where the window's margin may be" in out and "moved" not in out, out
        # a start on the left band and an end below the bottom one: both moved
        _run_cli(["swipe", "0.01", "0.5", "0.5", "0.999"])
        assert abs(sent[2][1] - 12 / 280) < 1e-9 and sent[2][2] == 0.5 and sent[2][3] == 0.5 and abs(sent[2][4] - 0.98) < 1e-9, sent[2]


def test_tap_and_long_press_on_the_window_margin_are_refused():
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="imctl-rect-")
    path = os.path.join(d, "phone-screen-rect.json")
    try:
        with _phone_window(DEVICE_RECT, rect_file=path) as (sent, measured):
            # the strip above the screen holds the window's own controls
            rc, out, err = _run_cli(["tap", "0.5", "0.03"])
            assert rc == 2 and sent == [] and out == "", (rc, sent, out)
            assert err.startswith("out_of_screen: (0.5,0.03) is on the iPhone Mirroring window's margin"), err
            assert "x 0.029-0.971, y 0.061-0.987" in err and err.rstrip().endswith("nothing was sent"), err
            # the thin edge on the left, by long press; the refusal comes before the --expect capture
            from imctl import cli
            expect_checks = []
            cli._require_expect = lambda args, **kw: expect_checks.append(1)
            rc, _, err = _run_cli(["longpress", "0.01", "0.5", "--duration", "1", "--expect", "Anything"])
            assert rc == 2 and sent == [] and err.startswith("out_of_screen: (0.01,0.5)"), (rc, sent, err)
            assert expect_checks == [], "the screen must not be captured for --expect once the point is refused"
            # on the phone screen, edge included: sent as before
            assert _run_cli(["tap", "0.5", "0.0613"])[0] == 0 and _run_cli(["longpress", "0.5", "0.5", "--duration", "1"])[0] == 0
            assert sent == [("tap", 0.5, 0.0613), ("long_press", 0.5, 0.5, 1.0)], sent
            assert len(measured) == 1, measured  # four commands, one capture
            # once the edges are remembered, a refused point never brings the mirror forward
            brought = []
            cli._require_live = lambda: brought.append(1)
            assert _run_cli(["tap", "0.99", "0.5"])[0] == 2 and _run_cli(["longpress", "0.5", "0.999"])[0] == 2
            assert brought == [] and len(measured) == 1, (brought, measured)
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)

    # edges that cannot be trusted: a point where the margin may be is refused — after one more look each time —
    # and a point well inside goes out without another capture
    with _phone_window((0.0, 0.0, 1.0, 1.0)) as (sent, measured):
        for _ in range(3):
            rc, _out, err = _run_cli(["tap", "0.5", "0.03"])
            assert rc == 2 and err.startswith("out_of_screen: (0.5,0.03) may be on the iPhone Mirroring window's margin"), (rc, err)
            assert "x 0.043-0.957, y 0.080-0.980" in err and "nothing was sent" in err and "no strip above the screen" in err, err
        assert sent == [] and len(measured) == 3, (sent, measured)
        for _ in range(3):
            rc, out, _err = _run_cli(["tap", "0.5", "0.5"])
            assert rc == 0 and out.startswith("tapped (0.5, 0.5) — the phone screen's edges are not known"), (rc, out)
        assert len(sent) == 3 and len(measured) == 3, (sent, measured)
        rc, _out, err = _run_cli(["longpress", "0.99", "0.5", "--duration", "1"])
        assert rc == 2 and len(sent) == 3 and err.startswith("out_of_screen: (0.99,0.5) may be"), (rc, sent, err)
    # a window whose image cannot be read, nothing remembered: nothing says where the phone screen is — refused
    # with capture_failed wherever the point is, as a swipe is
    from imctl.window import WindowError
    with _phone_window(rect_error=WindowError("no image")) as (sent, _measured):
        for argv in (["tap", "0.5", "0.03"], ["tap", "0.5", "0.5"], ["longpress", "0.5", "0.5", "--duration", "1"]):
            rc, out, err = _run_cli(argv)
            assert rc == 7 and sent == [] and out == "" and err.startswith("capture_failed:") and "nothing was sent" in err, (argv, rc, sent, err)
    # no window record once the mirror is live: nothing says where the phone screen is, and without the window's
    # size the bands cannot be measured — capture_failed, nothing sent, nothing captured
    from imctl import cli
    with _phone_window(DEVICE_RECT) as (sent, measured):
        cli._window_info = lambda: None
        for argv in (["longpress", "0.5", "0.03", "--duration", "1"], ["tap", "0.5", "0.5"], ["swipe", "0.5", "0.6", "0.5", "0.4"]):
            rc, out, err = _run_cli(argv)
            assert rc == 7 and sent == [] and measured == [] and out == "", (argv, rc, sent, measured, out)
            assert err.startswith("capture_failed:") and "nothing was sent" in err, (argv, err)
    # a swipe whose window is there for the measurement — which cannot be trusted — and has no record right after
    with _phone_window((0.0, 0.0, 1.0, 1.0)) as (sent, measured):
        seen = [cli._window_info(), None]
        cli._window_info = lambda: seen.pop(0)
        rc, out, err = _run_cli(["swipe", "0.5", "0.6", "0.5", "0.4"])
        assert rc == 7 and sent == [] and len(measured) == 1 and out == "" and err.startswith("capture_failed:"), (rc, sent, measured, err)
    # the doubt does not outlast a clean look: untrusted once, then the pointer is out of the way
    looks = [(0.0, 0.0, 1.0, 1.0), DEVICE_RECT]
    with _phone_window(DEVICE_RECT) as (sent, measured):
        cli._screen_rect = lambda: (measured.append(1), looks.pop(0))[1]
        assert _run_cli(["tap", "0.5", "0.07"])[0] == 2   # edges not known: 0.07 is inside the band at the top
        rc, out, _err = _run_cli(["tap", "0.5", "0.07"])   # measured again and trusted: 0.07 is on the screen (it starts at 0.0613)
        assert rc == 0 and out.strip() == "tapped (0.5, 0.07)", (rc, out)   # edges known: no note
        assert sent == [("tap", 0.5, 0.07)] and len(measured) == 2 and looks == [], (sent, measured, looks)


def test_screenrect_fallback_band():
    from imctl import screenrect
    assert screenrect.fallback() == (0.04, 0.08, 0.96, 0.98)
    x0, y0, x1, y1 = screenrect.fallback(280, 620)
    assert abs(x0 - 12 / 280) < 1e-9 and y0 == 0.08 and abs(x1 - (1 - 12 / 280)) < 1e-9 and y1 == 0.98
    # wider than the one measured margin on every side
    assert x0 > DEVICE_RECT[0] and y0 > DEVICE_RECT[1] and x1 < DEVICE_RECT[2] and y1 < DEVICE_RECT[3]
    # a small window: the bands are counted in points and are never made thinner to fit — the top band stays
    # above the 38 pt of controls that were measured …
    for w, h in ((200, 400), (140, 300), (100, 150)):
        x0, y0, _x1, _y1 = screenrect.fallback(w, h)
        assert abs(y0 - max(0.08, 48 / h)) < 1e-9 and y0 * h >= 48 - 1e-9 and abs(x0 - max(0.04, 12 / w)) < 1e-9, (w, h, y0)
    # … and a window too small to have a part clear of its margin has none: everything is refused there
    assert screenrect.fallback(10, 10) is None and screenrect.fallback(23, 400) is None and screenrect.fallback(280, 59) is None
    with _phone_window((0.0, 0.0, 1.0, 1.0), window=(20, 40)) as (sent, _measured):
        rc, _out, err = _run_cli(["tap", "0.5", "0.5"])
        assert rc == 2 and sent == [] and "too small" in err and "nothing was sent" in err, (rc, sent, err)
        rc, _out, err = _run_cli(["swipe", "0.5", "0.4", "0.5", "0.6"])
        assert rc == 2 and sent == [] and "too small" in err, (rc, sent, err)
    for bad in (None, 0, -5, float("nan"), "x"):
        assert screenrect.fallback(bad, bad) == (0.04, 0.08, 0.96, 0.98), bad


def test_open_app_min_confidence():
    """phone_open reports the confidence of the label it taps; NORACU_OCR_MIN_CONFIDENCE
    (opt-in) keeps it from tapping a label read below that. Fully injected — no phone."""
    import contextlib
    import io
    from types import SimpleNamespace

    from imctl import cli, gestures
    from imctl.gestures import OPEN_MIN_DIFF, _min_confidence, open_app
    from imctl.vision import OCRHit

    # the env value: only a number above 0 and at most 1 turns the minimum on
    for raw in (None, "", "  "):
        assert _min_confidence(raw) == (None, None), raw
    for raw in ("abc", "0", "-0.5", "1.5", "nan", "inf", "90"):
        assert _min_confidence(raw) == (None, raw), raw   # set, and not usable: phone_open refuses (below)
    assert _min_confidence("0.5") == (0.5, None) and _min_confidence(" 1 ") == (1.0, None)

    def frame(total_diff, size=100):
        q, r = divmod(total_diff, size)
        return bytes([q + 1] * r + [q] * (size - r))

    ZEROS = b"\x00" * 100
    OPENED = frame(round(OPEN_MIN_DIFF * 100))
    UNCHANGED = frame(round(OPEN_MIN_DIFF * 100) - 1)
    HEADER = OCRHit(text="Top Hit", nx=0.18, ny=0.16, confidence=1.0)
    LABEL_AT = (0.18, 0.27)

    def card(confidence):
        return [HEADER, OCRHit(text="X", nx=0.18, ny=0.27, confidence=confidence)]

    def run(screens, lumas):
        screens, lumas = list(screens), list(lumas)
        taps, homes, typed, rep = [], [], [], {}
        result = open_app(
            "X", spotlight_open=True, read_screen=lambda **kw: screens.pop(0),
            luma=lambda: lumas.pop(0), sleep=lambda s: None,
            tap=lambda nx, ny: taps.append((nx, ny)),
            home=lambda: homes.append(1) or True,
            clear_text=lambda: None, type_text=typed.append, report=rep)
        assert screens == [] and lumas == [], (screens, lumas)  # every scripted read was used
        return result, taps, homes, rep

    saved = gestures.OCR_MIN_CONFIDENCE
    try:
        # off (the default): a label read with a low confidence is tapped as before; the report has it
        gestures.OCR_MIN_CONFIDENCE = None
        res, taps, homes, rep = run([card(0.3), card(0.3), []], [ZEROS, OPENED])
        assert res == "opened" and taps == [LABEL_AT] and homes == []
        assert rep == {"confidence": 0.3, "min_confidence": None}, rep

        gestures.OCR_MIN_CONFIDENCE = 0.5
        # below the minimum: nothing tapped, back on the Home Screen
        res, taps, homes, rep = run([card(0.3), card(0.3)], [])
        assert res == "low_confidence" and taps == [] and homes == [1]
        assert rep == {"confidence": 0.3, "min_confidence": 0.5, "home": True}, rep
        # exactly the minimum counts as enough
        res, taps, homes, rep = run([card(0.5), card(0.5), []], [ZEROS, OPENED])
        assert res == "opened" and taps == [LABEL_AT] and rep["confidence"] == 0.5
        # a confidence that is not a number counts as below
        res, taps, homes, rep = run([card(float("nan")), card(float("nan"))], [])
        assert res == "low_confidence" and taps == [] and homes == [1]
        # the label tap did nothing and the read after it shows the label below the minimum:
        # no second tap (the icon above the label)
        res, taps, homes, rep = run([card(0.9), card(0.9), card(0.3)], [ZEROS, UNCHANGED])
        assert res == "not_confirmed" and taps == [LABEL_AT] and homes == [1]
        assert rep["confidence"] == 0.9, rep
        # … and at or above it: the second tap goes out, and the report names that read
        res, taps, homes, rep = run([card(0.9), card(0.9), card(0.6), []],
                                    [ZEROS, UNCHANGED, ZEROS, OPENED])
        assert res == "opened" and len(taps) == 2 and taps[0] == LABEL_AT
        assert rep["confidence"] == 0.6, rep
    finally:
        gestures.OCR_MIN_CONFIDENCE = saved

    # ── CLI lines ──
    p = build_parser()
    real_live, real_gestures = cli._require_live, cli.gestures
    cli._require_live = lambda: None
    try:
        def lines(result, **rep):
            cli.gestures = SimpleNamespace(
                open_spotlight_checked=lambda: True,
                open_app=lambda name, spotlight_open=True, report=None, **kw:
                    report.update(home=True, **rep) or result)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli._cmd_open(p.parse_args(["open", "X"]))
            return code, out.getvalue().strip(), err.getvalue().strip()

        assert lines("opened") == (0, "opened 'X'", "")
        assert lines("opened", confidence=0.9, min_confidence=None) == (
            0, "opened 'X' (label read with confidence 0.90)", "")
        assert lines("opened", confidence=0.9, min_confidence=0.5) == (
            0, "opened 'X' (label read with confidence 0.90; minimum 0.50)", "")
        assert lines("low_confidence", confidence=0.3, min_confidence=0.5) == (
            4, "", "open_not_confirmed: Spotlight showed 'X' but the label was read with "
                   "confidence 0.30, below NORACU_OCR_MIN_CONFIDENCE=0.50, so nothing was "
                   "tapped; back on the Home Screen")
        assert lines("not_confirmed", confidence=0.9, min_confidence=None) == (
            4, "", "open_not_confirmed: tapped 'X' in Spotlight (label read with confidence "
                   "0.90) but the app did not open; back on the Home Screen")
        # a minimum that is set and cannot be read: refused before the mirror is touched
        touched = []
        cli._require_live = lambda: touched.append("live")
        cli.gestures = SimpleNamespace(OCR_MIN_CONFIDENCE_PROBLEM="90",
                                       open_spotlight_checked=lambda: touched.append("spotlight") or True,
                                       open_app=lambda *a, **kw: touched.append("open") or "opened")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli._cmd_open(p.parse_args(["open", "X"]))
        assert code == 2 and touched == [] and out.getvalue() == "", (code, touched, out.getvalue())
        assert err.getvalue().startswith("invalid_args: NORACU_OCR_MIN_CONFIDENCE is set to '90'") and "nothing was sent" in err.getvalue(), err.getvalue()
    finally:
        cli._require_live, cli.gestures = real_live, real_gestures


def test_screenrect_save_survives_null_times():
    """More remembered sizes than are kept, one of them with a time that is null: the oldest are dropped
    and the file is written — it used to raise TypeError, which ended the input command."""
    import json
    import os
    import shutil
    import tempfile
    from imctl import screenrect

    d = tempfile.mkdtemp(prefix="imctl-rect-null-")
    try:
        p = os.path.join(d, "rect.json")
        sizes = {f"{i}x{i}": {"measured_at": float(i), "untrusted_at": 0} for i in range(screenrect.MAX_SIZES + 1)}
        sizes["0x0"]["measured_at"] = None
        sizes["1x1"]["untrusted_at"] = None
        screenrect._save(p, sizes)
        with open(p, encoding="utf-8") as f:
            kept = json.load(f)["sizes"]
        assert len(kept) == screenrect.MAX_SIZES and "0x0" not in kept and "1x1" in kept, sorted(kept)
    finally:
        shutil.rmtree(d, True)


def test_key_event_carries_no_modifier():
    """A key imctl presses by itself carries no modifier, whatever is held on the Mac's keyboard: the
    flags are set to none before the event is posted."""
    from imctl import input as input_module

    calls = []
    saved = {n: getattr(input_module, n) for n in ("CGEventCreateKeyboardEvent", "CGEventSetFlags", "CGEventPost")}
    input_module.CGEventCreateKeyboardEvent = lambda src, code, down: ("kb", code, down)
    input_module.CGEventSetFlags = lambda event, flags: calls.append(("flags", event, flags))
    input_module.CGEventPost = lambda tap, event: calls.append(("post", event))
    try:
        input_module._key_event(51, True, "src")
    finally:
        for n, v in saved.items():
            setattr(input_module, n, v)
    assert calls == [("flags", ("kb", 51, True), 0), ("post", ("kb", 51, True))], calls


def test_scroll_trackpad_checks_focus_after_the_pause():
    """scroll_trackpad moves the pointer over the mirror, pauses, then posts the wheel events: when
    another app comes to the front during that pause, no wheel event goes out."""
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl.input import FocusLost, scroll_trackpad
    from imctl.window import WindowBounds

    events = []
    focus = [True]
    names = ("_focus_check", "ensure_frontmost", "get_bounds", "_source", "_mouse_event", "_scroll_event", "time")
    saved = {n: getattr(input_module, n) for n in names}
    input_module._focus_check = lambda: focus[0]
    input_module.ensure_frontmost = lambda: None
    input_module.get_bounds = lambda: WindowBounds(0, 0, 100, 100)
    input_module._source = lambda: "src"
    input_module._mouse_event = lambda kind, x, y, source: events.append(("mouse", kind))
    input_module._scroll_event = (lambda source, delta, x=None, y=None, phase=None:
                                  events.append(("scroll", delta, phase)))

    def pause(seconds):
        if seconds >= 0.1:  # the pause after the pointer move: the person switches apps in it
            focus[0] = False

    input_module.time = SimpleNamespace(sleep=pause)
    try:
        try:
            scroll_trackpad(-500)
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
    finally:
        for n, v in saved.items():
            setattr(input_module, n, v)
    assert [e[0] for e in events] == ["mouse"], events


def test_late_paste_watch_leaves_out_a_text_under_four_characters():
    """A text of two or three characters is never confirmed by a sighting, so the watch after an
    unconfirmed paste does not take a rise in its count for the paste: "in" showing up in "Sign in"
    is not the text arriving late."""
    import argparse
    import contextlib
    import io

    from imctl import cli
    from imctl.vision import OCRHit

    def hits(*texts):
        return [OCRHit(text=t, nx=0.5, ny=0.3 + i * 0.05, confidence=0.9) for i, t in enumerate(texts)]

    now = [0.0]

    def sleep(s):
        now[0] += s

    reads = []

    def read_screen():
        reads.append(now[0])
        return hits("Sign in", "Join")

    assert cli._watch_late_paste("in", baseline=0, read_screen=read_screen, sleep=sleep,
                                 clock=lambda: now[0]) is None
    assert reads == [], reads   # not watched at all: no read, no 15 s wait
    # four characters are still watched
    now[0] = 0.0
    assert cli._watch_late_paste("join", baseline=0, read_screen=read_screen, sleep=sleep,
                                 clock=lambda: now[0]) is not None

    # and the line phone_type prints for it does not speak of a 15 s check that was not made
    real = (cli._require_live, cli._require_expect, cli.input.type_text)
    cli._require_live = lambda: None
    cli._require_expect = lambda args: None
    cli.input.type_text = lambda text, replace=False, report=None: False
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli._cmd_type(argparse.Namespace(text="in", replace=False, expect=None))
    finally:
        cli._require_live, cli._require_expect, cli.input.type_text = real
    msg = err.getvalue()
    assert code == 4 and msg.startswith("type_not_confirmed:"), (code, msg)
    assert "15s check" not in msg and "fewer than four characters" in msg, msg


def test_long_press_ends_when_another_app_comes_to_the_front():
    """A long hold looks at the frontmost app again as it goes: when another app comes to the front,
    the button is let go there and the press is not reported as a whole one. A hold of up to
    LONG_PRESS_CHECK_S is one sleep, as before."""
    from types import SimpleNamespace

    import imctl.input as input_module
    from imctl.input import FocusLost, long_press
    from imctl.window import WindowBounds

    events, sleeps = [], []
    focus = [True]
    names = ("_focus_check", "ensure_frontmost", "get_bounds", "_source", "_mouse_event", "time")
    saved = {n: getattr(input_module, n) for n in names}
    input_module._focus_check = lambda: focus[0]
    input_module.ensure_frontmost = lambda: None
    input_module.get_bounds = lambda: WindowBounds(0, 0, 100, 100)
    input_module._source = lambda: "src"
    input_module._mouse_event = lambda kind, x, y, source: events.append(kind)

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:  # two seconds into the hold the person switches apps
            focus[0] = False

    input_module.time = SimpleNamespace(sleep=sleep)
    try:
        try:
            long_press(0.5, 0.5, 5.0)
            raise AssertionError("expected FocusLost")
        except FocusLost:
            pass
        assert events == [input_module.kCGEventLeftMouseDown, input_module.kCGEventLeftMouseUp], events
        assert sleeps == [1.0, 1.0], sleeps   # let go after 2 s, not held for the 5 s asked for

        # the whole hold when nobody takes the front: the time asked for, in pieces
        del events[:], sleeps[:]
        focus[0] = True
        input_module.time = SimpleNamespace(sleep=sleeps.append)
        long_press(0.5, 0.5, 2.5)
        assert sleeps == [1.0, 1.0, 0.5] and len(events) == 2, (sleeps, events)
        # a short hold is one sleep
        del events[:], sleeps[:]
        long_press(0.5, 0.5)
        assert sleeps == [0.8] and len(events) == 2, (sleeps, events)
    finally:
        for n, v in saved.items():
            setattr(input_module, n, v)


def test_restore_pasteboard_reports_a_refused_write():
    """A write the pasteboard refuses is not reported as restored."""
    from imctl import input as input_module

    class PB:
        def __init__(self, ok):
            self.ok = ok

        def clearContents(self):
            pass

        def setData_forType_(self, d, t):
            return self.ok

        def writeObjects_(self, objs):
            return self.ok

    class Item:
        def setData_forType_(self, d, t):
            return True

    items = ("items", [[("public.utf8-plain-text", b"mine")]])
    saved_new_item = input_module._new_item
    input_module._new_item = Item
    try:
        assert input_module.restore_pasteboard(PB(True), ("text", b"mine")) is True
        assert input_module.restore_pasteboard(PB(False), ("text", b"mine")) is False
        assert input_module.restore_pasteboard(PB(True), items) is True
        assert input_module.restore_pasteboard(PB(False), items) is False
        # a pasteboard whose methods answer nothing is taken at its word, as before
        assert input_module.restore_pasteboard(PB(None), ("text", b"mine")) is True
    finally:
        input_module._new_item = saved_new_item


def test_tophit_header_only_near_the_top():
    """The words "Top Hit" further down the screen are not Spotlight's card header."""
    from imctl import gestures
    from imctl.vision import OCRHit

    low = [OCRHit(text="Top Hit", nx=0.2, ny=0.62, confidence=1.0), OCRHit(text="Maps", nx=0.3, ny=0.70, confidence=1.0)]
    assert gestures._tophit_header(low) is None
    assert gestures._spotlight_up(low) is False
    assert gestures.choose_app_hit(low, "Maps") is None
    high = [OCRHit(text="Top Hit", nx=0.2, ny=0.15, confidence=1.0), OCRHit(text="Maps", nx=0.3, ny=0.22, confidence=1.0)]
    assert gestures._tophit_header(high) is high[0]
    assert gestures.choose_app_hit(high, "Maps") is high[1]


def test_clipboard_not_put_back_is_said_on_every_path():
    """A clipboard that could not be put back is reported whatever ends the call — a window error or a capture
    failure before ⌘V, as well as a lost focus — and the report says whether it may be empty (cleared, then the
    write refused) or still holds the typed text (what it held could not be saved: another device's, too large)."""
    import contextlib, io
    from imctl import input as input_module, gestures
    from imctl.window import WindowError
    from imctl.vision import CaptureError
    assert input_module.restore_failure(("remote", None)) == "kept_text"
    assert input_module.restore_failure(("too_large", None)) == "kept_text"
    assert input_module.restore_failure(("items", [[("public.utf8-plain-text", b"x")]])) == "may_be_empty"
    assert input_module.restore_failure(b"raw") == "may_be_empty"
    cli = _cli_under_test
    real = (cli._require_live, cli._require_expect, input_module.type_text, gestures.open_spotlight_checked, gestures.open_app)
    cli._require_live = lambda: None
    cli._require_expect = lambda args: None

    def failing(exc_type, reason):
        def f(*a, **kw):
            e = exc_type("the mirroring window is not on screen")
            e.restore_failed = reason
            raise e
        return f
    try:
        for reason, words in (("may_be_empty", "may be empty now"), ("kept_text", "still holds the typed text")):
            # phone_type: a window error before ⌘V
            input_module.type_text = failing(WindowError, reason)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli._run(cli.build_parser().parse_args(["type", "hello world"]))
            assert rc == 3 and words in err.getvalue(), err.getvalue()
            # phone_open: a capture failure while the name was being pasted
            gestures.open_spotlight_checked = lambda: True
            gestures.open_app = lambda *a, report=None, **kw: (report.__setitem__("restore_failed", reason), (_ for _ in ()).throw(CaptureError("gone")))[1]
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cli._open_and_report(cli.build_parser().parse_args(["open", "Maps"]))
            assert rc == 7 and err.getvalue().startswith("capture_failed:") and words in err.getvalue(), err.getvalue()
        # nothing failed: nothing is said about the clipboard
        input_module.type_text = failing(WindowError, None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cli._run(cli.build_parser().parse_args(["type", "hello world"]))
        assert "clipboard" not in err.getvalue(), err.getvalue()
    finally:
        cli._require_live, cli._require_expect, input_module.type_text, gestures.open_spotlight_checked, gestures.open_app = real

    # open_app hands a failed restore of a capture failure before ⌘V on to its caller
    told = {}
    def typing(_name):
        e = CaptureError("blank frame")
        e.restore_failed = "may_be_empty"
        raise e
    try:
        gestures.open_app("Maps", spotlight_open=True, report=told, read_screen=lambda **kw: [], luma=lambda: b"",
                          sleep=lambda s: None, tap=lambda x, y: None, home=lambda: True, clear_text=lambda: None,
                          type_text=typing)
        assert False, "the capture error must go on"
    except CaptureError:
        pass
    assert told.get("restore_failed") == "may_be_empty", told


def test_search_field_checked_after_the_clear():
    """2026-11-21 device run (iOS 27, the top-field Spotlight): Cmd+A + Delete left the previous
    query in the field once in eight tries ("Clock zq7x — Ask Siri" before the clear, still there
    after it, read "Flock z07y"), and the name typed next went in after it, so the app was not found.
    The field is now read after the clear: its placeholder, or no line at the field's height, is
    empty; other text gets one more clear, and text still there after it is reported instead of
    typing after it. The reads below are the device's."""
    from imctl import gestures as gestures_mod
    from imctl.gestures import clear_search_field, open_app
    from imctl.vision import CaptureError, OCRHit

    def H(nx, ny, t):
        return OCRHit(text=t, nx=nx, ny=ny, confidence=0.9)

    def run(*screens):
        clears, reads = [], list(screens)
        ok = clear_search_field(clear=lambda: clears.append(1), read_screen=lambda **kw: reads.pop(0),
                                sleep=lambda s: None)
        return ok, len(clears), reads

    placeholder = [H(0.274, 0.122, "Search or Ask")]
    stayed = [H(0.253, 0.127, "Flock z07y")]           # the read after the clear that did not take
    assert run(placeholder) == (True, 1, [])           # emptied: one clear, one read
    assert run([H(0.276, 0.123, "Search or ASK")]) == (True, 1, [])
    assert run(stayed, placeholder) == (True, 2, [])   # the second clear took
    # still there after the second clear (OCR reads the same text a little differently): not emptied
    assert run(stayed, [H(0.253, 0.127, "Flock z97x")]) == (False, 2, [])
    # no line at the field's height (the bottom-field layout, or nothing read), or only a line above
    # it: no evidence, as before this check — one clear
    assert run([]) == (True, 1, [])
    assert run([H(0.4, 0.05, "Mail - New message from Alice")]) == (True, 1, [])
    # the field split by OCR into its query and completion is still the field
    assert run([H(0.2, 0.122, "Clock zq7x"), H(0.45, 0.123, "- Ask Siri")], placeholder) == (True, 2, [])

    def failing(**kw):
        raise CaptureError("no capture")

    clears = []
    assert clear_search_field(clear=lambda: clears.append(1), read_screen=failing, sleep=lambda s: None) is True
    assert clears == [1]   # a read that fails is no evidence

    # open_app: a clear that could not empty the field → not_cleared; nothing typed or tapped, back Home
    typed, taps, homes = [], [], []
    res = open_app("Clock", spotlight_open=True, read_screen=lambda **kw: [], luma=lambda: b"\x00",
                   sleep=lambda s: None, tap=lambda x, y: taps.append((x, y)),
                   home=lambda: homes.append(1) or True, clear_text=lambda: False,
                   type_text=lambda t: typed.append(t) or True)
    assert res == "not_cleared" and typed == [] and taps == [] and homes == [1]
    # the default clear reads the screen open_app was given (not its wrapper) and passes on its result
    reads, keys = [stayed, stayed], []
    real_clear = gestures_mod.inp.clear_text
    gestures_mod.inp.clear_text = lambda: keys.append("clear")
    try:
        res = open_app("Clock", spotlight_open=True, read_screen=lambda **kw: reads.pop(0), luma=lambda: b"\x00",
                       sleep=lambda s: None, tap=lambda x, y: taps.append((x, y)), home=lambda: True,
                       type_text=lambda t: typed.append(t) or True)
    finally:
        gestures_mod.inp.clear_text = real_clear
    assert res == "not_cleared" and keys == ["clear", "clear"] and reads == [] and typed == [] and taps == []


def test_search_field_placeholder_in_either_layout():
    """The field after a clear that took, as the other reads of this module know it: the magnifier
    glyph read as "Q" in front of the placeholder; "Search", the bottom-field layout's placeholder
    (read "Q Search" at ny 0.821 on the 2026-11-06 device run); and that layout's top part, where a
    section header can sit at the top field's height (its Top Hit header was measured at ny ≈ 0.14;
    the header text below is an example, not a device read) — the bottom field's placeholder says
    the field is empty all the same. Each of these was taken for text left: two clears, then
    not_cleared, for an open that would have worked."""
    from imctl.gestures import clear_search_field, _field_left
    from imctl.vision import OCRHit

    def H(nx, ny, t):
        return OCRHit(text=t, nx=nx, ny=ny, confidence=0.9)

    def run(*screens):
        clears, reads = [], list(screens)
        ok = clear_search_field(clear=lambda: clears.append(1), read_screen=lambda **kw: reads.pop(0),
                                sleep=lambda s: None)
        return ok, len(clears), reads

    assert run([H(0.274, 0.122, "Q Search or Ask")]) == (True, 1, [])
    assert run([H(0.03, 0.122, "Q"), H(0.274, 0.122, "Search or Ask")]) == (True, 1, [])
    assert run([H(0.25, 0.122, "Search")]) == (True, 1, [])
    bottom_empty = [H(0.12, 0.14, "Siri Suggestions"), H(0.2, 0.30, "Calendar"), H(0.15, 0.821, "Q Search")]
    assert _field_left(bottom_empty) == []
    assert run(bottom_empty) == (True, 1, [])
    assert run([H(0.12, 0.14, "Siri Suggestions"), H(0.04, 0.93, "Q"), H(0.12, 0.93, "Search")]) == (True, 1, [])
    # that layout with the previous query still in its field (the echo down there) is not empty: the
    # bottom field shows no placeholder, and the header at the top field's height is taken for text left
    bottom_stayed = [H(0.12, 0.14, "Top Hit"), H(0.3, 0.2, "Clock"), H(0.3, 0.821, "Clock zq7x")]
    assert _field_left(bottom_stayed) != []
    assert run(bottom_stayed, bottom_stayed) == (False, 2, [])
    # text that only starts like the placeholder, or holds it with more, is not the placeholder
    assert run([H(0.25, 0.122, "Searchlight")], [H(0.25, 0.122, "Searchlight")]) == (False, 2, [])
    assert run([H(0.25, 0.122, "Search or Ask me")], [H(0.25, 0.122, "Search or Ask me")]) == (False, 2, [])


def test_open_stops_when_the_clear_used_up_the_time():
    """Reading the field after the clear takes a capture and OCR, twice when text is left, and the
    time limit can run out inside it: open_app then stops before typing, as it does when the limit is
    reached before the clear."""
    from imctl.gestures import open_app

    now = [0.0]
    typed, taps, homes = [], [], []

    def clear():
        now[0] += 5.0   # the clear and its reads took 5 s
        return True

    res = open_app("Clock", spotlight_open=True, read_screen=lambda **kw: [], luma=lambda: b"\x00",
                   sleep=lambda s: None, tap=lambda x, y: taps.append((x, y)),
                   home=lambda: homes.append(1) or True, clear_text=clear,
                   type_text=lambda t: typed.append(t) or True, deadline_s=3.0, clock=lambda: now[0])
    assert res == "deadline" and typed == [] and taps == [] and homes == [1], (res, typed, taps, homes)
    # within the limit the open goes on to typing, as before
    now[0] = 0.0
    res = open_app("Clock", spotlight_open=True, read_screen=lambda **kw: [], luma=lambda: b"\x00",
                   sleep=lambda s: None, tap=lambda x, y: taps.append((x, y)),
                   home=lambda: True, clear_text=clear, type_text=lambda t: typed.append(t) or True,
                   deadline_s=30.0, clock=lambda: now[0])
    assert typed == ["Clock"], (res, typed)


if __name__ == "__main__":
    # every test_* function in this file, in file order (before 0.2.4 a hand-kept list ran 28 of 47)
    _tests = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    for _t in _tests:
        _t()
    print(f"all smoke tests passed ({len(_tests)})")
