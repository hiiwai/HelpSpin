"""TRACT analysis in three cached stages.

1. processing   FIDs -> phased real spectra          (depends on LB, SI, p0, p1,
                                                       group delay; and on the
                                                       range when p0 is automatic)
2. integration  spectra -> integrals and decay fits  (mode, range, peak and
                                                       noise settings, sliding
                                                       window)
3. physics      rates -> eta -> tau_c, Monte Carlo   (field, CSA set, S^2, MC)

A run reuses every stage whose inputs did not change, so switching the CSA
preset or editing S^2 costs only stage 3 -- milliseconds. The standalone GUI
re-processed, re-fitted and re-drew everything for any change.

scipy (curve_fit, find_peaks) is imported on first use; this module itself is
imported only when the TRACT window opens, so HelSpin's start-up is untouched.
WORKER-SAFE: no Qt. A TractAnalysis object is used by one thread at a time.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from ..domain.tract import (
    DEFAULT_PRESET,
    PRESETS,
    TractError,
    auto_phase_p0,
    baseline_nodes,
    complex_spectra,
    peak_integrals,
    ppm_axis,
    real_spectra,
    region_integrals,
    tau_c_array,
    tau_c_monte_carlo,
    window_noise,
)


def _mono(t, a, r):
    return a * np.exp(-r * t)


@dataclass(frozen=True)
class DecayFit:
    amp: float
    rate: float
    rate_err: float
    norm: np.ndarray            # I / I(first delay)


def fit_decay(delays: np.ndarray, integrals: np.ndarray) -> DecayFit:
    """Mono-exponential fit of integrals normalised to the first delay."""
    from scipy.optimize import curve_fit

    y = np.asarray(integrals, float)
    y0 = y[0] if y[0] != 0 else np.max(np.abs(y))
    if not (np.isfinite(y0) and y0 != 0):
        raise TractError("no signal in the integration range")
    yn = y / y0
    if not np.all(np.isfinite(yn)):
        raise TractError("integrals are not finite")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        popt, pcov = curve_fit(_mono, delays, yn, p0=[1.0, 5.0], maxfev=20000)
    err = float(np.sqrt(np.diag(pcov))[1]) if np.all(np.isfinite(pcov)) else float("nan")
    return DecayFit(amp=float(popt[0]), rate=float(popt[1]), rate_err=err, norm=yn)


def pick_peaks(ref: np.ndarray, ppm: np.ndarray, lo: float, hi: float, n_peaks: int = 10,
               min_snr: float = 6.0, min_sep_ppm: float = 0.05,
               noise_region: tuple[float, float] = (10.8, 12.0),
               ) -> tuple[np.ndarray, float]:
    from scipy.signal import find_peaks

    dppm = abs(ppm[1] - ppm[0])
    nm = (ppm > min(noise_region)) & (ppm < max(noise_region))
    noise = float(np.std(ref[nm])) if nm.sum() > 10 else float(np.std(ref)) * 0.05
    idx = np.where((ppm > min(lo, hi)) & (ppm < max(lo, hi)))[0]
    if idx.size < 3:
        return np.array([], int), noise
    found, _ = find_peaks(ref[idx], height=min_snr * noise,
                          distance=max(1, int(min_sep_ppm / dppm)))
    found = idx[found]
    found = found[np.argsort(ref[found])[::-1]][: int(n_peaks)]
    return np.sort(found), noise


@dataclass(frozen=True)
class Settings:
    lb: float = 8.0
    size: int = 4096
    p0: float | None = None        # None -> automatic
    p1: float = 0.0
    grpdly: float | None = None    # None -> from acqus
    mode: str = "peaks"            # "peaks" or "region"
    lo: float = 7.8
    hi: float = 10.5
    n_peaks: int = 10
    half_width: float = 0.03
    min_snr: float = 6.0
    noise_region: tuple = (10.8, 12.0)
    baseline_ppm: tuple = ()        # region mode only
    field_mhz: float | None = None  # None -> BF1
    preset: str = DEFAULT_PRESET    # key of PRESETS, or "custom"
    csa_ppm: float = PRESETS[DEFAULT_PRESET][1]
    theta_deg: float = PRESETS[DEFAULT_PRESET][2]
    r_nh: float = PRESETS[DEFAULT_PRESET][3]
    s2_values: tuple = (1.0, 0.9, 0.85)
    mc_samples: int = 2000
    sliding_width: float = 0.3
    sliding_step: float = 0.1

    def processing_key(self, data) -> tuple:
        grp = data.grpdly if self.grpdly is None else self.grpdly
        size = max(int(self.size), data.fids.shape[1])
        phase = ("auto", min(self.lo, self.hi), max(self.lo, self.hi)) \
            if self.p0 is None else ("manual", float(self.p0))
        return (float(self.lb), size, phase, float(self.p1), float(grp))

    def integration_key(self, data) -> tuple:
        return self.processing_key(data) + (
            self.mode, min(self.lo, self.hi), max(self.lo, self.hi),
            int(self.n_peaks), float(self.half_width), float(self.min_snr),
            tuple(self.noise_region),
            tuple(self.baseline_ppm) if self.mode == "region" else (),
            float(self.sliding_width), float(self.sliding_step))


@dataclass
class Processed:
    ppm: np.ndarray
    spec_a: np.ndarray             # 1st FID of each pair, (n_delays, size)
    spec_b: np.ndarray             # 2nd FID of each pair
    p0: float
    grpdly: float


@dataclass
class Integrated:
    int_a: np.ndarray
    int_b: np.ndarray
    fit_a: DecayFit
    fit_b: DecayFit
    peaks: np.ndarray              # indices (peak mode)
    peak_rates: list               # dicts: ppm, R_first, R_first_err, R_second, ...
    snr: float
    sliding_centre: list
    sliding_rates: list            # (R_a, R_b) or (nan, nan)


@dataclass
class Result:
    settings: Settings
    ppm: np.ndarray
    spec_a: np.ndarray
    spec_b: np.ndarray
    delays: np.ndarray
    p0: float
    grpdly: float
    field_mhz: float
    int_a: np.ndarray
    int_b: np.ndarray
    fit_a: DecayFit
    fit_b: DecayFit
    eta: float
    fast_is_first: bool
    tau_c: dict                    # S2 -> (tau_c_ns, err_ns, valid_fraction)
    peaks: np.ndarray
    per_peak: list                 # dicts
    snr: float
    sliding: dict
    messages: list = field(default_factory=list)

    @property
    def main_s2(self) -> float:
        return float(self.settings.s2_values[0])


def clean_s2(values) -> tuple[tuple, list]:
    """S^2 values usable in J(w): 0 < S^2 <= 1. (kept, messages)."""
    kept, dropped = [], []
    for v in values:
        try:
            f = float(v)
        except (TypeError, ValueError):
            dropped.append(str(v))
            continue
        if 0 < f <= 1 and math.isfinite(f):
            kept.append(f)
        else:
            dropped.append(f"{v:g}" if isinstance(v, float) else str(v))
    messages = [f"S2 value(s) {', '.join(dropped)} ignored (need 0 < S2 <= 1)."] \
        if dropped else []
    return tuple(kept or [1.0]), messages


class TractAnalysis:
    """One dataset, with the processing and integration stages cached."""

    def __init__(self, data):
        self.data = data
        self._proc_key: tuple | None = None
        self._proc: Processed | None = None
        self._int_key: tuple | None = None
        self._int: Integrated | None = None
        self.runs = {"processing": 0, "integration": 0, "physics": 0}

    # -- stage 1 ----------------------------------------------------------------
    def processed(self, st: Settings) -> Processed:
        key = st.processing_key(self.data)
        if key == self._proc_key and self._proc is not None:
            return self._proc
        d = self.data
        grp = key[4]
        size = key[1]
        ppm = ppm_axis(size, d.sw_hz, d.o1, d.bf1)
        fa, fb = d.fids[0::2], d.fids[1::2]
        ca = complex_spectra(fa, d.sw_hz, grp, st.lb, size, st.p1)
        cb = complex_spectra(fb, d.sw_hz, grp, st.lb, size, st.p1)
        p0 = st.p0
        if p0 is None:
            # The reference is the sum of the first three of each kind; the
            # transform is linear, so summing spectra equals transforming the
            # summed FID.
            ref = ca[:3].sum(0) + cb[:3].sum(0)
            p0 = auto_phase_p0(ref, ppm, (st.lo, st.hi))
        proc = Processed(ppm=ppm, spec_a=real_spectra(ca, p0),
                         spec_b=real_spectra(cb, p0), p0=float(p0), grpdly=float(grp))
        self._proc_key, self._proc = key, proc
        self._int_key, self._int = None, None
        self.runs["processing"] += 1
        return proc

    # -- stage 2 ----------------------------------------------------------------
    def integrated(self, st: Settings) -> Integrated:
        proc = self.processed(st)
        key = st.integration_key(self.data)
        if key == self._int_key and self._int is not None:
            return self._int
        delays = self.data.delays
        ppm, spec_a, spec_b = proc.ppm, proc.spec_a, proc.spec_b
        peaks, peak_rates, snr = np.array([], int), [], float("nan")
        if st.mode == "peaks":
            ref = spec_a[:3].sum(0) + spec_b[:3].sum(0)
            peaks, _noise = pick_peaks(ref, ppm, st.lo, st.hi, st.n_peaks, st.min_snr,
                                       noise_region=st.noise_region)
            if peaks.size == 0:
                raise TractError("No peaks found: lower min S/N or widen the range.")
            pa = peak_integrals(spec_a, peaks, ppm, st.half_width)
            pb = peak_integrals(spec_b, peaks, ppm, st.half_width)
            int_a, int_b = pa.sum(0), pb.sum(0)
            win_noise = window_noise(spec_a, ppm, st.half_width, st.noise_region)
            if math.isfinite(win_noise) and win_noise > 0:
                snr = float(int_a[0] / (win_noise * math.sqrt(len(peaks))))
            for i, p in enumerate(peaks):
                row = {"ppm": float(ppm[p])}
                try:
                    fa_i, fb_i = fit_decay(delays, pa[i]), fit_decay(delays, pb[i])
                    row.update(R_first=fa_i.rate, R_first_err=fa_i.rate_err,
                               R_second=fb_i.rate, R_second_err=fb_i.rate_err,
                               eta=abs(fa_i.rate - fb_i.rate) / 2)
                except Exception:
                    row.update(R_first=np.nan, R_first_err=np.nan, R_second=np.nan,
                               R_second_err=np.nan, eta=np.nan)
                peak_rates.append(row)
        elif st.mode == "region":
            sa = baseline_nodes(spec_a, ppm, list(st.baseline_ppm))
            sb = baseline_nodes(spec_b, ppm, list(st.baseline_ppm))
            int_a = region_integrals(sa, ppm, st.lo, st.hi)
            int_b = region_integrals(sb, ppm, st.lo, st.hi)
        else:
            raise TractError(f"unknown integration mode {st.mode!r}")

        fit_a, fit_b = fit_decay(delays, int_a), fit_decay(delays, int_b)

        # Sliding window: region integration, no baseline nodes.
        centres, rates = [], []
        if st.sliding_width > 0 and st.sliding_step > 0:
            c = max(st.lo, st.hi) - st.sliding_width / 2
            while c - st.sliding_width / 2 >= min(st.lo, st.hi) - 1e-9:
                ia = region_integrals(spec_a, ppm, c - st.sliding_width / 2,
                                      c + st.sliding_width / 2)
                ib = region_integrals(spec_b, ppm, c - st.sliding_width / 2,
                                      c + st.sliding_width / 2)
                try:
                    pair = (fit_decay(delays, ia).rate, fit_decay(delays, ib).rate)
                except Exception:
                    pair = (float("nan"), float("nan"))
                centres.append(c)
                rates.append(pair)
                c -= st.sliding_step
        out = Integrated(int_a=int_a, int_b=int_b, fit_a=fit_a, fit_b=fit_b, peaks=peaks,
                         peak_rates=peak_rates, snr=snr, sliding_centre=centres,
                         sliding_rates=rates)
        self._int_key, self._int = key, out
        self.runs["integration"] += 1
        return out

    # -- stage 3 ----------------------------------------------------------------
    def run(self, st: Settings) -> Result:
        msgs = list(self.data.messages)
        s2_values, s2_msgs = clean_s2(st.s2_values)
        msgs += s2_msgs
        if s2_values != tuple(st.s2_values):
            st = replace(st, s2_values=s2_values)
        proc = self.processed(st)
        integ = self.integrated(st)
        self.runs["physics"] += 1

        field_mhz = st.field_mhz or self.data.bf1
        phys = dict(field_mhz_1h=field_mhz, csa_ppm=st.csa_ppm, theta_deg=st.theta_deg,
                    r_nh_angstrom=st.r_nh)
        fit_a, fit_b = integ.fit_a, integ.fit_b
        fast_is_first = fit_a.rate >= fit_b.rate
        fast, slow = (fit_a, fit_b) if fast_is_first else (fit_b, fit_a)
        eta = (fast.rate - slow.rate) / 2
        if not fast_is_first:
            msgs.append("The 2nd FID of each pair decays faster than the 1st. With "
                        "tractf3gpphwg the 1st is normally the faster one: "
                        "check the data.")
        if abs(3 * math.cos(math.radians(st.theta_deg)) ** 2 - 1) < 1e-9:
            msgs.append("theta is the magic angle: eta does not depend on tau_c there.")

        tau = {}
        for s2 in s2_values:
            tc = float(tau_c_array(np.array([eta]), s2=s2, **phys)[0])
            err, frac = tau_c_monte_carlo(fast.rate, fast.rate_err, slow.rate,
                                          slow.rate_err, n=int(st.mc_samples), s2=s2,
                                          **phys)
            tau[s2] = (tc * 1e9, err * 1e9, frac)

        s2_main = s2_values[0]
        per_peak = [dict(r) for r in integ.peak_rates]
        if per_peak:
            etas = np.array([r["eta"] for r in per_peak], float)
            tcs = tau_c_array(etas, s2=s2_main, **phys) * 1e9
            for r, t in zip(per_peak, tcs, strict=True):
                r["tau_c_ns"] = float(t)
        sliding = {"centre": list(integ.sliding_centre), "tau_c_ns": []}
        if integ.sliding_rates:
            pairs = np.array(integ.sliding_rates, float)
            sl_eta = np.abs(pairs[:, 0] - pairs[:, 1]) / 2
            sliding["tau_c_ns"] = [float(v) for v in
                                   tau_c_array(sl_eta, s2=s2_main, **phys) * 1e9]

        return Result(settings=st, ppm=proc.ppm, spec_a=proc.spec_a, spec_b=proc.spec_b,
                      delays=self.data.delays, p0=proc.p0, grpdly=proc.grpdly,
                      field_mhz=float(field_mhz), int_a=integ.int_a, int_b=integ.int_b,
                      fit_a=fit_a, fit_b=fit_b, eta=eta, fast_is_first=fast_is_first,
                      tau_c=tau, peaks=integ.peaks, per_peak=per_peak, snr=integ.snr,
                      sliding=sliding, messages=msgs)


# -- text output -------------------------------------------------------------------

def _preset_label(st: Settings) -> str:
    return PRESETS[st.preset][0] if st.preset in PRESETS else "custom"


def report_text(data, res: Result) -> str:
    st = res.settings
    lines = [
        f"Dataset      : {data.folder}",
        f"Pulse program: {data.pulprog}   TE = {data.temperature:.2f} K   "
        f"BF1 = {data.bf1:.4f} MHz",
        f"vd list      : {data.vd_file}  ({len(res.delays)} delays, "
        f"{res.delays.min()*1e3:g}-{res.delays.max()*1e3:g} ms)",
        f"Processing   : LB {st.lb} Hz, SI {res.ppm.size}, p0 {res.p0:.1f}, "
        f"p1 {st.p1:.1f}, group delay {res.grpdly:g} pts",
    ]
    if st.mode == "peaks":
        lines.append(f"Integration  : {len(res.peaks)} peak windows "
                     f"(+/-{st.half_width} ppm, local baseline) in "
                     f"{min(st.lo, st.hi)}-{max(st.lo, st.hi)} ppm; "
                     f"S/N (sum, 1st delay) ~ {res.snr:.0f}")
    else:
        lines.append(f"Integration  : region {min(st.lo, st.hi)}-"
                     f"{max(st.lo, st.hi)} ppm, "
                     f"baseline nodes {list(st.baseline_ppm) or 'none'}")
    lines += [
        f"R (1st of pair) = {res.fit_a.rate:.2f} +/- {res.fit_a.rate_err:.2f} s-1",
        f"R (2nd of pair) = {res.fit_b.rate:.2f} +/- {res.fit_b.rate_err:.2f} s-1",
        f"eta = (R_fast - R_slow)/2 = {res.eta:.2f} s-1",
        f"Physics: {_preset_label(st)}: "
        f"field {res.field_mhz:.2f} MHz, CSA {st.csa_ppm} ppm, "
        f"theta {st.theta_deg} deg, r_NH {st.r_nh} A",
    ]
    for s2, (tc, err, frac) in res.tau_c.items():
        lines.append(f"  S2 = {s2:<5}: tau_c = {tc:.2f} +/- {err:.2f} ns"
                     + ("" if frac > 0.99 else f"  ({frac*100:.0f}% valid MC samples)"))
    if res.messages:
        lines.append("Notes:")
        lines += [f"  - {m}" for m in res.messages]
    return "\n".join(lines)


def csv_text(data, res: Result) -> str:
    out = [f"# {line}" for line in report_text(data, res).splitlines()]
    out.append("delay_s,I_first_norm,I_second_norm,I_first_raw,I_second_raw")
    for t, a, b, ra, rb in zip(res.delays, res.fit_a.norm, res.fit_b.norm,
                               res.int_a, res.int_b, strict=True):
        out.append(f"{t:.6g},{a:.6g},{b:.6g},{ra:.6g},{rb:.6g}")
    if res.per_peak:
        out.append("")
        out.append("ppm,R_first,R_first_err,R_second,R_second_err,eta,tau_c_ns")
        for r in res.per_peak:
            out.append(",".join(f"{r[k]:.4g}" for k in
                                ("ppm", "R_first", "R_first_err", "R_second",
                                 "R_second_err", "eta", "tau_c_ns")))
    return "\n".join(out) + "\n"


def write_csv(path, data, res: Result) -> Path:
    path = Path(path)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(csv_text(data, res))
    return path
