# ruff: noqa: F811 (fixtures taken over from test_peaks_panel)
"""Peak lists on HelSpin's plot: several at once, apart from the PP window."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
from matplotlib.backend_bases import MouseEvent
from PySide6.QtCore import Qt

from helspin.__main__ import MainWindow
from helspin.core.settings import load_follow_main_zoom
from helspin.domain.peak_list import (
    Peak,
    PeakList,
    PeakListError,
    Point,
    belongs,
    from_json,
    from_xeasy,
    to_csv,
    to_json,
    to_topspin,
    to_xeasy,
)
from helspin.infrastructure.peak_spectrum import axes_of_2d, read_peak_spectrum
from helspin.services.peak_picking import MR_AI, SIMPLE

from .peak_fixtures import PEAKS, spectrum_2d, write_bruker_2d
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
    assert _rows(both) == [f"MR-Ai ({POSITIVE}, open in PP)", f"mine ({POSITIVE}, saved)"]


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


def test_pp_zooms_on_its_own_from_the_start(window, expno, second, qtbot):
    """"is PP panel zoom and canvas zoom is decoupled or still synch"."""
    _plot(window, qtbot, expno)
    plot = window._canvas
    plot.set_map_view((9.0, 7.5), (125.0, 110.0))
    plot.set_contour_levels(0, 9)
    window._show_peaks()
    pp = window._peaks_panel
    _settle(qtbot, window)
    assert not pp.follow.isChecked()
    assert pp.plot.map_view() == plot.map_view()               # the same to begin with
    assert pp.plot.traces[0].contour_levels == 9
    mine = (8.6, 7.9), (120.0, 116.0)
    pp.plot.set_map_view(*mine)
    pp.plot.set_contour_levels(0, 5)
    pp.range_bar.set_zoom_toggle(True)
    plot.set_map_view((10.0, 7.0), (130.0, 108.0))
    _settle(qtbot, window)
    assert pp.plot.map_view() == mine
    assert plot.zoom_mode()                     # what the mouse does is shared
    assert plot.map_view() == ((10.0, 7.0), (130.0, 108.0))
    assert plot.traces[0].contour_levels == 9
    _plot(window, qtbot, second)                               # the spectrum follows
    window._spectrum_list.selectionChanged.emit(1)
    _settle(qtbot, window)
    assert pp.path == second and pp.plot.map_view() == plot.map_view()
    window._spectrum_list.selectionChanged.emit(0)
    _settle(qtbot, window)
    assert pp.plot.map_view() == mine and pp.plot.traces[0].contour_levels == 5
    pp.btn_pick.click()                                        # read again
    _settle(qtbot, window)
    assert pp.plot.map_view() == mine
    pp.follow.setChecked(True)
    _settle(qtbot, window)
    assert pp.plot.map_view() == plot.map_view()
    assert load_follow_main_zoom()                             # for the next start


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


@pytest.mark.parametrize("beside", [0, 3, 8])
@pytest.mark.parametrize("zoom", ["", "x", "y"])
def test_a_double_click_near_a_grey_one_confirms_it(both, zoom, beside):
    pp, plot = both._peaks_panel, both._peaks_panel.plot
    pp.follow.setChecked(False)
    scores = np.array(pp.session.scores)
    shown = np.flatnonzero(pp.session.shown())
    scores[shown] = 0.9
    scores[shown[0]] = 0.3
    pp.session.scores, pp.session.settings.cut = scores, 0.5
    pp._show_list()
    plot.set_zoom_mode(zoom == "x")
    plot.set_y_zoom_mode(zoom == "y")
    plot._canvas.draw()
    view, ax = plot.map_view(), plot._map_axes[0][0]
    f1, f2 = pp.session._ppm[shown[0]]
    x, y = ax.transData.transform((f2, f1)) + (beside, 0)
    for double in (False, True):
        for kind in ("button_press_event", "button_release_event"):
            event = MouseEvent(kind, plot._canvas, x, y, 1,
                               dblclick=double and "press" in kind)
            plot._canvas.callbacks.process(kind, event)
    assert shown[0] in pp.session.kept and not pp.session.added
    assert len(pp.model.rows) == POSITIVE and pp.marks().doubtful is None
    assert plot.map_view() == view


def test_compare_moves_to_the_plot(both):
    assert both._peaks_panel.btn_compare.isHidden()
    both._canvas.clear()
    assert not both._peaks_panel.btn_compare.isHidden()


# -- saved lists that come back by themselves --------------------------------


@pytest.mark.parametrize("stem, stated, yes", [
    ("GB1_50_30", "", True), ("GB1_50_30_2", "", True), ("GB1_50_30 checked", "", True),
    ("GB1_50_301", "", False), ("GB1_50_3", "", False), ("GB1_50_31_2", "", False),
    ("01_GB1_50_30", "", True), ("02_GB1_50_31", "", False),
    ("30", "", True), ("notes", "", False),
    ("anything", "GB1_50/30", True),
    ("GB1_50_30", "GB1_50/31", False),                     # the file knows better
    ("anything", "Z:\\data\\GB1_50\\30", True),            # from another computer
    ("anything", "/data/GB1_50/30/pdata/2", False),
    ("GB1_50_30", "old name/30", True)])                   # the folder was renamed
def test_whose_list_a_file_is(stem, stated, yes):
    assert belongs(stem, stated, Path("/Volumes/x/GB1_50/30")) is yes


def _found(window, qtbot):
    qtbot.waitUntil(lambda: not window._peak_lists.searching(), timeout=10000)
    qtbot.wait(20)


@pytest.fixture
def sample(tmp_path):
    """Two experiments, with lists saved as PP names them."""
    folder = tmp_path / "GB1_50"
    for number in ("3", "30"):
        write_bruker_2d(folder / number, spectrum_2d())
    axes = read_peak_spectrum(folder / "30").axes
    text = "# Number of dimensions 2\n#INAME 1 HN\n#INAME 2 N\n" + "".join(
        f"{i} {h:.3f} {n:.3f} 1 U 1.0 0 e 0 0 0\n"
        for i, (n, h, _) in enumerate(PEAKS, 1))
    for age, name in enumerate(("GB1_50_30_2", "GB1_50_30", "GB1_50_3", "other")):
        (folder / f"{name}.peaks").write_text(text)
        os.utime(folder / f"{name}.peaks", (1e9 - age, 1e9 - age))
    (folder / "._GB1_50_30.peaks").write_bytes(b"\0\5\x16\7")
    (folder / "GB1_50_30.json").write_text('{"made by": "another program"}')
    assert len(axes) == 2
    return folder


def _start_again(window, qtbot, path):
    """A new HelSpin, with this spectrum plotted."""
    window.close()
    new = MainWindow()
    qtbot.addWidget(new)
    _plot(new, qtbot, path)
    _found(new, qtbot)
    return new


def _ticks(window):
    return {x.name: x.visible for x in window._peak_lists._rows}


def test_saved_lists_come_with_their_spectrum(window, sample, qtbot):
    _plot(window, qtbot, sample / "30")
    _found(window, qtbot)
    n = len(PEAKS)
    assert _rows(window) == [f"GB1_50_30_2 ({n}, saved)", f"GB1_50_30 ({n}, saved)"]
    assert _ticks(window) == {"GB1_50_30_2": True, "GB1_50_30": False}    # the newest
    _plot(window, qtbot, sample / "3")
    _found(window, qtbot)
    assert _rows(window)[2] == f"GB1_50_3 ({n}, saved)" and len(_rows(window)) == 3
    assert len(_crosses(window)) == 2


def test_choices_are_there_after_a_restart(window, sample, qtbot, tmp_path):
    _plot(window, qtbot, sample / "30")
    _found(window, qtbot)
    lists = window._peak_lists
    far = tmp_path / "elsewhere" / "published.peaks"
    far.parent.mkdir()
    far.write_text((sample / "other.peaks").read_text())
    lists.add_file(far)
    _tick(window, 0, False)
    lists.set_colour(lists._rows[2], "#123456")
    lists.view.item(1).setSelected(True)
    lists.btn_remove.click()
    again = _start_again(window, qtbot, sample / "30")
    assert _ticks(again) == {"GB1_50_30_2": False, "published": True}
    assert _crosses(again)[0].get_color() == "#123456"
    again._peak_lists.add_file(sample / "GB1_50_30.peaks")       # taken back
    far.unlink()
    last = _start_again(again, qtbot, sample / "30")
    assert _ticks(last) == {"GB1_50_30_2": False, "GB1_50_30": True}
    last.close()


def test_a_list_saved_in_pp_is_offered_at_once(both, qtbot, tmp_path):
    pp = both._peaks_panel
    file = pp.save_list(tmp_path / "my peaks.peaks")
    _found(both, qtbot)
    assert _rows(both)[1] == f"my peaks ({POSITIVE}, saved)"
    assert _ticks(both) == {"MR-Ai": True, "my peaks": False}
    assert "# Picked from sample/7" in file.read_text()
    pp.remove(1)
    pp.save_list(file)                                           # saved again
    _found(both, qtbot)
    assert _rows(both)[1] == f"my peaks ({POSITIVE - 1}, saved)"


# -- a titration: numbered lists with their concentrations -------------------


@pytest.mark.parametrize("point", [
    Point(1, 0.0, 50.0, 298.15), Point(12, 1250.5), Point(3, None, None, 310.0),
    Point(4)])
def test_the_point_is_in_the_header_and_comes_back(point):
    made = PeakList(("15N", "1H"), [Peak(1, (120.0, 8.0), 5.0)], point=point)
    text = to_xeasy(made)
    # comments only: other programs skip them
    assert all(x.startswith("#") for x in text.splitlines()[:-1])
    limits = [(135.0, 103.0), (11.0, 6.0)]
    assert from_xeasy(text, ("15N", "1H"), limits).point == point
    assert from_json(to_json(made)).point == point
    assert point.header() in to_topspin(made)
    assert "ligand (uM)" in to_csv(made)


def _save_point(window, folder, qtbot, **typed):
    """Save list..., as the dialog suggests it, with these values typed."""
    pp = window._peaks_panel
    ask = pp.save_dialog()
    ask.series.setChecked(True)
    for name, text in typed.items():
        getattr(ask, name).setText(text)
    pp.session.point = ask.point()
    pp.save_list(folder / ask.name())
    _found(window, qtbot)
    return ask


def test_a_titration_is_saved_point_by_point(window, sample, qtbot):
    for old in sample.glob("*.peaks"):
        old.unlink()
    acqus = sample / "30" / "acqus"
    acqus.write_text(acqus.read_text().replace("##END", "##$TE= 298.1\n##END"))
    for number in ("3", "30"):
        _plot(window, qtbot, sample / number)
    window._spectrum_list.selectionChanged.emit(0)
    window._show_peaks()
    pp = window._peaks_panel
    _settle(qtbot, window)
    ask = pp.save_dialog()
    assert not ask.series.isChecked() and ask.point() is None      # a list on its own
    assert ask.name() == "GB1_50_3.peaks"
    ask = _save_point(window, sample, qtbot, ligand="0", protein="50")
    assert ask.name() == "01_GB1_50_3.peaks"
    window._spectrum_list.selectionChanged.emit(1)
    _settle(qtbot, window)
    ask = pp.save_dialog()                          # the next number, protein carried on
    assert ask.series.isChecked() and ask.point() == Point(2, None, 50.0, 298.1)
    _save_point(window, sample, qtbot, ligand="12,5")
    assert "# Point 2; ligand 12.5 uM; protein 50 uM; temperature 298.1 K" in (
        sample / "02_GB1_50_30.peaks").read_text()
    assert pp.save_dialog().point().number == 2                    # saved again: the same
    again = _start_again(window, qtbot, sample / "30")
    _plot(again, qtbot, sample / "3")
    _found(again, qtbot)
    assert _rows(again) == [f"01, 0 \u00b5M ({POSITIVE}, saved)",
                            f"02, 12.5 \u00b5M ({POSITIVE}, saved)"]
    again._show_peaks()
    _settle(qtbot, again)
    ask = again._peaks_panel.save_dialog()
    own = {"3": Point(1, 0.0, 50.0), "30": Point(2, 12.5, 50.0, 298.1)}
    assert ask.point() == own[again._peaks_panel.path.name]
    again.close()


def test_the_save_dialog_takes_only_numbers(both):
    ask = both._peaks_panel.save_dialog()
    ask.series.setChecked(True)
    save = ask.buttons.button(ask.buttons.StandardButton.Save)
    for text, good in (("abc", False), ("-1", False), ("1e-1", True), ("", True)):
        ask.ligand.setText(text)
        assert save.isEnabled() is good
