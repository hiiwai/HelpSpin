"""Positive and negative 2D contours, their colour pairs, and the Pos / Neg /
Both toolbar buttons (0.9.29).

Until 0.9.29 a 2D map drew POSITIVE levels only, so every negative peak -- the
CH2 peaks of an edited HSQC, folded peaks, NOE/ROE cross-peaks of opposite
sign -- was simply invisible. These tests pin down:

* the negative ladder mirrors the positive one, and only reachable levels
  are drawn (no stray contour, no warning, on a map with no negatives);
* each spectrum is drawn in a colour PAIR, the negative colour being the
  complement of the positive one unless chosen, and BOTH stay visible on the
  white plot (WCAG non-text contrast 3:1);
* the sign setting, the explicit negative colour and the buttons survive
  undo, sessions and export.
"""

import colorsys
import json
import warnings

import numpy as np
import pytest
from matplotlib.colors import to_hex
from PySide6.QtCore import QMimeData, QSettings
from PySide6.QtGui import QColor

import helspin.core.settings as settings_module
from helspin.domain.contour_colours import (
    ACHROMATIC_NEGATIVE,
    MIN_CONTRAST,
    complementary,
    contour_pair,
    contrast_on_white,
    is_achromatic,
    parse_hex,
    visible_on_white,
)
from helspin.domain.contour_colours import (
    to_hex as domain_to_hex,
)
from helspin.domain.project import PALETTES
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.spectrum_canvas import SpectrumCanvas
from helspin.ui.spectrum_list_panel import SpectrumListPanel

# --- fixtures ---------------------------------------------------------------


class _Axis:
    def __init__(self, n, hi, lo):
        self.size = n
        self._v = np.linspace(hi, lo, n)

    def ppm_scale(self):
        return self._v


def _peak(f1, f2, amp, c1, c2):
    return amp * np.exp(-(((f1 - c1) / 2.0) ** 2 + ((f2 - c2) / 3.0) ** 2))


class _Signed2D:
    """Two positive and two negative peaks over noise."""

    def __init__(self, kind="mixed"):
        n1, n2 = 48, 96
        f1 = np.arange(n1)[:, None]
        f2 = np.arange(n2)[None, :]
        rng = np.random.default_rng(7)
        noise = rng.normal(0, 1e6, (n1, n2))
        pos = _peak(f1, f2, 5e8, 10, 20) + _peak(f1, f2, 3e8, 30, 70)
        neg = _peak(f1, f2, 4e8, 20, 50) + _peak(f1, f2, 2e8, 38, 30)
        if kind == "mixed":
            self.real = pos - neg + noise
        elif kind == "positive":
            self.real = pos + noise
        elif kind == "negative":
            self.real = -neg + noise
        else:   # flat
            self.real = np.zeros((n1, n2))
        self.axis_f1 = _Axis(n1, 130.0, 10.0)
        self.axis_f2 = _Axis(n2, 10.0, 0.0)
        self.ns = 1
        self.rg = 1.0


class _Reader:
    def __init__(self, kind="mixed"):
        self.kind = kind

    def read_2d(self, path, procno=1):
        return _Signed2D(self.kind)

    def read_1d(self, path, procno=1):   # pragma: no cover - not used
        raise AssertionError("1D read not expected")


def _mime(*paths):
    items = [
        {"path": p, "dimensionality": 2, "label": p.rsplit("/", 1)[-1]}
        for p in paths
    ]
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps(items).encode("utf-8"))
    return mime


def _canvas(qtbot, kind="mixed", paths=("/d/a",)):
    canvas = SpectrumCanvas(reader=_Reader(kind))
    qtbot.addWidget(canvas)
    canvas.handle_mime_data(_mime(*paths))
    qtbot.waitUntil(lambda: len(canvas.traces) == len(paths), timeout=3000)
    return canvas


def _contour_sets(canvas):
    """(levels, edge colour) of every contour set on the figure."""
    found = []
    for ax in canvas._figure.axes:
        for coll in ax.collections:
            levels = getattr(coll, "levels", None)
            if levels is None:
                continue
            colours = {to_hex(c, keep_alpha=False) for c in coll.get_edgecolor()}
            assert len(colours) == 1, "one contour set, one colour"
            found.append((np.asarray(levels), colours.pop().upper()))
    return found


def _hue(colour):
    return colorsys.rgb_to_hls(*parse_hex(colour))[0]


# --- domain: the colour rules ---------------------------------------------


@pytest.mark.parametrize("name", list(PALETTES))
def test_every_palette_colour_gets_a_visible_distinct_pair(name):
    """'Both must be visible': every positive and negative colour drawn has at
    least 3:1 contrast on white, and the two of a pair are not the same."""
    for colour in PALETTES[name]:
        positive, negative = contour_pair(colour)
        assert contrast_on_white(positive) >= MIN_CONTRAST, (colour, positive)
        assert contrast_on_white(negative) >= MIN_CONTRAST, (colour, negative)
        assert positive.upper() != negative.upper(), colour


@pytest.mark.parametrize("colour", [
    "#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#4477AA",
    "#FFE119", "#42D4F4", "#1A0000", "#000080",
])
def test_negative_is_the_complementary_hue(colour):
    """Hue turned half way round the wheel (darkening keeps the hue)."""
    turned = (_hue(colour) + 0.5) % 1.0
    difference = abs(_hue(complementary(colour)) - turned)
    assert min(difference, 1.0 - difference) < 0.02


@pytest.mark.parametrize("colour", ["#000000", "#666666", "#BBBBBB", "#FFFFFF"])
def test_colours_without_a_hue_pair_with_red(colour):
    """The complement of black is white -- invisible. Black/grey get red."""
    assert is_achromatic(colour)
    assert complementary(colour) == ACHROMATIC_NEGATIVE


def test_visible_colours_are_drawn_exactly_as_chosen():
    for colour in ("#000000", "#0072B2", "#D62728", "#117733"):
        assert visible_on_white(colour) == colour


def test_pale_colours_are_darkened_keeping_their_hue():
    for colour in ("#FFE119", "#88CCEE", "#BBBBBB", "#FFFF00"):
        drawn = visible_on_white(colour)
        assert contrast_on_white(drawn) >= MIN_CONTRAST
        assert contrast_on_white(drawn) < MIN_CONTRAST + 0.3, "no darker than needed"
        if not is_achromatic(colour):
            difference = abs(_hue(drawn) - _hue(colour))
            assert min(difference, 1.0 - difference) < 0.02


def test_explicit_negative_colour_is_used_but_kept_visible():
    assert contour_pair("#000000", "#0072B2") == ("#000000", "#0072B2")
    _pos, negative = contour_pair("#000000", "#FFFF00")
    assert contrast_on_white(negative) >= MIN_CONTRAST


def test_colour_parsing_edges():
    assert parse_hex("#abc") == parse_hex("#aabbcc")
    assert parse_hex("red") is None
    assert parse_hex("#12345") is None
    assert parse_hex("#ggghhh") is None
    assert parse_hex(None) is None
    assert domain_to_hex((1.2, -0.1, 0.5)) == "#FF0080"
    # Unparseable: passed through for matplotlib to judge, and a negative
    # colour that is guaranteed visible.
    assert visible_on_white("red") == "red"
    assert complementary("not a colour") == ACHROMATIC_NEGATIVE
    assert contrast_on_white("nonsense") == 1.0


# --- canvas: levels ---------------------------------------------------------


def test_negative_ladder_mirrors_the_positive_one(qtbot):
    canvas = _canvas(qtbot)
    positive, negative = canvas.contour_levels_for(canvas.traces[0])
    assert positive and negative
    assert all(v > 0 for v in positive) and all(v < 0 for v in negative)
    assert negative == sorted(negative), "matplotlib needs increasing levels"
    # Same floor and same factor on both sides of zero.
    assert np.isclose(min(positive), -max(negative))
    assert np.allclose(np.diff(np.log(positive)),
                       np.log(canvas.traces[0].contour_factor))


def test_only_reachable_levels_are_drawn(qtbot):
    """A map with no negative peaks asks for no negative levels at all --
    older matplotlib turned an all-unreachable level list into a warning and
    a stray contour at the data minimum."""
    canvas = _canvas(qtbot, kind="positive")
    trace = canvas.traces[0]
    positive, negative = canvas.contour_levels_for(trace)
    assert negative == []
    low, high = np.min(trace.matrix), np.max(trace.matrix)
    assert all(low < v < high for v in positive)


@pytest.mark.parametrize("kind", ["flat", "positive", "negative"])
@pytest.mark.parametrize("sign", SpectrumCanvas.CONTOUR_SIGNS)
def test_one_signed_or_empty_maps_draw_without_warnings(qtbot, kind, sign):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        canvas = _canvas(qtbot, kind=kind)
        canvas.set_contour_sign(sign)
        canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
        canvas._canvas.draw()


# --- canvas: what is drawn --------------------------------------------------


def test_both_signs_are_drawn_by_default_in_the_pair_colours(qtbot):
    canvas = _canvas(qtbot)
    assert canvas.contour_sign() == canvas.CONTOUR_BOTH
    colour_pos, colour_neg = canvas.contour_colours(canvas.traces[0])
    sets = _contour_sets(canvas)
    assert len(sets) == 2
    by_colour = {colour: levels for levels, colour in sets}
    assert np.all(by_colour[colour_pos.upper()] > 0)
    assert np.all(by_colour[colour_neg.upper()] < 0)


def test_pos_only_and_neg_only(qtbot):
    canvas = _canvas(qtbot)
    colour_pos, colour_neg = (c.upper() for c in canvas.contour_colours(canvas.traces[0]))

    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)
    sets = _contour_sets(canvas)
    assert [c for _l, c in sets] == [colour_pos]
    assert np.all(sets[0][0] > 0)

    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)
    sets = _contour_sets(canvas)
    assert [c for _l, c in sets] == [colour_neg]
    assert np.all(sets[0][0] < 0)


def test_each_spectrum_has_its_own_pair_in_an_overlay(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    pairs = [tuple(c.upper() for c in canvas.contour_colours(t)) for t in canvas.traces]
    assert pairs[0] != pairs[1]
    drawn = {c for _l, c in _contour_sets(canvas)}
    assert drawn == {*pairs[0], *pairs[1]}


def test_negative_colour_follows_the_spectrum_colour_until_chosen(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_trace_color(0, "#0072B2")
    assert canvas.contour_colours(canvas.traces[0])[1] == complementary("#0072B2")

    canvas.set_negative_color(0, "#117733")
    assert canvas.traces[0].color_negative == "#117733"
    canvas.set_trace_color(0, "#000000")
    assert canvas.contour_colours(canvas.traces[0]) == ("#000000", "#117733")

    canvas.set_negative_color(0, None)      # back to automatic
    assert canvas.contour_colours(canvas.traces[0])[1] == ACHROMATIC_NEGATIVE
    canvas.set_negative_color(0, "")        # "" means automatic too
    assert canvas.traces[0].color_negative is None
    canvas.set_negative_color(5, "#123456")  # out of range: ignored


def test_named_colours_are_paired_too(qtbot):
    """A colour matplotlib knows by name is normalised before pairing."""
    canvas = _canvas(qtbot)
    canvas.set_trace_color(0, "blue")
    assert canvas.contour_colours(canvas.traces[0]) == contour_pair("#0000ff")


def test_new_palette_or_styles_reset_the_pair(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_negative_color(0, "#117733")
    canvas.set_palette(["#0072B2"])
    assert canvas.traces[0].color_negative is None
    canvas.set_negative_color(0, "#117733")
    canvas.apply_styles(canvas.slot_styles())
    assert canvas.traces[0].color_negative is None


def test_invalid_sign_is_ignored(qtbot):
    canvas = _canvas(qtbot)
    steps = len(canvas._undo)
    canvas.set_contour_sign("sideways")
    assert canvas.contour_sign() == canvas.CONTOUR_BOTH
    assert len(canvas._undo) == steps, "a refused change is not an undo step"


def test_sign_change_is_undoable(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)
    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)   # no-op: no extra step
    assert canvas.undo()
    assert canvas.contour_sign() == canvas.CONTOUR_BOTH
    assert canvas.redo()
    assert canvas.contour_sign() == canvas.CONTOUR_NEGATIVE


def test_undo_restores_an_explicit_negative_colour(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_negative_color(0, "#117733")
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)    # an undoable step
    canvas.set_negative_color(0, None)
    canvas.undo()
    assert canvas.traces[0].color_negative == "#117733"


# --- names and their sign key -----------------------------------------------


def _texts(ax):
    return [(t.get_text(), to_hex(t.get_color()).upper()) for t in ax.texts]


def test_overlay_names_carry_a_plus_minus_key_with_both(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    canvas._canvas.draw()
    texts = _texts(canvas._axes)
    for trace in canvas.traces:
        colour_pos, colour_neg = (c.upper() for c in canvas.contour_colours(trace))
        assert (trace.label, colour_pos) in texts
        assert ("+", colour_pos) in texts
        assert ("−", colour_neg) in texts


def test_single_sign_names_are_in_the_drawn_colour_without_a_key(qtbot):
    canvas = _canvas(qtbot)
    trace = canvas.traces[0]
    colour_pos, colour_neg = (c.upper() for c in canvas.contour_colours(trace))
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)
    assert _texts(canvas._axes) == [(trace.label, colour_pos)]
    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)
    assert _texts(canvas._axes) == [(trace.label, colour_neg)]


def test_panel_titles_get_the_key_too(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
    canvas._canvas.draw()
    for ax, trace in zip(canvas._figure.axes, canvas.traces, strict=True):
        colour_pos, colour_neg = (c.upper() for c in canvas.contour_colours(trace))
        assert ax.get_title() == trace.label
        assert to_hex(ax.title.get_color()).upper() == colour_pos
        assert ("−", colour_neg) in _texts(ax)


def test_labels_off_removes_the_key_as_well(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_labels_visible(False)
    assert len(canvas._axes.texts) == 0


@pytest.mark.parametrize("suffix", ["png", "svg", "pdf"])
def test_export_with_the_key(qtbot, tmp_path, suffix):
    """The key is anchored to the name's extent; it must lay out in a saved
    figure (tight bounding box) as well as on screen, in both layouts."""
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    for arrangement in (canvas.ARRANGEMENT_OVERLAY, canvas.ARRANGEMENT_STACKED):
        canvas.set_arrangement(arrangement)
        out = tmp_path / f"{arrangement}.{suffix}"
        canvas.save_image(out)
        assert out.stat().st_size > 0


# --- sessions ---------------------------------------------------------------


def test_session_keeps_sign_and_explicit_negative_colour(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)
    canvas.set_negative_color(1, "#117733")
    state = json.loads(json.dumps(canvas.session_state()))

    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    assert restored.restore_session(state) == []
    assert restored.contour_sign() == restored.CONTOUR_NEGATIVE
    assert restored.traces[0].color_negative is None
    assert restored.traces[1].color_negative == "#117733"


def test_a_session_from_before_negative_contours_restores_positive_only(qtbot):
    """Such a file was made when only positive levels existed -- that is
    what it showed, so that is what it restores."""
    canvas = _canvas(qtbot)
    state = json.loads(json.dumps(canvas.session_state()))
    del state["contour_sign"]
    for entry in state["spectra"]:
        del entry["color_negative"]
    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    assert restored.restore_session(state) == []
    assert restored.contour_sign() == restored.CONTOUR_POSITIVE
    assert restored.traces[0].color_negative is None


def test_rubbish_sign_and_colour_in_a_session_are_survivable(qtbot):
    canvas = _canvas(qtbot)
    state = json.loads(json.dumps(canvas.session_state()))
    state["contour_sign"] = "sideways"
    state["spectra"][0]["color_negative"] = 42
    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    assert restored.restore_session(state) == []
    assert restored.contour_sign() == restored.CONTOUR_POSITIVE
    assert restored.traces[0].color_negative is None


# --- spectrum list panel ----------------------------------------------------


class _T:
    """Minimal trace for the panel."""

    def __init__(self, scale, levels, colour, negative=None):
        self.label = f"t{scale}"
        self.visible = True
        self.color = colour
        self.color_negative = negative
        self.show_negative = True
        self.y_scale = scale
        self.y_offset = 0.0
        self.x_offset = 0.0
        self.is_2d = True
        self.contour_levels = levels
        self.contour_factor = 1.3 + levels / 100.0
        self.contour_base_sigma = 3.0 + levels / 10.0
        self.intensity = np.asarray([])
        self.ppm = np.asarray([])


def test_neg_colour_button_only_in_2d(qtbot):
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.show()
    assert not panel._neg_color_button.isVisible()
    assert panel._color_button.text() == "Colour"
    panel.set_mode("2D")
    assert panel._neg_color_button.isVisible()
    assert panel._color_button.text() == "Pos colour"
    panel.set_mode("1D")
    assert not panel._neg_color_button.isVisible()
    assert panel._color_button.text() == "Colour"


def test_picking_a_row_shows_that_spectrums_values(qtbot):
    """Picking a row does not rebuild the list, and until 0.9.29 nothing
    else refreshed the boxes: they kept the previous spectrum's values."""
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.set_mode("2D")
    traces = [_T(1.0, 12, "#000000"), _T(7.0, 20, "#0072B2", "#117733")]
    panel.set_traces(traces, 0)
    emitted = []
    panel.yScaleChanged.connect(lambda *a: emitted.append(a))
    panel.contourLevelsChanged.connect(lambda *a: emitted.append(a))

    panel._list.setCurrentRow(1)
    assert panel._scale_spin.value() == 7.0
    assert panel._levels_spin.value() == 20
    assert panel._factor_spin.value() == pytest.approx(1.5)
    assert panel._base_spin.value() == pytest.approx(5.0)
    assert panel._current_colours == ("#0072b2", "#117733")
    assert emitted == [], "showing values must not write them back"


def test_neg_colour_is_disabled_for_a_1d_spectrum(qtbot):
    """A mixed canvas is in 2D mode, but a 1D trace has no negative contours."""
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.set_mode("2D")
    one_d = _T(1.0, 12, "#000000")
    one_d.is_2d = False
    panel.set_traces([_T(1.0, 12, "#0072B2"), one_d], 0)
    assert panel._neg_color_button.isEnabled()
    panel._list.setCurrentRow(1)
    assert not panel._neg_color_button.isEnabled()
    panel._list.setCurrentRow(0)
    assert panel._neg_color_button.isEnabled()


def test_neg_colour_menu_emits_choice_and_automatic(qtbot, monkeypatch):
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.set_mode("2D")
    panel.set_traces([_T(1.0, 12, "#0072B2")], 0)
    got = []
    panel.negativeColorChangeRequested.connect(lambda i, c: got.append((i, c)))

    opened_on = []

    def fake_get_color(initial, parent=None):
        opened_on.append(initial.name())
        return QColor("#117733")

    monkeypatch.setattr(
        "helspin.ui.spectrum_list_panel.QColorDialog.getColor", fake_get_color
    )
    panel._neg_choose_action.trigger()
    panel._neg_auto_action.trigger()
    assert got == [(0, "#117733"), (0, "")]
    # The picker opens on the colour currently drawn, not on white.
    assert opened_on == [complementary("#0072b2").lower()]


def test_cancelled_colour_picker_changes_nothing(qtbot, monkeypatch):
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.set_traces([_T(1.0, 12, "#0072B2")], 0)
    got = []
    panel.negativeColorChangeRequested.connect(lambda *a: got.append(a))
    panel.colorChangeRequested.connect(lambda *a: got.append(a))
    monkeypatch.setattr(
        "helspin.ui.spectrum_list_panel.QColorDialog.getColor",
        lambda *a, **k: QColor(),     # invalid = cancelled
    )
    panel._on_neg_color_clicked()
    panel._on_color_clicked()
    assert got == []


# --- main window: the buttons -----------------------------------------------


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        settings_module, "_settings", lambda: QSettings(ini, QSettings.IniFormat)
    )
    from helspin.__main__ import MainWindow

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    win._canvas._reader = _Reader()
    return win


def _load_2d(qtbot, win, *paths):
    win._canvas.handle_mime_data(_mime(*paths))
    qtbot.waitUntil(lambda: len(win._canvas.traces) == len(paths), timeout=3000)


def _checked(win):
    return [s for s, a in win._sign_actions.items() if a.isChecked()]


def test_sign_buttons_appear_in_2d_only(qtbot, window):
    group = [window._sign_separator, window._sign_separator_end,
             *window._sign_actions.values()]
    assert not any(a.isVisible() for a in group)
    _load_2d(qtbot, window, "/d/a")
    assert all(a.isVisible() for a in group)
    assert _checked(window) == [SpectrumCanvas.CONTOUR_BOTH]
    window._clear_canvas()
    assert not any(a.isVisible() for a in group)


def test_sign_buttons_drive_the_canvas_with_exactly_one_lit(qtbot, window):
    _load_2d(qtbot, window, "/d/a")
    for sign in (SpectrumCanvas.CONTOUR_POSITIVE, SpectrumCanvas.CONTOUR_NEGATIVE,
                 SpectrumCanvas.CONTOUR_BOTH):
        window._sign_actions[sign].trigger()
        assert window._canvas.contour_sign() == sign
        assert _checked(window) == [sign]
    # Clicking the lit button again does not leave none lit.
    window._sign_actions[SpectrumCanvas.CONTOUR_BOTH].trigger()
    assert _checked(window) == [SpectrumCanvas.CONTOUR_BOTH]


def test_undo_and_redo_move_the_buttons_with_the_canvas(qtbot, window):
    _load_2d(qtbot, window, "/d/a")
    window._sign_actions[SpectrumCanvas.CONTOUR_NEGATIVE].trigger()
    window._use_stacked()
    window._undo()
    assert window._overlay_action.isChecked() and not window._stacked_action.isChecked()
    window._undo()
    assert _checked(window) == [SpectrumCanvas.CONTOUR_BOTH]
    window._redo()
    assert _checked(window) == [SpectrumCanvas.CONTOUR_NEGATIVE]


def test_opening_a_session_sets_every_view_button(qtbot, window, tmp_path, monkeypatch):
    _load_2d(qtbot, window, "/d/a")
    window._sign_actions[SpectrumCanvas.CONTOUR_POSITIVE].trigger()
    window._use_stacked()
    window._grid_action.trigger()
    path = tmp_path / "s.helspin"
    path.write_text(json.dumps(window._canvas.session_state()))

    window._sign_actions[SpectrumCanvas.CONTOUR_BOTH].trigger()
    window._use_overlay()
    window._grid_action.trigger()

    monkeypatch.setattr(
        "helspin.__main__.QFileDialog.getOpenFileName",
        lambda *a, **k: (str(path), ""),
    )
    window._open_session()
    assert _checked(window) == [SpectrumCanvas.CONTOUR_POSITIVE]
    assert window._stacked_action.isChecked()
    assert window._grid_action.isChecked()


def test_neg_colour_from_the_panel_reaches_the_canvas(qtbot, window):
    _load_2d(qtbot, window, "/d/a")
    window._spectrum_list.negativeColorChangeRequested.emit(0, "#117733")
    assert window._canvas.traces[0].color_negative == "#117733"
    window._spectrum_list.negativeColorChangeRequested.emit(0, "")
    assert window._canvas.traces[0].color_negative is None


# --- Preferences: a positive AND a negative colour per slot (0.9.30) -------


def _prefs(qtbot, styles=None):
    from helspin.ui.preferences_dialog import PreferencesDialog

    dialog = PreferencesDialog(styles=styles)
    qtbot.addWidget(dialog)
    return dialog


def test_preferences_offer_a_negative_colour_per_slot(qtbot):
    from helspin.ui.preferences_dialog import SLOT_COUNT

    dialog = _prefs(qtbot)
    assert len(dialog._negatives) == SLOT_COUNT
    for swatch, negative in zip(dialog._swatches, dialog._negatives, strict=True):
        assert negative.is_automatic()
        # Shown as drawn: the complement, visible on white.
        assert negative.color() == complementary(QColor(swatch.color()).name())
        assert contrast_on_white(negative.color()) >= MIN_CONTRAST
    assert all(s["neg_color"] is None for s in dialog.styles())


def test_automatic_negative_follows_the_positive_colour(qtbot):
    dialog = _prefs(qtbot)
    dialog._swatches[0].set_color("#0072B2")
    assert dialog._negatives[0].color() == complementary("#0072b2")
    assert dialog.styles()[0]["neg_color"] is None


def test_picking_a_negative_colour_and_going_back_to_auto(qtbot, monkeypatch):
    dialog = _prefs(qtbot)
    negative = dialog._negatives[1]
    monkeypatch.setattr(
        "helspin.ui.preferences_dialog.QColorDialog.getColor",
        lambda *a, **k: QColor("#117733"),
    )
    negative._swatch.click()
    assert dialog.styles()[1]["neg_color"] == "#117733"
    assert not negative._auto.isChecked()
    # A fixed choice no longer follows the positive colour.
    dialog._swatches[1].set_color("#000000")
    assert negative.color() == "#117733"

    negative._auto.click()
    assert negative._auto.isChecked()
    assert dialog.styles()[1]["neg_color"] is None
    assert negative.color() == ACHROMATIC_NEGATIVE    # complement of black


def test_cancelled_negative_picker_changes_nothing(qtbot, monkeypatch):
    dialog = _prefs(qtbot)
    monkeypatch.setattr(
        "helspin.ui.preferences_dialog.QColorDialog.getColor",
        lambda *a, **k: QColor(),
    )
    dialog._negatives[0]._swatch.click()
    assert dialog._negatives[0].is_automatic()


def test_unticking_auto_keeps_the_colour_shown(qtbot):
    dialog = _prefs(qtbot)
    negative = dialog._negatives[1]
    shown = negative.color()
    negative._auto.click()           # untick
    assert dialog.styles()[1]["neg_color"] == shown
    dialog._swatches[1].set_color("#000000")
    assert negative.color() == shown, "a fixed choice no longer follows"


def test_given_negative_colours_round_trip(qtbot):
    from helspin.ui.preferences_dialog import default_styles

    given = default_styles()
    given[2]["neg_color"] = "#117733"
    dialog = _prefs(qtbot, given)
    out = dialog.styles()
    assert out[2]["neg_color"] == "#117733"
    assert not dialog._negatives[2]._auto.isChecked()
    assert out[0]["neg_color"] is None


def test_old_styles_without_a_negative_colour_are_automatic(qtbot):
    """Styles saved before 0.9.30 have no neg_color key."""
    old = [{"color": "#0072B2", "style": "-", "width": 1.0}]
    dialog = _prefs(qtbot, old)
    assert dialog.styles()[0]["neg_color"] is None


def test_apply_palette_and_reset_make_every_negative_automatic(qtbot):
    from helspin.ui.preferences_dialog import default_styles

    given = default_styles()
    for entry in given:
        entry["neg_color"] = "#117733"
    dialog = _prefs(qtbot, given)
    dialog._apply_palette()
    assert all(s["neg_color"] is None for s in dialog.styles())

    dialog = _prefs(qtbot, given)
    dialog._reset()
    assert all(s["neg_color"] is None for s in dialog.styles())


def test_slot_negative_colours_reach_the_canvas(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    styles = canvas.slot_styles()
    styles[0]["neg_color"] = "#117733"
    canvas.apply_styles(styles)
    assert canvas.traces[0].color_negative == "#117733"
    assert canvas.traces[1].color_negative is None
    assert canvas.contour_colours(canvas.traces[0])[1] == "#117733"


def test_a_new_2d_spectrum_takes_its_slots_negative_colour(qtbot):
    canvas = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(canvas)
    styles = canvas.slot_styles()
    styles[0]["neg_color"] = "#117733"
    canvas.apply_styles(styles)
    canvas.handle_mime_data(_mime("/d/a"))
    qtbot.waitUntil(lambda: len(canvas.traces) == 1, timeout=3000)
    assert canvas.traces[0].color_negative == "#117733"


def test_rubbish_slot_negative_colour_means_automatic(qtbot):
    canvas = _canvas(qtbot)
    styles = canvas.slot_styles()
    styles[0]["neg_color"] = 42
    canvas.apply_styles(styles)
    assert canvas.traces[0].color_negative is None


def test_slot_negative_colours_are_saved_and_loaded(tmp_path, monkeypatch):
    from helspin.ui.preferences_dialog import default_styles

    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr(
        settings_module, "_settings", lambda: QSettings(ini, QSettings.IniFormat)
    )
    styles = default_styles()
    styles[3]["neg_color"] = "#117733"
    settings_module.save_slot_styles(styles)
    loaded = settings_module.load_slot_styles()
    assert loaded[3]["neg_color"] == "#117733"
    assert loaded[0]["neg_color"] is None

    # Saved by an earlier version (no key) or edited by hand (not a string).
    raw = [{"color": "#000000", "style": "-", "width": 1.0},
           {"color": "#000000", "style": "-", "width": 1.0, "neg_color": 5}]
    QSettings(ini, QSettings.IniFormat).setValue(
        "appearance/slot_styles", json.dumps(raw)
    )
    loaded = settings_module.load_slot_styles()
    assert [e["neg_color"] for e in loaded] == [None, None]


def test_preferences_ok_applies_and_saves_the_negative_colours(
    qtbot, window, monkeypatch
):
    """The whole path: Preferences -> OK -> canvas and saved settings."""
    import helspin.__main__ as main_module
    from helspin.ui.preferences_dialog import PreferencesDialog

    class Accepting(PreferencesDialog):
        def exec(self):
            self._negatives[0].set_explicit("#117733")
            return PreferencesDialog.Accepted

    monkeypatch.setattr(main_module, "PreferencesDialog", Accepting)
    _load_2d(qtbot, window, "/d/a")
    window._preferences()
    assert window._canvas.traces[0].color_negative == "#117733"
    assert settings_module.load_slot_styles()[0]["neg_color"] == "#117733"


# --- Neg colour menu: Show / Hide, per spectrum (0.9.30; wording 0.9.31) ---


def test_one_spectrums_negatives_can_be_hidden(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    neg_a = canvas.contour_colours(canvas.traces[0])[1].upper()
    neg_b = canvas.contour_colours(canvas.traces[1])[1].upper()
    canvas.set_negative_visible(0, False)
    drawn = {c for _l, c in _contour_sets(canvas)}
    assert neg_a not in drawn and neg_b in drawn
    # Its name loses the key; the other spectrum keeps it.
    texts = _texts(canvas._axes)
    assert ("−", neg_a) not in texts and ("−", neg_b) in texts
    canvas.set_negative_visible(0, True)
    assert neg_a in {c for _l, c in _contour_sets(canvas)}
    canvas.set_negative_visible(9, False)        # out of range: ignored


def test_hidden_negatives_with_neg_only_draw_nothing_for_that_spectrum(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_contour_sign(canvas.CONTOUR_NEGATIVE)
    canvas.set_negative_visible(0, False)
    assert _contour_sets(canvas) == []
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)
    assert len(_contour_sets(canvas)) == 1, "positive contours are unaffected"


def test_hidden_negatives_survive_session_and_undo(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_negative_visible(0, False)
    state = json.loads(json.dumps(canvas.session_state()))
    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    assert restored.restore_session(state) == []
    assert restored.traces[0].show_negative is False

    del state["spectra"][0]["show_negative"]      # a pre-0.9.30 session
    assert restored.restore_session(state) == []
    assert restored.traces[0].show_negative is True

    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)   # an undoable step
    canvas.set_negative_visible(0, True)
    canvas.undo()
    assert canvas.traces[0].show_negative is False


def test_neg_colour_menu_has_show_and_hide(qtbot):
    panel = SpectrumListPanel()
    qtbot.addWidget(panel)
    panel.set_mode("2D")
    hidden = _T(1.0, 12, "#0072B2")
    hidden.show_negative = False
    panel.set_traces([_T(1.0, 12, "#000000"), hidden], 0)
    got = []
    panel.negativeVisibilityChanged.connect(lambda i, v: got.append((i, v)))

    assert panel._neg_shown_action.text() == "Show"
    assert panel._neg_hidden_action.text() == "Hide"
    assert panel._neg_shown_action.isChecked()
    assert not panel._neg_hidden_action.isChecked()
    assert panel._neg_color_button.text() == "Neg colour"

    panel._list.setCurrentRow(1)            # the menu follows the selection
    assert panel._neg_hidden_action.isChecked()
    assert panel._neg_color_button.text() == "Neg hidden"

    panel._neg_shown_action.trigger()
    panel._neg_hidden_action.trigger()
    assert got == [(1, True), (1, False)]
    assert panel._neg_hidden_action.isChecked() != panel._neg_shown_action.isChecked()


def test_neg_shown_menu_reaches_the_canvas(qtbot, window):
    _load_2d(qtbot, window, "/d/a")
    window._spectrum_list._neg_hidden_action.trigger()
    assert window._canvas.traces[0].show_negative is False
    assert window._spectrum_list._neg_color_button.text() == "Neg hidden"
    window._spectrum_list._neg_shown_action.trigger()
    assert window._canvas.traces[0].show_negative is True
