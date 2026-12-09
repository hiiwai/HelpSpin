"""2D Subtract and Add (0.9.32), by the same rules as 1D.

Before 0.9.32 both buttons refused 2D maps ("not supported yet") and the
status bar said "pick two different 1D spectra" -- easy to miss, so the
buttons looked broken. Now A - B and A + B make a derived 2D map:

* each map's Y scale is applied first, as in 1D;
* the result covers only the ppm region both maps span, in F1 and F2, on a
  common grid with as many points per axis as the larger map -- never index
  by index;
* maps on the same grid (a titration series) are combined point by point,
  with no interpolation at all;
* a difference switches Pos-only contours to Pos + Neg, in the same undo step;
* sessions rebuild it from its recipe, and Refresh All recomputes it when a
  source is re-read (Refresh used to try to READ a difference's made-up path,
  which reported a 1D difference as unreadable).
"""

import json

import numpy as np
import pytest
from matplotlib.contour import ContourSet
from PySide6.QtCore import QItemSelectionModel, QMimeData, QSettings

import helspin.core.settings as settings_module
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.spectrum_canvas import (
    SpectrumCanvas, Trace, _resample_along, combine_maps,
)

pytestmark = pytest.mark.usefixtures("qapp")


# --- data ------------------------------------------------------------------------

class _Axis:
    def __init__(self, n, hi, lo):
        self.size = n
        self._v = np.linspace(hi, lo, n)

    def ppm_scale(self):
        return self._v


def _peaks(f1, f2, seed=0, shift=0.0):
    """A small HSQC-like map on the given ppm axes."""
    rng = np.random.default_rng(seed)
    y, x = np.meshgrid(f1, f2, indexing="ij")
    m = rng.normal(0.0, 1.0, (f1.size, f2.size))
    for cx, cy, amp in ((8.5, 120.0, 90), (7.8, 112.0, 70), (9.2, 128.0, 60)):
        m += amp * np.exp(-(((x - cx - shift) / 0.03) ** 2
                            + ((y - cy) / 0.3) ** 2))
    return m


class _Data2D:
    def __init__(self, f1, f2, matrix):
        self.real = matrix
        self.axis_f1 = _Axis(f1.size, f1[0], f1[-1])
        self.axis_f2 = _Axis(f2.size, f2[0], f2[-1])
        self.ns = 1
        self.rg = 1.0


class _Reader:
    """Maps by path: '/d/a' and '/d/b' share a grid (a titration pair),
    '/d/c' has a different grid, '/d/far' does not overlap in F1.
    ``version`` changes the data, to stand in for reprocessing."""

    grids = {
        "a": (60, 135.0, 100.0, 140, 12.0, -2.0),
        "b": (60, 135.0, 100.0, 140, 12.0, -2.0),
        "c": (47, 130.0, 105.0, 101, 10.5, 6.5),
        "far": (40, 60.0, 10.0, 140, 12.0, -2.0),
    }

    def __init__(self):
        self.version = 0
        self.reads = []

    def axes(self, name):
        n1, hi1, lo1, n2, hi2, lo2 = self.grids[name]
        return np.linspace(hi1, lo1, n1), np.linspace(hi2, lo2, n2)

    def read_2d(self, path, procno=1):
        path = str(path)
        self.reads.append(path)
        if "::" in path:
            # What the real reader does with a difference's made-up path.
            raise FileNotFoundError(path)
        name = path.rsplit("/", 1)[-1]
        f1, f2 = self.axes(name)
        shift = 0.02 if name == "b" else 0.0
        matrix = _peaks(f1, f2, seed=len(name), shift=shift)
        return _Data2D(f1, f2, matrix * (1.0 + self.version))

    def read_1d(self, path, procno=1):
        raise AssertionError("2D only")


def _mime(*paths):
    items = [{"path": p, "dimensionality": 2, "label": p.rsplit("/", 1)[-1]}
             for p in paths]
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps(items).encode("utf-8"))
    return mime


def _canvas(qtbot, *paths, reader=None):
    canvas = SpectrumCanvas(reader=reader or _Reader())
    qtbot.addWidget(canvas)
    canvas.handle_mime_data(_mime(*paths))
    qtbot.waitUntil(lambda: len(canvas.traces) == len(paths), timeout=3000)
    return canvas


def _contour_sets(canvas, axes=None):
    axes = axes or canvas._figure.axes
    return [c for ax in axes for c in ax.collections
            if isinstance(c, ContourSet)]


# --- combine_maps: the calculation --------------------------------------------------


def test_same_grid_is_point_by_point_with_scales():
    f1, f2 = np.linspace(130, 100, 30), np.linspace(10, 6, 50)
    a, b = _peaks(f1, f2, 1), _peaks(f1, f2, 2, shift=0.05)
    rf1, rf2, diff = combine_maps(f1, f2, a, 2.0, f1, f2, b, 0.5, "-")
    np.testing.assert_array_equal(rf1, f1)
    np.testing.assert_array_equal(rf2, f2)
    np.testing.assert_array_equal(diff, a * 2.0 - b * 0.5)
    _, _, total = combine_maps(f1, f2, a, 1.0, f1, f2, b, 1.0, "+")
    np.testing.assert_array_equal(total, a + b)


def test_different_grids_meet_on_the_overlap_exactly_for_a_plane():
    """Bilinear interpolation is exact for a plane, so A - B of two planes
    sampled on different grids must equal the plane difference exactly --
    which index-by-index subtraction would not."""
    f1_a, f2_a = np.linspace(135, 100, 61), np.linspace(12, -2, 141)
    f1_b, f2_b = np.linspace(128.3, 104.1, 37), np.linspace(10.7, 5.2, 77)

    def plane_a(f1, f2):
        y, x = np.meshgrid(f1, f2, indexing="ij")
        return 3.0 * x - 0.5 * y + 7.0

    def plane_b(f1, f2):
        y, x = np.meshgrid(f1, f2, indexing="ij")
        return -1.5 * x + 0.25 * y

    f1, f2, diff = combine_maps(f1_a, f2_a, plane_a(f1_a, f2_a), 1.0,
                                f1_b, f2_b, plane_b(f1_b, f2_b), 1.0, "-")
    assert (f1[0], f1[-1]) == (128.3, 104.1)       # only where both have data
    assert (f2[0], f2[-1]) == (10.7, 5.2)
    assert f1.size == 61 and f2.size == 141        # the larger map's points
    assert f1[0] > f1[-1] and f2[0] > f2[-1]        # descending, as ppm axes
    np.testing.assert_allclose(diff, plane_a(f1, f2) - plane_b(f1, f2),
                               atol=1e-9)


def test_index_by_index_would_have_been_wrong():
    f1_a, f2_a = np.linspace(135, 100, 40), np.linspace(12, -2, 80)
    f1_b, f2_b = np.linspace(130, 95, 40), np.linspace(11, -3, 80)
    a, b = _peaks(f1_a, f2_a, 1), _peaks(f1_b, f2_b, 1)
    f1, f2, diff = combine_maps(f1_a, f2_a, a, 1.0, f1_b, f2_b, b, 1.0, "-")
    assert diff.shape == (40, 80)
    assert not np.allclose(diff, a - b)


def test_ascending_axes_are_accepted():
    f1, f2 = np.linspace(130, 100, 30), np.linspace(10, 6, 50)
    a = _peaks(f1, f2, 1)
    b = _peaks(f1, f2, 2)
    up1, up2 = f1[::-1], f2[::-1]
    b_up = b[::-1, ::-1]
    rf1, rf2, diff = combine_maps(f1, f2, a, 1.0, up1, up2, b_up, 1.0, "-")
    np.testing.assert_allclose(diff, a - b, atol=1e-9)


def test_resampling_onto_the_same_points_changes_nothing():
    axis = np.linspace(130, 100, 31)
    values = np.random.default_rng(4).normal(size=(31, 9))
    np.testing.assert_array_equal(
        _resample_along(values, axis, axis, along=0), values
    )


@pytest.mark.parametrize("b_axes", [
    (np.linspace(60, 10, 30), np.linspace(12, -2, 50)),     # F1 apart
    (np.linspace(135, 100, 30), np.linspace(30, 20, 50)),   # F2 apart
])
def test_no_overlap_in_either_dimension_is_refused(b_axes):
    f1, f2 = np.linspace(135, 100, 30), np.linspace(12, -2, 50)
    b1, b2 = b_axes
    assert combine_maps(f1, f2, np.ones((30, 50)), 1.0,
                        b1, b2, np.ones((30, 50)), 1.0, "-") is None


def test_malformed_maps_are_refused_not_raised():
    f1, f2 = np.linspace(135, 100, 30), np.linspace(12, -2, 50)
    good = np.ones((30, 50))
    assert combine_maps(f1, f2, np.ones((29, 50)), 1.0, f1, f2, good, 1.0,
                        "-") is None
    assert combine_maps(f1, f2, np.ones(1500), 1.0, f1, f2, good, 1.0,
                        "-") is None
    one = np.array([120.0])
    assert combine_maps(one, f2, np.ones((1, 50)), 1.0, one, f2,
                        np.ones((1, 50)), 1.0, "-") is None


def test_nan_in_a_map_stays_local():
    f1, f2 = np.linspace(135, 100, 30), np.linspace(12, -2, 50)
    a = _peaks(f1, f2, 1)
    a[3, 4] = np.nan
    _, _, diff = combine_maps(f1, f2, a, 1.0, f1, f2, _peaks(f1, f2, 2),
                              1.0, "-")
    assert np.isnan(diff[3, 4]) and np.isfinite(diff).sum() == diff.size - 1


# --- on the canvas ------------------------------------------------------------------


def test_subtract_two_maps_makes_a_derived_map(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    a, b = canvas.traces
    assert canvas.subtract(0, 1) is True
    derived = canvas.traces[2]
    assert derived.is_2d and derived.is_difference
    assert derived.label == "Δ  a  −  b"
    assert derived.source_a == a.path and derived.source_b == b.path
    np.testing.assert_array_equal(derived.matrix, a.matrix - b.matrix)
    assert canvas.mode() == "2D"


def test_y_scale_is_applied_first_and_remembered(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.traces[0].y_scale = 2.0
    canvas.traces[1].y_scale = 0.5
    canvas.subtract(0, 1)
    a, b, derived = canvas.traces
    np.testing.assert_array_equal(derived.matrix,
                                  a.matrix * 2.0 - b.matrix * 0.5)
    assert derived.source_scales == (2.0, 0.5)


def test_difference_shows_negative_contours_in_one_undo_step(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)    # default is both
    canvas.subtract(0, 1)
    assert canvas.contour_sign() == canvas.CONTOUR_BOTH
    assert canvas.combine_showed_negatives
    derived_sets = [cs for cs in _contour_sets(canvas)
                    if min(cs.levels) < 0]
    assert derived_sets, "the difference's negative contours are drawn"
    canvas.undo()
    assert len(canvas.traces) == 2
    assert canvas.contour_sign() == canvas.CONTOUR_POSITIVE


@pytest.mark.parametrize("sign", ["negative", "both"])
def test_a_chosen_sign_setting_is_left_alone(qtbot, sign):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    chosen = {"negative": canvas.CONTOUR_NEGATIVE,
              "both": canvas.CONTOUR_BOTH}[sign]
    canvas.set_contour_sign(chosen)
    canvas.subtract(0, 1)
    assert canvas.contour_sign() == chosen
    assert not canvas.combine_showed_negatives


def test_sum_keeps_the_sign_setting(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.set_contour_sign(canvas.CONTOUR_POSITIVE)
    assert canvas.add_spectra(0, 1) is True
    a, b, total = canvas.traces
    np.testing.assert_array_equal(total.matrix, a.matrix + b.matrix)
    assert total.label == "Δ  a  +  b"
    assert canvas.contour_sign() == canvas.CONTOUR_POSITIVE


def test_different_grids_on_the_canvas(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/c")
    assert canvas.subtract(0, 1)
    derived = canvas.traces[2]
    assert derived.matrix.shape == (60, 140)
    assert (derived.ppm_f1[0], derived.ppm_f1[-1]) == (130.0, 105.0)
    assert (derived.ppm_f2[0], derived.ppm_f2[-1]) == (10.5, 6.5)


def test_refusals_say_why(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/far")
    assert canvas.subtract(0, 1) is False
    assert "do not overlap in both F1 and F2" in canvas.combine_refusal
    assert canvas.subtract(0, 0) is False
    assert canvas.combine_refusal == "pick two different spectra"
    assert canvas.subtract(0, 7) is False
    # A 1D and a 2D spectrum (a drop refuses mixing; the guard stays).
    canvas._traces.append(Trace(path="/d/one", label="one",
                                ppm=np.linspace(10, 0, 50),
                                intensity=np.ones(50), color="#000000"))
    assert canvas.subtract(0, 2) is False
    assert "1D and a 2D" in canvas.combine_refusal
    assert len(canvas.traces) == 3 and not canvas.can_undo()


def test_identical_maps_give_an_empty_difference_without_failing(qtbot):
    reader = _Reader()
    reader.grids = dict(reader.grids, a2=reader.grids["a"])
    canvas = _canvas(qtbot, "/d/a", "/d/a2", reader=reader)
    canvas.traces[1].matrix = canvas.traces[0].matrix.copy()
    assert canvas.subtract(0, 1)
    assert not np.any(canvas.traces[2].matrix)
    canvas._redraw()                        # zero map: no levels, no error
    assert canvas.contour_levels_for(canvas.traces[2]) == ([], [])


def test_stacked_gives_the_difference_its_own_panel(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.subtract(0, 1)
    canvas.set_arrangement(canvas.ARRANGEMENT_STACKED)
    assert len(canvas._figure.axes) >= 3
    assert len({id(cs.axes) for cs in _contour_sets(canvas)}) == 3


def test_a_difference_exports(qtbot, tmp_path):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.subtract(0, 1)
    out = tmp_path / "diff.svg"
    canvas._figure.savefig(out)
    assert out.stat().st_size > 1000


# --- sessions -----------------------------------------------------------------------


def test_session_rebuilds_the_2d_difference_with_its_settings(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/c")
    canvas.traces[0].y_scale = 1.5
    canvas.subtract(0, 1)
    derived = canvas.traces[2]
    derived.contour_levels = 7
    derived.contour_base_sigma = 2.5
    derived.color_negative = "#117733"
    derived.show_negative = False
    expected = derived.matrix.copy()
    state = json.loads(json.dumps(canvas.session_state()))

    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    assert restored.restore_session(state) == []
    again = restored.traces[2]
    assert again.is_2d and again.is_difference
    np.testing.assert_array_equal(again.matrix, expected)
    assert again.source_scales == (1.5, 1.0)
    assert (again.contour_levels, again.contour_base_sigma) == (7, 2.5)
    assert again.color_negative == "#117733" and again.show_negative is False


def test_session_without_a_source_reports_the_difference(qtbot):
    canvas = _canvas(qtbot, "/d/a", "/d/b")
    canvas.subtract(0, 1)
    state = canvas.session_state()
    state["spectra"] = [e for e in state["spectra"] if e["path"] != "/d/b"]
    restored = SpectrumCanvas(reader=_Reader())
    qtbot.addWidget(restored)
    failed = restored.restore_session(state)
    assert len(restored.traces) == 1
    assert len(failed) == 1 and "source spectra" in failed[0]


# --- Refresh All ----------------------------------------------------------------


def _refresh(qtbot, canvas):
    finished, failed = [], []
    canvas.reloadFinished.connect(lambda *a: finished.append(a))
    canvas.reloadFailed.connect(lambda p, m: failed.append((p, m)))
    canvas.reload_plotted()
    qtbot.waitUntil(lambda: bool(finished), timeout=5000)
    return finished[-1], failed


def test_refresh_does_not_read_a_difference_and_recomputes_it(qtbot):
    reader = _Reader()
    canvas = _canvas(qtbot, "/d/a", "/d/b", reader=reader)
    canvas.traces[0].y_scale = 2.0
    canvas.subtract(0, 1)
    reader.version = 1                       # both sources "reprocessed"
    (reloaded, unchanged, failures), failed = _refresh(qtbot, canvas)
    assert failed == [] and failures == 0
    assert not [p for p in reader.reads if "::" in p]
    a, b, derived = canvas.traces
    np.testing.assert_array_equal(derived.matrix, a.matrix * 2.0 - b.matrix)
    assert np.allclose(a.matrix, 2.0 * _peaks(*reader.axes("a"), seed=1))


def test_refresh_keeps_a_difference_whose_source_was_removed(qtbot):
    reader = _Reader()
    canvas = _canvas(qtbot, "/d/a", "/d/b", reader=reader)
    canvas.subtract(0, 1)
    before = canvas.traces[2].matrix.copy()
    canvas.remove_trace("/d/b")
    reader.version = 1
    _refresh(qtbot, canvas)
    np.testing.assert_array_equal(canvas.traces[1].matrix, before)


class _Reader1D:
    def __init__(self):
        self.version = 0
        self.reads = []

    def read_1d(self, path, procno=1):
        path = str(path)
        self.reads.append(path)
        if "::" in path:
            raise FileNotFoundError(path)

        class Spec:
            pass

        spec = Spec()
        n = 200
        spec.axis = _Axis(n, 10.0, 0.0)
        spec.real = (np.exp(-((np.arange(n) - (60 if path.endswith("a")
                                               else 64)) / 4.0) ** 2)
                     * 100 * (1 + self.version))
        spec.ns, spec.rg = 1, 1.0
        return spec

    def read_2d(self, path, procno=1):
        raise AssertionError("1D only")


def test_refresh_with_a_1d_difference_reports_no_failure(qtbot):
    """The same Refresh fix for 1D: a difference used to be re-read from its
    made-up path, which failed -- "could not reload" for every difference."""
    reader = _Reader1D()
    canvas = SpectrumCanvas(reader=reader)
    qtbot.addWidget(canvas)
    items = [{"path": p, "dimensionality": 1, "label": p[-1]}
             for p in ("/d/a", "/d/b")]
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps(items).encode("utf-8"))
    canvas.handle_mime_data(mime)
    qtbot.waitUntil(lambda: len(canvas.traces) == 2, timeout=3000)
    canvas.subtract(0, 1)
    before = canvas.traces[2].intensity.copy()
    reader.version = 2                         # every source now 3x as tall
    (_, _, failures), failed = _refresh(qtbot, canvas)
    assert failed == [] and failures == 0
    a, b, derived = canvas.traces
    np.testing.assert_allclose(derived.intensity, a.intensity - b.intensity)
    np.testing.assert_allclose(derived.intensity, 3.0 * before)


# --- the window --------------------------------------------------------------------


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


def _select_rows(window, *rows):
    lst = window._spectrum_list._list
    lst.clearSelection()
    for row in rows:
        lst.selectionModel().select(lst.model().index(row, 0),
                                    QItemSelectionModel.Select)


def test_window_subtract_says_negatives_were_switched_on(qtbot, window):
    window._canvas.handle_mime_data(_mime("/d/a", "/d/b"))
    qtbot.waitUntil(lambda: len(window._canvas.traces) == 2, timeout=3000)
    window._use_contour_sign(window._canvas.CONTOUR_POSITIVE)
    _select_rows(window, 0, 1)
    window._spectrum_list._subtract_button.click()
    assert len(window._canvas.traces) == 3
    message = window.statusBar().currentMessage()
    assert message.startswith("Added difference spectrum")
    assert "Pos + Neg" in message
    assert window._sign_actions[window._canvas.CONTOUR_BOTH].isChecked()
    window._undo_action.trigger()
    assert window._sign_actions[window._canvas.CONTOUR_POSITIVE].isChecked()


def test_window_refusal_names_the_reason(qtbot, window):
    window._canvas.handle_mime_data(_mime("/d/a", "/d/far"))
    qtbot.waitUntil(lambda: len(window._canvas.traces) == 2, timeout=3000)
    _select_rows(window, 0, 1)
    window._spectrum_list._add_button.click()
    assert window.statusBar().currentMessage() == (
        "Could not add: the two maps do not overlap in both F1 and F2"
    )
    assert "1D" not in window.statusBar().currentMessage()
