"""The Peaks window: opens, picks on a worker, corrections, lists, menus."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QToolBar

import helspin.core.settings as settings_module
from helspin.__main__ import MainWindow
from helspin.domain.peak_list import PeakListError, from_json
from helspin.domain.peaks import PeakError, noise_level
from helspin.infrastructure import artina_model, deep_picker
from helspin.services.peak_picking import ARTINA, DEEP, MR_AI, SIMPLE
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.peaks_panel import PeaksPanel, from_slider, to_slider

from .artina_fixtures import made_up_weights, write_keras_file
from .deep_picker_stand_in import posix, write_stand_in
from .peak_fixtures import PEAKS, spectrum_2d, write_bruker_2d

pytestmark = pytest.mark.usefixtures("qapp")
POSITIVE = sum(p[2] > 0 for p in PEAKS)


@pytest.fixture(scope="module")
def expno(tmp_path_factory):
    return write_bruker_2d(tmp_path_factory.mktemp("d") / "sample" / "7", spectrum_2d())


@pytest.fixture(scope="module")
def second(tmp_path_factory):
    return write_bruker_2d(tmp_path_factory.mktemp("d") / "sample" / "8",
                           spectrum_2d(PEAKS[:3]))


@pytest.fixture
def panel(qtbot):
    p = PeaksPanel()
    qtbot.addWidget(p)
    p.show()
    yield p
    p.shutdown()


def _idle(qtbot, panel):
    qtbot.waitUntil(lambda: not panel.busy(), timeout=30000)


@pytest.fixture
def loaded(panel, expno, qtbot):
    panel.load(expno)
    _idle(qtbot, panel)
    assert panel.error == ""
    return panel


def _screen(panel, ppm_y, ppm_x):
    return _at(panel.plot, ppm_y, ppm_x)


def _at(canvas, ppm_y, ppm_x):
    """Position of a ppm point on the drawing inside a SpectrumCanvas."""
    plot = canvas._canvas
    plot.draw()
    x, y = canvas._map_axes[0][0].transData.transform((ppm_x, ppm_y))
    ratio = plot.devicePixelRatioF()
    return QPoint(round(x / ratio), round((plot.figure.bbox.height - y) / ratio))


def test_opening_picks_and_draws(loaded):
    assert loaded.model.rowCount() == POSITIVE
    assert loaded.pages.currentIndex() == 1
    assert loaded.summary.text() == f"sample/7: {POSITIVE} peaks"
    (left, right), _ = loaded.plot.map_view()
    assert left > right                               # ppm runs right to left


def test_controls_act_at_once(loaded):
    loaded.signs.setCurrentIndex(loaded.signs.findData("both"))
    assert loaded.model.rowCount() == len(PEAKS)
    loaded.leave_out.setChecked(True)
    loaded.out_from.setValue(8.3)
    loaded.out_to.setValue(7.0)
    assert loaded.model.rowCount() == len([p for p in PEAKS if not 7.0 <= p[1] <= 8.3])
    loaded.leave_out.setChecked(False)
    loaded.min_snr.setValue(42)
    assert loaded.model.rowCount() == len(PEAKS) - 1


def test_height_from_contours_keeps_what_the_map_shows(loaded):
    trace, noise = loaded.plot.traces[0], noise_level(loaded.spectrum.data)
    tops = {i: abs(p.height) for i, p in enumerate(loaded.model.peaks.peaks)}
    shown = []
    for scale in (1.0, 0.2, 0.1):                      # the wheel, contours higher
        loaded.plot.set_y_scale(0, scale)
        before = loaded.min_snr.value()
        level = loaded.plot.lowest_contour(trace)
        loaded.btn_contours.click()
        assert loaded.min_snr.value() == pytest.approx(level / noise, abs=0.11)
        assert loaded.min_snr.value() > before or scale == 1.0
        heights = [abs(p.height) for p in loaded.model.peaks.peaks]
        assert min(heights) >= level
        assert len(heights) == sum(h >= loaded.min_snr.value() * noise
                                   for h in tops.values())
        shown.append(len(heights))
    assert shown[-1] < shown[0]
    loaded.plot.set_y_scale(0, 1.0)                    # the list waits for the button
    assert loaded.model.rowCount() == shown[-1]


def test_mouse_select_remove_add(loaded, qtbot):
    at = _screen(loaded, 118.0, 8.2)
    qtbot.mouseClick(loaded.plot._canvas, Qt.LeftButton, pos=at)
    assert len(loaded.selected()) == 1
    chosen = loaded.selected()
    loaded.remove_selected()
    assert loaded.model.rowCount() == POSITIVE - 1 and not loaded.selected()
    assert loaded.has_unsaved()
    qtbot.mouseDClick(loaded.plot._canvas, Qt.LeftButton, pos=at)
    assert loaded.model.rowCount() == POSITIVE and loaded.selected() == chosen
    loaded.undo()
    loaded.undo()
    assert loaded.model.rowCount() == POSITIVE and not loaded.btn_undo.isEnabled()


def _drag(qtbot, plot, a, b, held=Qt.NoModifier):
    qtbot.mousePress(plot, Qt.LeftButton, held, a)
    send_move(plot, b, held)
    qtbot.mouseRelease(plot, Qt.LeftButton, held, b)


def send_move(plot, pos, held=Qt.NoModifier):
    QApplication.sendEvent(plot, QMouseEvent(
        QEvent.MouseMove, QPointF(pos), plot.mapToGlobal(QPointF(pos)),
        Qt.NoButton, Qt.LeftButton, held))


def _wheel(canvas, up=True):
    widget = canvas._canvas
    middle = QPointF(widget.rect().center())
    QApplication.sendEvent(widget, QWheelEvent(
        middle, widget.mapToGlobal(middle), QPoint(), QPoint(0, 120 if up else -120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def test_the_wheel_changes_the_contour_height_and_never_zooms(loaded):
    """Reported: "wheel does zoom x axis should be z ... no xy zoom"."""
    view = loaded.plot.map_view()
    _wheel(loaded.plot)
    assert loaded.scale.value() == pytest.approx(1.1)
    _wheel(loaded.plot, up=False)
    assert loaded.scale.value() == pytest.approx(1.0)
    assert loaded.plot.map_view() == view


def test_zoom_buttons_ranges_and_contour_boxes_act_as_on_the_main_plot(loaded, qtbot):
    full = loaded.plot.map_view()
    loaded.range_bar.set_zoom_toggle(True)
    a, b = _screen(loaded, 112.0, 9.0), _screen(loaded, 124.0, 7.8)
    _drag(qtbot, loaded.plot._canvas, a, b)
    (left, right), f1 = loaded.plot.map_view()
    assert (left, right) == pytest.approx((9.0, 7.8), abs=0.02)
    assert f1 == pytest.approx((124.0, 112.0), abs=0.2)
    assert loaded.range_bar.current_range() == pytest.approx((left, right), abs=1e-3)
    assert not loaded.selected()
    _wheel(loaded.plot)
    assert loaded.plot.map_view()[0][0] < left                      # zoomed further in
    loaded.range_bar.fullRequested.emit()
    assert loaded.plot.map_view() == full
    loaded.levels.setValue(5)
    loaded.factor.setValue(1.6)
    loaded.base.setValue(7.0)
    trace = loaded.plot.traces[0]
    assert (trace.contour_levels, trace.contour_factor, trace.contour_base_sigma) == (
        5, 1.6, 7.0)


def test_the_least_score_is_found_and_can_be_moved(loaded):
    found = loaded.session.cut
    assert loaded.auto_cut.isChecked() and loaded.model.rowCount() == POSITIVE
    assert from_slider(loaded.cut.value()) == pytest.approx(found, rel=0.1)
    loaded.cut.setValue(loaded.cut.maximum())
    assert not loaded.auto_cut.isChecked() and loaded.model.rowCount() < POSITIVE
    loaded.auto_cut.setChecked(True)
    assert loaded.session.cut == found and loaded.model.rowCount() == POSITIVE
    for score in (0.01, 0.35, 0.9):
        assert from_slider(to_slider(score)) == pytest.approx(score, rel=0.05)


def test_sorting_keeps_the_selection(loaded):
    loaded.select({2})
    loaded.table.sortByColumn(3, Qt.DescendingOrder)
    assert loaded.selected() == {2}
    ratios = [float(loaded.model.data(loaded.model.index(r, 3)))
              for r in range(loaded.model.rowCount())]
    assert ratios == sorted(ratios, reverse=True)


def test_labels_are_typed_in_the_table(loaded, qtbot):
    last = loaded.model.columnCount() - 1
    assert loaded.model.setData(loaded.model.index(0, last), " G12 ")
    qtbot.waitUntil(lambda: loaded.model.data(loaded.model.index(0, last)) == "G12")
    assert not loaded.model.setData(loaded.model.index(0, 1), "9")
    loaded.numbers.setChecked(True)
    assert "G12" in {getattr(a, "get_text", str)() for a in loaded.plot._peak_artists}


def test_saving_and_comparing(loaded, tmp_path):
    loaded.remove_selected()
    written = loaded.save_list(tmp_path / "mine")
    assert written.name == "mine.peaks" and not loaded.has_unsaved()
    kept = loaded.save_list(tmp_path / "mine.json")
    assert len(from_json(kept.read_text()).peaks) == POSITIVE
    loaded.select({1})
    loaded.remove_selected()
    loaded.compare(written)
    assert f"{POSITIVE - 1} in both, 0 only here, 1 only there" in loaded.note.text()
    (tmp_path / "bad.peaks").write_text("nothing")
    with pytest.raises(PeakListError):
        loaded.compare(tmp_path / "bad.peaks")


def test_nothing_is_written_beside_the_data(loaded, expno):
    before = sorted(expno.rglob("*"))
    loaded.btn_checked.click()
    assert sorted(expno.rglob("*")) == before
    (kept,) = loaded.checked_folder().iterdir()
    with np.load(kept) as file:                       # so they can be sorted by type
        assert str(file["pulse_program"]) == "hsqcetfpf3gpsi"
        assert [a[0] for a in json.loads(str(file["axes"]))] == ["15N", "1H"]


def test_changing_the_method_picks_again(loaded, qtbot):
    loaded.min_snr.setValue(4)
    loaded.method.setCurrentIndex(loaded.method.findData(SIMPLE))
    _idle(qtbot, loaded)
    assert loaded.model.rowCount() > POSITIVE and not loaded.cut.isEnabled()
    loaded.min_snr.setValue(3)
    assert "Press Pick peaks" in loaded.note.text()


@pytest.fixture
def models(monkeypatch, tmp_path):
    """An empty folder for trained models, and a file to fill it from."""
    source = tmp_path / "fold_1.h5"
    write_keras_file(source, made_up_weights())
    monkeypatch.setattr(PeaksPanel, "model_folder", staticmethod(lambda: tmp_path / "m"))
    return source


def _choose(panel, method):
    panel.method.setCurrentIndex(panel.method.findData(method))


@pytest.mark.parametrize("how", ["download", "file"])
def test_artina_asks_for_its_model_once(loaded, models, how, qtbot, monkeypatch):
    asked = []
    monkeypatch.setattr(loaded, "_ask_for_model", lambda _method: asked.append(1) or how)
    monkeypatch.setattr(loaded, "_choose_model_file", lambda _method: str(models))
    monkeypatch.setattr(artina_model, "download", lambda folder, _report:
                        artina_model.install_file(folder, models))
    _choose(loaded, ARTINA)
    qtbot.waitUntil(lambda: not loaded.busy() and loaded.session.method == ARTINA,
                    timeout=30000)
    assert loaded.error == "" and loaded.cut.isEnabled()
    assert not loaded.btn_checked.isEnabled()           # nothing for MR-Ai to learn
    loaded.cut.setValue(to_slider(0.01))
    assert loaded.session.cut == pytest.approx(0.01, rel=0.05)
    _choose(loaded, MR_AI)
    _idle(qtbot, loaded)
    _choose(loaded, ARTINA)
    _idle(qtbot, loaded)
    assert loaded.session.method == ARTINA and len(asked) == 1


@posix
def test_deep_picker_is_installed_once_and_picks(loaded, tmp_path, qtbot, monkeypatch):
    asked, source = [], write_stand_in(tmp_path / "mine")
    monkeypatch.setattr(PeaksPanel, "program_folder",
                        staticmethod(lambda: tmp_path / "p"))
    monkeypatch.setattr(loaded, "_ask_for_model", lambda method: asked.append(method) or
                        "download")
    monkeypatch.setattr(deep_picker, "install", lambda folder, _report:
                        deep_picker.install_file(folder, source))
    _choose(loaded, DEEP)
    qtbot.waitUntil(lambda: not loaded.busy() and loaded.session.method == DEEP,
                    timeout=30000)
    assert loaded.error == "" and "overlapped" in loaded.note.text()
    assert loaded.model.rowCount() == 2 and loaded.cut.isEnabled()
    _choose(loaded, MR_AI)
    _idle(qtbot, loaded)
    _choose(loaded, DEEP)
    _idle(qtbot, loaded)
    assert loaded.session.method == DEEP and asked == [DEEP]


def test_without_its_model_artina_is_not_chosen(loaded, models, monkeypatch):
    monkeypatch.setattr(loaded, "_ask_for_model", lambda _method: "")
    _choose(loaded, ARTINA)
    assert loaded.method.currentData() == MR_AI == loaded.session.method
    assert not loaded.busy() and loaded.model.rowCount() == POSITIVE


def test_a_failed_download_says_so_and_keeps_the_peaks(loaded, models, qtbot,
                                                       monkeypatch):
    def fail(*_args):
        raise PeakError("nmrtist.org could not be reached (no network)")
    monkeypatch.setattr(loaded, "_ask_for_model", lambda _method: "download")
    monkeypatch.setattr(artina_model, "download", fail)
    _choose(loaded, ARTINA)
    _idle(qtbot, loaded)
    assert "could not be reached" in loaded.summary.text() + loaded.note.text()
    assert loaded.model.rowCount() == POSITIVE
    assert loaded.method.currentData() == MR_AI


def test_unsaved_corrections_are_asked_about(loaded, monkeypatch):
    loaded.select({1})
    loaded.remove_selected()
    asked = []
    monkeypatch.setattr(loaded, "_may_discard", lambda what: asked.append(what))
    loaded.pick()
    assert not loaded.confirm_close()
    assert len(asked) == 2 and loaded.model.rowCount() == POSITIVE - 1


def test_switching_keeps_corrections_and_settings(loaded, second, expno, qtbot):
    loaded.select({1})
    loaded.remove_selected()
    loaded.cut.setValue(to_slider(0.7))
    loaded.min_snr.setValue(6)
    loaded.load(second)
    _idle(qtbot, loaded)
    assert loaded.model.rowCount() == 3
    assert loaded.min_snr.value() == 6                   # same nuclei: same settings
    assert loaded.auto_cut.isChecked()                   # but its own least score
    loaded.min_snr.setValue(5)
    assert loaded.has_unsaved()                          # the other one still counts
    loaded.which.setCurrentIndex(loaded.which.findData(str(expno)))
    loaded.which.activated.emit(loaded.which.currentIndex())
    assert not loaded.busy()                             # at once, nothing re-read
    assert loaded.model.rowCount() == POSITIVE - 1 and not loaded.auto_cut.isChecked()
    assert loaded.summary.text().startswith("sample/7") and loaded.min_snr.value() == 6
    loaded.undo()
    assert loaded.model.rowCount() == POSITIVE


def test_another_kind_of_spectrum_starts_from_the_usual_settings(loaded, tmp_path, qtbot):
    """Reported: 13C-13C with a water range and another spectrum's cut-off."""
    from dataclasses import replace
    carbon = spectrum_2d()
    carbon.axes = tuple(replace(a, nucleus="13C") for a in carbon.axes)
    loaded.cut.setValue(0)
    loaded.min_snr.setValue(20)
    loaded.leave_out.setChecked(True)
    loaded.load(write_bruker_2d(tmp_path / "sample" / "9", carbon))
    _idle(qtbot, loaded)
    assert loaded.auto_cut.isChecked() and loaded.min_snr.value() == 5
    assert not loaded.leave_out.isEnabled()
    assert loaded.settings().excluded == ()
    assert "only on 1H-15N" in loaded.note.text()


def test_picking_again_reads_a_reprocessed_spectrum(panel, tmp_path, qtbot):
    expno = write_bruker_2d(tmp_path / "sample" / "9", spectrum_2d())
    panel.load(expno)
    _idle(qtbot, panel)
    (spectrum_2d(PEAKS[:3]).data * 1000).astype("<i4").tofile(
        expno / "pdata" / "1" / "2rr")
    panel.btn_pick.click()
    _idle(qtbot, panel)
    assert panel.model.rowCount() == 3


def test_stop_and_pick_again(loaded, qtbot):
    loaded.pick()
    assert loaded.btn_pick.text() == "Stop"
    loaded.btn_pick.click()
    _idle(qtbot, loaded)
    assert loaded.btn_pick.text() == "Pick peaks" and loaded.error == ""


def test_an_unreadable_folder_says_why(panel, tmp_path, qtbot):
    panel.load(tmp_path)
    _idle(qtbot, panel)
    assert "no processed 2D or 3D" in panel.message.text()
    assert panel.pages.currentIndex() == 0 and not panel.shows(tmp_path)


def test_a_late_result_of_another_spectrum_is_dropped(panel, expno, tmp_path, qtbot):
    panel.load(expno)
    panel.load(tmp_path)
    _idle(qtbot, panel)
    qtbot.wait(200)
    assert panel.spectrum is None and panel.model.rowCount() == 0


def test_drop_from_the_explorer(panel, expno, qtbot):
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps([{"path": str(expno)}]).encode())
    assert panel.handle_mime_data(mime)
    _idle(qtbot, panel)
    assert panel.model.rowCount() == POSITIVE
    assert not panel.handle_mime_data(QMimeData())


def test_plot_menu_of_the_window(loaded, tmp_path):
    canvas = loaded.plot
    _context(canvas, 118.0, 8.2)
    texts = [a.text() for a in canvas.build_context_menu().actions()]
    assert "hp: add peak here" in texts and "Save image\u2026" in texts
    (tmp_path / "a.peaks").write_text(" 1 8.2 118.0 1 U 1.0 0 e 0 0 0\n")
    loaded.compare(tmp_path / "a.peaks")
    assert "s" in {a.get_marker() for a in canvas._peak_artists}


def _context(canvas, ppm_y, ppm_x):
    at = _at(canvas, ppm_y, ppm_x)
    canvas._context_point = canvas._data_point_at(canvas._canvas.mapTo(canvas, at))
    canvas._context_axes = canvas._axes


# -- from the main window ----------------------------------------------------


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(settings_module, "_settings",
                        lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr("helspin.__main__.load_data_roots", lambda: [])
    w = MainWindow()
    qtbot.addWidget(w)
    # a question box would wait for ever here
    monkeypatch.setattr(PeaksPanel, "_may_discard", lambda self, what: True)
    yield w
    w.close()


def test_pp_is_next_to_tract_and_in_the_file_menu(window):
    main = window.findChild(QToolBar, "MainToolBar")
    labels = [a.text() for a in main.actions() if a.text()]
    assert labels.index("PP\u2026") == labels.index("TRACT\u2026") + 1
    file_menu = window.menuBar().actions()[0].menu()
    assert "&PP (peak picking)\u2026" in [a.text() for a in file_menu.actions()]


def test_the_window_opens_the_2d_on_the_plot_once(window, expno, qtbot):
    window._canvas.add_dataset(expno, "sample/7", 2)
    qtbot.waitUntil(lambda: bool(window._canvas.traces), timeout=10000)
    window._peaks_action.trigger()
    panel = window._peaks_panel
    _idle(qtbot, panel)
    assert panel.model.rowCount() == POSITIVE
    panel.select({1})
    panel.remove_selected()
    window._peaks_action.trigger()                     # brought forward, not re-read
    assert window._peaks_panel is panel and not panel.busy()
    assert panel.model.rowCount() == POSITIVE - 1


def _plot(window, qtbot, *paths):
    for path in paths:
        n = len(window._canvas.traces)
        window._canvas.add_dataset(path, f"{path.parent.name}/{path.name}", 2)
        qtbot.waitUntil(lambda n=n: len(window._canvas.traces) > n, timeout=10000)


def test_pp_shows_the_plotted_spectrum_not_the_explorer_row(
        window, expno, second, qtbot, monkeypatch):
    """Reported on 0.9.45: another row was highlighted in the explorer, and PP
    opened that one instead of the spectrum on the plot."""
    monkeypatch.setattr(window, "_single_selected_dataset", lambda: second)
    window._on_explorer_pressed()
    assert window._peaks_target() == second               # nothing plotted
    _plot(window, qtbot, expno)
    window._on_explorer_pressed()
    assert window._peaks_target() == expno


def test_pp_and_loaded_spectra_follow_each_other(window, expno, second, qtbot):
    _plot(window, qtbot, expno, second)
    window._spectrum_list.selectionChanged.emit(0)
    window._show_peaks()
    panel = window._peaks_panel
    _idle(qtbot, panel)
    assert panel.path == expno and panel.which.count() == 2
    window._spectrum_list.selectionChanged.emit(1)
    _idle(qtbot, panel)
    assert panel.path == second and panel.model.rowCount() == 3
    panel.which.setCurrentIndex(0)
    panel.which.activated.emit(0)
    assert panel.path == expno and window._canvas.selected_index() == 0


@pytest.fixture
def edit_on_plot(monkeypatch):
    """Editing on HelSpin's own plot, switched off since Peak lists."""
    monkeypatch.setattr(MainWindow, "EDIT_PEAKS_ON_PLOT", True)


@pytest.fixture
def both(window, expno, qtbot):
    """HelSpin with a spectrum plotted and the PP window open on it."""
    window.resize(1000, 700)
    window.show()
    _plot(window, qtbot, expno)
    window._show_peaks()
    window._peaks_panel.follow.setChecked(True)
    _settle(qtbot, window)
    return window


def _settle(qtbot, window):
    qtbot.waitUntil(lambda: not window._peaks_panel.busy()
                    and not window._peaks_link.busy(), timeout=30000)


def _on_plot(window, ppm_y, ppm_x):
    return _at(window._canvas, ppm_y, ppm_x)


def _crosses(window):
    return [a for a in window._canvas._peak_artists if hasattr(a, "get_marker")]


def test_crosses_sit_on_the_peaks_of_the_plot(both, expno):
    (found,) = _crosses(both)
    # The plot's ppm scale is stretched by one point over its width.
    at = sorted((float(y), float(x)) for x, y in found.get_xydata())
    for here, there in zip(at, sorted(p[:2] for p in PEAKS if p[2] > 0), strict=True):
        assert here == pytest.approx(there, abs=0.13)
    # on the plot's own contours, to a fraction of a point
    trace = both._canvas.traces[0]
    for x, y in found.get_xydata():
        row = int(np.argmin(abs(np.asarray(trace.ppm_f1) - y)))
        column = int(np.argmin(abs(np.asarray(trace.ppm_f2) - x)))
        near = trace.matrix[row - 2:row + 3, column - 2:column + 3]
        assert trace.matrix[row, column] > 0.9 * near.max()


@pytest.mark.usefixtures("edit_on_plot")
def test_editing_on_the_plot_edits_the_list_and_back(both, qtbot):
    canvas, panel = both._canvas._canvas, both._peaks_panel
    at = _on_plot(both, 118.0, 8.2)
    qtbot.mouseClick(canvas, Qt.LeftButton, pos=at)
    (ident,) = panel.selected()
    assert len(_crosses(both)) == 2                         # with the orange ring
    qtbot.keyClick(canvas, Qt.Key_Delete)
    assert panel.model.rowCount() == POSITIVE - 1
    assert len(_crosses(both)[0].get_xdata()) == POSITIVE - 1
    qtbot.mouseDClick(canvas, Qt.LeftButton, pos=at)
    assert panel.selected() == {ident} and panel.model.rowCount() == POSITIVE
    panel.undo()
    assert panel.model.rowCount() == POSITIVE - 1
    both._canvas.peakUndoWanted.emit()
    assert sum(len(a.get_xdata()) for a in _crosses(both)) == POSITIVE


@pytest.mark.usefixtures("edit_on_plot")
def test_the_plot_menu_names_the_peak(both):
    canvas = both._canvas
    _context(canvas, 118.0, 8.2)
    texts = {a.text(): a for a in canvas.build_context_menu().actions()}
    (delete,) = [a for t, a in texts.items() if t.startswith("dp: delete peak ")]
    assert "(8.20" in delete.text() and "118.0" in delete.text()
    delete.trigger()
    assert both._peaks_panel.model.rowCount() == POSITIVE - 1
    both._peaks_panel.close()                         # nothing is edited unseen
    texts = [a.text() for a in canvas.build_context_menu().actions()]
    assert "hp: add peak here" not in texts and _crosses(both)


@pytest.mark.usefixtures("edit_on_plot")
def test_mp_moves_a_peak_and_keeps_its_number(both, qtbot):
    """Asked for: "how can I move the peaks ... mp from the right click menu?"."""
    panel = both._peaks_panel
    for canvas in (both._canvas, panel.plot):
        _context(canvas, 118.0, 8.2)
        (move,) = [a for a in canvas.build_context_menu().actions()
                   if a.text().startswith("mp: move peak ")]
        move.trigger()
        (ident,) = panel.selected()
        new = _at(canvas, 117.0, 8.4)
        qtbot.mouseClick(canvas._canvas, Qt.LeftButton, pos=new)
        qtbot.mouseDClick(canvas._canvas, Qt.LeftButton, pos=new)   # a hasty one
        (peak,) = [p for p in panel.model.rows if p.ident == ident]
        assert peak.ppm == pytest.approx((117.0, 8.4), abs=0.1)
        assert panel.model.rowCount() == POSITIVE and panel.selected() == {ident}
        panel.undo()
        (peak,) = [p for p in panel.model.rows if p.ident == ident]
        assert peak.ppm == pytest.approx((118.0, 8.2), abs=0.03)
        canvas.move_peak(ident)                                     # given up
        qtbot.keyClick(canvas._canvas, Qt.Key_Escape)
        qtbot.mouseClick(canvas._canvas, Qt.LeftButton, pos=new)
        assert panel.model.rowCount() == POSITIVE and not panel.session.moved


@pytest.mark.usefixtures("edit_on_plot")
def test_np_moves_one_or_all_selected_peaks(both, qtbot):
    panel, canvas = both._peaks_panel, both._canvas
    home = {p.ident: p.ppm for p in panel.model.rows}
    for ident, (f1, f2) in home.items():
        panel.session.move(ident, (f1 + 0.15, f2 + 0.02))
    panel._show_list()
    _context(canvas, 118.15, 8.22)
    (one,) = [a for a in canvas.build_context_menu().actions()
              if a.text().startswith("np: peak ")]
    one.trigger()
    (ident,) = panel.selected()
    at = {p.ident: p.ppm for p in panel.model.rows}
    assert at[ident] == pytest.approx(home[ident], abs=1e-3)
    assert sum(at[i] != pytest.approx(home[i], abs=1e-3) for i in at) == POSITIVE - 1
    panel.select(set(home))
    _context(canvas, 104.0, 6.3)
    (every,) = [a for a in canvas.build_context_menu().actions()
                if a.text() == f"np: {POSITIVE} selected peaks to their nearest top"]
    every.trigger()
    for p in panel.model.rows:
        assert p.ppm == pytest.approx(home[p.ident], abs=1e-3)
    panel.undo()
    panel.btn_top.click()
    assert panel.model.rows[1].ppm == pytest.approx(home[panel.model.rows[1].ident],
                                                    abs=1e-3)


@pytest.mark.usefixtures("edit_on_plot")
@pytest.mark.parametrize("zoom", [False, True])
def test_ctrl_drag_moves_the_peak_and_not_the_spectrum(both, qtbot, zoom):
    """Reported: "currently spectra move not a peak selected"."""
    panel = both._peaks_panel
    both._adjustment_bar.set_zoom_toggle(zoom)
    for canvas in (both._canvas, panel.plot):
        view = canvas.map_view()
        a, b = _at(canvas, 118.0, 8.2), _at(canvas, 117.0, 8.4)
        _drag(qtbot, canvas._canvas, a, b, Qt.ControlModifier)
        (ident,) = panel.selected()
        (peak,) = [p for p in panel.model.rows if p.ident == ident]
        assert peak.ppm == pytest.approx((117.0, 8.4), abs=0.1)
        assert canvas.map_view() == view and canvas.traces[0].y_offset == 0
        panel.undo()
        assert panel.model.rowCount() == POSITIVE and not panel.session.moved
        # beside every peak nothing moves, and a click still selects
        _drag(qtbot, canvas._canvas, _at(canvas, 106.0, 6.5), b, Qt.ControlModifier)
        assert canvas.map_view() == view and not panel.session.moved
        panel.select(set())
        qtbot.mouseClick(canvas._canvas, Qt.LeftButton, Qt.ControlModifier, a)
        assert panel.selected() == {ident}


def test_zoom_is_the_same_in_both(both, qtbot):
    panel, canvas = both._peaks_panel, both._canvas
    canvas.set_map_view((9.0, 7.5), (125.0, 110.0))
    _settle(qtbot, both)
    assert panel.plot.map_view() == ((9.0, 7.5), (125.0, 110.0))
    panel.range_bar.fullRequested.emit()
    _settle(qtbot, both)
    assert np.allclose(canvas.map_view(), panel.plot.map_view())
    assert canvas.map_view()[0][0] > 10
    both._adjustment_bar.set_zoom_toggle(True)
    assert panel.plot.zoom_mode() and canvas.zoom_mode()
    panel.range_bar.set_zoom_toggle(False)
    assert not panel.plot.zoom_mode() and not canvas.zoom_mode()


def test_contours_are_the_same_in_both(both, qtbot):
    panel, canvas = both._peaks_panel, both._canvas
    main, here = canvas.traces[0], panel.plot.traces[0]
    _wheel(panel.plot)
    _settle(qtbot, both)
    assert main.y_scale == pytest.approx(1.1)
    canvas.set_contour_levels(0, 7)
    canvas.set_negative_color(0, "#00AA00")
    canvas.set_contour_sign("positive")
    _settle(qtbot, both)
    assert here is panel.plot.traces[0]
    assert panel.plot.contour_levels_for(here) == canvas.contour_levels_for(main)
    assert panel.plot.contour_colours(here) == canvas.contour_colours(main)
    assert panel.plot.contour_sign() == "positive" and panel.levels.value() == 7
    drawn = [len(c._axes.collections) for c in (canvas, panel.plot)]
    assert drawn[0] == drawn[1]
    canvas._canvas.draw()
    both._undo()                                       # one step back, in both
    _settle(qtbot, both)
    assert canvas.contour_sign() == panel.plot.contour_sign() == "both"


def test_height_from_contours_follows_the_wheel_on_the_main_plot(both, qtbot):
    pp, canvas = both._peaks_panel, both._canvas
    _wheel(canvas, up=False)
    _settle(qtbot, both)
    pp.btn_contours.click()
    # both hold the same numbers, whoever read the file
    level = canvas.lowest_contour(canvas.traces[0])
    assert pp.min_snr.value() * noise_level(pp.spectrum.data) == pytest.approx(
        level, rel=0.02)


def test_changes_made_while_pp_is_closed_are_taken_over(both, qtbot):
    both._peaks_panel.close()
    both._canvas.set_contour_levels(0, 5)
    both._show_peaks()
    assert both._peaks_panel.plot.traces[0].contour_levels == 5


def test_crosses_follow_the_spectrum_and_go_with_it(both, second, qtbot):
    _plot(both, qtbot, second)
    both._spectrum_list.selectionChanged.emit(1)
    _settle(qtbot, both)
    sizes = sorted(len(a.get_xdata()) for a in _crosses(both))
    assert sizes == [3, POSITIVE]                     # both spectra's, in overlay
    both._canvas.set_arrangement(both._canvas.ARRANGEMENT_STACKED)
    assert {len(a.get_xdata()) for a in _crosses(both)} == {3, POSITIVE}
    assert len({a.axes for a in _crosses(both)}) == 2
    both._canvas.remove_trace(second)
    assert [len(a.get_xdata()) for a in _crosses(both)] == [POSITIVE]


def test_quitting_with_unsaved_corrections_can_be_cancelled(window, monkeypatch):
    window._show_peaks()
    monkeypatch.setattr(window._peaks_panel, "confirm_close", lambda: False)
    assert window.close() is False
    monkeypatch.setattr(window._peaks_panel, "confirm_close", lambda: True)
    assert window.close() and window._peaks_panel is None


def test_start_up_does_not_import_the_peak_code(tmp_path):
    code = ("import sys\nimport helspin.__main__\n"
            "print([k for k in sys.modules if 'peak' in k and 'helspin' in k])")
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
        env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin",
             "HOME": str(tmp_path),
             "PYTHONPATH": str(Path(__file__).resolve().parent.parent)})
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"
