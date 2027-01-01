"""The trained weights of ARTINA's peak picking network, from its authors.

They are free for non-commercial use, but nmrtist.org does not allow passing
them on, so HelSpin has no copy. The user either lets HelSpin fetch them from
there, or chooses a file downloaded earlier. The authors' archive is 1.9 GB,
nearly all of it examples; only the 20 MB of one model are read from it, also
over the network.

WORKER-SAFE: no Qt.
"""

from __future__ import annotations

import io
import os
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..domain.artina_net import needed
from ..domain.peaks import PeakError

URL = ("https://nmrtist.org/static/public/publications/artina/models/"
       "ARTINA_peak_picking.zip")
# Five models were trained, each without a fifth of the 100 proteins. The
# authors' example uses the first.
MODEL = "model/fold_1.h5"
FILE = "artina_peak_picking.npz"
BLOCK = 1 << 20
Progress = Callable[[float], None]


class _Remote(io.RawIOBase):
    """A file on a web server, of which only the parts read are fetched."""

    def __init__(self, url: str, report: Callable[[int], None] | None = None):
        self._url, self._at, self._report = url, 0, report
        self._blocks: dict[int, bytes] = {}
        with self._open(urllib.request.Request(url, method="HEAD")) as reply:
            self.size = int(reply.headers.get("Content-Length") or 0)
        if not self.size:
            raise PeakError("nmrtist.org did not say how large the file is")

    @staticmethod
    def _open(request):
        try:
            return urllib.request.urlopen(request, timeout=30)
        except (urllib.error.URLError, OSError) as exc:
            raise PeakError(f"nmrtist.org could not be reached ({exc})") from None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._at = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._at,
                             io.SEEK_END: self.size}[whence]
        return self._at

    def _block(self, number: int) -> bytes:
        if number not in self._blocks:
            first = number * BLOCK
            last = min(first + BLOCK, self.size) - 1
            request = urllib.request.Request(
                self._url, headers={"Range": f"bytes={first}-{last}"})
            with self._open(request) as reply:
                if reply.status != 206:          # it would send all 1.9 GB
                    raise PeakError("nmrtist.org does not send parts of the file. "
                                    "Download it in a browser and choose the file.")
                try:
                    data = reply.read()
                except OSError as exc:
                    raise PeakError(f"the download was interrupted ({exc})") from None
            if len(data) != last - first + 1:
                raise PeakError("the download was interrupted")
            self._blocks = {k: v for k, v in self._blocks.items() if k >= number - 1}
            self._blocks[number] = data
            if self._report is not None:
                self._report(len(data))
        return self._blocks[number]

    def readinto(self, buffer) -> int:
        number, inside = divmod(self._at, BLOCK)
        if self._at >= self.size:
            return 0
        part = self._block(number)[inside:inside + len(buffer)]
        buffer[:len(part)] = part
        self._at += len(part)
        return len(part)


def _from_keras(handle) -> dict[str, np.ndarray]:
    try:
        import h5py
    except ImportError:
        raise PeakError("ARTINA's model file needs the Python package h5py: "
                        "pip install h5py") from None
    found: dict[str, np.ndarray] = {}

    def take(name, item):
        if isinstance(item, h5py.Dataset):
            layer, part = name.split("/")[-2:]
            found[f"{layer}/{part.split(':')[0]}"] = np.asarray(item, dtype=np.float32)
    try:
        with h5py.File(handle, "r") as model:
            model["model_weights"].visititems(take)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise PeakError(f"this is not a Keras model file ({exc})") from None
    return found


def _check(weights: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    shapes = needed()
    if {k: v.shape for k, v in weights.items()} != shapes:
        raise PeakError("this file holds another network, not ARTINA's peak picking "
                        "model (fold_1.h5 to fold_5.h5)")
    if not all(np.isfinite(v).all() for v in weights.values()):
        raise PeakError("the model file is damaged")
    return weights


def _from_zip(handle) -> dict[str, np.ndarray]:
    try:
        with zipfile.ZipFile(handle) as archive:
            names = archive.namelist()
            models = sorted(n for n in names if Path(n).name.startswith("fold_")
                            and n.endswith(".h5") and "__MACOSX" not in n)
            if not models:
                raise PeakError("there is no fold_1.h5 in this archive; "
                                "ARTINA_peak_picking.zip is the right one")
            name = MODEL if MODEL in models else models[0]
            return _from_keras(io.BytesIO(archive.read(name)))
    except (zipfile.BadZipFile, EOFError) as exc:
        raise PeakError(f"the archive cannot be read ({exc})") from None


def _store(folder: Path, weights: dict[str, np.ndarray]) -> Path:
    target = Path(folder) / FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")          # a crash leaves no half file
    with open(part, "wb") as handle:
        np.savez(handle, **_check(weights))
    os.replace(part, target)
    load.cache_clear()
    return target


def install_file(folder: Path, source: Path) -> Path:
    """Keep the weights of ARTINA_peak_picking.zip or of one of its .h5 files."""
    source = Path(source)
    with open(source, "rb") as handle:
        weights = (_from_zip(handle) if zipfile.is_zipfile(source)
                   else _from_keras(handle))
    return _store(folder, weights)


def download(folder: Path, progress: Progress | None = None, url: str = URL) -> Path:
    """Fetch the weights from nmrtist.org: about 20 MB."""
    got = 0

    def report(size: int) -> None:
        nonlocal got
        got += size
        if progress is not None:
            progress(min(0.99, got / 21e6))
    return _store(folder, _from_zip(io.BufferedReader(_Remote(url, report), BLOCK)))


def installed(folder: Path) -> bool:
    return (Path(folder) / FILE).is_file()


@lru_cache(maxsize=1)
def load(folder: Path) -> dict[str, np.ndarray]:
    try:
        with np.load(Path(folder) / FILE) as packed:
            return _check({name: packed[name] for name in packed.files})
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise PeakError(f"ARTINA's model cannot be read ({exc}). "
                        "Get it again.") from None


__all__ = ["URL", "download", "install_file", "installed", "load"]
