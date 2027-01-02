"""Adapt: a peak list carried over to the next spectrum of a titration."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from helspin.domain.peak_list import (
    ADAPTED,
    HAND,
    Peak,
    PeakList,
    annotation,
    to_topspin,
    to_xeasy,
)
from helspin.infrastructure.peak_files import foreign_list
from helspin.services.peak_adapt import EITHER, FAR, GONE, SHARED, WEAK, adapt
from helspin.services.peak_picking import FROM_LIST, Settings, start_from
from helspin.ui.peaks_panel import PeaksPanel
from tests.peak_fixtures import PEAKS, spectrum_2d, write_bruker_2d

WEIGHT, WIDTH = np.array([0.14, 1.0]), np.array([0.3, 0.05])


def _adapt(peaks, tops, reach=0.1, heights=None, tall=None):
    at, to = np.array(peaks, float), np.array(tops, float).reshape(-1, 2)
    return adapt(at, np.array(heights or [50.0] * len(at)), to,
                 np.array(tall or [50.0] * len(to)), reach, WEIGHT, WIDTH)


def test_neighbours_moving_together_each_keep_their_own():
    # both 0.04 ppm down: the second one is nearest to the first one's new top
    answer = _adapt([(120, 8.20), (120, 8.14)], [(120, 8.16), (120, 8.10)])
    assert [t for t, _ in answer] == [0, 1]


def test_what_did_not_move_stays_and_is_not_doubtful():
    answer = _adapt([(120, 8.2), (115, 7.9)], [(115, 7.9), (120, 8.2), (121, 8.24)])
    assert answer == [(1, ""), (0, "")]


@pytest.mark.parametrize("tops, tall, expected", [
    ([(120, 8.5)], None, (-1, f"{GONE}: nearest 0.30 ppm")),
    ([(120, 8.299)], None, (0, FAR)),                   # the whole reach counts
    ([(120, 8.28)], None, (0, FAR)),
    ([(120, 8.235), (120, 8.16)], None, (0, EITHER)),
    ([(120, 8.2)], [5.0], (0, WEAK)),
    ([(120, 8.2)], [-50.0], (-1, GONE)),                # a top of the other sign
    ([], None, (-1, GONE))])
def test_what_has_to_be_checked(tops, tall, expected):
    assert _adapt([(120, 8.2)], tops, tall=tall)[0] == expected


def test_two_peaks_never_take_one_top():
    answer = _adapt([(120, 8.20), (120, 8.19)], [(120, 8.2)])
    assert answer == [(0, ""), (-1, SHARED)]


@pytest.mark.parametrize("far", [0.02, 0.05, 0.084, 0.09, 0.0999])
@pytest.mark.parametrize("tall", [50.0, 10.0, 400.0])
def test_a_free_top_within_reach_is_always_taken(far, tall):
    """From 84 % of the reach on, or 63 % with another height, peaks stayed (0.10.4)."""
    assert _adapt([(120, 8.2)], [(120, 8.2 + far)], tall=[tall])[0][0] == 0


def _further(peaks, tops, tall=None, by_hand=(), reach=0.1):
    at, to = np.array(peaks, float), np.array(tops, float).reshape(-1, 2)
    return adapt(at, np.full(len(at), 50.0), to, np.array(tall or [50.0] * len(to)),
                 reach, WEIGHT, WIDTH, True, by_hand)


def test_peaks_pointed_at_look_further_for_a_top_of_like_height():
    assert _further([(120, 8.2)], [(120, 8.5)]) == [(0, FAR)]
    assert _further([(120, 8.2)], [(120, 8.4), (120, 8.5)], [8.0, 50.0]) == [(1, FAR)]
    for tops, tall in (([(120, 8.71)], None), ([(120, 8.4)], [-50.0]),
                       ([(120, 8.4)], [12.0])):
        (top, why), = _further([(120, 8.2)], tops, tall)
        assert top == -1 and why.startswith(GONE)
    assert _further([(120, 8.2)], []) == [(-1, GONE)]


def test_two_looking_further_never_take_one_top():
    answer = _further([(120, 8.2), (120, 8.22)], [(120, 8.5)])
    assert sorted(t for t, _ in answer) == [-1, 0] and answer[1][0] == 0
    answer = _further([(120, 8.2), (120, 8.22)], [(120, 8.5), (120, 8.6)])
    assert sorted(t for t, _ in answer) == [0, 1]


def test_beside_another_peak_only_one_put_there_by_hand_goes_on():
    peaks, tops = [(120, 8.20), (120, 8.25)], [(120, 8.2), (120, 8.5)]
    assert _further(peaks, tops) == [(0, ""), (-1, SHARED)]
    assert _further(peaks, tops, by_hand=[False, True]) == [(0, ""), (1, FAR)]


# -- on spectra ---------------------------------------------------------------

MOVES = {1: (0.35, 0.04), 2: (0.0, 0.0), 4: (-0.4, -0.05), 7: (0.3, 0.03)}


def _moved():
    return [(f1 + MOVES.get(i, (0, 0))[0], f2 + MOVES.get(i, (0, 0))[1], h)
            for i, (f1, f2, h) in enumerate(PEAKS, 1)]


def _list():
    """Numbered with a gap and out of order, two with labels."""
    return PeakList(("15N", "1H"), [
        Peak(i * 3, (f1, f2), h * 1000, label={1: "G10", 7: "A3"}.get(i, ""))
        for i, (f1, f2, h) in reversed(list(enumerate(PEAKS, 1)))], spectrum="sample/7")


def _right(session, places):
    found = {p.ident: p.ppm for p in session.peaks().peaks}
    for i, (f1, f2, _) in enumerate(places, 1):
        assert found[i * 3] == pytest.approx((f1, f2), abs=0.06), i


def test_a_list_goes_over_with_numbers_labels_and_signs():
    session = start_from(spectrum_2d(_moved(), seed=3), _list(), Settings())
    _right(session, PEAKS)
    assert not session.unsaved and session.corrections == 0
    everything = {p.ident for p in session.peaks().peaks}
    count = session.adapt(everything, 0.1)
    _right(session, _moved())                          # the negative one (7) too
    peaks = {p.ident: p for p in session.peaks().peaks}
    assert peaks.keys() == everything and count["gone"] == 0
    assert (peaks[3].label, peaks[21].label) == ("G10", "A3")
    assert peaks[21].height < 0 and {p.origin for p in peaks.values()} == {ADAPTED}
    assert session.corrections == 0 and session.unsaved
    session.move(3, (111.0, 9.6))
    assert {p.ident: p for p in session.peaks().peaks}[3].origin == HAND
    session.undo()
    session.undo()                                     # one step for the whole adapt
    _right(session, PEAKS)
    assert not session.check
    assert session.add((130.3, 7.1)) == 25             # after the list's numbers


def test_only_those_asked_for_move_and_the_others_keep_their_tops():
    session = start_from(spectrum_2d(_moved(), seed=3), _list(), Settings())
    session.adapt({3}, 0.1)
    _right(session, [_moved()[0], *PEAKS[1:]])
    # 120.8 is the third peak's top: another peak beside it may not have it
    session.move(6, (120.9, 7.42))
    assert session.adapt({6}, 0.1)["gone"] == 1
    session.check.pop(3, None)
    assert list(session.check) == [6] and session.check[6].startswith(GONE)
    session.looked_at({6})
    assert not session.check
    session.undo()
    assert list(session.check) == [6]


def test_heights_are_compared_over_the_whole_list_not_the_box():
    """Alone in its box, a weak peak was measured against the strongest top: it
    stayed, or its own top was called much weaker."""
    places = [(f1, f2 + 0.07, h) for f1, f2, h in PEAKS]       # all of them moved
    places[0] = (*places[0][:2], 300.0)
    session = start_from(spectrum_2d(places, seed=3), _list(), Settings())
    assert session.adapt({24}, 0.1)["gone"] == 0               # the lowest one
    _right(session, [*PEAKS[:7], places[7]])
    assert session.check[24] == FAR


# -- in the PP window ---------------------------------------------------------


@pytest.fixture
def series(tmp_path, qtbot):
    sample = tmp_path / "sample"
    one = write_bruker_2d(sample / "7", spectrum_2d())
    two = write_bruker_2d(sample / "8", spectrum_2d(_moved(), seed=3))
    (sample / "01_sample_7.peaks").write_text(to_xeasy(_list()))
    panel = PeaksPanel()
    qtbot.addWidget(panel)
    panel.show()
    panel.load(two)
    _idle(qtbot, panel)
    yield panel, one, sample / "01_sample_7.peaks"
    panel.shutdown()


def _idle(qtbot, panel):
    qtbot.waitUntil(lambda: not panel.busy(), timeout=30000)


def _place(panel, f1, f2):
    plot = panel.plot._canvas
    plot.draw()
    x, y = panel.plot._map_axes[0][0].transData.transform((f2, f1))
    ratio = plot.devicePixelRatioF()
    from PySide6.QtCore import QPoint
    return QPoint(round(x / ratio), round((plot.figure.bbox.height - y) / ratio))


@pytest.mark.parametrize("zoom", [False, True])
def test_a_box_adapts_the_peaks_inside_and_does_not_zoom(series, qtbot, zoom):
    panel, _, file = series
    panel._fill_from_menu()
    assert "01_sample_7.peaks" in [a.text() for a in panel.from_menu.actions()]
    panel.start_from(file)
    _idle(qtbot, panel)
    assert panel.session.method == FROM_LIST and len(panel.model.rows) == len(PEAKS)
    panel.plot.set_zoom_mode(zoom)
    view, plot = panel.plot.map_view(), panel.plot._canvas
    panel.btn_region.click()
    assert "Drag a box" in panel.hint.text()
    a, b = _place(panel, 109.0, 9.8), _place(panel, 111.5, 9.2)
    QTest.mousePress(plot, Qt.LeftButton, pos=a)
    QTest.mouseMove(plot, b)
    QTest.mouseRelease(plot, Qt.LeftButton, pos=b)
    _right(panel.session, [_moved()[0], *PEAKS[1:]])
    assert panel.plot.map_view() == view and not panel.plot._peak_box
    assert panel.model.peaks.peaks and "1 moved" in panel.hint.text()
    panel.btn_adapt_all.click()
    _right(panel.session, _moved())
    panel.undo()
    panel.undo()
    _right(panel.session, PEAKS)


def _mouse(plot, a, b, keys=Qt.NoModifier):
    QTest.mousePress(plot, Qt.LeftButton, keys, a)
    for step in range(1, 4):
        QTest.mouseMove(plot, a + (b - a) * step / 3)
        QTest.qWait(1)
    QTest.mouseRelease(plot, Qt.LeftButton, keys, b)


@pytest.mark.parametrize("off", [(0.46, -0.05), (0.34, -0.10), (-2.0, 0.2)])
@pytest.mark.parametrize("how", ["region", "selected"])
def test_a_peak_dragged_away_comes_back(series, qtbot, off, how):
    """Reported on 0.10.5 with a picture: two peaks dragged off their tops, by the
    first two distances, stayed there. Nothing had to be saved first."""
    panel, _, _ = series
    panel.reach.setValue(0.1)
    (f1, f2), plot = (_moved()[1][:2]), panel.plot._canvas
    peak = min(panel.model.rows, key=lambda p: abs(p.ppm[0] - f1) + abs(p.ppm[1] - f2))
    there = peak.ppm
    _mouse(plot, _place(panel, *there), _place(panel, there[0] + off[0],
                                               there[1] + off[1]), Qt.ControlModifier)

    def now():
        return next(p.ppm for p in panel.model.rows if p.ident == peak.ident)

    left = np.array(now()) - there
    assert left == pytest.approx(off, abs=0.12) and abs(left[1]) > 0.03
    if how == "region":
        panel.btn_region.click()
        _mouse(plot, _place(panel, now()[0] - 1, now()[1] + 0.06),
               _place(panel, now()[0] + 1, now()[1] - 0.06))
    else:
        panel.select({peak.ident})
        panel.btn_adapt_chosen.click()
    assert now() == pytest.approx(there, abs=1e-6)
    assert "1 moved" in panel.hint.text() and "stays" not in panel.hint.text()
    panel.undo()
    assert np.array(now()) - there == pytest.approx(left)


def test_all_keeps_to_the_reach_and_a_peak_that_stays_is_named(series, qtbot):
    panel, _, _ = series
    peak = panel.model.rows[0]
    panel.session.move(peak.ident, (peak.ppm[0], peak.ppm[1] - 0.2))
    panel._show_list()
    panel.btn_adapt_all.click()
    assert f"Peak {peak.ident} stays: {GONE}: nearest 0.20 ppm." in panel.hint.text()
    assert "bold" in panel.hint.styleSheet()
    panel.undo()                                       # no longer true: not said
    assert "stays" not in panel.hint.text() and "gray" in panel.hint.styleSheet()
    panel.btn_adapt_all.click()
    panel.btn_region.click()
    assert "Drag a box" in panel.hint.text()
    panel.plot.want_peak_box(False)
    panel.reach.setValue(0.25)
    panel.btn_adapt_all.click()
    assert "stays" not in panel.hint.text() and "gray" in panel.hint.styleSheet()
    assert panel.model.peaks.peaks and not panel.session.corrections


def test_escape_and_a_click_leave_everything(series, qtbot):
    panel, _, file = series
    panel.start_from(file)
    _idle(qtbot, panel)
    panel.btn_region.click()
    QTest.mouseClick(panel.plot._canvas, Qt.LeftButton, pos=_place(panel, 110, 9.5))
    assert panel.plot._peak_box and not panel.session.can_undo
    QTest.keyClick(panel.plot._canvas, Qt.Key_Escape)
    assert not panel.plot._peak_box and "Double-click" in panel.hint.text()


def test_marked_peaks_are_shown_one_after_the_other(series, qtbot):
    panel, _, file = series
    panel.start_from(file)
    _idle(qtbot, panel)
    assert panel.btn_next.isHidden()
    panel.session.move(6, (128.0, 6.5))                # nothing there
    panel.session.move(9, (133.0, 6.3))
    panel.btn_adapt_all.click()
    panel.session.looked_at(set(panel.session.check) - {6, 9})
    panel._show_list()
    assert panel.marks().check.sum() == 2 and not panel.btn_next.isHidden()
    panel.btn_next.click()
    assert panel.selected() == {6}
    panel.btn_next.click()
    assert panel.selected() == {9}
    (left, right), _ = panel.plot.map_view()
    assert left > 6.3 > right
    panel.btn_right.click()
    assert set(panel.session.check) == {6}
    row = next(r for r, p in enumerate(panel.model.rows) if p.ident == 6)
    assert panel.model.index(row, 5).data().startswith(f"check: {GONE}: nearest ")
    panel.plot.peaksRight.emit(panel.path, 6)
    assert panel.btn_next.isHidden()


def test_start_from_a_spectrum_open_here(series, qtbot):
    panel, one, _ = series
    two = panel.path
    panel.load(one)
    _idle(qtbot, panel)
    panel.session.set_label(1, "K5")
    there = panel.session.peaks().peaks
    panel.load(two)
    _idle(qtbot, panel)
    panel.start_from(one)
    _idle(qtbot, panel)
    here = panel.session.peaks().peaks
    assert [(p.ident, p.ppm, p.label) for p in here] == [
        (p.ident, p.ppm, p.label) for p in there]


def test_a_useless_list_says_so_and_keeps_the_peaks(series, qtbot, tmp_path):
    panel, _, _ = series
    before = [p.ident for p in panel.model.rows]
    (tmp_path / "x.peaks").write_text("nonsense")
    panel.start_from(tmp_path / "x.peaks")
    _idle(qtbot, panel)
    assert panel.error and [p.ident for p in panel.model.rows] == before


# -- Bruker Dynamics Center ---------------------------------------------------


def test_peaklist_xml_is_as_topspin_writes_it():
    """Element and attribute names of a list written by TopSpin."""
    made = _list()
    made.spectrum = "/data/sample/7/pdata/2"
    top = ET.fromstring(to_topspin(made).encode())
    assert top.tag == "PeakList" and "modified" in top.attrib
    header, *peaks = top[0]
    assert (top[0].tag, header.tag) == ("PeakList2D", "PeakList2DHeader")
    assert set(header.attrib) == {"creator", "date", "expNo", "name", "procNo", "source"}
    assert (header.get("expNo"), header.get("procNo"), header.get("name")) == (
        "7", "2", "sample")
    assert header[0].tag == "PeakPickDetails"
    assert {p.tag for p in peaks} == {"Peak2D"} and len(peaks) == len(PEAKS)
    assert [p.get("annotation") for p in peaks if "annotation" in p.attrib] == [
        "A3", "G10"]                       # no list number that would pass for a residue
    assert peaks[-1].attrib == {"F1": "110.00000", "F2": "9.50000", "annotation": "G10",
                                "intensity": "100000.00", "type": "0"}


def test_saving_for_dynamics_center_keeps_a_foreign_list(series):
    panel, _, _ = series
    ask = panel.save_dialog()
    assert not ask.bruker.isHidden()
    ask.bruker.click()
    assert ask.for_bruker and ask.result()
    folder = Path(panel.path) / "pdata" / "1"
    (folder / "peaklist.xml").write_text("<PeakList/>")
    for _ in range(2):                                 # the second replaces our own
        assert panel.save_for_bruker() == folder / "peaklist.xml"
    assert len(ET.parse(folder / "peaklist.xml").getroot()[0]) == 1 + len(
        panel.model.rows)
    assert (folder / "peaklist_before_helspin_1.xml").read_text() == "<PeakList/>"
    assert not (folder / "peaklist_before_helspin_2.xml").exists()


@pytest.mark.parametrize("label, nuclei, expected", [
    ("G10", ("15N", "1H"), "10GlyN/10GlyH"), ("Gly10", ("15N", "1H"), "10GlyN/10GlyH"),
    ("L8N-H", ("15N", "1H"), "8LeuN/8LeuH"), ("L8N-HN", ("15N", "1H"), "8LeuN/8LeuH"),
    ("L8HN/N", ("15N", "1H"), "8LeuN/8LeuH"),
    ("W43NE1-HE1", ("15N", "1H"), "43TrpNE1/43TrpHE1"),
    ("A5CB-HB", ("13C", "1H"), "5AlaCB/5AlaHB"),
    ("G10", ("13C", "1H"), "G10"),                     # which carbon is not known
    ("8LeuN/8LeuH", ("15N", "1H"), "8LeuN/8LeuH"), ("U12", ("15N", "1H"), "U12"),
    ("folded?", ("15N", "1H"), "folded?"), ("", ("15N", "1H"), ""),
    ("G10", ("15N", "13C", "1H"), "G10")])
def test_labels_as_dynamics_center_reads_them(label, nuclei, expected):
    assert annotation(label, nuclei) == expected


def test_both_xml_choices_write_their_own(series, tmp_path):
    panel, _, _ = series
    panel.session.set_label(panel.model.rows[0].ident, "G10")
    for kind, expected in (("TopSpin (*.xml)", '"G10"'),
                           ("Bruker Dynamics Center (*.xml)", '"10GlyN/10GlyH"')):
        file = panel.save_list(tmp_path / "x.xml", kind)
        assert f"annotation={expected}" in file.read_text()


def test_our_file_changed_by_dynamics_center_is_kept(series):
    panel, _, _ = series
    file = panel.save_for_bruker()
    assert foreign_list(panel.path) is None
    file.write_text(file.read_text().replace('modified="2', 'modified="3'))
    assert foreign_list(panel.path) == file
    panel.save_for_bruker()
    assert (file.parent / "peaklist_before_helspin_1.xml").exists()
