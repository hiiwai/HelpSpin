"""TRACT window: background analysis, staged re-runs, drawing only what shows.

The panel builds every widget in __init__ and shows nothing by itself, like
the CEST panel, so these tests drive it directly and never run a modal exec.
Analysis runs on the panel's worker thread; tests wait for ``busy`` to clear.
"""

from __future__ import annotations

import json
import math
import time

import pytest
from PySide6.QtCore import QMimeData

from helspin.domain.tract import PRESETS
from helspin.infrastructure.tract_reader import load_tract
from helspin.services.tract_analysis import Settings, TractAnalysis, csv_text
from helspin.ui import tract_panel as tp
from helspin.ui.dataset_model import MIME_DATASET
from helspin.ui.tract_panel import TractPanel

from .tract_fixtures import GB1_VD, make_tract

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture(scope="module")
def gb1(tmp_path_factory):
    return make_tract(tmp_path_factory.mktemp("tractp") / "GB1" / "3")["folder"]


@pytest.fixture
def panel(qtbot):
    widget = TractPanel()
    qtbot.addWidget(widget)
    yield widget
    widget.shutdown()
    qtbot.waitUntil(lambda: widget._job is None, timeout=20000)


def wait(qtbot, panel, timeout=20000):
    qtbot.waitUntil(lambda: not panel.busy, timeout=timeout)


def test_builds_without_data(panel):
    assert panel.tabs.count() == 5
    assert "No TRACT experiment loaded" in panel.summary.text()
    assert "TRACT\u2026 on the toolbar" in panel.summary.text()
    assert panel.result is None and not panel.busy
    panel._changed()                         # no experiment: nothing is queued
    assert not panel._debounce.isActive()
    with pytest.raises(tp.TractError):
        panel.csv()


def test_load_analyses_on_the_worker_and_matches_direct_analysis(qtbot, panel, gb1):
    panel.load(gb1)
    assert panel.busy
    wait(qtbot, panel)
    assert panel.error == ""
    direct = TractAnalysis(load_tract(gb1)).run(Settings())
    assert panel.result.tau_c[1.0][0] == pytest.approx(direct.tau_c[1.0][0], rel=1e-9)
    assert "τc = 4.2" in panel.summary.text()
    assert panel.sp_grp.value() == pytest.approx(67.98)
    assert panel.sp_field.value() == pytest.approx(600.13)
    assert panel.sp_p0.value() == panel.result.p0
    assert "GB1/3" in panel.windowTitle()
    assert panel.table.rowCount() == len(panel.result.per_peak) > 0
    assert "tau_c" in panel.report.toPlainText()


def test_preset_change_reruns_only_the_physics(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    runs = dict(panel._analysis.runs)
    panel.cb_preset.setCurrentIndex(panel.preset_keys.index("helix"))
    qtbot.waitUntil(lambda: panel._analysis.runs["physics"] > runs["physics"],
                    timeout=5000)
    wait(qtbot, panel)
    assert panel._analysis.runs["processing"] == runs["processing"]
    assert panel._analysis.runs["integration"] == runs["integration"]
    _, csa, th, r = PRESETS["helix"]
    shown = (panel.sp_csa.value(), panel.sp_theta.value(), panel.sp_rnh.value())
    assert shown == (csa, th, r)
    direct = TractAnalysis(load_tract(gb1)).run(
        Settings(preset="helix", csa_ppm=csa, theta_deg=th, r_nh=r, field_mhz=600.13,
                 grpdly=67.98))
    assert panel.result.tau_c[1.0][0] == pytest.approx(direct.tau_c[1.0][0], rel=1e-9)
    # editing one value of the set makes it Custom
    panel.sp_csa.setValue(170.0)
    assert panel.preset_keys[panel.cb_preset.currentIndex()] == "custom"
    wait(qtbot, panel)
    assert panel.result.settings.csa_ppm == 170.0


def test_choices_apply_at_once_number_boxes_after_a_pause(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    panel.cb_preset.setCurrentIndex(panel.preset_keys.index("beta"))
    assert panel._job is not None and not panel._debounce.isActive()
    wait(qtbot, panel)
    panel.sp_mc.setValue(1000)
    assert panel._debounce.isActive() and panel.busy
    wait(qtbot, panel)
    assert panel.result.settings.mc_samples == 1000


def test_analyse_button_is_back_at_the_bottom(panel):
    """Reported on 0.9.37: "analysis button at the bottom disappeared, I can
    not recalculate depending on the model and parameters"."""
    assert panel.btn_run.text() == "Analyse" and panel.btn_run.isEnabled()
    layout = panel.btn_run.parentWidget().layout()
    order = [layout.itemAt(i).widget() for i in range(layout.count())]
    assert order.index(panel.btn_run) > order.index(panel.sp_mc.parentWidget())
    panel.analyse_now()                          # no data: says what to do
    assert "No TRACT experiment loaded" in panel.summary.text()


def test_analyse_takes_a_typed_but_unconfirmed_number(qtbot, panel, gb1):
    """On macOS clicking a button does not take focus, so a number typed into
    a box was never confirmed and auto-apply never saw it."""
    panel.load(gb1)
    wait(qtbot, panel)
    panel.sp_csa.lineEdit().setText("150.0")     # typed, no Enter, no focus out
    assert panel.sp_csa.value() != 150.0
    panel.btn_run.click()
    wait(qtbot, panel)
    assert panel.result.settings.csa_ppm == 150.0
    assert panel.preset_keys[panel.cb_preset.currentIndex()] == "custom"
    previous = panel._analysis
    panel.btn_run.click()                        # nothing changed: still recalculates
    wait(qtbot, panel)
    assert panel._analysis is not previous
    assert panel._analysis.runs == {"processing": 1, "integration": 1, "physics": 1}


def test_data_labels_are_short_lines_with_full_paths_in_tooltips(qtbot, panel, gb1):
    """Wrapped labels were cut off on macOS ("BF1" and the rest missing)."""
    panel.load(gb1)
    wait(qtbot, panel)
    assert panel.lbl_folder.text() == "GB1/3"
    assert panel.lbl_folder.toolTip() == str(gb1)
    info = panel.lbl_info.text().split("\n")
    assert len(info) == 3 and "BF1 600.13 MHz" in info[1] and "20 pairs" in info[2]
    assert panel.lbl_vd.text().startswith("vdlist\n20 delays")
    assert panel.lbl_vd.toolTip() == str(gb1 / "vdlist")
    assert not any(w.wordWrap() for w in (panel.lbl_folder, panel.lbl_info,
                                          panel.lbl_vd))


def test_processing_change_reprocesses(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    before = panel._analysis.runs["processing"]
    panel.sp_lb.setValue(3.0)
    qtbot.waitUntil(lambda: panel._analysis.runs["processing"] > before, timeout=5000)
    wait(qtbot, panel)
    assert panel.result.settings.lb == 3.0


def test_rapid_edits_coalesce_to_the_last_settings(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    for lb in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
        panel.sp_lb.setValue(lb)
        panel._request("analyse")
    wait(qtbot, panel)
    assert panel.result.settings.lb == 6.0
    assert panel._analysis.runs["processing"] <= 3      # first load + at most two


def test_unreadable_experiment_is_reported_not_raised(qtbot, panel, tmp_path):
    folder = make_tract(tmp_path / "bad" / "1")["folder"]
    (folder / "ser").unlink()
    panel.load(folder)
    wait(qtbot, panel)
    assert panel.result is None
    assert "no 'ser'" in panel.error and "no 'ser'" in panel.notes.text()
    assert "Cannot load" in panel.summary.text()


def test_failed_analysis_keeps_the_previous_result(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    good = panel.result
    panel.sp_snr.setValue(100.0)
    panel.sp_lo.setValue(10.4)
    panel._request("analyse")
    wait(qtbot, panel)
    assert "No peaks found" in panel.error
    assert panel.result is good
    assert "previous result" in panel.summary.text()
    panel.sp_snr.setValue(6.0)
    panel.sp_lo.setValue(7.8)
    panel._request("analyse")
    wait(qtbot, panel)
    assert panel.error == "" and panel.result is not good


def test_only_the_visible_tab_is_drawn(qtbot, panel, gb1):
    panel.show()
    panel.tabs.setCurrentIndex(0)
    panel.load(gb1)
    wait(qtbot, panel)
    assert panel.decay_plot.has_content() and panel.stack_plot.has_content()
    assert {panel.short_plot, panel.long_plot, panel.sliding_plot} <= panel._stale
    assert not panel.sliding_plot.has_content()
    panel.tabs.setCurrentIndex(3)
    assert panel.sliding_plot.has_content() and panel.sliding_plot not in panel._stale
    # a physics change does not mark the spectra plots for redrawing
    panel.tabs.setCurrentIndex(1)
    assert not panel._stale
    panel.cb_preset.setCurrentIndex(panel.preset_keys.index("beta"))
    wait(qtbot, panel)
    assert panel._stale == {panel.decay_plot, panel.sliding_plot}


def test_hidden_window_draws_on_show(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    assert not panel.decay_plot.has_content()        # never shown: nothing drawn
    panel.show()
    assert panel.decay_plot.has_content()


def test_save_and_copy_draw_a_stale_plot_first(qtbot, panel, gb1, tmp_path):
    panel.load(gb1)
    wait(qtbot, panel)
    out = panel.save_image(tmp_path / "s", plot=panel.sliding_plot)
    assert out.suffix == ".png" and out.stat().st_size > 1000
    assert panel.default_image_name(panel.sliding_plot) == "GB1_3_tract_sliding.png"

    class Clip:
        image = None

        def setImage(self, image):
            Clip.image = image

    panel.copy_image(panel.long_plot, dpi=50, clipboard=Clip())
    assert Clip.image is not None and not Clip.image.isNull()
    with pytest.raises(tp.TractError):
        TractPanel().save_image(tmp_path / "x.png")


def test_csv_matches_the_service_output(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    assert panel.csv() == csv_text(panel.data, panel.result)
    assert panel.csv().startswith("# Dataset")


def test_plot_menu_matches_cest(qtbot, panel, gb1):
    menu = panel.build_plot_menu(panel.decay_plot)
    texts = [a.text() for a in menu.actions() if a.text()]
    markers = ["Add vertical marker here", "Add horizontal marker here",
               "Remove nearest marker", "Clear all markers"]
    assert texts == ["Save image…", "Copy image", "Save this panel only…",
                     "Copy this panel only"] + markers
    texts = [a.text() for a in panel.build_plot_menu(panel.short_plot).actions()
             if a.text()]
    assert texts == ["Save image…", "Copy image"] + markers
    assert not any(a.isEnabled() for a in menu.actions() if a.text())
    panel.show()
    panel.load(gb1)
    wait(qtbot, panel)
    panel.decay_plot.context_point = (100.0, 0.5)
    menu = panel.build_plot_menu(panel.decay_plot)
    enabled = {a.text(): a.isEnabled() for a in menu.actions() if a.text()}
    assert enabled["Save image…"] and enabled["Add vertical marker here"]
    assert not enabled["Clear all markers"]
    assert panel.decay_plot.add_marker("vertical")
    panel.set_marker_style({"color": "#ff0000"})
    assert panel.decay_plot.marker_style["color"] == "#ff0000"


def test_drop_from_the_explorer_loads(qtbot, panel, gb1):
    mime = QMimeData()
    mime.setData(MIME_DATASET, json.dumps([{"path": str(gb1)}]).encode())
    assert panel.handle_mime_data(mime)
    wait(qtbot, panel)
    assert panel.data.folder == gb1
    bad = QMimeData()
    bad.setData(MIME_DATASET, b"not json")
    assert not panel.handle_mime_data(bad)
    assert not panel.handle_mime_data(QMimeData())


def test_vd_override_and_procno_path(qtbot, panel, gb1, tmp_path):
    panel.load(gb1 / "pdata" / "1")
    wait(qtbot, panel)
    assert panel.data.folder == gb1
    vd = tmp_path / "vd12"
    vd.write_text("\n".join(GB1_VD.split()[:12]))
    panel.set_vd_file(vd)
    wait(qtbot, panel)
    assert panel.data.n_pairs == 12 and panel.data.vd_file == vd
    panel.reload()                      # same experiment: the override stays
    wait(qtbot, panel)
    assert panel.data.n_pairs == 12


def test_unreadable_s2_entries_are_noted(qtbot, panel, gb1):
    panel.ed_s2.setText("0.9, abc, 0")
    panel.load(gb1)
    wait(qtbot, panel)
    assert list(panel.result.tau_c) == [0.9]
    assert "abc" in panel.notes.text() and "ignored" in panel.notes.text()


def test_manual_p0_is_used(qtbot, panel, gb1):
    panel.load(gb1)
    wait(qtbot, panel)
    panel.chk_auto.setChecked(False)
    assert panel.sp_p0.isEnabled()
    panel.sp_p0.setValue(20.0)
    wait(qtbot, panel)
    qtbot.waitUntil(lambda: panel.result.settings.p0 == 20.0, timeout=5000)
    assert panel.result.p0 == 20.0


def test_latest_experiment_wins_when_switching_while_busy(qtbot, panel, gb1, tmp_path):
    other = make_tract(tmp_path / "other" / "5", tau_ns=8.0)["folder"]
    panel.load(gb1)
    panel.load(other)
    wait(qtbot, panel)
    assert panel.data.folder == other
    assert panel.result.tau_c[1.0][0] == pytest.approx(8.0, abs=0.3)


def test_loading_never_blocks_the_gui_thread(qtbot, panel, gb1, monkeypatch):
    real = tp.load_tract

    def slow(path, vd=None):
        time.sleep(0.4)                  # a slow network share
        return real(path, vd)

    monkeypatch.setattr(tp, "load_tract", slow)
    start = time.perf_counter()
    panel.load(gb1)
    assert time.perf_counter() - start < 0.2
    assert panel.busy and "Reading" in panel.summary.text()
    wait(qtbot, panel)
    assert panel.result is not None


def test_no_result_is_applied_after_shutdown(qtbot, panel, gb1, monkeypatch):
    real = tp.load_tract
    monkeypatch.setattr(tp, "load_tract",
                        lambda p, v=None: (time.sleep(0.2), real(p, v))[1])
    panel.load(gb1)
    panel.shutdown()
    qtbot.waitUntil(lambda: panel._job is None, timeout=10000)
    assert panel.result is None
    panel.load(gb1)                      # a closed-down panel starts nothing
    assert not panel.busy


def test_floats_parser():
    assert tp._floats("1, 2;3  4") == ([1.0, 2.0, 3.0, 4.0], [])
    assert tp._floats("") == ([], [])
    values, bad = tp._floats("1, x, 2e-1")
    assert values == [1.0, 0.2] and bad == ["x"]
    assert math.isclose(tp.PLOT_DPI, 100)


# --- 0.9.40: Analyse recalculates everything --------------------------------


def test_analyse_recalculates_everything_from_the_fids(qtbot, panel, gb1):
    """Requested: "analyse should recalculate, and the report and fitting --
    everything -- should be updated"."""
    panel.load(gb1)
    wait(qtbot, panel)
    before = panel._analysis
    panel.btn_run.click()
    wait(qtbot, panel)
    assert panel._analysis is not before                  # nothing reused
    assert panel._analysis.runs == {"processing": 1, "integration": 1, "physics": 1}


def test_analyse_redraws_every_plot_and_the_report(qtbot, panel, gb1, monkeypatch):
    panel.load(gb1)
    wait(qtbot, panel)
    drawn = []
    real = panel._draw
    monkeypatch.setattr(panel, "_draw", lambda plot: (drawn.append(plot), real(plot)))
    panel.report.setPlainText("old")
    panel.table.setRowCount(0)
    panel.sp_csa.lineEdit().setText("150.0")          # a physics-only edit
    panel.btn_run.click()
    wait(qtbot, panel)
    assert set(drawn) == set(panel._plots)                # hidden tabs included
    assert not panel._stale
    assert all(plot.has_content() for plot in panel._plots)
    assert "CSA 150.0 ppm" in panel.report.toPlainText()
    assert panel.table.rowCount() == len(panel.result.per_peak) > 0
    assert "CSA 150 ppm" in panel.summary.text()


def test_requests_keep_the_most_thorough_kind(qtbot, panel, gb1, monkeypatch):
    panel.load(gb1)
    wait(qtbot, panel)
    started = []
    monkeypatch.setattr(panel._pool, "start", lambda job: started.append(job))
    panel._job = object()                                  # pretend one is running
    panel._request("analyse")
    panel._request("full")
    panel._request("analyse")
    assert panel._want == "full"
    panel._request("load")
    panel._request("full")
    assert panel._want == "load"
    panel._job = None
    panel._want = None
