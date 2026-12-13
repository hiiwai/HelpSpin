"""0.9.34: 1D traces through the 2D maps at the cursor.

Requested: "in 2D mode the cursor can show the trace at the current cursor
position -- right menu: show trace F1, or F2, or both". Rules pinned here:

* right-click (2D only) offers Trace F2 (row), Trace F1 (column) and
  Trace F1 + F2 as checkable items; a second click on the checked one turns
  traces off;
* the row is the data row nearest the cursor's F1, drawn along F2 with its
  baseline at THAT row's ppm, positive up the screen; the column likewise,
  positive to the left (towards higher ppm);
* every drawn map gets its slice, all in the one trace style from
  Preferences (0.9.35: colour, width, line style, opacity); one scale
  for all of them (intensity x Y scale, the tallest value in view reaching
  the trace height), so overlaid maps compare as scaled;
* side by side, every panel shows its map's slice, and the hovered panel
  (not only the first) has the crosshair;
* the traces are an overlay like the crosshair: gone on leaving the plot,
  on a redraw and in every exported image; nothing in sessions or undo.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import QMimeData

from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.spectrum_canvas import SpectrumCanvas

pytestmark = pytest.mark.usefixtures("qapp")

F1 = np.linspace(130.0, 100.0, 61)       # descending, 0.5 ppm per row
F2 = np.linspace(10.0, 6.0, 81)          # descending, 0.05 ppm per point
PEAK_F1, PEAK_F2 = 115.0, 8.0            # exactly on a grid point


class _Axis:
    def __init__(self, values):
        self._v = values
        self.size = values.size

    def ppm_scale(self):
        return self._v


class _Data2D:
    def __init__(self, matrix, f1=F1, f2=F2):
        self.real = matrix
        self.axis_f1 = _Axis(f1)
        self.axis_f2 = _Axis(f2)
        self.ns, self.rg = 1, 1.0


def peak_map(amplitude=100.0, f1=F1, f2=F2, centre=(PEAK_F1, PEAK_F2)):
    y, x = np.meshgrid(f1, f2, indexing="ij")
    return amplitude * np.exp(-(((x - centre[1]) / 0.1) ** 2
                                + ((y - centre[0]) / 1.0) ** 2))


class _Reader:
    def __init__(self, maps):
        self.maps = maps

    def read_2d(self, path, procno=1):
        value = self.maps[str(path).rsplit("/", 1)[-1]]
        return value if isinstance(value, _Data2D) else _Data2D(value)

    def read_1d(self, path, procno=1):
        raise AssertionError("2D only")


class Move:
    def __init__(self, axes, xdata, ydata):
        self.inaxes = axes
        self.xdata, self.ydata = xdata, ydata
        self.button = None
        self.x = self.y = 0


def canvas_with(qtbot, **maps) -> SpectrumCanvas:
    canvas = SpectrumCanvas(reader=_Reader(maps))
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    items = [{"path": f"/d/{name}", "dimensionality": 2, "label": name}
             for name in maps]
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps(items).encode("utf-8"))
    canvas.handle_mime_data(mime)
    qtbot.waitUntil(lambda: len(canvas.traces) == len(maps)
                    and not canvas._inflight, timeout=5000)
    return canvas


def cursor_lines(canvas, kind=None):
    lines = [a for a in (canvas._crosshair or ())
             if (a.get_gid() or "").startswith("cursor-trace")]
    if kind is not None:
        lines = [a for a in lines if a.get_gid() == f"cursor-trace-{kind}"]
    return lines


def menu_items(canvas) -> dict:
    return {a.text(): a for a in canvas.build_context_menu().actions()
            if a.text()}


# --- the menu ------------------------------------------------------------------


def test_the_trace_items_are_in_the_2d_menu(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    items = menu_items(canvas)
    for text in ("Trace F2 (row)", "Trace F1 (column)", "Trace F1 + F2"):
        assert items[text].isCheckable() and not items[text].isChecked()
    assert items["Trace off"].isCheckable() and items["Trace off"].isChecked()
    height = items["Trace height"]
    assert not height.isEnabled()          # nothing to size while off
    assert [a.text() for a in height.menu().actions()] == [
        "Taller", "Shorter", "Reset"]


def test_menu_items_toggle_and_exclude_each_other(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    menu_items(canvas)["Trace F2 (row)"].trigger()
    assert canvas.trace_mode() == canvas.TRACE_F2
    items = menu_items(canvas)
    assert items["Trace F2 (row)"].isChecked()
    assert not items["Trace F1 (column)"].isChecked()
    assert items["Trace height"].isEnabled()
    items["Trace F1 + F2"].trigger()
    assert canvas.trace_mode() == canvas.TRACE_BOTH
    menu_items(canvas)["Trace F1 + F2"].trigger()       # clicked again: off
    assert canvas.trace_mode() == canvas.TRACE_OFF
    menu_items(canvas)["Trace F1 (column)"].trigger()
    assert not menu_items(canvas)["Trace off"].isChecked()
    menu_items(canvas)["Trace off"].trigger()            # 0.9.35: explicit off
    assert canvas.trace_mode() == canvas.TRACE_OFF
    assert menu_items(canvas)["Trace off"].isChecked()


def test_no_trace_items_in_1d(qtbot):
    class _Spec:
        def __init__(self):
            self.real = np.ones(64)
            self.axis = _Axis(np.linspace(10, 0, 64))
            self.ns, self.rg = 1, 1.0

    class _OneD:
        def read_1d(self, path, procno=1):
            return _Spec()

    canvas = SpectrumCanvas(reader=_OneD())
    qtbot.addWidget(canvas)
    canvas.add_dataset("/d/x", "x", 1)
    qtbot.waitUntil(lambda: len(canvas.traces) == 1, timeout=5000)
    assert not any(t.startswith("Trace") for t in menu_items(canvas))
    canvas.set_trace_mode(canvas.TRACE_BOTH)            # set, but 1D
    canvas._on_mouse_move(Move(canvas._axes, 5.0, 0.5))
    assert cursor_lines(canvas) == []
    assert canvas._crosshair is not None                # crosshair as ever


def test_unknown_mode_is_refused(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    with pytest.raises(ValueError):
        canvas.set_trace_mode("diagonal")


# --- what is drawn -----------------------------------------------------------------


def test_row_trace_is_the_nearest_row_drawn_up_the_screen(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas._on_mouse_move(Move(canvas._axes, 9.0, PEAK_F1 + 0.2))
    (line,) = cursor_lines(canvas, "f2")
    assert cursor_lines(canvas, "f1") == []
    xs, ys = np.asarray(line.get_xdata()), np.asarray(line.get_ydata())
    # Baseline at the row's own ppm (115.0), not the cursor's (115.2).
    far = np.abs(xs - PEAK_F2) > 1.0
    assert np.allclose(ys[far], PEAK_F1, atol=1e-6)
    # The peak: the tallest value in view -> TRACE_HEIGHT of the plot,
    # and UP the screen although F1 runs downwards.
    ax = canvas._axes
    bottom, top = ax.get_ylim()
    tip = ys[np.argmin(np.abs(xs - PEAK_F2))]
    assert abs(tip - PEAK_F1) == pytest.approx(
        canvas.TRACE_HEIGHT * abs(top - bottom), rel=1e-6)
    base_px = ax.transData.transform((PEAK_F2, PEAK_F1))[1]
    tip_px = ax.transData.transform((PEAK_F2, tip))[1]
    assert tip_px > base_px                              # up the screen
    # Only the view's columns, and the limits untouched by plotting.
    assert xs.max() <= F2.max() and xs.min() >= F2.min()
    assert ax.get_ylim() == (bottom, top)


def test_column_trace_points_left_on_the_screen(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_F1)
    canvas._on_mouse_move(Move(canvas._axes, PEAK_F2 + 0.01, 125.0))
    (line,) = cursor_lines(canvas, "f1")
    xs, ys = np.asarray(line.get_xdata()), np.asarray(line.get_ydata())
    far = np.abs(ys - PEAK_F1) > 10.0
    assert np.allclose(xs[far], PEAK_F2, atol=1e-6)      # nearest column
    ax = canvas._axes
    left, right = ax.get_xlim()
    tip = xs[np.argmin(np.abs(ys - PEAK_F1))]
    assert abs(tip - PEAK_F2) == pytest.approx(
        canvas.TRACE_HEIGHT * abs(left - right), rel=1e-6)
    assert (ax.transData.transform((tip, PEAK_F1))[0]
            < ax.transData.transform((PEAK_F2, PEAK_F1))[0])


def test_both_draws_a_row_and_a_column(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert len(cursor_lines(canvas, "f2")) == 1
    assert len(cursor_lines(canvas, "f1")) == 1
    assert canvas._crosshair[0].get_xdata()[0] == pytest.approx(8.0)


def test_overlaid_maps_share_one_scale_and_one_trace_colour(qtbot):
    """Half the intensity -> half the trace: one scale for every map."""
    canvas = canvas_with(qtbot, a=peak_map(100.0), b=peak_map(50.0))
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas._on_mouse_move(Move(canvas._axes, 9.0, PEAK_F1))
    lines = cursor_lines(canvas, "f2")
    assert len(lines) == 2
    heights = [np.max(np.abs(np.asarray(line.get_ydata()) - PEAK_F1)) for line in lines]
    assert heights[1] == pytest.approx(heights[0] / 2, rel=1e-6)
    # 0.9.35: one colour for every map's trace (Preferences), not the map's
    assert {line.get_color() for line in lines} == {
        canvas.cursor_trace_style()["color"]}


def test_y_scale_scales_the_trace_of_that_map(qtbot):
    canvas = canvas_with(qtbot, a=peak_map(100.0), b=peak_map(50.0))
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas.traces[1].y_scale = 2.0       # b matched to a
    canvas._on_mouse_move(Move(canvas._axes, 9.0, PEAK_F1))
    a, b = cursor_lines(canvas, "f2")
    assert np.allclose(a.get_ydata(), b.get_ydata())


def test_trace_height_taller_shorter_reset(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_F2)

    def height():
        canvas._on_mouse_move(Move(canvas._axes, 9.0, PEAK_F1))
        (line,) = cursor_lines(canvas)
        return np.max(np.abs(np.asarray(line.get_ydata()) - PEAK_F1))

    base = height()
    canvas.scale_trace_height(canvas.TRACE_HEIGHT_STEP)
    assert height() == pytest.approx(base * canvas.TRACE_HEIGHT_STEP)
    canvas.scale_trace_height(1 / canvas.TRACE_HEIGHT_STEP ** 2)
    assert height() == pytest.approx(base / canvas.TRACE_HEIGHT_STEP)
    canvas.scale_trace_height(None)
    assert height() == pytest.approx(base)
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        canvas.scale_trace_height(bad)
    assert canvas.trace_height() == canvas.TRACE_HEIGHT
    canvas.scale_trace_height(1e9)
    assert canvas.trace_height() == canvas.TRACE_HEIGHT_LIMITS[1]
    canvas.scale_trace_height(1e-9)
    assert canvas.trace_height() == canvas.TRACE_HEIGHT_LIMITS[0]


def test_menu_shows_the_trace_at_the_right_click_point(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas._context_point = (8.0, 115.0)
    menu_items(canvas)["Trace F2 (row)"].trigger()
    assert len(cursor_lines(canvas, "f2")) == 1
    before = np.max(np.abs(cursor_lines(canvas)[0].get_ydata() - 115.0))
    menu_items(canvas)["Trace height"].menu().actions()[0].trigger()  # Taller
    after = np.max(np.abs(cursor_lines(canvas)[0].get_ydata() - 115.0))
    assert after == pytest.approx(before * canvas.TRACE_HEIGHT_STEP)
    menu_items(canvas)["Trace F2 (row)"].trigger()                    # off
    assert cursor_lines(canvas) == []


def test_a_map_the_cursor_is_not_over_gets_no_trace(qtbot):
    """b covers F1 100..115 only: above it, only a has a row."""
    f1_b = np.linspace(115.0, 100.0, 31)
    canvas = canvas_with(qtbot, a=peak_map(),
                         b=_Data2D(peak_map(f1=f1_b, centre=(110.0, 8.0)),
                                   f1=f1_b))
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas._on_mouse_move(Move(canvas._axes, 9.0, 125.0))
    assert len(cursor_lines(canvas, "f2")) == 1
    canvas._on_mouse_move(Move(canvas._axes, 9.0, 110.0))
    assert len(cursor_lines(canvas, "f2")) == 2


def test_the_scale_follows_the_view(qtbot):
    """Zoomed to a region without the big peak, the small one fills the
    trace height: the reference is what is IN VIEW."""
    m = peak_map(100.0) + peak_map(10.0, centre=(105.0, 7.0))
    canvas = canvas_with(qtbot, a=m)
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas.set_f1_range(110.0, 100.0)
    canvas.set_f2_range(7.5, 6.5)
    canvas._on_mouse_move(Move(canvas._axes, 7.2, 105.0))
    (line,) = cursor_lines(canvas)
    bottom, top = canvas._axes.get_ylim()
    height = np.max(np.abs(np.asarray(line.get_ydata()) - 105.0))
    assert height == pytest.approx(canvas.TRACE_HEIGHT * abs(top - bottom),
                                   rel=1e-3)


def test_flat_and_nan_maps_draw_nothing_and_do_not_fail(qtbot):
    nan_map = peak_map()
    nan_map[:] = np.nan
    canvas = canvas_with(qtbot, z=np.zeros((F1.size, F2.size)), n=nan_map)
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert cursor_lines(canvas) == []
    assert canvas._crosshair is not None


def test_partly_nan_map_still_traces(qtbot):
    m = peak_map()
    m[:, :10] = np.nan
    canvas = canvas_with(qtbot, a=m)
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert len(cursor_lines(canvas)) == 1


# --- side by side --------------------------------------------------------------


def test_side_by_side_every_panel_traces_and_the_hovered_one_has_the_crosshair(qtbot):
    canvas = canvas_with(qtbot, a=peak_map(), b=peak_map(60.0))
    canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
    panels = [ax for ax, _maps in canvas._map_axes]
    assert len(panels) == 2
    canvas.set_trace_mode(canvas.TRACE_F2)
    canvas._on_mouse_move(Move(panels[1], 9.0, PEAK_F1))
    lines = cursor_lines(canvas, "f2")
    assert {id(line.axes) for line in lines} == {id(ax) for ax in panels}
    vline = canvas._crosshair[0]
    assert vline.axes is panels[1]        # before 0.9.34: first panel only


def test_crosshair_alone_on_a_second_panel(qtbot):
    canvas = canvas_with(qtbot, a=peak_map(), b=peak_map())
    canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
    second = canvas._map_axes[1][0]
    with qtbot.waitSignal(canvas.cursorMoved, timeout=1000) as blocker:
        canvas._on_mouse_move(Move(second, 8.5, 120.0))
    assert blocker.args == [pytest.approx(8.5), pytest.approx(120.0)]
    assert cursor_lines(canvas) == []


# --- an overlay, never content ---------------------------------------------------


def test_traces_without_the_crosshair(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_crosshair_enabled(False)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert canvas._crosshair is None
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert len(canvas._crosshair) == 2 and len(cursor_lines(canvas)) == 2


def test_leaving_redraw_and_mode_change_remove_the_traces(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    ax = canvas._axes
    canvas._on_mouse_move(Move(ax, 8.0, 115.0))
    assert cursor_lines(canvas)
    assert [line for line in ax.lines
            if (line.get_gid() or "").startswith("cursor")]   # really drawn
    canvas._on_mouse_leave(None)
    assert canvas._crosshair is None
    assert not [line for line in ax.lines
                if (line.get_gid() or "").startswith("cursor")]
    canvas._on_mouse_move(Move(ax, 8.0, 115.0))
    canvas._redraw()
    assert not [line for a in canvas._figure.axes for line in a.lines
                if (line.get_gid() or "").startswith("cursor")]
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    canvas.set_trace_mode(canvas.TRACE_OFF)
    assert canvas._crosshair is None


def test_exported_images_never_contain_the_traces(qtbot, tmp_path):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    path = tmp_path / "map.svg"
    canvas.save_image(str(path))
    text = path.read_text()
    assert "cursor-trace" not in text
    assert canvas._crosshair is None


def test_trace_mode_is_not_in_sessions_or_undo(qtbot):
    canvas = canvas_with(qtbot, a=peak_map())
    state = json.dumps(canvas.session_state())
    undo_depth = len(canvas._undo)
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas.scale_trace_height(2.0)
    canvas._context_point = (8.0, 115.0)
    menu_items(canvas)["Trace F2 (row)"].trigger()
    assert json.dumps(canvas.session_state()) == state
    assert len(canvas._undo) == undo_depth


def test_the_reference_is_cached_until_the_view_or_scale_changes(qtbot,
                                                                 monkeypatch):
    canvas = canvas_with(qtbot, a=peak_map())
    canvas.set_trace_mode(canvas.TRACE_F2)
    import helspin.ui.spectrum_canvas as module

    calls = []
    real = module.crop_slice
    monkeypatch.setattr(module, "crop_slice",
                        lambda *a, **k: calls.append(k.get("margin")) or real(*a, **k))
    for y in (110.0, 112.0, 114.0):
        canvas._on_mouse_move(Move(canvas._axes, 8.0, y))
    reference_crops = [m for m in calls if m == 0]
    assert len(reference_crops) == 2          # one reference: F1 + F2 crop
    canvas.traces[0].y_scale = 3.0
    canvas._on_mouse_move(Move(canvas._axes, 8.0, 115.0))
    assert len([m for m in calls if m == 0]) == 4
