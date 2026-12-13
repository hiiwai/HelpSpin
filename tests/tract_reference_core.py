"""tract_core.py - standalone TRACT analysis for Bruker data (tractf3gpphwg).

TEST ORACLE: the standalone tool exactly as it was used before HelSpin 0.9.36,
kept unchanged apart from this paragraph so tests/test_tract.py can check that
HelSpin's TRACT window gives the same numbers. Do not "fix" anything here: a
difference from this file is a deliberate, documented change (see
test_tract.py) or a regression.

Reads a Bruker experiment folder (acqus + ser + vd list), processes the
interleaved alpha/beta 1D spectra, fits mono-exponential decays and converts
the cross-correlation rate eta = (R_fast - R_slow)/2 into a rotational
correlation time tau_c (Lee et al. 2006; algebraic solution as in
Robson et al. 2021, with S^2 scaling of the spectral density).

Dependencies: numpy, scipy. matplotlib is only needed for the CLI plot.

Command line:
    python tract_core.py <expno_folder> [--vd FILE] [--mode peaks|region] ...
    python tract_core.py --help
"""
from __future__ import annotations

import argparse
import math
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import curve_fit
from scipy.signal import find_peaks

# --------------------------------------------------------------------------
# Physical constants (SI)
# --------------------------------------------------------------------------
MU0 = 1.25663706212e-6        # vacuum permeability, T m / A
H_PLANCK = 6.62607015e-34     # J s
GAMMA_H = 2.6752218744e8      # rad s-1 T-1
GAMMA_N = -2.71261804e7       # rad s-1 T-1

# 15N CSA parameter sets: (label, |CSA| ppm, angle CSA axis vs N-H in degrees, r_NH in A).
# Yao et al., J. Am. Chem. Soc. 132, 4295 (2010), GB3: values are defined together with
# the vibrationally corrected r_NH = 1.04 A, so always use them as a set.
PRESETS = {
    "all": ("All residues (Yao 2010)", 166.0, 19.6, 1.04),
    "beta": ("beta-strand (Yao 2010)", 162.0, 18.8, 1.04),
    "helix": ("alpha-helix (Yao 2010)", 173.0, 19.8, 1.04),
    "lee2006": ("TRACT paper (Lee 2006)", 160.0, 17.0, 1.02),
}
DEFAULT_PRESET = "all"


# --------------------------------------------------------------------------
# Bruker reading
# --------------------------------------------------------------------------
def _num(text: str):
    text = text.strip()
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return text


def read_jcamp(path: Path) -> dict:
    """Parse a Bruker JCAMP-DX parameter file (acqus, acqu2s, procs ...)."""
    params: dict = {}
    lines = Path(path).read_text(errors="replace").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("##$"):
            key, _, val = line[3:].partition("=")
            key, val = key.strip(), val.strip()
            if val.startswith("(") and ".." in val:
                block = []
                i += 1
                while i < len(lines) and not lines[i].startswith(("##", "$$")):
                    block.append(lines[i])
                    i += 1
                joined = " ".join(block)
                if "<" in joined:
                    params[key] = re.findall(r"<([^>]*)>", joined)
                else:
                    params[key] = [_num(x) for x in joined.split()]
                continue
            if val.startswith("<"):
                params[key] = val.strip("<>")
            else:
                params[key] = _num(val)
        i += 1
    return params


_UNIT = {"": 1.0, "s": 1.0, "m": 1e-3, "ms": 1e-3, "u": 1e-6, "us": 1e-6,
         "µ": 1e-6, "µs": 1e-6, "n": 1e-9, "ns": 1e-9}


def parse_vd(path: Path) -> np.ndarray:
    """Read a Bruker vd list (one value per line, optional unit u/m/s/n)."""
    values = []
    for raw in Path(path).read_text(errors="replace").splitlines():
        line = raw.split(";")[0].split("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)", line)
        if not m:
            raise ValueError(f"Cannot parse vd entry '{raw}' in {path}")
        unit = m.group(2)
        if unit not in _UNIT:
            raise ValueError(f"Unknown vd unit '{unit}' in {path}")
        values.append(float(m.group(1)) * _UNIT[unit])
    if not values:
        raise ValueError(f"No delays found in {path}")
    return np.asarray(values)


def find_vd_file(folder: Path, acqus: dict) -> Path | None:
    """vdlist in the expno (TopSpin <=4), else lists/vd/<VDLIST>* (TopSpin 5)."""
    folder = Path(folder)
    if (folder / "vdlist").is_file():
        return folder / "vdlist"
    vd_dir = folder / "lists" / "vd"
    if vd_dir.is_dir():
        files = sorted(p for p in vd_dir.iterdir() if p.is_file())
        name = str(acqus.get("VDLIST", "")).strip()
        if name:
            for p in files:
                if p.name == name or p.stem == name:
                    return p
        if len(files) == 1:
            return files[0]
    return None


@dataclass
class BrukerData:
    folder: Path
    acqus: dict
    fids: np.ndarray            # (n_fid, n_complex) complex
    sw_hz: float
    bf1: float                  # MHz
    o1: float                   # Hz
    grpdly: float               # points
    delays: np.ndarray          # s, one per alpha/beta pair
    vd_file: Path | None
    pulprog: str
    temperature: float
    messages: list = field(default_factory=list)

    @property
    def n_pairs(self) -> int:
        return len(self.delays)


def load_bruker(folder, vd_file=None) -> BrukerData:
    folder = Path(folder)
    acqus = read_jcamp(folder / "acqus")
    ser = folder / "ser"
    if not ser.is_file():
        raise FileNotFoundError(f"No 'ser' file in {folder}")
    td = int(acqus["TD"])
    dtypa = int(acqus.get("DTYPA", 0))
    endian = ">" if int(acqus.get("BYTORDA", 0)) == 1 else "<"
    dtype = np.dtype(endian + ("f8" if dtypa == 2 else "i4"))
    raw = np.fromfile(ser, dtype=dtype)
    # each FID record is padded to a multiple of 1024 bytes
    block = math.ceil(td * dtype.itemsize / 1024) * 1024 // dtype.itemsize
    if raw.size % block:
        block = td
    n_fid = raw.size // block
    data = raw[: n_fid * block].reshape(n_fid, block)[:, :td].astype(float)
    fids = data[:, 0::2] + 1j * data[:, 1::2]

    messages = []
    grpdly = float(acqus.get("GRPDLY", -1))
    if grpdly <= 0:
        grpdly = 0.0
        messages.append("GRPDLY not found in acqus: set the group delay by hand.")

    vd_path = Path(vd_file) if vd_file else find_vd_file(folder, acqus)
    if vd_path is None:
        raise FileNotFoundError(
            "No vd list found (expected 'vdlist' or lists/vd/*). Choose it manually.")
    delays = parse_vd(vd_path)
    n_pairs = n_fid // 2
    if n_fid % 2:
        messages.append(f"Odd number of FIDs ({n_fid}); last FID ignored.")
    if len(delays) != n_pairs:
        messages.append(f"{len(delays)} delays in list but {n_pairs} alpha/beta pairs "
                        f"acquired; using the first {min(len(delays), n_pairs)}.")
    n = min(len(delays), n_pairs)
    delays = delays[:n]
    fids = fids[: 2 * n]

    return BrukerData(folder=folder, acqus=acqus, fids=fids,
                      sw_hz=float(acqus["SW_h"]), bf1=float(acqus["BF1"]),
                      o1=float(acqus["O1"]), grpdly=grpdly, delays=delays,
                      vd_file=vd_path, pulprog=str(acqus.get("PULPROG", "")),
                      temperature=float(acqus.get("TE", float("nan"))),
                      messages=messages)


# --------------------------------------------------------------------------
# Processing
# --------------------------------------------------------------------------
def process_fids(fids, sw_hz, grpdly, lb=5.0, size=4096, p0=0.0, p1=0.0):
    """EM, zero-fill, FFT, digital-filter removal, phase; returns real spectra
    ordered from high to low ppm."""
    fids = np.atleast_2d(fids)
    n = fids.shape[-1]
    size = max(int(size), n)
    t = np.arange(n) / sw_hz
    d = fids * np.exp(-np.pi * lb * t)
    d = np.pad(d, ((0, 0), (0, size - n)))
    s = np.fft.fftshift(np.fft.fft(d, axis=-1), axes=-1)
    k = np.arange(size) / size
    s = s * np.exp(2j * np.pi * grpdly * k)                 # group delay
    s = s * np.exp(1j * np.deg2rad(p0 + p1 * k))            # phase
    return s[:, ::-1].real


def ppm_axis(size, sw_hz, o1, bf1):
    j = np.arange(size)
    f = (size / 2 - 1 - j) * sw_hz / size
    return (o1 + f) / bf1


def auto_phase_p0(spec_complex_fn, ppm, region=(7.5, 10.5), step=1.0):
    """Grid search for p0 maximising the absorptive integral of a region."""
    m = (ppm > min(region)) & (ppm < max(region))
    best_p0, best = 0.0, -np.inf
    for p0 in np.arange(-180.0, 180.0, step):
        s = spec_complex_fn(p0)[m]
        score = s.sum() - 2.0 * np.abs(np.minimum(s, 0)).sum()
        if score > best:
            best_p0, best = p0, score
    return best_p0


def baseline_nodes(spectra, ppm, nodes_ppm, half_width=0.05):
    """Subtract a piecewise-linear baseline through node regions (ppm)."""
    if not nodes_ppm:
        return spectra
    idx, out = [], spectra.copy()
    for x in sorted(nodes_ppm, reverse=True):
        m = np.where(np.abs(ppm - x) <= half_width)[0]
        if m.size:
            idx.append(m)
    if not idx:
        return spectra
    centres = np.array([m.mean() for m in idx])
    order = np.argsort(centres)
    xs = np.arange(ppm.size)
    for r in range(out.shape[0]):
        ys = np.array([out[r, m].mean() for m in idx])
        out[r] -= np.interp(xs, centres[order], ys[order])
    return out


# --------------------------------------------------------------------------
# Integration
# --------------------------------------------------------------------------
def region_integrals(spectra, ppm, lo, hi):
    m = (ppm > min(lo, hi)) & (ppm < max(lo, hi))
    return spectra[:, m].sum(axis=1)


def _window_integral(spectra, i_lo, i_hi):
    seg = spectra[:, i_lo:i_hi + 1]
    ramp = np.linspace(0.0, 1.0, seg.shape[1])[None, :]
    base = spectra[:, [i_lo]] + ramp * (spectra[:, [i_hi]] - spectra[:, [i_lo]])
    return (seg - base).sum(axis=1)


def pick_peaks(ref, ppm, lo, hi, n_peaks=10, min_snr=6.0, min_sep_ppm=0.05,
               noise_region=(10.8, 12.0)):
    dppm = abs(ppm[1] - ppm[0])
    nm = (ppm > min(noise_region)) & (ppm < max(noise_region))
    noise = float(np.std(ref[nm])) if nm.sum() > 10 else float(np.std(ref)) * 0.05
    idx = np.where((ppm > min(lo, hi)) & (ppm < max(lo, hi)))[0]
    found, _ = find_peaks(ref[idx], height=min_snr * noise,
                          distance=max(1, int(min_sep_ppm / dppm)))
    found = idx[found]
    found = found[np.argsort(ref[found])[::-1]][: int(n_peaks)]
    return np.sort(found), noise


def peak_integrals(spectra, peaks, ppm, half_width_ppm=0.03):
    dppm = abs(ppm[1] - ppm[0])
    hw = max(1, int(round(half_width_ppm / dppm)))
    out = []
    for p in peaks:
        lo, hi = max(0, p - hw), min(spectra.shape[1] - 1, p + hw)
        out.append(_window_integral(spectra, lo, hi))
    return np.array(out)                      # (n_peaks, n_delays)


# --------------------------------------------------------------------------
# Fitting and tau_c
# --------------------------------------------------------------------------
def _mono(t, a, r):
    return a * np.exp(-r * t)


@dataclass
class DecayFit:
    amp: float
    rate: float
    rate_err: float
    norm: np.ndarray            # I / I(first delay)


def fit_decay(delays, integrals) -> DecayFit:
    y = np.asarray(integrals, float)
    y0 = y[0] if y[0] != 0 else np.max(np.abs(y))
    yn = y / y0
    r0 = 5.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        popt, pcov = curve_fit(_mono, delays, yn, p0=[1.0, r0], maxfev=20000)
    err = float(np.sqrt(np.diag(pcov))[1]) if np.all(np.isfinite(pcov)) else float("nan")
    return DecayFit(amp=float(popt[0]), rate=float(popt[1]), rate_err=err, norm=yn)


def eta_prefactor(field_mhz_1h, csa_ppm=160.0, theta_deg=17.0, r_nh_angstrom=1.02):
    """Return p*dN*(3cos^2(theta)-1) and omega_N for the given field."""
    b0 = 2 * math.pi * field_mhz_1h * 1e6 / GAMMA_H
    r = r_nh_angstrom * 1e-10
    p = MU0 * GAMMA_H * GAMMA_N * H_PLANCK / (16 * math.pi ** 2 * math.sqrt(2) * r ** 3)
    dn = GAMMA_N * b0 * csa_ppm * 1e-6 / (3 * math.sqrt(2))
    geom = 3 * math.cos(math.radians(theta_deg)) ** 2 - 1
    return abs(p * dn * geom), abs(GAMMA_N * b0)


def tau_c_from_eta(eta, field_mhz_1h, csa_ppm=160.0, theta_deg=17.0,
                   r_nh_angstrom=1.02, s2=1.0):
    """Solve eta = k * (4 J(0) + 3 J(wN)), J(w) = 0.4 S2 tau / (1 + w^2 tau^2).
    Returns tau_c in seconds (nan if eta <= 0)."""
    if not np.isfinite(eta) or eta <= 0:
        return float("nan")
    k, wn = eta_prefactor(field_mhz_1h, csa_ppm, theta_deg, r_nh_angstrom)
    a = eta / k / (0.4 * s2)                 # = 4 tau + 3 tau / (1 + w^2 tau^2)
    roots = np.roots([4 * wn ** 2, -a * wn ** 2, 7.0, -a])
    real = roots[np.abs(roots.imag) < 1e-12 * max(1.0, np.abs(roots).max())].real
    real = real[real > 0]
    return float(real.min()) if real.size else float("nan")


def eta_from_tau_c(tau_c, field_mhz_1h, csa_ppm=160.0, theta_deg=17.0,
                   r_nh_angstrom=1.02, s2=1.0):
    k, wn = eta_prefactor(field_mhz_1h, csa_ppm, theta_deg, r_nh_angstrom)
    j = lambda w: 0.4 * s2 * tau_c / (1 + (w * tau_c) ** 2)
    return k * (4 * j(0.0) + 3 * j(wn))


def tau_c_monte_carlo(r_fast, e_fast, r_slow, e_slow, n=2000, seed=0, **phys):
    rng = np.random.default_rng(seed)
    rf = rng.normal(r_fast, e_fast, n)
    rs = rng.normal(r_slow, e_slow, n)
    tc = np.array([tau_c_from_eta((a - b) / 2, **phys) for a, b in zip(rf, rs)])
    ok = np.isfinite(tc)
    if ok.sum() < 2:
        return float("nan"), 0.0
    return float(np.std(tc[ok])), float(ok.mean())


# --------------------------------------------------------------------------
# Full analysis
# --------------------------------------------------------------------------
@dataclass
class Settings:
    lb: float = 8.0
    size: int = 4096
    p0: float | None = None        # None -> auto
    p1: float = 0.0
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


@dataclass
class Result:
    settings: Settings
    ppm: np.ndarray
    spec_a: np.ndarray             # 1st FID of each pair, (n_delays, size)
    spec_b: np.ndarray             # 2nd FID of each pair
    delays: np.ndarray
    p0: float
    int_a: np.ndarray
    int_b: np.ndarray
    fit_a: DecayFit
    fit_b: DecayFit
    eta: float
    fast_is_first: bool
    tau_c: dict                    # S2 -> (tau_c_ns, err_ns, valid_fraction)
    peaks: np.ndarray              # indices (peak mode)
    per_peak: list                 # dicts
    snr: float
    sliding: dict
    messages: list


def analyse(data: BrukerData, st: Settings) -> Result:
    msgs = list(data.messages)
    size = max(st.size, data.fids.shape[1])
    ppm = ppm_axis(size, data.sw_hz, data.o1, data.bf1)
    fa, fb = data.fids[0::2], data.fids[1::2]

    p0 = st.p0
    if p0 is None:
        ref_fid = fa[:3].sum(0) + fb[:3].sum(0)
        fn = lambda ph: process_fids(ref_fid, data.sw_hz, data.grpdly, st.lb, size, ph, st.p1)[0]
        p0 = auto_phase_p0(fn, ppm, (st.lo, st.hi))
    spec_a = process_fids(fa, data.sw_hz, data.grpdly, st.lb, size, p0, st.p1)
    spec_b = process_fids(fb, data.sw_hz, data.grpdly, st.lb, size, p0, st.p1)

    field_mhz = st.field_mhz or data.bf1
    phys = dict(field_mhz_1h=field_mhz, csa_ppm=st.csa_ppm, theta_deg=st.theta_deg,
                r_nh_angstrom=st.r_nh)

    peaks, per_peak, snr = np.array([], int), [], float("nan")
    if st.mode == "peaks":
        ref = spec_a[:3].sum(0) + spec_b[:3].sum(0)
        peaks, noise = pick_peaks(ref, ppm, st.lo, st.hi, st.n_peaks, st.min_snr,
                                  noise_region=st.noise_region)
        if peaks.size == 0:
            raise RuntimeError("No peaks found: lower min S/N or widen the range.")
        pa = peak_integrals(spec_a, peaks, ppm, st.half_width)
        pb = peak_integrals(spec_b, peaks, ppm, st.half_width)
        int_a, int_b = pa.sum(0), pb.sum(0)
        # S/N of the summed peak integrals at the first delay
        dppm = abs(ppm[1] - ppm[0])
        hw = max(1, int(round(st.half_width / dppm)))
        nm = np.where((ppm > min(st.noise_region)) & (ppm < max(st.noise_region)))[0]
        centres = nm[hw:-hw:2 * hw + 1] if nm.size > 4 * hw else nm[:0]
        if centres.size:
            empty = np.array([_window_integral(spec_a, c - hw, c + hw) for c in centres])
            win_noise = float(np.std(empty))
            snr = float(int_a[0] / (win_noise * math.sqrt(len(peaks))))
        for i, p in enumerate(peaks):
            row = {"ppm": float(ppm[p])}
            try:
                fa_i, fb_i = fit_decay(data.delays, pa[i]), fit_decay(data.delays, pb[i])
                row.update(R_first=fa_i.rate, R_first_err=fa_i.rate_err,
                           R_second=fb_i.rate, R_second_err=fb_i.rate_err,
                           eta=abs(fa_i.rate - fb_i.rate) / 2)
                row["tau_c_ns"] = tau_c_from_eta(row["eta"], s2=st.s2_values[0], **phys) * 1e9
            except Exception:
                row.update(R_first=np.nan, R_first_err=np.nan, R_second=np.nan,
                           R_second_err=np.nan, eta=np.nan, tau_c_ns=np.nan)
            per_peak.append(row)
    else:
        sa = baseline_nodes(spec_a, ppm, list(st.baseline_ppm))
        sb = baseline_nodes(spec_b, ppm, list(st.baseline_ppm))
        int_a, int_b = region_integrals(sa, ppm, st.lo, st.hi), region_integrals(sb, ppm, st.lo, st.hi)

    fit_a, fit_b = fit_decay(data.delays, int_a), fit_decay(data.delays, int_b)
    fast_is_first = fit_a.rate >= fit_b.rate
    fast, slow = (fit_a, fit_b) if fast_is_first else (fit_b, fit_a)
    eta = (fast.rate - slow.rate) / 2
    if not fast_is_first:
        msgs.append("The 2nd FID of each pair decays faster than the 1st. With "
                    "tractf3gpphwg the 1st is normally the faster one: check the data.")

    tau = {}
    for s2 in st.s2_values:
        tc = tau_c_from_eta(eta, s2=s2, **phys)
        err, frac = tau_c_monte_carlo(fast.rate, fast.rate_err, slow.rate, slow.rate_err,
                                      n=st.mc_samples, s2=s2, **phys)
        tau[s2] = (tc * 1e9, err * 1e9, frac)

    # sliding window (region integration, no baseline nodes)
    sliding = {"centre": [], "tau_c_ns": []}
    if st.sliding_width > 0 and st.sliding_step > 0:
        c = max(st.lo, st.hi) - st.sliding_width / 2
        while c - st.sliding_width / 2 >= min(st.lo, st.hi) - 1e-9:
            ia = region_integrals(spec_a, ppm, c - st.sliding_width / 2, c + st.sliding_width / 2)
            ib = region_integrals(spec_b, ppm, c - st.sliding_width / 2, c + st.sliding_width / 2)
            try:
                ra, rb = fit_decay(data.delays, ia).rate, fit_decay(data.delays, ib).rate
                tc = tau_c_from_eta(abs(ra - rb) / 2, s2=st.s2_values[0], **phys) * 1e9
            except Exception:
                tc = float("nan")
            sliding["centre"].append(c)
            sliding["tau_c_ns"].append(tc)
            c -= st.sliding_step

    return Result(settings=st, ppm=ppm, spec_a=spec_a, spec_b=spec_b, delays=data.delays,
                  p0=float(p0), int_a=int_a, int_b=int_b, fit_a=fit_a, fit_b=fit_b,
                  eta=eta, fast_is_first=fast_is_first, tau_c=tau, peaks=peaks,
                  per_peak=per_peak, snr=snr, sliding=sliding, messages=msgs)


def report_text(data: BrukerData, res: Result) -> str:
    st = res.settings
    lines = [
        f"Dataset      : {data.folder}",
        f"Pulse program: {data.pulprog}   TE = {data.temperature:.2f} K   BF1 = {data.bf1:.4f} MHz",
        f"vd list      : {data.vd_file}  ({len(res.delays)} delays, "
        f"{res.delays.min()*1e3:g}-{res.delays.max()*1e3:g} ms)",
        f"Processing   : LB {st.lb} Hz, SI {res.ppm.size}, p0 {res.p0:.1f}, p1 {st.p1:.1f}, "
        f"group delay {data.grpdly:g} pts",
    ]
    if st.mode == "peaks":
        lines.append(f"Integration  : {len(res.peaks)} peak windows (+/-{st.half_width} ppm, local "
                     f"baseline) in {min(st.lo, st.hi)}-{max(st.lo, st.hi)} ppm; "
                     f"S/N (sum, 1st delay) ~ {res.snr:.0f}")
    else:
        lines.append(f"Integration  : region {min(st.lo, st.hi)}-{max(st.lo, st.hi)} ppm, "
                     f"baseline nodes {list(st.baseline_ppm) or 'none'}")
    lines += [
        f"R (1st of pair) = {res.fit_a.rate:.2f} +/- {res.fit_a.rate_err:.2f} s-1",
        f"R (2nd of pair) = {res.fit_b.rate:.2f} +/- {res.fit_b.rate_err:.2f} s-1",
        f"eta = (R_fast - R_slow)/2 = {res.eta:.2f} s-1",
        f"Physics: {PRESETS[st.preset][0] if st.preset in PRESETS else 'custom'}: "
        f"field {st.field_mhz or data.bf1:.2f} MHz, CSA {st.csa_ppm} ppm, "
        f"theta {st.theta_deg} deg, r_NH {st.r_nh} A",
    ]
    for s2, (tc, err, frac) in res.tau_c.items():
        lines.append(f"  S2 = {s2:<5}: tau_c = {tc:.2f} +/- {err:.2f} ns"
                     + ("" if frac > 0.99 else f"  ({frac*100:.0f}% valid MC samples)"))
    if res.messages:
        lines.append("Notes:")
        lines += [f"  - {m}" for m in res.messages]
    return "\n".join(lines)


def write_csv(path, data: BrukerData, res: Result):
    path = Path(path)
    with path.open("w", encoding="utf-8") as f:
        for line in report_text(data, res).splitlines():
            f.write(f"# {line}\n")
        f.write("delay_s,I_first_norm,I_second_norm,I_first_raw,I_second_raw\n")
        for t, a, b, ra, rb in zip(res.delays, res.fit_a.norm, res.fit_b.norm,
                                   res.int_a, res.int_b):
            f.write(f"{t:.6g},{a:.6g},{b:.6g},{ra:.6g},{rb:.6g}\n")
        if res.per_peak:
            f.write("\nppm,R_first,R_first_err,R_second,R_second_err,eta,tau_c_ns\n")
            for r in res.per_peak:
                f.write(",".join(f"{r[k]:.4g}" for k in
                                 ("ppm", "R_first", "R_first_err", "R_second",
                                  "R_second_err", "eta", "tau_c_ns")) + "\n")


def plot_result(res: Result, fig=None, title=""):
    """Draw decays + spectra into a matplotlib Figure (creates one if None)."""
    import matplotlib.pyplot as plt
    if fig is None:
        fig = plt.figure(figsize=(12, 4.6))
    fig.clear()
    ax1, ax2 = fig.subplots(1, 2)
    d = res.delays
    tt = np.linspace(0, d.max(), 200)
    ax1.plot(d * 1e3, res.fit_a.norm, "o", color="C3",
             label=f"1st of pair: R = {res.fit_a.rate:.1f} ± {res.fit_a.rate_err:.1f} s$^{{-1}}$")
    ax1.plot(d * 1e3, res.fit_b.norm, "s", color="C0",
             label=f"2nd of pair: R = {res.fit_b.rate:.1f} ± {res.fit_b.rate_err:.1f} s$^{{-1}}$")
    ax1.plot(tt * 1e3, _mono(tt, res.fit_a.amp, res.fit_a.rate), "C3-")
    ax1.plot(tt * 1e3, _mono(tt, res.fit_b.amp, res.fit_b.rate), "C0-")
    ax1.axhline(0, color="k", lw=0.5)
    ax1.set_xlabel("relaxation delay (ms)")
    ax1.set_ylabel("I / I(first delay)")
    s2 = res.settings.s2_values[0]
    tc, err, _ = res.tau_c[s2]
    head = f"{title}\n" if title else ""
    ax1.set_title(f"{head}τc = {tc:.2f} ± {err:.2f} ns (S² {s2}, CSA {res.settings.csa_ppm:g} ppm)",
                  fontsize=10)
    ax1.legend(fontsize=9)
    ppm = res.ppm
    st = res.settings
    m = (ppm > min(st.lo, st.hi) - 2) & (ppm < max(st.lo, st.hi) + 0.5)
    top = max(res.spec_a[0][m].max(), res.spec_b[0][m].max())
    n = len(d)
    rows = sorted(set(np.linspace(0, n - 1, min(5, n)).round().astype(int)))
    for k, i in enumerate(rows):
        off = k * 0.8 * top
        ax2.plot(ppm, res.spec_a[i] + off, "C3", lw=0.6)
        ax2.plot(ppm, res.spec_b[i] + off, "C0", lw=0.6)
        ax2.text(ppm[m].max() - 0.05, off + 0.15 * top, f"{d[i]*1e3:g} ms", fontsize=8)
    if st.mode == "peaks":
        for p in res.peaks:
            ax2.axvspan(ppm[p] - st.half_width, ppm[p] + st.half_width, color="0.85", zorder=0)
    else:
        ax2.axvspan(min(st.lo, st.hi), max(st.lo, st.hi), color="0.92", zorder=0)
    ax2.set_xlim(ppm[m].max(), ppm[m].min())
    ax2.set_ylim(-0.4 * top, (len(rows) - 1) * 0.8 * top + 1.4 * top)
    ax2.set_yticks([])
    ax2.set_xlabel("¹H (ppm)")
    ax2.set_title("1st (red) / 2nd (blue) of pair", fontsize=10)
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv=None):
    presets_help = "; ".join(f"{k} = {v[0]}: {v[1]:g} ppm, {v[2]:g} deg, {v[3]:g} A"
                             for k, v in PRESETS.items())
    ap = argparse.ArgumentParser(description="Standalone TRACT analysis of Bruker data.",
                                 epilog=f"CSA presets: {presets_help}")
    ap.add_argument("folder", help="Bruker experiment (expno) folder")
    ap.add_argument("--vd", help="vd list file (default: vdlist or lists/vd/*)")
    ap.add_argument("--mode", choices=["peaks", "region"], default="peaks")
    ap.add_argument("--range", nargs=2, type=float, default=[7.8, 10.5], metavar=("LO", "HI"))
    ap.add_argument("--npeaks", type=int, default=10)
    ap.add_argument("--hw", type=float, default=0.03, help="peak half-window, ppm")
    ap.add_argument("--baseline", type=float, nargs="*", default=[], help="node ppm (region mode)")
    ap.add_argument("--lb", type=float, default=8.0)
    ap.add_argument("--si", type=int, default=4096)
    ap.add_argument("--p0", type=float, default=None, help="default: automatic")
    ap.add_argument("--p1", type=float, default=0.0)
    ap.add_argument("--field", type=float, default=None, help="1H MHz (default BF1)")
    ap.add_argument("--preset", choices=list(PRESETS), default=DEFAULT_PRESET,
                    help=f"15N CSA parameter set (default {DEFAULT_PRESET})")
    ap.add_argument("--csa", type=float, default=None, help="override preset CSA, ppm")
    ap.add_argument("--theta", type=float, default=None, help="override preset angle, deg")
    ap.add_argument("--rnh", type=float, default=None, help="override preset r_NH, A")
    ap.add_argument("--s2", type=float, nargs="+", default=[1.0, 0.9, 0.85])
    ap.add_argument("--mc", type=int, default=2000)
    ap.add_argument("--plot", help="save figure (png/pdf)")
    ap.add_argument("--csv", help="save decays and per-peak table")
    a = ap.parse_args(argv)

    _, csa, theta, rnh = PRESETS[a.preset]
    preset = a.preset
    if a.csa is not None or a.theta is not None or a.rnh is not None:
        preset = "custom"
        csa = a.csa if a.csa is not None else csa
        theta = a.theta if a.theta is not None else theta
        rnh = a.rnh if a.rnh is not None else rnh
    st = Settings(lb=a.lb, size=a.si, p0=a.p0, p1=a.p1, mode=a.mode, lo=a.range[0],
                  hi=a.range[1], n_peaks=a.npeaks, half_width=a.hw,
                  baseline_ppm=tuple(a.baseline), field_mhz=a.field, preset=preset,
                  csa_ppm=csa, theta_deg=theta, r_nh=rnh, s2_values=tuple(a.s2),
                  mc_samples=a.mc)
    data = load_bruker(a.folder, a.vd)
    res = analyse(data, st)
    print(report_text(data, res))
    if res.per_peak:
        print("\n   ppm   R(1st)  R(2nd)   eta   tau_c(ns, S2 %.2f)" % st.s2_values[0])
        for r in res.per_peak:
            print(f"{r['ppm']:7.3f} {r['R_first']:7.1f} {r['R_second']:7.1f} "
                  f"{r['eta']:6.2f} {r['tau_c_ns']:7.2f}")
    if a.plot:
        import matplotlib
        matplotlib.use("Agg")
        plot_result(res, title=Path(a.folder).parent.name).savefig(a.plot, dpi=130)
        print(f"saved {a.plot}")
    if a.csv:
        write_csv(a.csv, data, res)
        print(f"saved {a.csv}")


if __name__ == "__main__":
    main()
