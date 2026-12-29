"""TRACT…: a toolbar button beside CEST… shown only for TRACT data, plus
File -> TRACT…, opening one reusable window.

0.9.36 had only the File menu item and it was not found ("I do not see the
tract button at all"). Since 0.9.37 the toolbar button appears while the
spectrum selected on the plot is a TRACT experiment ("tract button only for
tract data"); the File menu item is enabled for that, or for one TRACT
experiment selected in the explorer (raw data without pdata).

Also pins the cost to HelSpin: the TRACT window, its analysis code and
scipy.optimize are NOT imported at start-up -- only when the window opens.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QSettings

import helspin.core.settings as settings_module
from helspin.__main__ import MainWindow

from .tract_fixtures import make_tract

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(settings_module, "_settings",
                        lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr("helspin.__main__.load_data_roots", lambda: [])


@pytest.fixture
def window(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    yield w
    w.close()


def _plot(window, path, program):
    """Put a 1D trace on the canvas as a drop from the explorer would."""
    canvas = window._canvas
    path = Path(path)
    canvas._pending_meta[path] = {"pulse_program": program,
                                  "position": len(canvas.traces)}
    canvas._on_loaded(path, np.linspace(12.0, -1.0, 256), np.random.rand(256),
                      f"{path.parent.name}/{path.name}")
    return len(canvas.traces) - 1


def _file_menu_texts(window):
    file_menu = window.menuBar().actions()[0].menu()
    return [a.text() for a in file_menu.actions()]


def test_tract_is_in_the_file_menu_after_cest(window):
    texts = _file_menu_texts(window)
    assert "&TRACT…" in texts
    assert texts.index("&TRACT…") == texts.index("&CEST…") + 1


def _main_toolbar_labels(window):
    from PySide6.QtWidgets import QToolBar

    main = window.findChild(QToolBar, "MainToolBar")
    return [a.text() for a in main.actions() if a.text()]


def test_tract_button_sits_beside_cest_and_is_hidden_without_data(window):
    labels = _main_toolbar_labels(window)
    assert labels.index("TRACT\u2026") == labels.index("CEST\u2026") + 1
    assert not window._tract_toolbar_action.isVisible()
    assert "tractf3gpphwg" in window._tract_toolbar_action.toolTip()


def test_tract_button_shows_only_while_a_tract_spectrum_is_selected(window, tmp_path):
    """Requested: "tract button only for tract data"."""
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    hsqc = tmp_path / "s" / "4"
    hsqc.mkdir()
    button = window._tract_toolbar_action
    i_tract = _plot(window, tract, "tractf3gpphwg")
    assert button.isVisible()                  # the first drop is selected
    i_hsqc = _plot(window, hsqc, "hsqcetfpf3gpsi")
    window._spectrum_list.selectionChanged.emit(i_hsqc)     # picked in the list
    assert window._canvas.selected_index() == i_hsqc
    assert not button.isVisible()
    window._spectrum_list.selectionChanged.emit(i_tract)
    assert button.isVisible()
    window._canvas.remove_trace(tract)
    assert not button.isVisible()
    window._clear_canvas()
    assert not button.isVisible()


def test_tract_button_follows_undo(window, tmp_path):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    _plot(window, tract, "tractf3gpphwg")
    assert window._tract_toolbar_action.isVisible()
    window._clear_canvas()
    assert not window._tract_toolbar_action.isVisible()
    window._undo()
    assert window._tract_toolbar_action.isVisible()


def test_tract_button_check_reads_nothing_from_disk(window, tmp_path, monkeypatch):
    reads = []
    monkeypatch.setattr(window, "_pulse_program_of",
                        lambda path: reads.append(path) or "")
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    index = _plot(window, tract, "tractf3gpphwg")
    for _ in range(20):
        window._spectrum_list.selectionChanged.emit(index)
        window._canvas.viewChanged.emit()
    assert reads == [] and window._tract_toolbar_action.isVisible()


def test_file_menu_item_is_enabled_only_for_tract_data(window, tmp_path):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    hsqc = tmp_path / "s" / "4"
    hsqc.mkdir()
    window._sync_tract_action()
    assert not window._tract_action.isEnabled()
    i_tract = _plot(window, tract, "tractf3gpphwg")
    i_hsqc = _plot(window, hsqc, "hsqcetfpf3gpsi")
    window._canvas.select_trace(i_hsqc)
    window._sync_tract_action()
    assert not window._tract_action.isEnabled()
    window._canvas.select_trace(i_tract)
    window._sync_tract_action()
    assert window._tract_action.isEnabled()
    assert window._tract_target() == tract


def test_menu_opening_rechecks_the_selection(window, tmp_path):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    window._canvas.select_trace(_plot(window, tract, "tractf3gpphwg"))
    window._tract_action.setEnabled(False)
    window.menuBar().actions()[0].menu().aboutToShow.emit()
    assert window._tract_action.isEnabled()


def test_trace_without_a_stored_program_is_checked_in_acqus_once(window, tmp_path,
                                                                 monkeypatch):
    tract = make_tract(tmp_path / "s" / "3", pulprog="tractf3gpphwg.iw")["folder"]
    reads = []
    real = window._pulse_program_of
    monkeypatch.setattr(window, "_pulse_program_of",
                        lambda path: reads.append(path) or real(path))
    window._canvas.select_trace(_plot(window, tract, ""))      # e.g. an old session
    assert window._tract_target() == tract
    window._sync_tract_button()
    assert window._tract_toolbar_action.isVisible()
    assert len(reads) == 1                                     # cached per path


def test_a_difference_trace_is_never_a_target(window, tmp_path):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    index = _plot(window, tract, "tractf3gpphwg")
    window._canvas._traces[index].is_difference = True
    window._canvas.select_trace(index)
    assert window._tract_target() is None
    window._sync_tract_button()
    assert not window._tract_toolbar_action.isVisible()


class _Node:
    def __init__(self, path):
        self.path = path
        self.kind = None
        self.parent = None


class _Index:
    def __init__(self, path):
        self._node = _Node(path)

    def internalPointer(self):
        return self._node


def test_explorer_selection_is_the_fallback(window, tmp_path, monkeypatch):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    other = make_tract(tmp_path / "s" / "9", pulprog="zgesgp")["folder"]
    browser = window._browser

    def select(*paths):
        monkeypatch.setattr(browser, "selected_source_indexes",
                            lambda: [_Index(p) for p in paths])

    select(tract)
    assert window._tract_target() == tract
    select(tract, tract)                           # one row seen twice: still one
    assert window._tract_target() == tract
    select(other)
    assert window._tract_target() is None
    select(tract, other)
    assert window._tract_target() is None          # ambiguous: not guessed
    select()
    assert window._tract_target() is None


def test_menu_check_never_touches_disk_for_a_multi_selection(window, tmp_path,
                                                              monkeypatch):
    """Hundreds of selected rows on a share must not cost a stat each."""
    reads = []
    monkeypatch.setattr(window, "_pulse_program_of",
                        lambda path: reads.append(path) or "")
    monkeypatch.setattr(window._browser, "selected_source_indexes",
                        lambda: [_Index(tmp_path / str(i)) for i in range(500)])
    window._sync_tract_action()
    assert reads == [] and not window._tract_action.isEnabled()


def test_show_tract_loads_the_selection_and_reuses_the_window(qtbot, window, tmp_path):
    tract = make_tract(tmp_path / "s" / "3")["folder"]
    window._canvas.select_trace(_plot(window, tract, "tractf3gpphwg"))
    window._tract_toolbar_action.trigger()
    panel = window._tract_panel
    assert panel.parent() is window and panel.isWindow()
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert panel.data.folder == tract
    assert panel.result.tau_c[1.0][0] == pytest.approx(4.2, abs=0.1)
    panel.sp_field.setValue(800.0)                # an edit made in the window
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    analysis = panel._analysis
    window._tract_toolbar_action.trigger()        # pressed again: brought forward
    assert window._tract_panel is panel
    assert not panel.busy and panel._analysis is analysis     # not read again
    assert panel.sp_field.value() == 800.0                    # edit kept


def test_tract_window_closes_with_the_main_window(qtbot, window):
    window._show_tract()                      # nothing selected: opens empty
    panel = window._tract_panel
    assert panel.result is None and panel.isVisible()
    window.close()
    assert window._tract_panel is None
    assert not panel.isVisible() and panel._closing


# -- which experiment opens (0.9.44) ------------------------------------------------
#
# Reported on 0.9.43: "your app does not say which data". Two experiments of one
# sample looked the same in the figure; and with one on the plot, adding a second
# and pressing TRACT… opened the first again.

def _experiment(tmp_path, expno, kelvin, sample="GB1"):
    folder = make_tract(tmp_path / sample / str(expno))["folder"]
    acqus = folder / "acqus"
    lines = [f"##$TE= {kelvin}" if line.startswith("##$TE=") else line
             for line in acqus.read_text().splitlines()]
    acqus.write_text("\n".join(lines) + "\n")
    return folder


def _press_tract(qtbot, window):
    window._tract_toolbar_action.trigger()
    panel = window._tract_panel
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    return panel


def test_adding_a_second_tract_experiment_opens_that_one(qtbot, window, tmp_path):
    first, second = _experiment(tmp_path, 11, 298.0), _experiment(tmp_path, 12, 284.0)
    _plot(window, first, "tractf3gpphwg")
    panel = _press_tract(qtbot, window)
    title = panel.decay_plot.axes.get_title()
    assert title.startswith("GB1/11\n298 K, 600 MHz")
    _plot(window, second, "tractf3gpphwg")                  # nothing clicked
    assert window._spectrum_list._list.currentRow() == 1    # and the list says so
    panel = _press_tract(qtbot, window)
    assert panel.data.folder == second
    title = panel.decay_plot.axes.get_title()
    assert title.startswith("GB1/12\n284 K, 600 MHz")
    assert panel.summary.text().startswith("GB1/12    284 K, 600 MHz")
    window._spectrum_list._list.setCurrentRow(0)            # back to the first
    assert _press_tract(qtbot, window).data.folder == first
    assert panel.summary.text().startswith("GB1/11    298 K, 600 MHz")


def _drop(window, path, program, position, order):
    canvas = window._canvas
    canvas._pending_meta[path] = {"pulse_program": program, "position": position,
                                  "drop_order": order}
    canvas._on_loaded(path, np.linspace(12.0, -1.0, 64), np.random.rand(64), path.name)


@pytest.mark.parametrize("arrival", [(0, 1, 2), (2, 1, 0), (1, 2, 0), (2, 0, 1)])
def test_dropped_together_selects_the_last_whatever_loads_first(window, tmp_path,
                                                                arrival):
    paths = [tmp_path / "s" / n for n in ("11", "12", "13")]
    for i in arrival:
        _drop(window, paths[i], "tractf3gpphwg", i, i + 1)
    canvas = window._canvas
    assert [t.path for t in canvas.traces] == paths
    assert canvas.selected_trace().path == paths[2]


def test_the_newest_drop_wins_after_spectra_were_removed(window, tmp_path):
    paths = [tmp_path / "s" / n for n in ("11", "12", "13", "14")]
    for i in range(3):
        _drop(window, paths[i], "tractf3gpphwg", i, i + 1)
    window._canvas.remove_trace(paths[0])
    window._canvas.remove_trace(paths[1])
    window._canvas.select_trace(0)
    _drop(window, paths[3], "tractf3gpphwg", 1, 4)
    assert window._canvas.selected_trace().path == paths[3]


def test_other_spectra_keep_the_first_one_selected(window, tmp_path):
    for i, name in enumerate(("1", "2", "3")):
        _drop(window, tmp_path / "s" / name, "zgesgp", i, i + 1)
        assert window._canvas.selected_index() == 0
    _drop(window, tmp_path / "s" / "11", "tractf3gpphwg", 3, 4)
    assert window._canvas.selected_index() == 3
    _drop(window, tmp_path / "s" / "5", "zgesgp", 4, 5)
    assert window._canvas.selected_trace().path.name == "11"
    _drop(window, tmp_path / "s" / "0", "zgesgp", -1, 6)          # inserted ahead
    assert window._canvas.selected_trace().path.name == "11"


def test_the_place_clicked_last_decides(qtbot, window, tmp_path, monkeypatch):
    first, second = _experiment(tmp_path, 11, 298.0), _experiment(tmp_path, 12, 284.0)
    other = make_tract(tmp_path / "s" / "9", pulprog="zgesgp")["folder"]
    chosen = [second]
    monkeypatch.setattr(window._browser, "selected_source_indexes",
                        lambda: [_Index(p) for p in chosen])
    _plot(window, first, "tractf3gpphwg")
    assert window._tract_target() == first            # nothing clicked since the drop
    window._browser.tree.pressed.emit(window._browser.tree.rootIndex())
    assert window._tract_target() == second
    assert _press_tract(qtbot, window).data.folder == second
    row = window._spectrum_list._list
    row.itemPressed.emit(row.item(0))                 # already the selected row
    assert window._tract_target() == first
    window._browser.tree.pressed.emit(window._browser.tree.rootIndex())
    chosen[:] = [other]                               # not TRACT: the plot's stays
    assert window._tract_target() == first
    chosen[:] = [first, second]                       # ambiguous: not guessed
    assert window._tract_target() == first


def test_start_up_does_not_import_the_tract_code(tmp_path):
    """Opening HelSpin must cost what it did before: the TRACT window, its
    analysis and scipy.optimize load only when File -> TRACT… is used."""
    code = (
        "import sys\n"
        "from PySide6.QtCore import QSettings\n"
        "from PySide6.QtWidgets import QApplication\n"
        "QSettings.setDefaultFormat(QSettings.Format.IniFormat)\n"
        "for s in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):\n"
        f"    QSettings.setPath(QSettings.Format.IniFormat, s, {str(tmp_path)!r})\n"
        "app = QApplication([])\n"
        "import helspin.__main__ as m\n"
        "m.load_data_roots = lambda: []\n"
        "w = m.MainWindow()\n"
        "w._sync_tract_action()\n"
        "names = ('helspin.ui.tract_panel', 'helspin.services.tract_analysis',\n"
        "         'helspin.infrastructure.tract_reader', 'scipy.optimize')\n"
        "print(sorted(k for k in names if k in sys.modules))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
        env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin",
             "HOME": str(tmp_path), "HELSPIN_CACHE_DIR": str(tmp_path / "cache"),
             "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "[]", out.stdout
