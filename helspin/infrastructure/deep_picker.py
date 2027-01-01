"""DEEP Picker, run as a program of its own.

Li, Hansen, Yuan, Bruschweiler-Li, Bruschweiler, Nat. Commun. 12, 5229 (2021),
https://github.com/lidawei1975/deep. It is under GPL 3.0, which does not go
together with HelSpin's licence, so nothing of it is in HelSpin: when the user
asks for it, its source is fetched from its authors and compiled on the user's
computer. HelSpin hands it a spectrum file and reads the list it writes.

WORKER-SAFE: no Qt.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.peaks import PeakError, noise_level

# One fixed state of the source: what was tested is what gets compiled.
COMMIT = "93bd1e93394c4108db746a031ee0c444313ee48d"
SOURCE = f"https://codeload.github.com/lidawei1975/deep/tar.gz/{COMMIT}"
EIGEN = "https://gitlab.com/libeigen/eigen/-/archive/3.4.0/eigen-3.4.0.tar.gz"
SIZES = (13.3e6, 2.7e6)                          # of the two downloads, for the bar
CPP = ("main_peak_picking", "fid_2d", "spectrum_fwhh", "spectrum_pick", "fwhh_dnn",
       "dnn_picker", "clique", "dnn_base", "cubic_spline", "commandline", "jsoncpp",
       "fid_base")
C = ("kiss_fft", "ann_data", "erfcx", "err_fcts", "im_w_of_x", "w_of_z")
NAME = "deep_picker.exe" if sys.platform == "win32" else "deep_picker"
MODEL = "2"                     # for lines 4 to 12 points wide; better on HSQCs
Report = Callable[[float], None]
NO_COMPILER = ("DEEP Picker has to be compiled, and no C++ compiler was found. "
               + ("In Terminal, run: xcode-select --install   Then try again."
                  if sys.platform == "darwin" else
                  "Install one (g++ or clang++), or choose a compiled deep_picker."))


def _quiet(_part: float) -> None:
    return


def installed(folder: Path) -> bool:
    return (Path(folder) / NAME).is_file()


def _fetch(url: str, target: Path, report: Report) -> None:
    site = url.split("/")[2]
    try:
        with urllib.request.urlopen(url, timeout=30) as reply, open(target, "wb") as out:
            while block := reply.read(1 << 18):
                out.write(block)
                report(float(out.tell()))
    except (urllib.error.URLError, OSError) as exc:
        raise PeakError(f"{site} could not be reached ({exc})") from None


def _unpack(archive: Path, folder: Path, wanted: Callable[[str], bool]) -> None:
    """Regular files only, each inside ``folder``, without the top directory."""
    try:
        with tarfile.open(archive) as tar:
            for item in tar:
                name = item.name.partition("/")[2]
                if not item.isfile() or ".." in name.split("/") or not wanted(name):
                    continue
                target, source = folder / name, tar.extractfile(item)
                if source is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read())
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise PeakError(f"the download is damaged ({exc})") from None


def _call(command: Sequence[str], folder: Path, report: Report,
          part: float = 0.0) -> None:
    """Run a program, stopping it when the report says that nobody wants it."""
    with tempfile.TemporaryFile("w+") as said:
        try:
            process = subprocess.Popen(
                command, cwd=folder, stdin=subprocess.DEVNULL, stdout=said,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise PeakError(f"{Path(command[0]).name} does not start ({exc})") from None
        try:
            while process.poll() is None:
                report(part)
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if process.returncode:
            said.seek(0)
            why = said.read().strip()[-400:] or f"code {process.returncode}"
            raise PeakError(f"{Path(command[0]).name} failed: {why}")


def _compilers() -> tuple[str, str]:
    for plus, plain in (("clang++", "clang"), ("g++", "gcc"), ("c++", "cc")):
        found = shutil.which(plus), shutil.which(plain)
        if found[0] and found[1]:
            # a Mac without its developer tools has only stand-ins
            try:
                ok = subprocess.run([found[0], "--version"], capture_output=True,
                                    timeout=30).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                ok = False
            if ok:
                return found[0], found[1]
    raise PeakError(NO_COMPILER)


def build(source: Path, eigen: Path, target: Path, report: Report) -> None:
    """Compile the picker alone; their CMake file wants the whole suite, and a
    processor of Intel's kind."""
    plus, plain = _compilers()
    (source / "DeepConfig.h").write_text(
        "#define deep_picker_VERSION_MAJOR 1\n#define deep_picker_VERSION_MINOR 2\n")
    common = ["-O3", "-w", "-I.", f"-I{eigen}", "-c"]
    jobs = ([[plus, "-std=c++17", *common, f"{n}.cpp", "-o", f"{n}.o"] for n in CPP]
            + [[plain, *common, f"{n}.c", "-o", f"{n}.o"] for n in C])
    stopped, done = False, 0

    def watch(_part: float) -> None:
        if stopped:
            raise PeakError("stopped")
    with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1))) as pool:
        running = [pool.submit(_call, job, source, watch) for job in jobs]
        try:
            while done < len(jobs):
                done = sum(f.done() for f in running)
                report(done / len(jobs))
                failed = next((f.exception() for f in running
                               if f.done() and f.exception()), None)
                if failed is not None:
                    raise failed
                time.sleep(0.05)
        except BaseException:
            stopped = True
            for waiting in running:
                waiting.cancel()
            raise
    _call([plus, "-o", str(target), *(f"{n}.o" for n in CPP + C)], source, report, 1.0)


def install(folder: Path, report: Report | None = None) -> Path:
    """Fetch the source from its authors and compile it: about a minute."""
    tell = report or _quiet
    _compilers()                                    # before downloading for nothing
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="deep_picker_") as scratch:
        work = Path(scratch)
        before = 0.0
        for name, url, size in (("deep", SOURCE, SIZES[0]), ("eigen", EIGEN, SIZES[1])):
            def got(amount: float, before: float = before) -> None:
                tell(min(0.4, 0.4 * (before + amount) / sum(SIZES)))
            _fetch(url, work / f"{name}.tar.gz", got)
            before += size
        wanted = {f"{n}.cpp" for n in CPP} | {f"{n}.c" for n in C} | {"LICENSE.txt"}
        _unpack(work / "deep.tar.gz", work / "deep",
                lambda n: n in wanted or n.endswith(".h"))
        _unpack(work / "eigen.tar.gz", work / "eigen", lambda n: n.startswith("Eigen/"))
        missing = [n for n in wanted if not (work / "deep" / n).is_file()]
        if missing:
            raise PeakError(f"the download lacks {missing[0]}")
        build(work / "deep", work / "eigen", work / NAME,
              lambda part: tell(0.4 + 0.6 * part))
        shutil.copy(work / "deep" / "LICENSE.txt", folder / "deep_picker_LICENSE.txt")
        return _keep(work / NAME, folder)


def _keep(program: Path, folder: Path) -> Path:
    """Put the program in place once it has shown what it is."""
    try:
        said = subprocess.run([str(program), "-h", "yes"], capture_output=True, text=True,
                              timeout=60, cwd=folder, errors="replace").stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PeakError(f"this program does not run here ({exc})") from None
    if "DEEP Picker" not in said or "-model" not in said:
        raise PeakError("this is not the deep_picker program")
    part = folder / (NAME + ".part")
    shutil.copy(program, part)
    part.chmod(0o755)
    os.replace(part, folder / NAME)
    return folder / NAME


def install_file(folder: Path, source: Path) -> Path:
    """Use a deep_picker that the user has compiled."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    return _keep(Path(source).resolve(), Path(folder))


def _write_nmrpipe(path: Path, spectrum: Any) -> None:
    import nmrglue as ng

    about = ng.fileiobase.create_blank_udic(2)
    for d, axis in enumerate(spectrum.axes):
        # only the points of the answer are used, so any field will do
        mhz = axis.mhz or 100.0
        about[d].update(size=axis.size, complex=False, time=False, freq=True,
                        encoding="states" if d == 0 else "direct", sw=axis.width * mhz,
                        obs=mhz, car=float(axis.ppm(axis.size / 2)) * mhz,
                        label=("Y", "X")[d])
    ng.pipe.write(str(path), ng.pipe.create_dic(about),
                  spectrum.data.astype(np.float32), overwrite=True)


def _read_tab(path: Path) -> np.ndarray:
    """(n, 4): point in each dimension from 0, height, confidence."""
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        raise PeakError("DEEP Picker wrote no list") from None
    names = next((x.split()[1:] for x in lines if x.startswith("VARS")), [])
    try:
        where = [names.index(n) for n in ("Y_AXIS", "X_AXIS", "HEIGHT", "CONFIDENCE")]
        rows = [[float(x.split()[i]) for i in where] for x in lines
                if re.match(r"\s*\d", x)]
    except (ValueError, IndexError):
        raise PeakError("DEEP Picker's list cannot be read") from None
    out = np.array(rows, dtype=float).reshape(-1, 4)
    out[:, :2] -= 1
    return out[np.isfinite(out).all(axis=1)]


def find(folder: Path, spectrum: Any, min_snr: float,
         report: Report | None = None) -> np.ndarray:
    """What DEEP Picker finds, both signs: see ``_read_tab``."""
    if spectrum.ndim != 2:
        raise PeakError("DEEP Picker picks 2D spectra only. Use MR-Ai or ARTINA here.")
    noise = noise_level(spectrum.data)
    least = max(3.5, min_snr)
    with tempfile.TemporaryDirectory(prefix="deep_picker_") as scratch:
        work = Path(scratch)
        _write_nmrpipe(work / "spectrum.ft2", spectrum)
        _call([str(Path(folder) / NAME), "-in", "spectrum.ft2", "-out", "peaks.tab",
               "-model", MODEL, "-noise_level", f"{noise:.6e}",
               "-scale", f"{least:g}", "-scale2", "3", "-negative", "yes",
               "-scale_negative", f"{least:g}", "-scale2_negative", "3"],
              work, report or _quiet, 0.5)
        return _read_tab(work / "peaks.tab")


__all__ = ["find", "install", "install_file", "installed"]
