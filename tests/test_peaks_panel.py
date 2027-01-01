"""The Peaks window: opens, picks on a worker, corrections, lists, menus."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt
from PySide6.QtWidgets import QToolBar

import helspin.core.settings as settings_module
from helspin.__main__ import MainWindow
from helspin.domain.peak_list import PeakListError, from_json
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.peaks_panel import PeaksPanel

from .peak_fixtures import PEAKS, spectrum_2d, write_bruker_2d

pytestmark = pytest.mark.usefixtures("qapp")
POSITIVE = sum(p[2] > 0 for p in PEAKS)


@pytest.fixture(scope="module")
def expno(tmp_path_factory):
    return write_bruker_2d(tmp_path_factory.mktemp("d") / "sample" / "7", spectrum_2d())


@pytest.fixture
def panel(qtbot):
    p = PeaksPanel()
    qtbot.addWidget(p)
    p.show()
    yield p
    if p.session is not None:
        p.session.unsaved = False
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
    """Widget position of a ppm point."""
    plot = panel.plot
    plot.draw()
    x, y = plot.axes.transData.transform((ppm_x, ppm_y))
    ratio = plot.devicePixelRatioF()
    return QPoint(round(x / ratio), round((plot.figure.bbox.height - y) / ratio))


def test_opening_picks_and_draws(loaded):
    assert loaded.model.rowCount() == POSITIVE
    assert loaded.pages.currentIndex() == 1
    assert loaded.summary.text() == f"sample/7: {POSITIVE} peaks"
    assert loaded.plot.has_content()
    left, right = loaded.plot.axes.get_xlim()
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


def test_mouse_select_remove_add(loaded, qtbot):
    at = _screen(loaded, 118.0, 8.2)
    qtbot.mouseClick(loaded.plot, Qt.LeftButton, pos=at)
    assert len(loaded.selected()) == 1
    chosen = loaded.selected()
    loaded.remove_selected()
    assert loaded.model.rowCount() == POSITIVE - 1 and not loaded.selected()
    assert loaded.has_unsaved()
    qtbot.mouseDClick(loaded.plot, Qt.LeftButton, pos=at)
    assert loaded.model.rowCount() == POSITIVE and loaded.selected() == chosen
    loaded.undo()
    loaded.undo()
    assert loaded.model.rowCount() == POSITIVE and not loaded.btn_undo.isEnabled()


def test_dragging_moves_the_map_and_selects_nothing(loaded, qtbot):
    at, before = _screen(loaded, 118.0, 8.2), loaded.plot.axes.get_xlim()
    qtbot.mousePress(loaded.plot, Qt.LeftButton, pos=at)
    qtbot.mouseMove(loaded.plot, pos=at + QPoint(60, 0))
    qtbot.mouseRelease(loaded.plot, Qt.LeftButton, pos=at + QPoint(60, 0))
    assert not loaded.selected()
    assert loaded.plot.axes.get_xlim() != before
    loaded.plot.whole()
    assert loaded.plot.axes.get_xlim() == before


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
    assert "G12" in {getattr(a, "get_text", str)() for a in loaded.plot._marks}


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
    loaded.keep_checked()
    assert sorted(expno.rglob("*")) == before
    assert len(list(loaded.checked_folder().iterdir())) == 1


def test_changing_the_method_picks_again(loaded, qtbot):
    loaded.min_snr.setValue(4)
    loaded.method.setCurrentIndex(1)
    _idle(qtbot, loaded)
    assert loaded.model.rowCount() > POSITIVE and not loaded.cut.isEnabled()
    loaded.min_snr.setValue(3)
    assert "Press Pick peaks" in loaded.note.text()


def test_unsaved_corrections_are_asked_about(loaded, monkeypatch):
    loaded.select({1})
    loaded.remove_selected()
    asked = []
    monkeypatch.setattr(loaded, "_may_discard", lambda what: asked.append(what))
    assert loaded.load(Path("/other")) is False
    loaded.pick()
    assert not loaded.confirm_close()
    assert len(asked) == 3 and loaded.model.rowCount() == POSITIVE - 1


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


def test_menu_image_and_crosshair(loaded, tmp_path, qtbot):
    at = _screen(loaded, 118.0, 8.2)
    loaded.plot.context_point = loaded.plot.data_point_at(at)
    actions = {a.text(): a for a in loaded.build_plot_menu().actions()}
    actions["Remove this peak"].trigger()
    assert loaded.model.rowCount() == POSITIVE - 1
    qtbot.mouseMove(loaded.plot, pos=at)
    assert loaded.plot._crosshair
    assert loaded.save_image(tmp_path / "map").stat().st_size > 1000
    assert not loaded.plot._crosshair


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
