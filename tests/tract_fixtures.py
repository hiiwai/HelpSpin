"""Synthetic Bruker tractf3gpphwg experiments for the TRACT tests.

A handful of amide peaks between 7.9 and 10.3 ppm whose two FIDs per delay
decay with R0 + eta (1st of the pair, the fast anti-TROSY) and R0 - eta (2nd),
eta computed from a chosen tau_c with the default CSA set. A digital-filter
group delay, residual water and noise are included, so the whole processing
path (group delay, auto phase, peak picking, noise windows) is exercised.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from helspin.domain.tract import eta_from_tau_c, parse_vd_text

GB1_VD = "\n".join(["10u", "5m", "10m", "20m", "30m", "40m", "50m", "60m", "75m",
                    "90m", "105m", "120m", "140m", "160m", "180m", "200m", "225m",
                    "250m", "275m", "300m"]) + "\n"


def make_tract(folder, tau_ns=4.2, td=2048, n_peaks=14, noise=2e3, seed=1,
               grpdly=67.98, vd_text=GB1_VD, dtypa=0, bytorda=0, swap=False,
               field=600.13, pulprog="tractf3gpphwg", vd_where="expno",
               extra_fids=0, partial_bytes=0, grpdly_in_acqus=True) -> dict:
    """Write acqus, acqu2s, ser and the vd list; return the true values."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    sw, bf1 = 9615.38, field
    o1 = 4.70 * bf1
    delays = parse_vd_text(vd_text)
    if vd_where == "expno":
        (folder / "vdlist").write_text(vd_text)
    elif vd_where == "lists":
        (folder / "lists" / "vd").mkdir(parents=True, exist_ok=True)
        (folder / "lists" / "vd" / "tract_vd_GB1").write_text(vd_text)
    eta = eta_from_tau_c(tau_ns * 1e-9, field, 166.0, 19.6, 1.04)
    ppm = rng.uniform(7.9, 10.3, n_peaks)
    amp = rng.uniform(0.5, 1.5, n_peaks) * 1e6
    r0 = rng.uniform(9, 13, n_peaks)
    n = td // 2
    t = (np.arange(n) - grpdly) / sw
    fids = []
    for d in delays:
        for sign in (+1, -1):            # 1st of pair = fast (R0 + eta)
            r = r0 + sign * eta
            s = np.zeros(n, complex)
            for p, a, rr in zip(ppm, amp, r, strict=True):
                f = (p - 4.70) * bf1
                s += a * np.exp(-rr * d) * np.exp((2j * np.pi * f - np.pi * 25) * t)
            s += 3e5 * np.exp(-np.pi * 40 * t)                       # water
            s += noise * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
            fids.append(s)
    if swap:                              # 2nd of pair faster
        fids = [fids[i ^ 1] for i in range(len(fids))]
    for _ in range(extra_fids):
        fids.append(noise * (rng.standard_normal(n) + 1j * rng.standard_normal(n)))
    arr = np.empty((len(fids), td))
    arr[:, 0::2] = np.real(fids)
    arr[:, 1::2] = np.imag(fids)
    endian = ">" if bytorda == 1 else "<"
    if dtypa == 2:
        out = arr.astype(endian + "f8")
    else:
        out = np.round(arr).astype(endian + "i4")
        rec = int(np.ceil(td * 4 / 1024) * 1024 // 4)
        if rec != td:
            pad = np.zeros((len(fids), rec), endian + "i4")
            pad[:, :td] = out
            out = pad
    raw = out.tobytes()
    if partial_bytes:
        raw += bytes(partial_bytes)          # a FID still being written
    (folder / "ser").write_bytes(raw)
    grp_line = f"##$GRPDLY= {grpdly}\n" if grpdly_in_acqus else ""
    (folder / "acqus").write_text(
        "##TITLE= Parameter file\n"
        f"##$BF1= {bf1}\n##$BYTORDA= {bytorda}\n##$DTYPA= {dtypa}\n{grp_line}"
        f"##$NS= 32\n##$O1= {o1}\n##$PULPROG= <{pulprog}>\n##$SW_h= {sw}\n"
        f"##$TD= {td}\n##$TE= 298.1\n##$VDLIST= <tract_vd_GB1>\n##END=\n")
    (folder / "acqu2s").write_text(f"##$TD= {len(fids)}\n##END=\n")
    return dict(eta=eta, tau_ns=tau_ns, delays=delays, ppm=ppm, folder=folder)
