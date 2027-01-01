"""Saved peak lists: reading one, finding a spectrum's, remembering choices."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from ..domain.paths import split_procno
from ..domain.peak_list import (
    PeakList,
    PeakListError,
    Point,
    belongs,
    from_json,
    from_xeasy,
)
from .peak_spectrum import PpmAxis, axes_of_2d

READABLE = "Peak lists (*.peaks *.json);;All files (*)"
SUFFIXES = (".peaks", ".json")
MOST_FILES, MOST_BYTES = 40, 5_000_000


def read_peak_list(path, axes: Sequence[PpmAxis]) -> PeakList:
    """A .peaks (XEASY, CYANA) or HelSpin .json file, for these axes."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise PeakListError(f"could not read {path}: {exc}") from exc
    if path.suffix.lower() == ".json":
        found = from_json(text)
        if found.ndim != len(axes):
            raise PeakListError(f"a {found.ndim}D peak list cannot be used on a "
                                f"{len(axes)}D")
    else:
        found = from_xeasy(text, [a.nucleus for a in axes], [a.limits for a in axes])
    return found


def check_inside(peaks: PeakList, axes: Sequence[PpmAxis], name: str) -> None:
    limits = [(min(a.limits), max(a.limits)) for a in axes]
    if not any(all(low <= x <= high for (low, high), x in
                   zip(limits, p.ppm, strict=True)) for p in peaks.peaks):
        raise PeakListError(f"no peak of {name} lies on this spectrum")


def _lists_in(folder: Path) -> list[tuple[float, Path]]:
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                # "._name" is what a Mac leaves beside files on a network share
                if (entry.name.startswith(".")
                        or not entry.name.lower().endswith(SUFFIXES)):
                    continue
                stat = entry.stat()
                if entry.is_file() and stat.st_size <= MOST_BYTES:
                    found.append((stat.st_mtime, Path(entry.path)))
    except OSError:
        pass
    return found


def lists_in(folder: Path) -> list[Path]:
    """The peak lists lying in a folder, by name."""
    return sorted(file for _, file in _lists_in(folder))


def procno_folder(spectrum) -> Path | None:
    """Where TopSpin and Dynamics Center look for peaklist.xml."""
    expno, procno = split_procno(spectrum)
    folder = expno / "pdata" / str(procno)
    return folder if folder.is_dir() else None


def foreign_list(spectrum) -> Path | None:
    """The peaklist.xml of a spectrum when it is not as HelSpin wrote it."""
    folder = procno_folder(spectrum)
    file = folder / "peaklist.xml" if folder is not None else None
    if file is None or not file.exists():
        return None
    try:
        text = file.read_text(encoding="utf-8", errors="replace")[:3000]
    except OSError:
        return file
    changed = re.search(r'<PeakList modified="([^"]*)"', text)
    made = re.search(r'creator="HelSpin" date="([^"]*)"', text)
    return None if made and changed and made[1] == changed[1] else file


def save_for_bruker(spectrum, text: str) -> tuple[Path, Path | None]:
    """Write peaklist.xml beside the spectrum. Another program's list that was
    there is kept under another name; returns (file, that other file)."""
    folder = procno_folder(spectrum)
    if folder is None:
        raise PeakListError("only a Bruker spectrum has a place for peaklist.xml")
    file, kept = folder / "peaklist.xml", None
    try:
        if foreign_list(spectrum):
            n = 1
            while (kept := folder / f"peaklist_before_helspin_{n}.xml").exists():
                n += 1
            file.rename(kept)
        file.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise PeakListError(f"could not write {file}: {exc}") from exc
    return file, kept


def saved_lists(path, shape: Sequence[int], known: Iterable[Path] = ()
                ) -> tuple[tuple[PpmAxis, ...], list[tuple[Path, PeakList]]]:
    """A plotted Bruker 2D's axes and saved lists, newest first.

    Looked for in the sample's folder, where the name or the file itself must
    say which experiment it is, and in the experiment's own folders. ``known``
    are lists added before from anywhere. WORKER THREAD: may be a slow share.
    """
    axes = axes_of_2d(path, shape)
    expno, procno = split_procno(path)
    own = _lists_in(expno) + _lists_in(expno / "pdata" / str(procno))
    sure = {file for _, file in own} | set(known)
    for file in known:
        try:
            own.append((file.stat().st_mtime, file))
        except OSError:
            continue                            # gone, or its disk is not there
    found: list[tuple[Path, PeakList]] = []
    seen = set()
    for _, file in sorted([*own, *_lists_in(expno.parent)], reverse=True):
        if file in seen or len(found) == MOST_FILES:
            continue
        seen.add(file)
        try:
            peaks = read_peak_list(file, axes)
            check_inside(peaks, axes, file.name)
        except PeakListError:
            continue                            # some other program's file
        if file in sure or belongs(file.stem, peaks.spectrum, path):
            found.append((file, peaks))
    return axes, found


def _point_in(file: Path) -> Point | None:
    try:
        text = file.read_text(encoding="utf-8", errors="replace")
        if file.suffix.lower() == ".json":
            return from_json(text).point
    except (OSError, PeakListError):
        return None
    return next((Point.from_header(line[2:].strip()) for line in text.splitlines()
                 if line.startswith("# Point ")), None)


def series_in(folder: Path, spectrum) -> tuple[Point | None, Point | None]:
    """From the lists named 01_..., 02_... in a folder: the point of this
    spectrum (the latest file), and the one with the highest number."""
    numbered = []
    for when, file in _lists_in(folder):
        hit = re.match(r"(\d{2,3})_", file.name)
        if hit:
            numbered.append((int(hit[1]), when, file))
    if not numbered:
        return None, None
    own = [(when, file) for _, when, file in numbered if belongs(file.stem, "", spectrum)]
    number, _, last = max(numbered)
    return _point_in(max(own)[1]) if own else None, _point_in(last) or Point(number)


class ListMemory:
    """What was chosen for saved lists, kept in HelSpin's own folder.

    Per file: the spectrum it was added to, and ``visible``, ``colour``,
    ``removed`` where the user decided them.
    """

    MOST = 2000

    def __init__(self, file: Path):
        self._file = Path(file)
        self._known: dict[str, dict] = {}
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            self._known = {str(k): dict(v) for k, v in data["lists"].items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass                                # none yet, or damaged: start anew

    def of(self, file) -> dict:
        return self._known.get(str(file), {})

    def files_of(self, spectrum) -> list[Path]:
        return [Path(f) for f, x in self._known.items()
                if x.get("spectrum") == str(spectrum) and not x.get("removed")]

    def note(self, file, **what) -> None:
        """Add to what is known of a file; None forgets a point."""
        now = {k: v for k, v in {**self._known.pop(str(file), {}), **what}.items()
               if v is not None}
        self._known[str(file)] = now            # the latest last
        for old in list(self._known)[:-self.MOST]:
            del self._known[old]
        part = self._file.with_suffix(".part")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps({"lists": self._known}, indent=1),
                            encoding="utf-8")
            os.replace(part, self._file)
        except OSError:
            pass                                # only convenience is lost
