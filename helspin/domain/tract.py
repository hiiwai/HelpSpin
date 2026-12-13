"""TRACT: rotational correlation time from 15N alpha/beta relaxation.

Ported from the standalone ``tract_core.py`` (Bruker tractf3gpphwg; Lee et al.,
J. Magn. Reson. 178, 72 (2006); algebraic solution as in Robson et al. 2021,
with S^2 scaling of the spectral density). The numbers are the same as the
standalone tool's -- tests/test_tract.py checks every stage against it -- but
three things that made the standalone GUI slow are done differently here:

* tau_c is solved for a whole ARRAY of eta at once (safeguarded Newton on a
  strictly increasing function) instead of one ``np.roots`` call per value.
  The Monte-Carlo error used 6000 of those calls per analysis: ~75% of the
  run time, now a few milliseconds.
* Automatic p0 transforms the reference FID ONCE and scores all 360 trial
  phases from that complex spectrum, instead of 360 full FFT passes.
* The panel caches the processed spectra and the decay fits, so changing a
  physics setting (CSA preset, field, S^2) re-runs only the tau_c step.

Pure numpy, no Qt and no scipy (architecture gate): the fits and the peak
finder live in services/tract_analysis.py.
"""

from __future__ import annotations

import math
import re

import numpy as np

# -- physical constants (SI) --------------------------------------------------
MU0 = 1.25663706212e-6        # vacuum permeability, T m / A
H_PLANCK = 6.62607015e-34     # J s
GAMMA_H = 2.6752218744e8      # rad s-1 T-1
GAMMA_N = -2.71261804e7       # rad s-1 T-1

# 15N CSA parameter sets: (label, |CSA| ppm, CSA-axis/N-H angle in degrees,
# r_NH in A). Yao et al., J. Am. Chem. Soc. 132, 4295 (2010), GB3: defined
# together with the vibrationally corrected r_NH = 1.04 A, so always use them
# as a set.
PRESETS: dict[str, tuple[str, float, float, float]] = {
    "all": ("All residues (Yao 2010)", 166.0, 19.6, 1.04),
    "beta": ("beta-strand (Yao 2010)", 162.0, 18.8, 1.04),
    "helix": ("alpha-helix (Yao 2010)", 173.0, 19.8, 1.04),
    "lee2006": ("TRACT paper (Lee 2006)", 160.0, 17.0, 1.02),
}
DEFAULT_PRESET = "all"

TRACT_PROGRAM_TOKEN = "tract"


class TractError(ValueError):
    """A TRACT dataset or setting that cannot be analysed, with the reason."""


def is_tract_program(pulprog: str | None) -> bool:
    """True for tractf3gpphwg and site-renamed copies (matched on 'tract')."""
    name = (pulprog or "").strip().strip("<>").lower()
    return TRACT_PROGRAM_TOKEN in name


# -- vd list -----------------------------------------------------------------

_UNIT = {"": 1.0, "s": 1.0, "m": 1e-3, "ms": 1e-3, "u": 1e-6, "us": 1e-6,
         "µ": 1e-6, "µs": 1e-6, "n": 1e-9, "ns": 1e-9}
_VD_RE = re.compile(r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([a-zA-Zµ]*)")


def parse_vd_text(text: str, source: str = "vd list") -> np.ndarray:
    """Delays in seconds from a Bruker vd list (one per line, unit u/m/s/n).

    ';' and '#' start comments, as TopSpin allows.
    """
    values = []
    for raw in text.splitlines():
        line = raw.split(";")[0].split("#")[0].strip()
        if not line:
            continue
        m = _VD_RE.fullmatch(line)
        if not m:
            raise TractError(f"cannot read vd entry '{raw.strip()}' in {source}")
        unit = m.group(2)
        if unit not in _UNIT:
            raise TractError(f"unknown vd unit '{unit}' in {source}")
        values.append(float(m.group(1)) * _UNIT[unit])
    if not values:
        raise TractError(f"no delays found in {source}")
    return np.asarray(values, dtype=np.float64)


# -- processing ----------------------------------------------------------------

def complex_spectra(fids: np.ndarray, sw_hz: float, grpdly: float, lb: float = 5.0,
                    size: int = 4096, p1: float = 0.0) -> np.ndarray:
    """EM, zero-fill, FFT, digital-filter removal and p1; NO p0.

    Complex, ordered from high to low ppm. ``real_spectra`` applies p0, so a
    p0 search needs only this one transform.
    """
    fids = np.atleast_2d(np.asarray(fids))
    n = fids.shape[-1]
    size = max(int(size), n)
    t = np.arange(n) / sw_hz
    d = fids * np.exp(-np.pi * lb * t)
    d = np.pad(d, ((0, 0), (0, size - n)))
    s = np.fft.fftshift(np.fft.fft(d, axis=-1), axes=-1)
    k = np.arange(size) / size
    s = s * np.exp(2j * np.pi * grpdly * k)                 # group delay
    s = s * np.exp(1j * np.deg2rad(p1 * k))                  # first-order phase
    return np.asarray(s[:, ::-1])


def real_spectra(spectra: np.ndarray, p0: float) -> np.ndarray:
    """Apply p0 (degrees) and keep the real part."""
    phase = np.deg2rad(p0)
    return np.asarray(spectra.real * math.cos(phase) - spectra.imag * math.sin(phase))


def process_fids(fids: np.ndarray, sw_hz: float, grpdly: float, lb: float = 5.0,
                 size: int = 4096, p0: float = 0.0, p1: float = 0.0) -> np.ndarray:
    """Real spectra, high to low ppm (the standalone tool's process_fids)."""
    return real_spectra(complex_spectra(fids, sw_hz, grpdly, lb, size, p1), p0)


def ppm_axis(size: int, sw_hz: float, o1: float, bf1: float) -> np.ndarray:
    j = np.arange(size)
    f = (size / 2 - 1 - j) * sw_hz / size
    return np.asarray((o1 + f) / bf1)


def auto_phase_p0(spectrum: np.ndarray, ppm: np.ndarray,
                  region: tuple[float, float] = (7.5, 10.5), step: float = 1.0) -> float:
    """p0 (degrees) maximising the absorptive integral of a region.

    ``spectrum`` is ONE complex spectrum from complex_spectra. Every trial
    phase on the -180..180 grid is scored at once; the score and the grid are
    the standalone tool's, so the same p0 comes out.
    """
    spectrum = np.asarray(spectrum).reshape(-1)
    m = (ppm > min(region)) & (ppm < max(region))
    trials = np.arange(-180.0, 180.0, step)
    if not m.any():
        return float(trials[0])
    re_, im_ = spectrum.real[m], spectrum.imag[m]
    rad = np.deg2rad(trials)[:, None]
    s = re_[None, :] * np.cos(rad) - im_[None, :] * np.sin(rad)
    score = s.sum(axis=1) - 2.0 * np.abs(np.minimum(s, 0)).sum(axis=1)
    return float(trials[int(np.argmax(score))])


def baseline_nodes(spectra: np.ndarray, ppm: np.ndarray, nodes_ppm,
                   half_width: float = 0.05) -> np.ndarray:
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


# -- integration ---------------------------------------------------------------

def region_integrals(spectra: np.ndarray, ppm: np.ndarray, lo: float,
                     hi: float) -> np.ndarray:
    m = (ppm > min(lo, hi)) & (ppm < max(lo, hi))
    return np.asarray(spectra[:, m].sum(axis=1))


def window_integral(spectra: np.ndarray, i_lo: int, i_hi: int) -> np.ndarray:
    """Sum over points i_lo..i_hi minus a straight line through the ends."""
    seg = spectra[:, i_lo:i_hi + 1]
    ramp = np.linspace(0.0, 1.0, seg.shape[1])[None, :]
    base = spectra[:, [i_lo]] + ramp * (spectra[:, [i_hi]] - spectra[:, [i_lo]])
    return np.asarray((seg - base).sum(axis=1))


def half_window_points(ppm: np.ndarray, half_width_ppm: float) -> int:
    dppm = abs(ppm[1] - ppm[0])
    return max(1, int(round(half_width_ppm / dppm)))


def peak_integrals(spectra: np.ndarray, peaks, ppm: np.ndarray,
                   half_width_ppm: float = 0.03) -> np.ndarray:
    hw = half_window_points(ppm, half_width_ppm)
    out = []
    for p in peaks:
        lo, hi = max(0, p - hw), min(spectra.shape[1] - 1, p + hw)
        out.append(window_integral(spectra, lo, hi))
    return np.array(out).reshape(len(out), spectra.shape[0])   # (n_peaks, n_delays)


def window_noise(spectra: np.ndarray, ppm: np.ndarray, half_width_ppm: float,
                 noise_region: tuple[float, float]) -> float:
    """Standard deviation of empty-window integrals over every spectrum.

    Windows of the same width as the peak windows, tiled across the noise
    region: the S/N then compares like with like. NaN when the region holds
    too few points.
    """
    hw = half_window_points(ppm, half_width_ppm)
    nm = np.where((ppm > min(noise_region)) & (ppm < max(noise_region)))[0]
    centres = nm[hw:-hw:2 * hw + 1] if nm.size > 4 * hw else nm[:0]
    if not centres.size:
        return float("nan")
    empty = np.array([window_integral(spectra, c - hw, c + hw) for c in centres])
    return float(np.std(empty))


# -- tau_c ---------------------------------------------------------------------

def eta_prefactor(field_mhz_1h: float, csa_ppm: float = 160.0, theta_deg: float = 17.0,
                  r_nh_angstrom: float = 1.02) -> tuple[float, float]:
    """Return |p * dN * (3cos^2(theta) - 1)| and omega_N for the given field."""
    b0 = 2 * math.pi * field_mhz_1h * 1e6 / GAMMA_H
    r = r_nh_angstrom * 1e-10
    p = MU0 * GAMMA_H * GAMMA_N * H_PLANCK / (16 * math.pi ** 2 * math.sqrt(2) * r ** 3)
    dn = GAMMA_N * b0 * csa_ppm * 1e-6 / (3 * math.sqrt(2))
    geom = 3 * math.cos(math.radians(theta_deg)) ** 2 - 1
    return abs(p * dn * geom), abs(GAMMA_N * b0)


def _solve_x(b: np.ndarray) -> np.ndarray:
    """x > 0 with 4x + 3x/(1+x^2) = b, elementwise (x = omega_N * tau_c).

    The left side is strictly increasing (its slope is >= 4 - 3/8), so there
    is exactly one root for b > 0, and it lies in [b/7, b/4]. Newton steps
    that leave the bracket fall back to bisection; 60 rounds are far more
    than double precision needs.
    """
    lo, hi = b / 7.0, b / 4.0
    x = b / 5.5
    for _ in range(60):
        x2 = x * x
        h = 4.0 * x + 3.0 * x / (1.0 + x2) - b
        lo = np.where(h < 0, x, lo)
        hi = np.where(h > 0, x, hi)
        dh = 4.0 + 3.0 * (1.0 - x2) / (1.0 + x2) ** 2
        step = h / dh
        new = x - step
        outside = (new <= lo) | (new >= hi)
        new = np.where(outside, 0.5 * (lo + hi), new)
        done = np.abs(new - x) <= 1e-15 * np.abs(x)
        x = new
        if bool(np.all(done)):
            break
    return np.asarray(x)


def tau_c_array(eta, field_mhz_1h: float, csa_ppm: float = 160.0,
                theta_deg: float = 17.0, r_nh_angstrom: float = 1.02,
                s2: float = 1.0) -> np.ndarray:
    """tau_c in seconds for every eta; NaN where eta <= 0 or not finite.

    Solves eta = k (4 J(0) + 3 J(wN)), J(w) = 0.4 S2 tau / (1 + w^2 tau^2).
    """
    eta = np.asarray(eta, dtype=np.float64)
    out = np.full(eta.shape, np.nan)
    k, wn = eta_prefactor(field_mhz_1h, csa_ppm, theta_deg, r_nh_angstrom)
    if not (k > 0 and math.isfinite(k) and wn > 0 and s2 > 0 and math.isfinite(s2)):
        return out
    ok = np.isfinite(eta) & (eta > 0)
    if ok.any():
        b = eta[ok] / k / (0.4 * s2) * wn          # a * omega_N, dimensionless
        out[ok] = _solve_x(b) / wn
    return out


def tau_c_from_eta(eta: float, field_mhz_1h: float, csa_ppm: float = 160.0,
                   theta_deg: float = 17.0, r_nh_angstrom: float = 1.02,
                   s2: float = 1.0) -> float:
    """tau_c in seconds (NaN if eta <= 0)."""
    return float(tau_c_array(np.array([eta]), field_mhz_1h, csa_ppm, theta_deg,
                             r_nh_angstrom, s2)[0])


def eta_from_tau_c(tau_c: float, field_mhz_1h: float, csa_ppm: float = 160.0,
                   theta_deg: float = 17.0, r_nh_angstrom: float = 1.02,
                   s2: float = 1.0) -> float:
    k, wn = eta_prefactor(field_mhz_1h, csa_ppm, theta_deg, r_nh_angstrom)

    def j(w: float) -> float:
        return 0.4 * s2 * tau_c / (1 + (w * tau_c) ** 2)

    return k * (4 * j(0.0) + 3 * j(wn))


def tau_c_monte_carlo(r_fast: float, e_fast: float, r_slow: float, e_slow: float,
                      n: int = 2000, seed: int = 0, *, field_mhz_1h: float,
                      csa_ppm: float = 160.0, theta_deg: float = 17.0,
                      r_nh_angstrom: float = 1.02,
                      s2: float = 1.0) -> tuple[float, float]:
    """(standard deviation of tau_c in s, fraction of valid samples).

    Rates are drawn from normal distributions with the fit errors; the same
    seed and draw order as the standalone tool, so the same samples.
    """
    rng = np.random.default_rng(seed)
    rf = rng.normal(r_fast, e_fast, n)
    rs = rng.normal(r_slow, e_slow, n)
    tc = tau_c_array((rf - rs) / 2, field_mhz_1h, csa_ppm, theta_deg, r_nh_angstrom, s2)
    ok = np.isfinite(tc)
    if ok.sum() < 2:
        return float("nan"), 0.0
    return float(np.std(tc[ok])), float(ok.mean())
