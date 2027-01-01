"""One spectrum's peak picking session: find, judge, correct by hand.

The slow part (networks, measurements) runs once and gives candidates; the
cut-off and every correction after that are instant.

WORKER-SAFE: no Qt.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.peak_list import AUTO, HAND, Peak, PeakList
from ..domain.peak_ranker import Ranker
from ..domain.peaks import (
    Candidates,
    PeakError,
    find_candidates,
    local_maxima,
    noise_level,
    refine,
)

RESOURCES = Path(__file__).resolve().parent.parent / "resources" / "mrai"
DEFAULT_CUT = 0.35
MIN_SNR = 4.0                 # MR-Ai looks at nothing lower
MR_AI, SIMPLE = "mrai", "simple"
SNAP_WIDTHS = 0.75            # a click this close to a candidate means it


@lru_cache(maxsize=1)
def network_weights() -> dict[str, np.ndarray]:
    """The P3 networks, read once."""
    with np.load(RESOURCES / "p3.npz") as packed:
        return {name: packed[name] for name in packed.files}


@lru_cache(maxsize=1)
def shipped_rankers() -> dict[int, Ranker]:
    data = json.loads((RESOURCES / "ranker.json").read_text())
    return {int(n): Ranker.from_dict(d) for n, d in data.items()}


@dataclass
class Settings:
    method: str = MR_AI
    cut: float = DEFAULT_CUT                  # MR-Ai: least score kept
    min_snr: float = 5.0                      # both: least height / noise
    signs: str = "positive"                       # positive, negative, both
    # ppm ranges left out, per dimension: [(dimension, high, low), ...]
    excluded: tuple[tuple[int, float, float], ...] = ()


@dataclass
class Session:
    """Candidates of one spectrum plus the corrections made to them."""

    spectrum: Any                             # infrastructure PeakSpectrum
    candidates: Candidates
    settings: Settings
    ranker: Ranker | None
    method: str
    floor: float                              # height / noise candidates begin at
    removed: set[int] = field(default_factory=set)     # candidate numbers
    kept: set[int] = field(default_factory=set)        # kept whatever the score
    added: list[Peak] = field(default_factory=list)    # no candidate there
    labels: dict[int, str] = field(default_factory=dict)
    unsaved: bool = False                     # corrected since last written out
    _history: list[Any] = field(default_factory=list)
    _added_ident: int = 0

    # Candidate i is peak number i + 1 for good, whatever the cut-off shows;
    # peaks added where there is no candidate are numbered after them.

    def __post_init__(self) -> None:
        self._added_ident = len(self.candidates.at) + 1
        self._ppm = np.column_stack([
            axis.ppm(self.candidates.points[:, d])
            for d, axis in enumerate(self.spectrum.axes)])
        self.rescore(self.ranker)

    def rescore(self, ranker: Ranker | None) -> None:
        self.ranker = ranker
        if ranker is None:
            self.scores = np.full(len(self.candidates.at), np.nan)
        else:
            self.scores = ranker.probability(self.candidates.features)

    @property
    def noise(self) -> float:
        return self.candidates.noise

    @property
    def scale(self) -> np.ndarray:
        """Typical peak width per dimension in ppm: the ruler for 'close'."""
        return np.array([w * a.width / a.size for w, a in
                         zip(self.candidates.widths, self.spectrum.axes, strict=True)])

    def shown(self) -> np.ndarray:
        """Which candidates are peaks now."""
        c, s = self.candidates, self.settings
        ok: np.ndarray = np.abs(c.heights) >= s.min_snr * c.noise
        if self.method == MR_AI:
            ok &= self.scores >= s.cut
        if s.signs != "both":
            ok &= (c.heights > 0) == (s.signs == "positive")
        for d, high, low in s.excluded:
            ok &= ~((self._ppm[:, d] <= max(high, low))
                    & (self._ppm[:, d] >= min(high, low)))
        ok[list(self.kept)] = True
        ok[list(self.removed)] = False
        return ok

    def peaks(self) -> PeakList:
        found = []
        for i in map(int, np.flatnonzero(self.shown())):
            found.append(Peak(i + 1, tuple(float(x) for x in self._ppm[i]),
                              float(self.candidates.heights[i]), float(self.scores[i]),
                              HAND if i in self.kept else AUTO,
                              self.labels.get(i + 1, "")))
        for p in self.added:
            p.label = self.labels.get(p.ident, "")
            found.append(p)
        return PeakList(tuple(a.nucleus for a in self.spectrum.axes), found,
                        self.noise, str(self.spectrum.path))

    # -- corrections, each undoable ---------------------------------------

    def _remember(self) -> None:
        self.unsaved = True
        self._history.append((set(self.removed), set(self.kept), list(self.added),
                              dict(self.labels)))

    def undo(self) -> bool:
        if not self._history:
            return False
        self.removed, self.kept, self.added, self.labels = self._history.pop()
        self.unsaved = True
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    @property
    def corrections(self) -> int:
        return len(self.removed) + len(self.kept) + len(self.added)

    def remove(self, idents: Iterable[int]) -> None:
        self._remember()
        for ident in idents:
            i = ident - 1
            if i < len(self.candidates.at):
                self.removed.add(i)
                self.kept.discard(i)
            else:
                self.added = [p for p in self.added if p.ident != ident]

    def add(self, ppm: Sequence[float]) -> int:
        """Add the peak at a position; returns its number.

        The nearest candidate not yet shown is taken when there is one within
        most of a peak width, otherwise the top of the nearest hill, otherwise
        exactly the point clicked (a shoulder the picker never saw).
        """
        self._remember()
        at = np.asarray(ppm, dtype=float)
        far = np.sqrt((((self._ppm - at) / self.scale) ** 2).sum(axis=1))
        far[self.shown()] = np.inf
        i = int(np.argmin(far)) if len(far) else -1
        if i >= 0 and far[i] <= SNAP_WIDTHS:
            self.removed.discard(i)
            self.kept.add(i)
            return i + 1
        point = np.array([float(a.point(x)) for a, x in
                          zip(self.spectrum.axes, at, strict=True)])
        point = self._climb(point)
        place = tuple(np.clip(np.round(point).astype(int), 0,
                              np.array(self.spectrum.data.shape) - 1))
        ident = self._added_ident
        self._added_ident += 1
        self.added.append(Peak(
            ident, tuple(float(a.ppm(x)) for a, x in
                         zip(self.spectrum.axes, point, strict=True)),
            float(self.spectrum.data[place]), math.nan, HAND))
        return ident

    def _climb(self, point: np.ndarray) -> np.ndarray:
        """A maximum within half a width of the click that is not a peak yet."""
        data = self.spectrum.data
        reach = np.maximum(1, np.round(self.candidates.widths * 0.5).astype(int))
        middle = np.round(point).astype(int)
        low = np.maximum(middle - reach, 0)
        high = np.minimum(middle + reach + 1, data.shape)
        if (low >= high).any():
            return point
        box = np.abs(data[tuple(slice(a, b) for a, b in zip(low, high, strict=True))])
        top = np.array(np.unravel_index(int(np.argmax(box)), box.shape)) + low
        edge = ((top == low) & (low > 0)) | ((top == high - 1) & (high < data.shape))
        if edge.any():                       # still rising: another peak's side
            return point
        fine: np.ndarray = refine(np.abs(data), top[None])[0]
        taken = [p.ppm for p in self.peaks().peaks]
        here = np.array([float(a.ppm(x)) for a, x in
                         zip(self.spectrum.axes, fine, strict=True)])
        if taken and (np.sqrt((((np.array(taken) - here) / self.scale) ** 2)
                              .sum(axis=1)) < 0.3).any():
            return point
        return fine

    def set_label(self, ident: int, text: str) -> None:
        if self.labels.get(ident, "") != text:
            self._remember()
            self.labels[ident] = text

    def truth(self) -> tuple[np.ndarray, np.ndarray]:
        """(features, is a peak) of every candidate, as corrected.

        Candidates outside what was looked at (excluded ranges, the other
        sign, below the height limit) are left out: nobody judged them.
        """
        c, s = self.candidates, self.settings
        judged = np.abs(c.heights) >= s.min_snr * c.noise
        if s.signs != "both":
            judged &= (c.heights > 0) == (s.signs == "positive")
        for d, high, low in s.excluded:
            judged &= ~((self._ppm[:, d] <= max(high, low))
                        & (self._ppm[:, d] >= min(high, low)))
        judged[list(self.kept | self.removed)] = True
        return c.features[judged], self.shown()[judged]


def start(spectrum: Any, settings: Settings, ranker: Ranker | None = None,
          progress: Callable[[float], None] | None = None) -> Session:
    """Pick a spectrum from the beginning."""
    data = spectrum.data
    if settings.method == MR_AI:
        candidates = find_candidates(data, network_weights(), min_snr=MIN_SNR,
                                     progress=progress)
        ranker = ranker or shipped_rankers()[data.ndim]
        # Surest first: the peaks shown are then numbers 1, 2, 3 ..., and a
        # lower cut-off adds higher numbers without changing these.
        order = np.argsort(-ranker.probability(candidates.features), kind="stable")
        candidates = replace(candidates, **{
            name: getattr(candidates, name)[order]
            for name in ("points", "at", "heights", "probability", "features")})
        return Session(spectrum, candidates, settings, ranker, MR_AI,
                       MIN_SNR)
    return Session(spectrum, _simple_candidates(data, settings), settings, None, SIMPLE,
                   max(2.0, settings.min_snr))


def _simple_candidates(data: np.ndarray, settings: Settings) -> Candidates:
    """Plain local maxima above the noise: no network, no judgement."""
    from ..domain.peaks import FEATURES, typical_widths

    noise = noise_level(data)
    size = np.abs(data)
    at = local_maxima(size, max(2.0, settings.min_snr) * noise)
    if not len(at):
        raise PeakError(f"nothing stands {settings.min_snr:g} times above the noise")
    if len(at) > 50_000:
        raise PeakError(f"{len(at)} maxima: raise the least height / noise")
    heights = data[tuple(at.T)]
    order = np.argsort(-np.abs(heights), kind="stable")
    at, heights = at[order], heights[order]
    return Candidates(points=refine(size, at), at=at, heights=heights,
                      probability=np.full(len(at), np.nan, dtype=np.float32),
                      features=np.zeros((len(at), len(FEATURES)), dtype=np.float32),
                      noise=noise, widths=typical_widths(data, at))


__all__ = ["MR_AI", "SIMPLE", "Session", "Settings", "start"]
