"""Automatic picking on spectra with known peaks, corrections, files."""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from helspin.domain.peak_list import (
    HAND,
    Peak,
    PeakList,
    PeakListError,
    from_json,
    from_xeasy,
    match,
    to_csv,
    to_json,
    to_sparky,
    to_topspin,
    to_xeasy,
)
from helspin.domain.peak_ranker import automatic_cut
from helspin.domain.peaks import PeakError, local_maxima, noise_level, refine
from helspin.infrastructure.peak_spectrum import PpmAxis, read_peak_spectrum
from helspin.services.checked_spectra import count_checked, save_checked
from helspin.services.peak_picking import MR_AI, SIMPLE, Settings, start

from .peak_fixtures import PEAKS, spectrum_2d, spectrum_3d, write_bruker_2d


@pytest.fixture(scope="module")
def picked():
    return start(spectrum_2d(), Settings(signs="both"))


@pytest.fixture
def session(picked):
    """A fresh session on candidates found once."""
    from dataclasses import replace
    return replace(picked, settings=Settings(signs="both"), removed=set(), kept=set(),
                   added=[], moved={}, labels={}, _history=[], unsaved=False)


def _as_list(places):
    return PeakList(("15N", "1H"), [Peak(i + 1, tuple(p[:2])) for i, p in
                                    enumerate(places)])


def test_finds_the_peaks_and_nothing_else(session):
    both, extra, missed = match(session.peaks(), _as_list(PEAKS), session.scale, 0.5)
    assert (len(both), extra, missed) == (len(PEAKS), [], [])


def test_positions_are_better_than_a_point(session):
    found = {p.ident: p for p in session.peaks().peaks}
    both, _, _ = match(session.peaks(), _as_list(PEAKS), session.scale)
    for i, j in both:
        assert abs(found[i].ppm[0] - PEAKS[j - 1][0]) < 0.03       # a point is 0.125
        assert abs(found[i].ppm[1] - PEAKS[j - 1][1]) < 0.003      # a point is 0.01


def test_simple_picking_takes_noise_too():
    s = start(spectrum_2d(), Settings(SIMPLE, min_snr=3, signs="both"))
    assert len(s.peaks().peaks) > 20 * len(PEAKS)
    assert all(math.isnan(p.score) for p in s.peaks().peaks)


def test_a_3d_is_picked_by_the_same_code():
    spectrum, places = spectrum_3d()
    s = start(spectrum, Settings())
    truth = PeakList(("15N", "13C", "1H"), [Peak(i + 1, p) for i, p in enumerate(places)])
    both, extra, missed = match(s.peaks(), truth, s.scale, 0.5)
    assert (len(both), extra, missed) == (len(places), [], [])


def test_settings_act_without_picking_again(session):
    everything = len(session.peaks().peaks)
    session.settings = Settings(signs="positive")
    assert len(session.peaks().peaks) == everything - 1
    session.settings = Settings(signs="negative")
    assert [round(p.ppm[1], 1) for p in session.peaks().peaks] == [8.6]
    session.settings = Settings(signs="both", min_snr=42)
    assert len(session.peaks().peaks) == everything - 1            # the weak one
    session.settings = Settings(signs="both", excluded=((1, 8.3, 7.0),))
    assert all(p.ppm[1] > 8.3 for p in session.peaks().peaks)


def test_a_weak_peak_appears_when_the_cut_is_lowered():
    weak = [*PEAKS[:7], (123.5, 9.2, 12.0)]
    s = start(spectrum_2d(weak), Settings(cut=0.15))
    assert any(abs(p.ppm[1] - 9.2) < 0.01 for p in s.peaks().peaks)


def test_a_moved_peak_keeps_its_number_and_label(session):
    first = session.peaks().peaks[0]
    session.set_label(first.ident, "G12")
    session.move(first.ident, (first.ppm[0] + 1, first.ppm[1]))
    (moved,) = [p for p in session.peaks().peaks if p.ident == first.ident]
    assert moved.ppm[0] == pytest.approx(first.ppm[0] + 1) and moved.label == "G12"
    assert moved.height < first.height / 2 and session.corrections == 1
    x, y = session.truth()                             # not taught as a peak there
    session.settings = Settings(signs="both", cut=0.99)
    assert first.ident in {p.ident for p in session.peaks().peaks}
    session.settings = Settings(signs="both")
    session.undo()
    assert len(session.truth()[0]) == len(x) + 1
    assert session.peaks().peaks[0].ppm == first.ppm and session.undo()


def test_np_puts_peaks_on_the_nearest_top(session):
    before = {p.ident: p.ppm for p in session.peaks().peaks}
    assert session.to_top(before) == [] and not session.can_undo   # all are on one
    for ident, ppm in before.items():
        session.move(ident, ppm + np.array([0.9, -1.1]) * session.scale)
    assert sorted(session.to_top(before)) == sorted(before)
    for p in session.peaks().peaks:                     # the negative one as well
        assert p.ppm == pytest.approx(before[p.ident], abs=1e-3)
    session.undo()                                      # one step for all
    assert all(p.ppm != pytest.approx(before[p.ident], abs=1e-3)
               for p in session.peaks().peaks)
    # no top nearby, or one that has its own peak: it stays
    far = session.add((133.0, 6.5))
    assert session.to_top([far]) == []
    first, second = sorted(before)[:2]
    session.to_top([first])
    session.move(second, before[first] + 0.5 * session.scale)
    assert session.to_top([second]) == []


def test_the_cut_parts_the_scores_of_each_spectrum():
    rng = np.random.default_rng(0)

    def heaps(noise, peaks):
        z = np.concatenate([rng.normal(noise, 0.5, 300), rng.normal(peaks, 0.5, 80)])
        return 1 / (1 + np.exp(-z))
    strong, weak = heaps(-5, 4), heaps(-6, -2)         # weak: every score below 0.35
    for scores in (strong, weak):
        assert (scores >= automatic_cut(scores)).sum() == pytest.approx(80, abs=3)
    assert automatic_cut(np.array([0.9, 0.8])) == 0.35


def test_a_noisy_spectrum_keeps_its_peaks():
    """Reported: the best score of a weak spectrum was 0.40."""
    weak = [(*p[:2], p[2] / 9) for p in PEAKS]
    s = start(spectrum_2d(weak), Settings(signs="both", min_snr=5))
    found, _, _ = match(s.peaks(), _as_list(weak), s.scale, 0.5)
    s.settings = Settings(signs="both", min_snr=5, cut=0.35)
    fixed, _, _ = match(s.peaks(), _as_list(weak), s.scale, 0.5)
    assert len(found) >= 6 > len(fixed)


def test_numbers_do_not_depend_on_the_cut(session):
    session.settings = Settings(signs="both", cut=0.9)
    strict = {p.ident: p.ppm for p in session.peaks().peaks}
    session.settings = Settings(signs="both", cut=0.01)
    loose = {p.ident: p.ppm for p in session.peaks().peaks}
    assert len(loose) >= len(strict) and strict.items() <= loose.items()
    assert sorted(strict) == list(range(1, len(strict) + 1))


def test_remove_add_and_undo(session):
    before = session.peaks().peaks
    first = before[0]
    session.remove({first.ident})
    assert first.ident not in {p.ident for p in session.peaks().peaks}
    assert session.unsaved and session.corrections == 1
    # near where it was: the same peak comes back, with its number
    assert session.add([x + 0.3 * s for x, s in
                        zip(first.ppm, session.scale, strict=True)]) == first.ident
    assert session.undo() and session.undo() and not session.undo()
    assert [p.ident for p in session.peaks().peaks] == [p.ident for p in before]


def test_a_peak_in_empty_space_gets_a_new_number_never_reused(session):
    a = session.add((133.0, 6.5))
    session.remove({a})
    b = session.add((133.0, 6.5))
    assert b > a > len(session.candidates.at)
    peak = next(p for p in session.peaks().peaks if p.ident == b)
    assert peak.origin == HAND and abs(peak.ppm[1] - 6.5) < 0.03


def test_labels_follow_the_peak(session):
    session.set_label(1, "G12")
    assert session.peaks().peaks[0].label == "G12"
    session.undo()
    assert session.peaks().peaks[0].label == ""


def test_what_cannot_be_picked_says_why():
    empty = spectrum_2d()
    empty.data = np.zeros_like(empty.data)
    with pytest.raises(PeakError, match="empty"):
        start(empty, Settings())


def test_noise_ignores_peaks_and_blanked_regions():
    data = spectrum_2d().data
    data[:100] = 0
    assert noise_level(data) == pytest.approx(1.0, rel=0.05)


def test_maxima_wrap_round_the_edges_and_flat_tops_count_once():
    data = np.zeros((9, 9))
    data[0, 4], data[8, 4] = 5, 9
    data[4, 4] = data[4, 5] = 3
    assert sorted(map(tuple, local_maxima(data, 1))) == [(4, 4), (8, 4)]
    assert refine(data, np.array([[8, 4]])).shape == (1, 2)


# -- files -------------------------------------------------------------------


@pytest.fixture
def peaks():
    return PeakList(("15N", "1H"), [Peak(3, (120.123, 8.25), 1.5e6, 0.9, "auto", "A 7"),
                                    Peak(8, (110.5, 7.5), -2e5)], noise=1e4,
                    spectrum="/data/<a & b>")


def test_helspin_format_keeps_everything(peaks):
    again = from_json(to_json(peaks))
    assert again.peaks[0] == peaks.peaks[0]
    assert math.isnan(again.peaks[1].score) and again.noise == peaks.noise
    for bad in ("{}", "[]", "nonsense", '{"format": "other"}'):
        with pytest.raises(PeakListError):
            from_json(bad)


def test_xeasy_layout_and_reading_back(peaks):
    text = to_xeasy(peaks)
    lines = text.splitlines()
    assert lines[:3] == ["# Number of dimensions 2", "#INAME 1 HN", "#INAME 2 N"]
    assert lines[3].startswith("# Picked from ")
    assert lines[4].split()[:5] == ["3", "8.250", "120.123", "1", "U"]
    limits = [(135.0, 103.0), (11.0, 6.0)]
    again = from_xeasy(text, ("15N", "1H"), limits)
    assert [p.ident for p in again.peaks] == [3, 8]
    assert again.peaks[0].ppm == (120.123, 8.25) and again.peaks[0].label == "A 7"
    assert again.peaks[1].height == -2e5
    # no header, columns the other way round
    swapped = " 1 120.1 8.2 1 U 1.0 0 e 0 0 0\n"
    assert from_xeasy(swapped, ("15N", "1H"), limits).peaks[0].ppm == (120.1, 8.2)
    with pytest.raises(PeakListError, match="3D"):
        from_xeasy("# Number of dimensions 3\n", ("15N", "1H"), limits)
    with pytest.raises(PeakListError, match="no peaks"):
        from_xeasy("\n", ("15N", "1H"), limits)


def test_lists_say_which_kind_of_spectrum_they_are_from(peaks):
    from dataclasses import replace
    known = replace(peaks, pulse_program="hsqcetfpf3gpsi", mhz=(60.834, 600.13))
    assert from_json(to_json(known)).mhz == known.mhz
    assert from_json(to_json(known)).pulse_program == known.pulse_program
    limits = [(135.0, 103.0), (11.0, 6.0)]
    again = from_xeasy(to_xeasy(known), ("15N", "1H"), limits)
    assert again.pulse_program == known.pulse_program and len(again.peaks) == 2
    details = ET.fromstring(to_topspin(known)).find(".//PeakPickDetails").text
    assert details == "PULPROG hsqcetfpf3gpsi (15N 60.834 MHz, 1H 600.130 MHz)"
    assert to_csv(known).splitlines()[1].endswith(",hsqcetfpf3gpsi,60.834 600.130")
    # lists written by 0.9.45 know nothing of it
    old = json.loads(to_json(peaks))
    del old["pulse_program"], old["mhz"]
    assert from_json(json.dumps(old)).pulse_program == ""


def test_other_formats(peaks):
    assert to_sparky(peaks).splitlines()[2].split() == ["A_7", "120.123", "8.250",
                                                        "1500000"]
    rows = to_csv(peaks).splitlines()
    assert rows[1].startswith("3,120.1230,8.2500,1.5e+06,150.0,0.900,auto")
    tree = ET.fromstring(to_topspin(peaks))
    found = tree.findall(".//Peak2D")
    assert [p.get("F1") for p in found] == ["120.12300", "110.50000"]
    assert found[0].get("annotation") == "A 7"


def test_each_peak_is_matched_once():
    a = PeakList(("15N", "1H"), [Peak(1, (120, 8.0)), Peak(2, (120, 8.01))])
    b = PeakList(("15N", "1H"), [Peak(5, (120, 8.011)), Peak(6, (100, 7.0))])
    assert match(a, b, (0.3, 0.03)) == ([(2, 5)], [1], [6])


def test_bruker_folder_round_trip(tmp_path):
    made = spectrum_2d()
    expno = write_bruker_2d(tmp_path / "sample" / "7", made)
    got = read_peak_spectrum(expno)
    assert got.data.shape == made.data.shape and got.name == "sample/7"
    np.testing.assert_allclose(got.data / 1000, made.data, atol=1e-3)
    for a, b in zip(got.axes, made.axes, strict=True):
        assert (a.nucleus, a.size) == (b.nucleus, b.size)
        assert a.ppm(a.size / 2) == pytest.approx(b.ppm(b.size / 2))


@pytest.mark.parametrize("cut", [1, 2])
def test_ppm_is_that_of_the_plot(tmp_path, cut):
    """Up to 0.9.45 a spectrum stored in part (STSI) got half its 1H width."""
    from helspin.infrastructure.nmrglue_reader import NmrglueReader
    expno = write_bruker_2d(tmp_path / "7", spectrum_2d(), cut=cut)
    plot = NmrglueReader().read_2d(expno)
    for mine, its in zip(read_peak_spectrum(expno).axes, (plot.axis_f1, plot.axis_f2),
                         strict=True):
        point = mine.width / mine.size
        assert mine.limits == pytest.approx(its.ppm_limits(), abs=1.01 * point)


def test_only_a_later_procno_processed(tmp_path):
    expno = write_bruker_2d(tmp_path / "sample" / "7", spectrum_2d(), procno=3)
    (expno / "pdata" / "1").mkdir()
    assert read_peak_spectrum(expno).data.shape == (256, 512)
    with pytest.raises(PeakError, match="Process it in TopSpin"):
        read_peak_spectrum(expno / "pdata" / "1")


def test_ppm_steps_are_sw_over_si():
    axis = PpmAxis("1H", 1024, 12.0, 10.24, 600.0)
    assert float(axis.ppm(1023)) == pytest.approx(12.0 - 10.23)
    assert float(axis.point(axis.ppm(77.5))) == pytest.approx(77.5)


# -- checked spectra ---------------------------------------------------------


def test_checked_spectra_are_kept_once_each(session, tmp_path):
    session.remove({2})
    path = save_checked(tmp_path / "own", session)
    save_checked(tmp_path / "own", session)
    assert count_checked(tmp_path / "own") == 1
    with np.load(path) as kept:
        assert kept["spectrum"].shape == session.spectrum.data.shape
        assert kept["is_peak"].sum() == len(PEAKS) - 1
        assert len(from_json(str(kept["peaks"])).peaks) == len(PEAKS) - 1
        assert json.loads(str(kept["axes"]))[1][0] == "1H"
    assert not list((tmp_path / "own").glob("*.part"))


def test_plain_maxima_cannot_be_kept_as_checked(tmp_path):
    with pytest.raises(PeakError, match="MR-Ai"):
        save_checked(tmp_path, start(spectrum_2d(), Settings(SIMPLE)))


def test_method_is_remembered(session):
    assert session.method == MR_AI
