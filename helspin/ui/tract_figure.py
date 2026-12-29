"""The TRACT Overview figure: the standalone tool's own drawing code.

``plot_result`` is tract_core.plot_result, copied line for line (0.9.42,
requested: "I want to have the exact code back"). HelSpin 0.9.36-0.9.41 drew
the same data with code of its own, and the figure was never quite the one
made before. Do not restyle or "improve" it here:
tests/test_tract_overview.py compares both the source and the pixels with the
original. What the window adds (zoom, markers, export size) is in
tract_panel.py, applied after this function has drawn.

The only difference: the figure is always given, so pyplot is not imported.
"""

from __future__ import annotations

import numpy as np


def _mono(t, a, r):
    return a * np.exp(-r * t)


def plot_result(res, fig, title=""):
    """Draw decays + spectra into a matplotlib Figure."""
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
