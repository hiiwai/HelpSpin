"""TRACT analysis: same numbers as the standalone tool, faster, and safer.

The oracle is tests/tract_reference_core.py -- the standalone tract_core.py
unchanged. Every stage is compared with it on synthetic experiments. The
deliberate differences, each tested below, are:

* bad input raises TractError with a reason, not KeyError/ZeroDivisionError
  (S^2 = 0, the magic angle, missing acqus keys, too few delays);
* a ser that ends in a partial FID (acquisition running) keeps its padded
  record layout instead of being misread;
* DTYPA = 1 is read as float32 rather than as int32.
"""

from __future__ import annotations

import math
import time

import numpy as np
import pytest

from helspin.domain import tract as dt
from helspin.infrastructure.tract_reader import expno_of, load_tract
from helspin.services.tract_analysis import (
    Settings,
    TractAnalysis,
    clean_s2,
    csv_text,
    report_text,
)

from . import tract_reference_core as ref
from .tract_fixtures import GB1_VD, make_tract

RTOL = 1e-6        # curve_fit converges to ~1e-8; spectra agree to 1e-15


@pytest.fixture(scope="module")
def gb1(tmp_path_factory):
    return make_tract(tmp_path_factory.mktemp("tract") / "GB1" / "3")["folder"]


def _close(a, b, rtol=RTOL):
    if not (math.isfinite(a) or math.isfinite(b)):
        return math.isnan(a) == math.isnan(b) or (a == b)
    return abs(a - b) <= rtol * max(abs(b), 1e-300)


def _compare(folder, **kw):
    """Run the oracle and the new code with the same settings; compare all."""
    d0 = ref.load_bruker(folder)
    r0 = ref.analyse(d0, ref.Settings(**kw))
    d1 = load_tract(folder)
    r1 = TractAnalysis(d1).run(Settings(**kw))
    assert r1.p0 == r0.p0
    np.testing.assert_allclose(r1.spec_a, r0.spec_a, rtol=0,
                               atol=1e-9 * np.abs(r0.spec_a).max())
    np.testing.assert_array_equal(r1.peaks, r0.peaks)
    assert r1.fast_is_first == r0.fast_is_first
    for name in ("rate", "rate_err", "amp"):
        assert _close(getattr(r1.fit_a, name), getattr(r0.fit_a, name)), name
        assert _close(getattr(r1.fit_b, name), getattr(r0.fit_b, name)), name
    assert _close(r1.eta, r0.eta)
    assert _close(r1.snr, r0.snr)
    assert list(r1.tau_c) == list(r0.tau_c)
    for s2 in r0.tau_c:
        for a, b in zip(r1.tau_c[s2], r0.tau_c[s2], strict=True):
            assert _close(a, b, 1e-5), (s2, r1.tau_c[s2], r0.tau_c[s2])
    assert len(r1.per_peak) == len(r0.per_peak)
    for p1, p0 in zip(r1.per_peak, r0.per_peak, strict=True):
        for key in p0:
            assert _close(p1[key], p0[key], 1e-5), key
    np.testing.assert_allclose(r1.sliding["centre"], r0.sliding["centre"])
    np.testing.assert_allclose(r1.sliding["tau_c_ns"], r0.sliding["tau_c_ns"], rtol=1e-5)
    assert r1.messages == r0.messages
    return d0, r0, d1, r1


# -- whole analysis against the standalone tool --------------------------------

def test_default_peak_mode_matches_standalone(gb1):
    _compare(gb1)


def test_region_mode_with_baseline_nodes_matches_standalone(gb1):
    _compare(gb1, mode="region", baseline_ppm=(11.6, 11.0, 10.7, 6.2, 5.9))


def test_manual_processing_matches_standalone(gb1):
    _compare(gb1, p0=12.0, p1=-15.0, lb=3.0, size=8192)


@pytest.mark.parametrize("preset", list(dt.PRESETS))
def test_every_preset_matches_standalone(gb1, preset):
    _, csa, theta, rnh = dt.PRESETS[preset]
    _compare(gb1, preset=preset, csa_ppm=csa, theta_deg=theta, r_nh=rnh,
             s2_values=(0.8, 1.0))


def test_report_and_csv_text_match_standalone(gb1, tmp_path):
    d0, r0, d1, r1 = _compare(gb1)
    assert report_text(d1, r1) == ref.report_text(d0, r0)
    ref.write_csv(tmp_path / "ref.csv", d0, r0)
    assert csv_text(d1, r1) == (tmp_path / "ref.csv").read_text()


def test_swapped_order_is_flagged_like_standalone(tmp_path):
    folder = make_tract(tmp_path / "sw" / "1", swap=True)["folder"]
    _, _, _, r1 = _compare(folder)
    assert not r1.fast_is_first
    assert any("2nd FID" in m for m in r1.messages)


def test_padded_records_float64_and_big_endian_match_standalone(tmp_path):
    for i, kw in enumerate(({"td": 1000}, {"dtypa": 2}, {"bytorda": 1})):
        _compare(make_tract(tmp_path / f"v{i}" / "1", **kw)["folder"])


def test_odd_fid_count_and_short_vd_list_match_standalone(tmp_path):
    odd = make_tract(tmp_path / "odd" / "1", extra_fids=1)["folder"]
    _, _, d1, _ = _compare(odd)
    assert any("Odd number of FIDs" in m for m in d1.messages)
    short = make_tract(tmp_path / "short" / "1")["folder"]
    (short / "vdlist").write_text("\n".join(GB1_VD.split()[:12]) + "\n")
    _, _, d1, _ = _compare(short)
    assert d1.n_pairs == 12
    assert any("using the first 12" in m for m in d1.messages)


def test_recovers_the_true_tau_c(gb1):
    r = TractAnalysis(load_tract(gb1)).run(Settings())
    tc, err, frac = r.tau_c[1.0]
    assert abs(tc - 4.2) < 0.1
    assert 0 < err < 0.1 and frac == 1.0


# -- the pieces ------------------------------------------------------------------

def test_tau_c_solver_matches_np_roots_everywhere():
    etas = np.logspace(-3, 3.5, 300)
    for field in (300.0, 600.13, 1200.0):
        for s2 in (1.0, 0.85, 0.3):
            new = dt.tau_c_array(etas, field, 166.0, 19.6, 1.04, s2)
            old = np.array([ref.tau_c_from_eta(e, field, 166.0, 19.6, 1.04, s2)
                            for e in etas])
            np.testing.assert_allclose(new, old, rtol=1e-12)


def test_tau_c_round_trip_and_invalid_eta():
    for tau in (0.5e-9, 4e-9, 30e-9, 200e-9):
        eta = dt.eta_from_tau_c(tau, 800.0, 160.0, 17.0, 1.02, 0.9)
        assert dt.tau_c_from_eta(eta, 800.0, 160.0, 17.0, 1.02, 0.9) == pytest.approx(
            tau, rel=1e-12)
    out = dt.tau_c_array(np.array([0.0, -1.0, np.nan, np.inf, 2.0]), 600.0)
    assert np.isnan(out[:4]).all() and np.isfinite(out[4])
    assert math.isnan(dt.tau_c_from_eta(0.0, 600.0))


def test_s2_zero_and_magic_angle_give_nan_instead_of_crashing():
    # The standalone tool raised ZeroDivisionError for both.
    with pytest.raises(ZeroDivisionError):
        ref.tau_c_from_eta(5.0, 600.0, s2=0.0)
    assert math.isnan(dt.tau_c_from_eta(5.0, 600.0, s2=0.0))
    magic = math.degrees(math.acos(1 / math.sqrt(3)))
    assert math.isnan(dt.tau_c_from_eta(5.0, 600.0, theta_deg=magic))


def test_monte_carlo_matches_standalone_and_handles_nan_errors():
    phys = dict(field_mhz_1h=600.13, csa_ppm=166.0, theta_deg=19.6, r_nh_angstrom=1.04)
    for args in ((15.7, 0.2, 6.0, 0.1), (12.0, 3.0, 11.0, 3.0)):
        new = dt.tau_c_monte_carlo(*args, n=2000, s2=0.9, **phys)
        old = ref.tau_c_monte_carlo(*args, n=2000, s2=0.9, **phys)
        assert new[1] == old[1]
        assert new[0] == pytest.approx(old[0], rel=1e-10)
    new = dt.tau_c_monte_carlo(15.0, float("nan"), 6.0, 0.1, **phys)
    old = ref.tau_c_monte_carlo(15.0, float("nan"), 6.0, 0.1, **phys)
    assert math.isnan(new[0]) and math.isnan(old[0]) and new[1] == old[1] == 0.0


def test_monte_carlo_is_vectorised():
    """6000 np.roots calls took ~0.4 s per analysis; now it is one array pass."""
    phys = dict(field_mhz_1h=600.13, csa_ppm=166.0, theta_deg=19.6, r_nh_angstrom=1.04)
    start = time.perf_counter()
    for s2 in (1.0, 0.9, 0.85):
        dt.tau_c_monte_carlo(15.7, 0.2, 6.0, 0.1, n=2000, s2=s2, **phys)
    assert time.perf_counter() - start < 0.1


def test_auto_phase_and_processing_match_standalone(gb1):
    d = ref.load_bruker(gb1)
    ppm = ref.ppm_axis(4096, d.sw_hz, d.o1, d.bf1)
    fid = d.fids[:3].sum(0)
    fn = lambda ph: ref.process_fids(fid, d.sw_hz, d.grpdly, 8.0, 4096, ph, 7.0)[0]  # noqa: E731
    spec = dt.complex_spectra(fid, d.sw_hz, d.grpdly, 8.0, 4096, 7.0)[0]
    for region in ((7.8, 10.5), (9.0, 9.5), (0.5, 1.0)):
        assert dt.auto_phase_p0(spec, ppm, region) == ref.auto_phase_p0(fn, ppm, region)
    # an empty region: the standalone search returns its first trial, -180
    assert dt.auto_phase_p0(spec, ppm, (50, 60)) == ref.auto_phase_p0(fn, ppm, (50, 60))
    args = (d.fids, d.sw_hz, d.grpdly, 5.0, 4096, 33.0, 9.0)
    np.testing.assert_allclose(dt.process_fids(*args), ref.process_fids(*args),
                               rtol=0, atol=1e-6)


@pytest.mark.parametrize("text, expected", [
    ("10u\n5m\n0.1\n", [1e-5, 5e-3, 0.1]),
    ("10 u ; comment\n# whole line\n\n2ms\n1e-3s\n3n\n", [1e-5, 2e-3, 1e-3, 3e-9]),
    ("5µ\n", [5e-6]),
])
def test_vd_list_parsing(text, expected, tmp_path):
    np.testing.assert_allclose(dt.parse_vd_text(text), expected)
    (tmp_path / "vd").write_text(text, encoding="utf-8")
    np.testing.assert_allclose(ref.parse_vd(tmp_path / "vd"), expected)


@pytest.mark.parametrize("text, message", [
    ("10x\n", "unknown vd unit"), ("abc\n", "cannot read"), ("; only\n\n", "no delays")])
def test_vd_list_errors(text, message):
    with pytest.raises(dt.TractError, match=message):
        dt.parse_vd_text(text)


@pytest.mark.parametrize("name, yes", [
    ("tractf3gpphwg", True), ("<tractf3gpphwg>", True), ("TRACT_mod.iw", True),
    ("hsqcetfpf3gpsi", False), ("", False), (None, False)])
def test_is_tract_program(name, yes):
    assert dt.is_tract_program(name) is yes


def test_clean_s2():
    assert clean_s2((1.0, 0.9)) == ((1.0, 0.9), [])
    kept, msgs = clean_s2((0.0, 0.85, 1.5, -1, float("nan")))
    assert kept == (0.85,) and "ignored" in msgs[0]
    assert clean_s2(())[0] == (1.0,)


# -- staged caching ----------------------------------------------------------------

def test_physics_change_reuses_processing_and_fits(gb1):
    a = TractAnalysis(load_tract(gb1))
    a.run(Settings())
    for key in ("lee2006", "helix", "beta"):
        _, csa, th, r = dt.PRESETS[key]
        a.run(Settings(preset=key, csa_ppm=csa, theta_deg=th, r_nh=r))
    a.run(Settings(field_mhz=800.0, s2_values=(0.7,), mc_samples=500))
    assert a.runs == {"processing": 1, "integration": 1, "physics": 5}


def test_each_setting_invalidates_only_what_depends_on_it(gb1):
    a = TractAnalysis(load_tract(gb1))
    a.run(Settings(p0=5.0))
    a.run(Settings(p0=5.0, lo=8.0))                 # manual p0: range is integration only
    assert a.runs["processing"] == 1 and a.runs["integration"] == 2
    a.run(Settings(lo=8.0))                         # automatic p0 searches in the range
    assert a.runs["processing"] == 2
    a.run(Settings(lo=8.2))
    assert a.runs["processing"] == 3
    a.run(Settings(lo=8.2, lb=4.0))
    assert a.runs["processing"] == 4 and a.runs["integration"] == 5
    # baseline nodes only matter in region mode
    a.run(Settings(lo=8.2, lb=4.0, baseline_ppm=(6.0,)))
    assert a.runs["integration"] == 5
    a.run(Settings(lo=8.2, lb=4.0, mode="region", baseline_ppm=(6.0,)))
    assert a.runs == {"processing": 4, "integration": 6, "physics": 7}


def test_physics_only_run_is_fast(gb1):
    a = TractAnalysis(load_tract(gb1))
    a.run(Settings())
    start = time.perf_counter()
    a.run(Settings(preset="lee2006", csa_ppm=160.0, theta_deg=17.0, r_nh=1.02))
    assert time.perf_counter() - start < 0.2      # standalone: ~0.4 s for this step


def test_invalid_s2_values_are_dropped_with_a_note(gb1):
    r = TractAnalysis(load_tract(gb1)).run(Settings(s2_values=(0.0, 0.9)))
    assert list(r.tau_c) == [0.9]
    assert any("ignored" in m for m in r.messages)


def test_magic_angle_reports_instead_of_crashing(gb1):
    magic = math.degrees(math.acos(1 / math.sqrt(3)))
    r = TractAnalysis(load_tract(gb1)).run(Settings(theta_deg=magic, preset="custom"))
    assert math.isnan(r.tau_c[1.0][0])
    assert any("magic angle" in m for m in r.messages)


def test_no_peaks_and_no_signal_raise_tract_errors(gb1):
    a = TractAnalysis(load_tract(gb1))
    with pytest.raises(dt.TractError, match="No peaks found"):
        a.run(Settings(min_snr=1e6))
    with pytest.raises(dt.TractError, match="No peaks found"):
        a.run(Settings(lo=40.0, hi=41.0))
    with pytest.raises(dt.TractError, match="no signal"):
        a.run(Settings(mode="region", lo=40.0, hi=41.0))
    with pytest.raises(dt.TractError, match="unknown integration mode"):
        a.run(Settings(mode="bogus"))


def test_degenerate_settings_do_not_crash(gb1):
    a = TractAnalysis(load_tract(gb1))
    r = a.run(Settings(sliding_width=0.0, noise_region=(40.0, 41.0), size=512))
    assert r.sliding["centre"] == [] and r.sliding["tau_c_ns"] == []
    assert math.isnan(r.snr)
    r = a.run(Settings(lo=10.5, hi=7.8))               # reversed range is accepted
    assert r.peaks.size


# -- reader --------------------------------------------------------------------------

def test_partial_fid_while_acquiring_is_dropped_not_misread(tmp_path):
    # TD 1000 int32 = 4000 bytes, padded to 4096: 2000 extra bytes is a FID
    # half written. The standalone reader switched to unpadded records here.
    complete = make_tract(tmp_path / "a" / "1", td=1000)["folder"]
    partial = make_tract(tmp_path / "b" / "1", td=1000, partial_bytes=2000)["folder"]
    d_ok, d_part = load_tract(complete), load_tract(partial)
    np.testing.assert_array_equal(d_part.fids, d_ok.fids)
    assert any("incomplete FID" in m for m in d_part.messages)


def test_reader_errors_are_tract_errors(tmp_path):
    folder = make_tract(tmp_path / "x" / "1")["folder"]
    (folder / "ser").rename(folder / "ser.bak")
    with pytest.raises(dt.TractError, match="no 'ser'"):
        load_tract(folder)
    (folder / "ser.bak").rename(folder / "ser")
    (folder / "vdlist").unlink()
    with pytest.raises(dt.TractError, match="no vd list"):
        load_tract(folder)
    with pytest.raises(dt.TractError, match="does not exist"):
        load_tract(folder, tmp_path / "nope")
    with pytest.raises(dt.TractError, match="no acqus"):
        load_tract(tmp_path)
    text = (folder / "acqus").read_text()
    (folder / "acqus").write_text(text.replace("##$SW_h=", "##$XSW_h="))
    with pytest.raises(dt.TractError, match="no SW_h"):
        load_tract(folder)


def test_too_few_delays_is_refused(tmp_path):
    folder = make_tract(tmp_path / "f" / "1", vd_text="10u\n50m\n")["folder"]
    with pytest.raises(dt.TractError, match="at least 3"):
        load_tract(folder)


def test_topspin5_vd_location_override_and_procno_path(tmp_path):
    folder = make_tract(tmp_path / "t5" / "7", vd_where="lists")["folder"]
    d = load_tract(folder / "pdata" / "2")          # a procno path finds its expno
    assert d.folder == folder and d.vd_file.name == "tract_vd_GB1"
    other = tmp_path / "my_vd"
    other.write_text("\n".join(GB1_VD.split()[:10]))
    d = load_tract(folder, other)
    assert d.n_pairs == 10 and d.vd_file == other
    assert expno_of(folder / "pdata" / "3") == folder


def test_missing_grpdly_is_noted(tmp_path):
    folder = make_tract(tmp_path / "g" / "1", grpdly_in_acqus=False)["folder"]
    d = load_tract(folder)
    assert d.grpdly == 0.0
    assert any("GRPDLY" in m for m in d.messages)


def test_dtypa_1_is_read_as_float32(tmp_path):
    folder = make_tract(tmp_path / "f4" / "1", dtypa=2)["folder"]
    d8 = load_tract(folder)
    raw = np.fromfile(folder / "ser", "<f8").astype("<f4")
    (folder / "ser").write_bytes(raw.tobytes())
    (folder / "acqus").write_text((folder / "acqus").read_text().replace(
        "##$DTYPA= 2", "##$DTYPA= 1"))
    d4 = load_tract(folder)
    np.testing.assert_allclose(d4.fids, d8.fids, rtol=1e-6, atol=1.0)
