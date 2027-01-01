"""Reads a saved peak list onto the spectrum it belongs to."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..domain.peak_list import PeakList, PeakListError, from_json, from_xeasy
from .peak_spectrum import PpmAxis

READABLE = "Peak lists (*.peaks *.json);;All files (*)"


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
    found.spectrum = path.name
    return found
