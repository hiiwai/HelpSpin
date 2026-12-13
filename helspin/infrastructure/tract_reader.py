"""Read a Bruker TRACT experiment: acqus + ser + vd list.

The standalone tract_core reader, with the failure cases turned into
TractError messages instead of KeyError/IndexError tracebacks, and one fix:
a ``ser`` still being written (acquisition running) ends in a partial FID,
which the standalone reader could misalign by switching to unpadded records.
Records are now taken as TopSpin writes them (padded to 1024 bytes) whenever
TD makes padding necessary, and a trailing partial record is dropped with a
note.

WORKER-SAFE: plain file reads and numpy, no Qt.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..domain.paths import split_procno
from ..domain.tract import TractError, parse_vd_text

MIN_PAIRS = 3          # a two-parameter decay fit needs at least three delays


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


def read_vd_file(path: Path) -> np.ndarray:
    raw = Path(path).read_bytes()
    for encoding in ("utf-8", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:                                                 # pragma: no cover
        raise TractError(f"cannot decode vd list {path}")
    return parse_vd_text(text, str(path))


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
class TractData:
    folder: Path
    acqus: dict
    fids: np.ndarray            # (2 * n_pairs, n_complex) complex
    sw_hz: float
    bf1: float                  # MHz
    o1: float                   # Hz
    grpdly: float               # points (from acqus; 0 when absent)
    delays: np.ndarray          # s, one per alpha/beta pair
    vd_file: Path | None
    pulprog: str
    temperature: float
    messages: list = field(default_factory=list)

    @property
    def n_pairs(self) -> int:
        return len(self.delays)


def _float(acqus: dict, key: str) -> float:
    try:
        value = float(acqus[key])
    except KeyError:
        raise TractError(f"acqus has no {key}") from None
    except (TypeError, ValueError):
        raise TractError(f"acqus {key} is not a number: {acqus[key]!r}") from None
    if not math.isfinite(value):
        raise TractError(f"acqus {key} is not finite")
    return value


def expno_of(path) -> Path:
    """The experiment folder for an expno or a procno path."""
    expno, _ = split_procno(Path(path))
    return Path(expno)


def load_tract(folder, vd_file=None) -> TractData:
    """Read acqus, ser and the vd list. Raises TractError with the reason."""
    folder = expno_of(folder)
    if not (folder / "acqus").is_file():
        raise TractError(f"no acqus in {folder}")
    acqus = read_jcamp(folder / "acqus")
    ser = folder / "ser"
    if not ser.is_file():
        raise TractError(f"no 'ser' file in {folder} (a pseudo-2D is needed)")
    td = int(_float(acqus, "TD"))
    if td < 4 or td % 2:
        raise TractError(f"acqus TD = {td} is not a usable complex point count")
    sw_hz, bf1, o1 = _float(acqus, "SW_h"), _float(acqus, "BF1"), _float(acqus, "O1")
    if sw_hz <= 0 or bf1 <= 0:
        raise TractError(f"acqus SW_h = {sw_hz}, BF1 = {bf1}: cannot build a ppm axis")
    try:
        dtypa = int(float(acqus.get("DTYPA", 0)))
        bytorda = int(float(acqus.get("BYTORDA", 0)))
    except (TypeError, ValueError):
        raise TractError("acqus DTYPA/BYTORDA are not numbers") from None
    endian = ">" if bytorda == 1 else "<"
    kind = {2: "f8", 1: "f4"}.get(dtypa, "i4")
    dtype = np.dtype(endian + kind)
    raw = np.fromfile(ser, dtype=dtype)

    messages: list[str] = []
    # Each FID record is padded to a multiple of 1024 bytes.
    padded = math.ceil(td * dtype.itemsize / 1024) * 1024 // dtype.itemsize
    if raw.size % padded == 0:
        block = padded
    elif raw.size % td == 0:
        block = td                      # written without padding
    else:
        block = padded
        messages.append("ser ends in an incomplete FID (acquisition still running?); "
                        "it was ignored.")
    n_fid = raw.size // block
    if n_fid == 0:
        raise TractError(f"{ser} holds no complete FID yet")
    data = raw[: n_fid * block].reshape(n_fid, block)[:, :td].astype(np.float64)
    fids = data[:, 0::2] + 1j * data[:, 1::2]

    try:
        grpdly = float(acqus.get("GRPDLY", -1))
    except (TypeError, ValueError):
        grpdly = -1.0
    if not grpdly > 0:
        grpdly = 0.0
        messages.append("GRPDLY not found in acqus: set the group delay by hand.")

    vd_path = Path(vd_file) if vd_file else find_vd_file(folder, acqus)
    if vd_path is None:
        raise TractError("no vd list found (expected 'vdlist' or lists/vd/*). "
                         "Choose it with 'vd list…'.")
    if not vd_path.is_file():
        raise TractError(f"vd list {vd_path} does not exist")
    delays = read_vd_file(vd_path)
    n_pairs = n_fid // 2
    if n_fid % 2:
        messages.append(f"Odd number of FIDs ({n_fid}); last FID ignored.")
    if len(delays) != n_pairs:
        messages.append(f"{len(delays)} delays in list but {n_pairs} alpha/beta pairs "
                        f"acquired; using the first {min(len(delays), n_pairs)}.")
    n = min(len(delays), n_pairs)
    if n < MIN_PAIRS:
        raise TractError(f"only {n} alpha/beta pair(s) usable; at least {MIN_PAIRS} "
                         f"delays are needed for a decay fit")
    delays = delays[:n]
    fids = fids[: 2 * n]

    try:
        temperature = float(acqus.get("TE", float("nan")))
    except (TypeError, ValueError):
        temperature = float("nan")
    return TractData(folder=folder, acqus=acqus, fids=fids, sw_hz=sw_hz, bf1=bf1,
                     o1=o1, grpdly=grpdly, delays=delays, vd_file=vd_path,
                     pulprog=str(acqus.get("PULPROG", "")),
                     temperature=temperature, messages=messages)
