"""Synthetic processed spectra with peaks at known places."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from helspin.infrastructure.peak_spectrum import PeakSpectrum, PpmAxis

AXES_2D = (PpmAxis("15N", 256, 135.0, 32.0, 60.8), PpmAxis("1H", 512, 11.0, 5.0, 600.13))
# (15N, 1H, height / noise): apart, one negative, one lower
PEAKS = [(110.0, 9.5, 100.0), (118.0, 8.2, 80.0), (121.0, 7.4, 60.0), (126.0, 8.9, 70.0),
         (115.0, 7.9, 90.0), (130.0, 9.9, 50.0), (112.5, 8.6, -75.0), (123.5, 9.2, 35.0)]


def spectrum_2d(peaks=PEAKS, seed=0, axes=AXES_2D) -> PeakSpectrum:
    rng = np.random.default_rng(seed)
    data = rng.normal(0, 1.0, [a.size for a in axes]).astype(np.float32)
    grid = np.indices(data.shape)
    for *ppm, height in peaks:
        z = sum(((grid[d] - float(a.point(x))) / w) ** 2
                for d, (a, x, w) in enumerate(zip(axes, ppm, (1.3, 2.4), strict=True)))
        data += (height * np.exp(-z / 2)).astype(np.float32)
    return PeakSpectrum(data, tuple(axes), Path("/data/sample/7"), "sample/7")


def spectrum_3d() -> tuple[PeakSpectrum, list[tuple[float, ...]]]:
    axes = (PpmAxis("15N", 32, 130.0, 24.0, 60.8), PpmAxis("13C", 48, 66.0, 24.0, 150.9),
            PpmAxis("1H", 128, 10.0, 3.0, 600.13))
    places = [(8, 12, 30), (16, 30, 64), (24, 20, 100), (12, 38, 90), (20, 8, 45),
              (5, 25, 110)]
    data = np.random.default_rng(1).normal(0, 1, (32, 48, 128)).astype(np.float32)
    grid = np.indices(data.shape)
    for p in places:
        z = sum(((grid[d] - p[d]) / w) ** 2 for d, w in enumerate((1.1, 1.1, 2.0)))
        data += (80 * np.exp(-z / 2)).astype(np.float32)
    ppm = [tuple(float(a.ppm(x)) for a, x in zip(axes, p, strict=True)) for p in places]
    return PeakSpectrum(data, axes, Path("/data/sample/8"), "sample/8"), ppm


def write_bruker_2d(expno: Path, spectrum: PeakSpectrum, procno: int = 1,
                    cut: int = 1) -> Path:
    """``cut`` 2: only the left half of the direct width was stored (STSI)."""
    pdata = expno / "pdata" / str(procno)
    pdata.mkdir(parents=True)
    names = ("proc2s", "procs")
    for name, axis in zip(names, spectrum.axes, strict=True):
        (pdata / name).write_text(
            f"##$SI= {axis.size}\n##$SW_p= {axis.width * axis.mhz}\n"
            f"##$SF= {axis.mhz}\n"
            f"##$OFFSET= {axis.left}\n##$AXNUC= <{axis.nucleus}>\n"
            f"##$FTSIZE= {axis.size * (cut if name == 'procs' else 1)}\n"
            f"##$STSR= 0\n##$STSI= {axis.size}\n"
            "##$NC_proc= 0\n##$BYTORDP= 0\n"
            f"##$XDIM= {axis.size}\n##END=\n")
    for name, axis in zip(("acqu2s", "acqus"), spectrum.axes, strict=True):
        width = axis.width * (cut if name == "acqus" else 1)
        carrier = (axis.left - width / 2) * axis.mhz
        sfo1 = axis.mhz + carrier / 1e6
        (expno / name).write_text(
            f"##$NUC1= <{axis.nucleus}>\n##$PULPROG= <hsqcetfpf3gpsi>\n##$NS= 4\n"
            f"##$RG= 64\n##$SW_h= {width * axis.mhz}\n##$SFO1= {sfo1}\n"
            f"##$SW= {width * axis.mhz / sfo1}\n##$FnMODE= 6\n##$AQ_mod= 3\n"
            f"##$O1= {carrier}\n"
            f"##$BF1= {axis.mhz}\n##END=\n")
    (spectrum.data * 1000).astype("<i4").tofile(pdata / "2rr")
    return expno
