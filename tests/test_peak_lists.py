# ruff: noqa: F811 (fixtures taken over from test_peaks_panel)
"""Peak lists on HelSpin's plot: several at once, apart from the PP window."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

from helspin.domain.peak_list import PeakListError
from helspin.infrastructure.peak_spectrum import axes_of_2d, read_peak_spectrum
from helspin.services.peak_picking import MR_AI, SIMPLE

from .peak_fixtures import spectrum_2d, write_bruker_2d
from .test_peaks_panel import (  # noqa: F401 (fixtures)
    POSITIVE,
    _at,
    _context,
    _crosses,
    _plot,
    _settle,
    both,
    expno,
    second,
    window,
)

pytestmark = pytest.mark.usefixtures("qapp")


def _rows(window):
    view = window._peak_lists.view
    return [view.item(i).text() for i in range(view.count())]


def _tick(window, row, on):
    window._peak_lists.view.item(row).setCheckState(Qt.Checked if on else Qt.Unchecked)


def _pick_with(window, qtbot, method):
    pp = window._peaks_panel
    pp.method.setCurrentIndex(pp.method.findData(method))
    _settle(qtbot, window)


@pytest.mark.parametrize("cut", [1, 2])
def test_axes_are_those_the_picker_uses(tmp_path, cut):
    path = write_bruker_2d(tmp_path / "s" / "9", spectrum_2d(), cut=cut)
    whole = read_peak_spectrum(path)
    assert axes_of_2d(path, whole.data.shape) == whole.axes


def test_each_method_keeps_its_list_and_mark(both, qtbot):
    assert _rows(both) == [f"MR-Ai ({POSITIVE}, open in PP)"]
    _pick_with(both, qtbot, SIMPLE)
    assert _rows(both) == [f"MR-Ai ({POSITIVE})", f"All maxima ({POSITIVE}, open in PP)"]
    first, other = _crosses(both)
    assert first.get_marker() != other.get_marker()
    assert first.get_color() != other.get_color()
    assert both._peak_lists.note.text() == (
        f"{POSITIVE} in both, 0 only in MR-Ai, 0 only in All maxima")
    _tick(both, 0, False)
    assert len(_crosses(both)) == 1
    # a correction in PP shows here; the other list stays as it was
    both._peaks_panel.remove(1)
    _tick(both, 0, True)
    assert [len(a.get_xdata()) for a in _crosses(both)] == [POSITIVE, POSITIVE - 1]
    assert both._peak_lists.note.text().startswith(f"{POSITIVE - 1} in both, 1 only in")
    _pick_with(both, qtbot, MR_AI)
    assert len(_rows(both)) == 2 and "open in PP" in _rows(both)[0]


def test_the_key_names_the_lists_when_there_are_several(both, qtbot):
    axes = both._canvas._map_axes[0][0]
    assert axes.get_legend() is None
    _pick_with(both, qtbot, SIMPLE)
    axes = both._canvas._map_axes[0][0]
    assert [t.get_text() for t in axes.get_legend().get_texts()] == ["MR-Ai",
                                                                     "All maxima"]
    _tick(both, 1, False)
    assert axes.get_legend() is None


def test_saved_lists_lie_on_their_peaks(both, tmp_path):
    pp, lists = both._peaks_panel, both._peak_lists
    for name in ("mine.peaks", "mine.json"):
        lists.add_file(pp.save_list(tmp_path / name))
    assert len(_rows(both)) == 3
    live, xeasy, own = (a.get_xydata() for a in _crosses(both))
    assert np.abs(xeasy - live).max() < 0.001 and np.abs(own - live).max() < 1e-6
    lists.add_file(tmp_path / "mine.peaks")                  # again: not twice
    assert len(_rows(both)) == 3
    lists.view.item(0).setSelected(True)
    assert not lists.btn_remove.isEnabled()                  # it is open in PP
    lists.view.item(1).setSelected(True)
    lists.btn_remove.click()
    assert _rows(both) == [f"MR-Ai ({POSITIVE}, open in PP)", f"mine ({POSITIVE})"]


def test_lists_that_do_not_fit_say_why(window, expno, second, qtbot, tmp_path,
                                       monkeypatch):
    _plot(window, qtbot, expno)
    lists = window._peak_lists
    far = tmp_path / "far.peaks"
    far.write_text("# Number of dimensions 2\n1 1.0 20.0 1 U 1.0 0 e 0 0 0\n")
    with pytest.raises(PeakListError, match="no peak of far.peaks lies"):
        lists.add_file(far)
    _plot(window, qtbot, second)
    monkeypatch.setattr(window, "_selected_2d", lambda: None)
    with pytest.raises(PeakListError, match="Loaded spectra"):
        lists.add_file(far)
    assert _rows(window) == []


def test_lists_of_a_titration_stay_on_their_spectra(both, second, qtbot):
    _plot(both, qtbot, second)
    both._spectrum_list.selectionChanged.emit(1)
    _settle(qtbot, both)
    a, b = _rows(both)
    assert a.endswith(f": MR-Ai ({POSITIVE})") and b.endswith(": MR-Ai (3, open in PP)")
    both._canvas.remove_trace(second)
    assert _rows(both) == [f"MR-Ai ({POSITIVE})"]
    both._undo()                                             # spectrum and list back
    assert len(_rows(both)) == 2


def test_peaks_are_changed_only_in_pp(both, qtbot):
    plot, pp = both._canvas, both._peaks_panel
    at = _at(plot, 118.0, 8.2)
    qtbot.mouseClick(plot._canvas, Qt.LeftButton, pos=at)
    qtbot.keyClick(plot._canvas, Qt.Key_Delete)
    qtbot.mouseDClick(plot._canvas, Qt.LeftButton, pos=_at(plot, 105.0, 6.5))
    _context(plot, 118.0, 8.2)
    texts = [a.text() for a in plot.build_context_menu().actions()]
    assert not any(t.startswith(("hp", "mp", "np", "dp")) for t in texts)
    assert pp.model.rowCount() == POSITIVE and not pp.session.corrections
    _context(pp.plot, 118.0, 8.2)
    texts = [a.text() for a in pp.plot.build_context_menu().actions()]
    assert any(t.startswith("dp: delete peak") for t in texts)


def test_pp_can_go_its_own_way_and_come_back(both, second, qtbot):
    pp, plot = both._peaks_panel, both._canvas
    pp.follow.setChecked(False)
    before = plot.map_view()
    pp.plot.set_map_view((8.6, 7.9), (120.0, 116.0))
    pp.plot.set_contour_levels(0, 5)
    pp.range_bar.set_zoom_toggle(True)
    _settle(qtbot, both)
    assert plot.map_view() == before and plot.traces[0].contour_levels != 5
    assert not plot.zoom_mode()
    _plot(both, qtbot, second)
    both._spectrum_list.selectionChanged.emit(1)
    _settle(qtbot, both)
    assert pp.path != second and pp.plot.map_view() == ((8.6, 7.9), (120.0, 116.0))
    pp.close()
    both._show_peaks()
    assert pp.path != second and pp.plot.map_view() == ((8.6, 7.9), (120.0, 116.0))
    pp.follow.setChecked(True)
    _settle(qtbot, both)
    assert pp.path == second and pp.plot.map_view() == plot.map_view()
    assert not pp.plot.zoom_mode()


def test_doubtful_places_are_grey_in_pp_only_and_can_be_added(both):
    pp = both._peaks_panel
    scores = np.array(pp.session.scores)
    shown = np.flatnonzero(pp.session.shown())
    cut = 0.5
    scores[shown] = 0.9
    scores[shown[:2]] = 0.3, 0.01                 # just below the cut, and far below
    pp.session.scores = scores
    pp.session.settings.cut = cut
    assert list(pp.session.doubtful()) == [shown[0]]
    pp._show_list()
    marks = pp.marks()
    assert len(marks.doubtful) == 1 and len(pp.model.rows) == POSITIVE - 2
    assert len(_crosses(both)[0].get_xdata()) == POSITIVE - 2
    pp.scores.setChecked(True)
    assert pp.marks().doubtful_names == ["0.30"] and "0.90" in pp.marks().names
    f1, f2 = marks.doubtful[0]
    pp.add_at_point(f1, f2)
    assert len(pp.model.rows) == POSITIVE - 1 and pp.marks().doubtful is None
    pp.doubtful.setChecked(False)
    pp.undo()
    assert pp.marks().doubtful is None


def test_compare_moves_to_the_plot(both):
    assert both._peaks_panel.btn_compare.isHidden()
    both._canvas.clear()
    assert not both._peaks_panel.btn_compare.isHidden()
