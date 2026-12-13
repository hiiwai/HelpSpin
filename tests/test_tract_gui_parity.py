"""TRACT window parity with the standalone tract_gui, driven like a user.

Reported on 0.9.38: "analysis does not affect any values as original code".
Every setting is changed the way a person does it on a Mac -- typing into the
box with no Enter, then clicking Analyse, with buttons and combo boxes that do
not take the focus (macOS) and a Finnish locale (decimal comma) -- and the
result must equal what the standalone tool computes from the same boxes
(tests/tract_reference_core.py, with the standalone GUI's mapping: group delay
and field taken from their boxes).

Found by this file and fixed in 0.9.39: in a decimal-comma locale a typed
'.' was dropped ("1.02" became 1,000), and an S2 list typed as "0,85" was
read as 0 and 85 and fell back to S2 = 1.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QLocale, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton

from helspin.ui import tract_panel as tp
from helspin.ui.tract_panel import TractPanel

from . import tract_reference_core as ref
from .tract_fixtures import make_tract

pytestmark = pytest.mark.usefixtures("qapp")

FINNISH = QLocale(QLocale.Finnish, QLocale.Finland)


@pytest.fixture(scope="module")
def noisy(tmp_path_factory):
    """Noisy, TopSpin 5 layout, float64 ser, renamed pulse program."""
    return make_tract(tmp_path_factory.mktemp("parity") / "GB1" / "41", tau_ns=3.6,
                      noise=2.5e5, dtypa=2, vd_where="lists",
                      pulprog="tractf3gpphwg.iw", n_peaks=25, seed=7)["folder"]


@pytest.fixture
def panel(qtbot, noisy):
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.setLocale(FINNISH)
    for kind in (QPushButton, QComboBox, QCheckBox):       # macOS click focus
        for child in widget.findChildren(kind):
            child.setFocusPolicy(Qt.TabFocus)
    widget.show()
    widget.load(noisy)
    qtbot.waitUntil(lambda: not widget.busy, timeout=30000)
    assert widget.result is not None, widget.error
    yield widget
    widget.shutdown()
    qtbot.waitUntil(lambda: widget._job is None, timeout=30000)


def type_into(box, text):
    """Keys go to the focused box, as on screen."""
    box.setFocus()
    box.lineEdit().selectAll()
    QTest.keyClicks(box, text)


def analyse(qtbot, panel):
    QTest.mouseClick(panel.btn_run, Qt.LeftButton)
    qtbot.waitUntil(lambda: not panel.busy, timeout=30000)


def oracle(panel, folder):
    """What the standalone GUI computes from the boxes as they are now."""
    data = ref.load_bruker(folder)
    data.grpdly = panel.sp_grp.value()
    s2, _ = tp._floats(panel.ed_s2.text())
    nodes, _ = tp._floats(panel.ed_nodes.text())
    st = ref.Settings(
        lb=panel.sp_lb.value(), size=int(panel.cb_si.currentText()),
        p0=None if panel.chk_auto.isChecked() else panel.sp_p0.value(),
        p1=panel.sp_p1.value(),
        mode="peaks" if panel.cb_mode.currentIndex() == 0 else "region",
        lo=panel.sp_lo.value(), hi=panel.sp_hi.value(), n_peaks=panel.sp_npk.value(),
        half_width=panel.sp_hw.value(), min_snr=panel.sp_snr.value(),
        noise_region=(panel.sp_nlo.value(), panel.sp_nhi.value()),
        baseline_ppm=tuple(nodes), field_mhz=panel.sp_field.value(),
        preset=panel.preset_keys[panel.cb_preset.currentIndex()],
        csa_ppm=panel.sp_csa.value(), theta_deg=panel.sp_theta.value(),
        r_nh=panel.sp_rnh.value(), s2_values=tuple(s2) or (1.0,),
        mc_samples=panel.sp_mc.value(),
        sliding_width=panel.sp_sw.value(), sliding_step=panel.sp_ss.value())
    return ref.analyse(data, st)


def assert_same(panel, folder):
    a, b = panel.result, oracle(panel, folder)
    assert a.p0 == b.p0
    assert list(a.tau_c) == list(b.tau_c)
    for s2 in b.tau_c:
        for x, y in zip(a.tau_c[s2], b.tau_c[s2], strict=True):
            assert x == pytest.approx(y, rel=1e-6, abs=1e-12), (s2, a.tau_c, b.tau_c)
    for name in ("rate", "rate_err"):
        assert getattr(a.fit_a, name) == pytest.approx(getattr(b.fit_a, name), rel=1e-6)
        assert getattr(a.fit_b, name) == pytest.approx(getattr(b.fit_b, name), rel=1e-6)
    np.testing.assert_array_equal(a.peaks, b.peaks)
    np.testing.assert_allclose(a.sliding["tau_c_ns"], b.sliding["tau_c_ns"], rtol=1e-5)
    for p, q in zip(a.per_peak, b.per_peak, strict=True):
        for key in q:
            if math.isfinite(q[key]):
                assert p[key] == pytest.approx(q[key], rel=1e-5), key


def test_first_result_equals_the_standalone_gui(panel, noisy):
    assert_same(panel, noisy)


def _expect(value, wanted):
    assert value == pytest.approx(wanted), (value, wanted)


EDITS = [
    ("csa", lambda p: type_into(p.sp_csa, "150")),
    ("theta with decimal comma", lambda p: (type_into(p.sp_theta, "15,5"),
                                            p.sp_theta.interpretText(),
                                            _expect(p.sp_theta.value(), 15.5))),
    ("r(NH) typed with a dot", lambda p: (type_into(p.sp_rnh, "1.02"),
                                          p.sp_rnh.interpretText(),
                                          _expect(p.sp_rnh.value(), 1.02))),
    ("field", lambda p: type_into(p.sp_field, "800")),
    ("S2 with decimal commas", lambda p: p.ed_s2.setText("0,85; 0,7")),
    ("S2 list with dots", lambda p: p.ed_s2.setText("0.8, 0.7")),
    ("monte carlo", lambda p: type_into(p.sp_mc, "500")),
    ("preset", lambda p: p.cb_preset.setCurrentIndex(p.preset_keys.index("beta"))),
    ("line broadening", lambda p: type_into(p.sp_lb, "3")),
    ("size", lambda p: p.cb_si.setCurrentText("8192")),
    ("p1", lambda p: type_into(p.sp_p1, "-20")),
    ("range low", lambda p: type_into(p.sp_lo, "8,0")),
    ("range high", lambda p: (type_into(p.sp_hi, "10.2"),
                              p.sp_hi.interpretText(),
                              _expect(p.sp_hi.value(), 10.2))),
    ("peaks", lambda p: type_into(p.sp_npk, "5")),
    ("half window", lambda p: type_into(p.sp_hw, "0,02")),
    ("min S/N", lambda p: type_into(p.sp_snr, "10")),
    ("noise region", lambda p: (type_into(p.sp_nlo, "10,9"),
                                type_into(p.sp_nhi, "11.8"))),
    ("sliding", lambda p: (type_into(p.sp_sw, "0.4"), type_into(p.sp_ss, "0,2"))),
    ("manual p0", lambda p: (p.chk_auto.setChecked(False), type_into(p.sp_p0, "10"))),
    ("group delay", lambda p: type_into(p.sp_grp, "67,5")),
    ("region mode", lambda p: p.cb_mode.setCurrentIndex(1)),
    ("region nodes", lambda p: (p.cb_mode.setCurrentIndex(1),
                                p.ed_nodes.setText("11,5; 6,0"))),
]


@pytest.mark.parametrize("label, edit", EDITS, ids=[e[0] for e in EDITS])
def test_every_setting_changes_the_result_like_the_standalone_gui(qtbot, panel, noisy,
                                                                  label, edit):
    before = panel.result
    edit(panel)
    analyse(qtbot, panel)
    assert panel.error == ""
    assert panel.result is not before
    assert_same(panel, noisy)


def test_all_edits_in_sequence(qtbot, panel, noisy):
    """Cumulative edits; where the standalone tool fails, so must the window."""
    failures = 0
    for _label, edit in EDITS:
        edit(panel)
        analyse(qtbot, panel)
        try:
            oracle(panel, noisy)
        except RuntimeError as exc:                 # e.g. "No peaks found"
            failures += 1
            assert str(exc).split(":")[0] in panel.error
            assert "previous result" in panel.summary.text()
            continue
        assert panel.error == ""
        assert_same(panel, noisy)
    assert failures < len(EDITS) // 2


def test_decimal_point_and_comma_both_work(qtbot, panel):
    assert panel.sp_rnh.locale().decimalPoint() == ","
    panel.sp_rnh.setFocus()
    panel.sp_rnh.lineEdit().selectAll()
    QTest.keyClicks(panel.sp_rnh.lineEdit(), "1.04")     # straight to the line edit
    panel.sp_rnh.interpretText()
    assert panel.sp_rnh.value() == pytest.approx(1.04)
    type_into(panel.sp_rnh, "1.03")
    panel.sp_rnh.interpretText()
    assert panel.sp_rnh.value() == pytest.approx(1.03)
    type_into(panel.sp_rnh, "1,01")
    panel.sp_rnh.interpretText()
    assert panel.sp_rnh.value() == pytest.approx(1.01)
    panel.setLocale(QLocale.c())                 # dot locale: a comma works too
    type_into(panel.sp_theta, "18,5")
    panel.sp_theta.interpretText()
    assert panel.sp_theta.value() == pytest.approx(18.5)


def test_analyse_with_nothing_changed_gives_the_same_numbers(qtbot, panel):
    first = panel.result
    analyse(qtbot, panel)
    assert panel.result is not first
    assert panel.result.tau_c == first.tau_c
    assert "run 2" in panel.summary.text()


def test_summary_states_the_model_used(qtbot, panel):
    type_into(panel.sp_csa, "150")
    analyse(qtbot, panel)
    assert "CSA 150 ppm" in panel.summary.text()


def test_a_display_error_does_not_stop_later_runs(qtbot, panel, monkeypatch):
    calls = []

    def broken(physics_only=False):
        calls.append(1)
        raise RuntimeError("drawing failed")

    monkeypatch.setattr(panel, "_show_result", broken)
    panel._want = None
    analyse(qtbot, panel)
    assert calls and "drawing failed" in panel.notes.text()
    monkeypatch.undo()
    type_into(panel.sp_csa, "150")
    analyse(qtbot, panel)
    assert panel.result.settings.csa_ppm == 150.0


@pytest.mark.parametrize("text, values, bad", [
    ("1.0, 0.9, 0.85", [1.0, 0.9, 0.85], []),
    ("0,85", [0.85], []),
    ("1,0, 0,9, 0,85", [1.0, 0.9, 0.85], []),
    ("0,85; 0,7", [0.85, 0.7], []),
    ("0.9,0.85", [0.9, 0.85], []),
    ("11,6 11,0 6,2", [11.6, 11.0, 6.2], []),
    ("1,0,9", [1.0, 0.0, 9.0], []),
    ("6, 11.0, x", [6.0, 11.0], ["x"]),
    ("", [], []),
])
def test_number_lists_accept_decimal_commas(text, values, bad):
    got, got_bad = tp._floats(text)
    assert got == pytest.approx(values) and got_bad == bad
