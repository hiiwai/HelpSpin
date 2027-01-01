"""Read a processed 2D or 3D spectrum for peak picking.

Bruker pdata (2rr, 3rrr), NMRPipe (.ft2, .ft3 in one file) and XEASY
(.16 with .param). The matrix always comes back as (indirect ..., direct).

WORKER-SAFE: file reads and numpy, no Qt.
"""

from __future__ import annotations

import contextlib
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..domain.metadata import strip_jcamp
from ..domain.paths import dataset_name, is_procno_path, procnos_in, split_procno
from ..domain.peaks import PeakError
from .nmrglue_reader import read_acqus


@dataclass(frozen=True)
class PpmAxis:
    """ppm of a point as TopSpin counts it: one step is SW / SI.

    AxisCalibration, which the plots use, spreads the same width over SI - 1
    steps; the two differ by up to one point at the right edge. A peak list
    goes to other programs, so it uses TopSpin's rule.
    """

    nucleus: str
    size: int
    left: float                       # ppm of point 0
    width: float                      # ppm
    mhz: float

    def ppm(self, points):
        return self.left - np.asarray(points, dtype=float) * self.width / self.size

    def point(self, ppm):
        return (self.left - np.asarray(ppm, dtype=float)) * self.size / self.width

    @property
    def limits(self) -> tuple[float, float]:
        return self.left, self.left - self.width * (self.size - 1) / self.size


@dataclass
class PeakSpectrum:
    data: np.ndarray                  # float32, direct dimension last
    axes: tuple[PpmAxis, ...]         # same order
    path: Path
    name: str
    pulse_program: str = ""
    kelvin: float | None = None       # as set (Bruker TE)

    @property
    def ndim(self) -> int:
        return self.data.ndim


def _number(parameters: dict, key: str) -> float:
    try:
        return float(parameters[key])
    except (KeyError, TypeError, ValueError):
        raise PeakError(f"{key} is missing from the processing parameters") from None


_NAMES = {"2rr": 2, "3rrr": 3}


def _bruker_folder(path: Path) -> tuple[Path, Path]:
    """(expno, procno folder) with the processed 2D or 3D."""
    names = _NAMES
    expno, procno = split_procno(path)
    folder = expno / "pdata" / str(procno)
    if not is_procno_path(path) and not any((folder / f).is_file() for f in names):
        # as the plot does: no spectrum in procno 1 -> the first procno with one
        folder = next((c for c in procnos_in(expno)
                       if any((c / f).is_file() for f in names)), folder)
    return expno, folder


def _bruker_axis(p: dict, acquired: Path, size: int) -> PpmAxis:
    mhz = _number(p, "SF")
    nucleus = strip_jcamp(p.get("AXNUC")) or ""
    if not nucleus and acquired.is_file():                 # TopSpin 1 and older
        nucleus = strip_jcamp(read_acqus(acquired).get("NUC1")) or ""
    # OFFSET and SW_p describe the points stored, also of a strip transform
    # (STSI), where acqus has the full width.
    return PpmAxis(nucleus, size, _number(p, "OFFSET"), _number(p, "SW_p") / mhz, mhz)


def axes_of_2d(path, shape) -> tuple[PpmAxis, ...]:
    """The axes of a processed Bruker 2D of this size, without its data."""
    expno, folder = _bruker_folder(Path(path))
    found = []
    for key, size in zip(("proc2s", "procs"), shape, strict=True):
        if not (folder / key).is_file():
            raise PeakError(f"{folder / key} is missing")
        found.append(_bruker_axis(read_acqus(folder / key),
                                  expno / key.replace("proc", "acqu"), size))
    return tuple(found)


def _bruker(path: Path) -> PeakSpectrum:
    import nmrglue as ng

    names = _NAMES
    expno, folder = _bruker_folder(path)
    ndim = next((n for f, n in names.items() if (folder / f).is_file()), 0)
    if not ndim:
        raise PeakError(
            f"no processed 2D or 3D (2rr, 3rrr) in {folder}. Process it in "
            "TopSpin first (xfb, or ft3d for a 3D).")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        dic, data = ng.bruker.read_pdata(str(folder), all_components=False)
    data = np.asarray(data, dtype=np.float32)
    # proc3s is F1 of a 3D, proc2s F2, procs the direct one
    keys = ("proc3s", "proc2s", "procs")[3 - ndim:]
    if data.ndim != ndim:
        sizes = [int(_number(dic[k], "SI")) for k in keys]
        if data.size != np.prod(sizes):
            raise PeakError(f"{folder}: the data do not have the size SI says "
                            f"({data.size} points, SI {sizes})")
        raise PeakError(f"{folder}: the submatrix layout could not be read")
    axes = [_bruker_axis(dic.get(key) or {}, expno / key.replace("proc", "acqu"), size)
            for key, size in zip(keys, data.shape, strict=True)]
    program, kelvin = "", None
    if (expno / "acqus").is_file():
        acqus = read_acqus(expno / "acqus")
        program = strip_jcamp(acqus.get("PULPROG")) or ""
        with contextlib.suppress(KeyError, TypeError, ValueError):
            kelvin = float(acqus["TE"])
        if kelvin is not None and not 0 < kelvin < 1000:       # never set
            kelvin = None
    return PeakSpectrum(data, tuple(axes), path, dataset_name(path), program, kelvin)


def _nmrpipe(path: Path) -> PeakSpectrum:
    import nmrglue as ng

    dic, data = ng.pipe.read(str(path))
    data = np.asarray(data)
    if data.ndim not in (2, 3) or np.iscomplexobj(data):
        raise PeakError(f"{path.name} is not a processed 2D or 3D spectrum")
    axes = []
    for d in range(data.ndim):
        uc = ng.pipe.make_uc(dic, data, dim=d)
        left, right = uc.ppm(0), uc.ppm(data.shape[d] - 1)
        udic = ng.pipe.guess_udic(dic, data)[d]
        size = data.shape[d]
        label = str(udic.get("label") or "")
        axes.append(PpmAxis(_nucleus(label, float(udic["obs"])), size, float(left),
                            float(left - right) * size / (size - 1), float(udic["obs"])))
    return PeakSpectrum(data.astype(np.float32), tuple(axes), path, path.name)


def _nucleus(label: str, _mhz: float) -> str:
    """NMRPipe axes are named freely (HN, N15, 15N, CA); give the isotope."""
    upper = label.upper()
    for element, isotope in (("N15", "15N"), ("15N", "15N"), ("C13", "13C"),
                             ("13C", "13C"), ("H", "1H"), ("C", "13C"), ("N", "15N"),
                             ("F", "19F"), ("P", "31P")):
        if upper.startswith(element):
            return isotope
    return label


def _xeasy(path: Path) -> PeakSpectrum:
    parameters = {}
    with open(path.with_suffix(".param"), errors="replace") as handle:
        for line in handle:
            hit = re.match(r"(.*?)[ .]{2,}\s*(\S+)\s*$", line)
            if hit:
                parameters[hit[1].strip()] = hit[2]
    try:
        n = int(parameters["Number of dimensions"])

        def each(name):
            return [parameters[f"{name} in w{i + 1}"] for i in range(n)]
        sizes = [int(x) for x in each("Size of spectrum")]
        blocks = [int(x) for x in each("Submatrix size")]
        mhz = [float(x) for x in each("Spectrometer frequency")]
        left = [float(x) for x in each("Maximum chemical shift")]
        width = [float(x) for x in each("Spectral sweep width")]
        nuclei = [parameters.get(f"Identifier for dimension w{i + 1}", "")
                  for i in range(n)]
    except (KeyError, ValueError) as exc:
        raise PeakError(f"{path.with_suffix('.param').name}: {exc} is missing") from None
    if blocks != sizes:
        raise PeakError("XEASY spectra stored in submatrices are not supported")
    raw = np.fromfile(path, np.uint8).reshape(-1, 2).astype(np.float32)
    if len(raw) != np.prod(sizes):
        raise PeakError(f"{path.name} does not have the size its .param says")
    mantissa, exponent = raw[:, 0], raw[:, 1]
    root2 = np.float32(np.sqrt(2.0))
    values = np.where(exponent < 48, (mantissa + 615) * root2 ** exponent,
                      -(mantissa + 615) * root2 ** (95 - exponent)) / 721
    data = values.reshape(sizes[::-1])        # w1, the direct one, runs fastest
    order = list(range(n))[::-1]
    axes = tuple(PpmAxis(nuclei[d], sizes[d], left[d], width[d], mhz[d]) for d in order)
    return PeakSpectrum(data.astype(np.float32), axes, path, path.name)


def read_peak_spectrum(path) -> PeakSpectrum:
    """Any supported spectrum; PeakError says why when it cannot be read."""
    path = Path(path)
    if path.is_dir():
        found = _bruker(path)
    elif path.name in ("2rr", "3rrr"):
        found = _bruker(path.parent)
    elif path.suffix == ".16":
        found = _xeasy(path)
    elif path.is_file():
        try:
            found = _nmrpipe(path)
        except PeakError:
            raise
        except Exception as exc:
            raise PeakError(f"{path.name} is not an NMRPipe spectrum ({exc})") from None
    else:
        raise PeakError(f"{path} does not exist")
    if not np.isfinite(found.data).all():
        raise PeakError(f"{found.name} contains values that are not numbers")
    return found
