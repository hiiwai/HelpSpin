"""Left / Right halves beside Full, and fast 2D contouring (0.9.31).

Left and Right show the left or right half of what Full shows -- in 2D the
F2 axis, with F1 in full. Contouring was made fast without changing a single
line inside the view:

* only the part of the matrix under the view (plus a margin) is contoured,
  and the lines inside the view are exactly those of the whole map;
* the noise statistics are computed once per matrix, not on every redraw;
* lines are cached per level, so a redraw that changes no geometry (colour,
  opacity, labels) generates no contours, and one more contour level costs
  one level.
"""

import json

import numpy as np
import pytest
from matplotlib.contour import ContourSet
from matplotlib.figure import Figure
from PySide6.QtCore import QMimeData, QSettings

import helspin.core.settings as settings_module
import helspin.ui.spectrum_canvas as canvas_module
from helspin.ui.adjustment_bar import AdjustmentBar
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.spectrum_canvas import SpectrumCanvas, crop_slice

pytestmark = pytest.mark.usefixtures("qapp")

N1, N2 = 60, 140
F2 = (12.0, -2.0)      # 1H, descending as ppm axes are
F1 = (135.0, 100.0)    # 15N


class _Axis:
    def __init__(self, n, hi, lo):
        self.size = n
        self._v = np.linspace(hi, lo, n)

    def ppm_scale(self):
        return self._v


def _matrix(seed=5, nan=False):
    rng = np.random.default_rng(seed)
    f1 = np.arange(N1)[:, None]
    f2 = np.arange(N2)[None, :]
    m = rng.normal(0.0, 1.0, (N1, N2))
    for c1, c2, amp in ((10, 20, 80), (30, 45, -60), (45, 100, 50),
                        (20, 125, 40), (50, 70, -30)):
        m += amp * np.exp(-(((f1 - c1) / 2.5) ** 2 + ((f2 - c2) / 2.0) ** 2))
    if nan:
        m[5:8, 10:15] = np.nan
    return m


class _Data2D:
    def __init__(self, nan=False):
        self.real = _matrix(nan=nan)
        self.axis_f1 = _Axis(N1, *F1)
        self.axis_f2 = _Axis(N2, *F2)
        self.ns = 1
        self.rg = 1.0


class _Data1D:
    def __init__(self, hi=10.0, lo=0.0, n=200):
        self.real = np.exp(-((np.arange(n) - n / 3) / 4.0) ** 2) * 100
        self.axis = _Axis(n, hi, lo)
        self.ns = 1
        self.rg = 1.0


class _Reader:
    def __init__(self, nan=False):
        self.nan = nan

    def read_2d(self, path, procno=1):
        return _Data2D(self.nan)

    def read_1d(self, path, procno=1):
        if str(path).endswith("wide"):
            return _Data1D(14.0, -1.0)
        return _Data1D()


def _mime(*paths, dim=2):
    items = [{"path": p, "dimensionality": dim, "label": p.rsplit("/", 1)[-1]}
             for p in paths]
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps(items).encode("utf-8"))
    return mime


def _canvas(qtbot, paths=("/d/a",), dim=2, nan=False):
    canvas = SpectrumCanvas(reader=_Reader(nan))
    qtbot.addWidget(canvas)
    canvas.handle_mime_data(_mime(*paths, dim=dim))
    qtbot.waitUntil(lambda: len(canvas.traces) == len(paths), timeout=3000)
    if dim == 2:
        canvas.set_contour_sign(canvas.CONTOUR_BOTH)
    return canvas


def _contour_sets(canvas):
    return [c for ax in canvas._figure.axes for c in ax.collections
            if isinstance(c, ContourSet)]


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


# --- crop_slice --------------------------------------------------------------


@pytest.mark.parametrize("ascending", [False, True])
def test_crop_slice_brackets_the_view(ascending):
    axis = np.linspace(10.0, 0.0, 11)          # 10, 9, ..., 0
    if ascending:
        axis = axis[::-1]
    got = axis[crop_slice(axis, 7.5, 3.2, margin=0)]
    assert sorted(got) == [3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    # Either argument order; exact grid values are included, not widened.
    got = axis[crop_slice(axis, 3.0, 8.0, margin=0)]
    assert sorted(got) == [3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    # The margin adds points beyond each edge, clamped to the data.
    got = axis[crop_slice(axis, 7.5, 3.2, margin=2)]
    assert sorted(got) == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]


def test_crop_slice_keeps_the_cell_of_a_view_narrower_than_one_point():
    axis = np.linspace(10.0, 0.0, 11)
    assert sorted(axis[crop_slice(axis, 5.6, 5.4, margin=0)]) == [5.0, 6.0]


def test_crop_slice_edges_and_degenerate_axes():
    axis = np.linspace(10.0, 0.0, 11)
    whole = axis[crop_slice(axis, 50.0, -50.0)]
    assert whole.size == 11
    outside = axis[crop_slice(axis, 30.0, 20.0)]
    assert 1 <= outside.size <= 3 and outside.max() == 10.0
    assert crop_slice(np.array([5.0]), 6.0, 4.0) == slice(0, 1)
    assert crop_slice(np.array([]), 6.0, 4.0) == slice(0, 0)


def test_crop_slice_always_covers_the_view_inside_the_data():
    rng = np.random.default_rng(3)
    for ascending in (False, True):
        axis = np.linspace(10.0, -2.0, 97)
        if ascending:
            axis = axis[::-1]
        for _ in range(300):
            a, b = rng.uniform(-2.0, 10.0, 2)
            high, low = max(a, b), min(a, b)
            got = axis[crop_slice(axis, high, low, margin=0)]
            assert got.min() <= low and got.max() >= high


# --- the lines inside the view are those of the whole map --------------------


def _inside(vertices, f2, f1, inset=1e-9):
    x, y = vertices[:, 0], vertices[:, 1]
    keep = ((x < max(f2) - inset) & (x > min(f2) + inset)
            & (y < max(f1) - inset) & (y > min(f1) + inset))
    return vertices[keep]


def _same_points(a, b):
    """Every vertex of each set lies on one of the other's.

    Not exact equality: contourpy may walk a line from its other end when it
    starts at a different place, interpolating an edge from the opposite
    point -- a difference in the last bit (1e-14 ppm), nothing visible.
    Not equal counts either: a loop cut outside the view is an open line,
    so it lacks the repeated closing vertex of the same loop drawn whole.
    """
    from scipy.spatial import cKDTree

    assert (len(a) == 0) == (len(b) == 0)
    if len(a) == 0:
        return
    assert cKDTree(b).query(a)[0].max() < 1e-9
    assert cKDTree(a).query(b)[0].max() < 1e-9


@pytest.mark.parametrize("view", [
    ((9.3, 6.1), (131.0, 112.0)),          # a zoom
    ((12.0, 5.0), (135.0, 100.0)),         # the Left half
    ((5.02, 4.97), (120.01, 119.98)),      # smaller than one grid cell
])
def test_cropped_contours_match_contouring_the_whole_map(qtbot, view):
    f2, f1 = view
    canvas = _canvas(qtbot)
    canvas.set_f2_range(*f2)
    canvas.set_f1_range(*f1)
    trace = canvas.traces[0]
    reference = Figure().add_subplot()
    for cs in _contour_sets(canvas):
        old = reference.contour(trace.ppm_f2, trace.ppm_f1, trace.matrix,
                                levels=list(cs.levels))
        for mine, theirs in zip(cs.get_paths(), old.get_paths()):
            _same_points(_inside(mine.vertices, f2, f1),
                         _inside(theirs.vertices, f2, f1))


def test_zoomed_contours_carry_only_the_view(qtbot):
    """Fewer vertices when zoomed: the speed, and smaller vector exports."""
    canvas = _canvas(qtbot)
    full = sum(len(p.vertices) for cs in _contour_sets(canvas)
               for p in cs.get_paths())
    canvas.set_f2_range(9.0, 7.0)
    canvas.set_f1_range(130.0, 120.0)
    zoomed = sum(len(p.vertices) for cs in _contour_sets(canvas)
                 for p in cs.get_paths())
    assert 0 < zoomed < full / 3


def test_levels_are_exactly_those_of_0_9_30(qtbot):
    """Cached statistics, same ladder: the 0.9.30 computation, verbatim."""
    canvas = _canvas(qtbot)
    trace = canvas.traces[0]

    def old(trace):
        finite = trace.matrix[np.isfinite(trace.matrix)]
        median = float(np.median(finite))
        mad = float(np.median(np.abs(finite - median))) * 1.4826
        sigma = mad if mad > 0 else float(np.nanstd(finite))
        base = sigma * float(trace.contour_base_sigma or 4.0)
        base = base / max(trace.y_scale, 1e-9)
        peak = float(np.nanmax(np.abs(finite)))
        if base <= 0 or peak <= base:
            base = peak / 20.0 if peak > 0 else 1.0
        n = max(2, int(trace.contour_levels))
        ratio = float(trace.contour_factor)
        if not np.isfinite(ratio) or ratio <= 1.0:
            ratio = 1.3
        ladder = sorted({float(base * (ratio ** i)) for i in range(n)
                         if np.isfinite(base * (ratio ** i))})
        low, high = float(np.min(finite)), float(np.max(finite))
        return ([v for v in ladder if low < v < high],
                sorted(-v for v in ladder if low < -v < high))

    for scale, count, factor, sigma in ((1.0, 12, 1.3, 4.0), (3.5, 7, 1.7, 2.5),
                                        (0.2, 20, 1.1, 6.0), (1.0, 5, 0.9, 0.0)):
        trace.y_scale, trace.contour_levels = scale, count
        trace.contour_factor, trace.contour_base_sigma = factor, sigma
        assert canvas.contour_levels_for(trace) == old(trace)


# --- the cache ----------------------------------------------------------------


class _Counting:
    """Wraps contourpy.contour_generator to count generators and levels."""

    def __init__(self, monkeypatch):
        self.generators = 0
        self.levels = 0
        real = canvas_module.contourpy.contour_generator
        counter = self

        class Proxy:
            def __init__(self, gen):
                self._gen = gen

            def lines(self, level):
                counter.levels += 1
                return self._gen.lines(level)

        def wrapped(*args, **kwargs):
            counter.generators += 1
            return Proxy(real(*args, **kwargs))

        monkeypatch.setattr(canvas_module.contourpy, "contour_generator",
                            wrapped)

    def reset(self):
        self.generators = self.levels = 0


def test_style_changes_generate_no_contours(qtbot, monkeypatch):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    count = _Counting(monkeypatch)
    canvas.set_trace_color(0, "#117733")
    canvas.set_trace_opacity(0.5)
    canvas.set_negative_color(1, "#AA3377")
    canvas.set_labels_visible(False)
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)    # a subset: cached
    canvas._redraw()
    assert count.generators == 0
    assert _contour_sets(canvas), "still drawn"


def test_one_more_level_computes_one_level(qtbot, monkeypatch):
    canvas = _canvas(qtbot)
    trace = canvas.traces[0]
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)
    trace.contour_levels = 4          # well below the data maximum
    canvas._redraw()
    before = canvas.contour_levels_for(trace)[0]
    count = _Counting(monkeypatch)
    trace.contour_levels += 1
    canvas._redraw()
    after = canvas.contour_levels_for(trace)[0]
    assert len(after) == len(before) + 1
    assert count.levels == 1


def test_statistics_are_computed_once_per_matrix(qtbot, monkeypatch):
    canvas = _canvas(qtbot)
    made = []
    real = canvas_module._MapStats.__init__

    def counting(self, data):
        made.append(1)
        real(self, data)

    monkeypatch.setattr(canvas_module._MapStats, "__init__", counting)
    trace = canvas.traces[0]
    for _ in range(3):
        trace.contour_levels += 1
        canvas._redraw()
    canvas.set_f2_range(8.0, 4.0)
    assert made == []
    # A reload assigns a new matrix: new statistics, new lines.
    trace.matrix = trace.matrix * 2.0
    canvas._redraw()
    assert made == [1]


def test_a_new_matrix_is_contoured_afresh(qtbot):
    canvas = _canvas(qtbot)
    trace = canvas.traces[0]
    first = [p.vertices.copy() for cs in _contour_sets(canvas)
             for p in cs.get_paths()]
    trace.matrix = np.roll(trace.matrix, 7, axis=1)
    canvas._redraw()
    second = [p.vertices for cs in _contour_sets(canvas)
              for p in cs.get_paths()]
    assert any(a.shape != b.shape or not np.array_equal(a, b)
               for a, b in zip(first, second))


def test_cache_forgets_removed_spectra_and_stays_one_view_big(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    assert len(canvas._contour_cache) == 2
    canvas.remove_trace("/d/b")
    assert len(canvas._contour_cache) == 1
    trace = canvas.traces[0]
    entry = canvas._contour_cache[id(trace)]
    for factor in (1.2, 1.4, 1.6, 1.8):
        trace.contour_factor = factor
        canvas._redraw()
    positive, negative = canvas.contour_levels_for(trace)
    assert set(entry.lines) == set(positive) | set(negative)
    # Hidden is kept (showing it again is instant); removing the last 2D map
    # switches to 1D and must still release its matrix.
    canvas.set_trace_visible(0, False)
    assert len(canvas._contour_cache) == 1
    canvas.remove_trace("/d/a")
    assert canvas._contour_cache == {}


# --- awkward data and views ---------------------------------------------------


def test_nan_in_a_map_is_masked_not_fatal(qtbot):
    canvas = _canvas(qtbot, nan=True)
    assert canvas._contour_cache[id(canvas.traces[0])].stats.masked
    assert _contour_sets(canvas)
    canvas.set_f2_range(11.0, 9.0)          # the NaN block is in this view
    canvas.set_f1_range(135.0, 125.0)


def test_a_view_outside_the_data_draws_nothing_and_does_not_fail(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_f2_range(60.0, 40.0)
    canvas.set_f1_range(20.0, 10.0)
    assert _contour_sets(canvas) == []
    canvas.full_range()
    assert _contour_sets(canvas)


def test_stacked_panels_are_cropped_too(qtbot):
    canvas = _canvas(qtbot, paths=("/d/a", "/d/b"))
    canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
    canvas.set_f2_range(9.0, 6.0)
    sets = _contour_sets(canvas)
    assert {id(cs.axes) for cs in sets} == {id(a) for a in canvas._figure.axes}


# --- Left / Right on the canvas ------------------------------------------------


def test_halves_in_2d_split_f2_and_show_f1_in_full(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_f1_range(125.0, 110.0)
    seen = []
    canvas.viewChanged.connect(lambda: seen.append(1))
    assert canvas.half_range("left") is True
    assert canvas.f2_range() == (12.0, 5.0)
    assert canvas.f1_range() is None
    assert canvas.half_range("right") is True
    assert canvas.f2_range() == (5.0, -2.0)
    assert seen == [1, 1]
    ax = canvas._figure.axes[0]
    assert ax.get_xlim() == (5.0, -2.0)
    assert ax.get_ylim() == (135.0, 100.0)


def test_halves_undo(qtbot):
    canvas = _canvas(qtbot)
    canvas.set_f2_range(9.0, 6.0)
    canvas.set_f1_range(130.0, 120.0)
    canvas.half_range("left")
    canvas.undo()
    assert canvas.f2_range() == (9.0, 6.0)
    assert canvas.f1_range() == (130.0, 120.0)


def test_halves_in_1d_use_the_union_of_the_spectra(qtbot):
    canvas = _canvas(qtbot, paths=("/d/s", "/d/wide"), dim=1)
    assert canvas.mode() == "1D"
    canvas.half_range("left")
    assert canvas.ppm_range() == (14.0, 6.5)
    canvas.half_range("right")
    assert canvas.ppm_range() == (6.5, -1.0)
    canvas.set_trace_visible(1, False)        # only 10 -> 0 is left
    canvas.half_range("left")
    assert canvas.ppm_range() == (10.0, 5.0)


def test_halves_with_nothing_loaded_change_nothing(qtbot):
    canvas = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(canvas)
    assert canvas.half_range("left") is False
    assert canvas.half_range("right") is False
    assert not canvas.can_undo()
    with pytest.raises(ValueError):
        canvas.half_range("middle")


# --- Left / Right buttons -------------------------------------------------------


def test_left_and_right_sit_right_after_full():
    bar = AdjustmentBar()
    layout = bar.layout()
    widgets = [layout.itemAt(i).widget() for i in range(4)]
    assert widgets[:3] == [bar._full_button, bar._left_half_button,
                           bar._right_half_button]
    assert bar._left_half_button.text() == "Left"
    assert bar._right_half_button.text() == "Right"


def test_left_and_right_are_disabled_until_there_is_a_figure(qtbot):
    bar = AdjustmentBar()
    assert not bar._left_half_button.isEnabled()
    assert not bar._right_half_button.isEnabled()
    bar.set_enabled_for_figure(True)
    got = []
    bar.halfRequested.connect(got.append)
    bar._left_half_button.click()
    bar._right_half_button.click()
    assert got == ["left", "right"]


def test_buttons_drive_the_canvas_and_the_range_boxes(qtbot, window):
    window._canvas.handle_mime_data(_mime("/d/a"))
    qtbot.waitUntil(lambda: len(window._canvas.traces) == 1, timeout=3000)
    bar = window._adjustment_bar
    bar._left_half_button.click()
    assert window._canvas.f2_range() == (12.0, 5.0)
    assert bar.current_range() == pytest.approx((12.0, 5.0))
    assert bar.f1_range() == pytest.approx((135.0, 100.0))
    bar._right_half_button.click()
    assert bar.current_range() == pytest.approx((5.0, -2.0))
    bar._full_button.click()
    assert window._canvas.f2_range() is None
    assert bar.current_range() == pytest.approx((12.0, -2.0))


def test_left_and_right_do_not_widen_the_window(qtbot):
    """The bar sets the window's minimum width. Left / Right at Qt's 80 px
    took it from 1229 to 1401 px in 2D -- wider than many laptop screens --
    so the bar's buttons are sized to their text, and the bar with Left and
    Right is no wider than it was without them."""
    from PySide6.QtWidgets import QPushButton

    bar = AdjustmentBar()
    qtbot.addWidget(bar)
    bar.set_mode("2D")
    fitted = [bar._full_button, bar._left_half_button, bar._right_half_button,
              bar._apply_button, bar._zoom_toggle, bar._y_zoom_toggle,
              bar._f1_apply]
    new_buttons = (bar._left_half_button, bar._right_half_button)
    for button in fitted:
        text = button.fontMetrics().horizontalAdvance(button.text())
        natural = QPushButton(button.text()).sizeHint().width()
        assert text < button.maximumWidth() <= natural, button.text()
    spacing = bar.layout().spacing()
    as_in_0_9_30 = (
        bar.minimumSizeHint().width()
        - sum(b.maximumWidth() for b in fitted)
        + sum(QPushButton(b.text()).sizeHint().width()
              for b in fitted if b not in new_buttons)
        - 2 * spacing
    )
    assert bar.minimumSizeHint().width() <= as_in_0_9_30
