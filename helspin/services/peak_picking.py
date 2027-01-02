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

from ..domain import artina_net
from ..domain.peak_list import (
    ADAPTED,
    AUTO,
    HAND,
    LIST,
    Peak,
    PeakList,
    PeakListError,
    Point,
)
from ..domain.peak_ranker import Ranker, automatic_cut
from ..domain.peaks import (
    FEATURES,
    Candidates,
    PeakError,
    find_candidates,
    local_maxima,
    noise_level,
    refine,
    typical_widths,
)
from .peak_adapt import SAME_TOP, adapt, height_ratio, weights

MOST_TOPS = 6000
RESOURCES = Path(__file__).resolve().parent.parent / "resources" / "mrai"
MIN_SNR = 4.0                 # MR-Ai looks at nothing lower
USUAL_SNR = 5.0
MR_AI, ARTINA, DEEP, SIMPLE = "mrai", "artina", "deep", "simple"
FROM_LIST = "list"            # started from a peak list, nothing picked
NAMES = {MR_AI: "MR-Ai", ARTINA: "ARTINA", DEEP: "DEEP Picker", SIMPLE: "All maxima",
         FROM_LIST: "From a list"}
JUDGED = (MR_AI, ARTINA, DEEP)      # methods that give every candidate a score
TOP_WIDTHS = 3.0              # np looks for a top no further away than this
SNAP_WIDTHS = 0.75            # a click this close to a candidate means it
# ppm per point of the picture ARTINA's network looks at. The authors give no
# numbers; these gave the best agreement with expert lists (HANDOFF.md).
ARTINA_STEPS = {"13C": 0.05, "15N": 0.05, "1H": 0.05}
ARTINA_DIRECT = 0.007
ARTINA_CUT = 0.9              # it is sure of too much: 0.5 keeps more noise
# DEEP Picker is nearly as confident of noise as of peaks, so the height counts
# too: a peak this many times above the noise gets half its confidence.
DEEP_HALF = 15.0
DOUBT = 6.0                   # odds this many times below the cut: still doubtful
ARTINA_MOST = 4000            # the strongest maxima; each takes about 10 ms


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
    cut: float | None = None                  # MR-Ai: least score kept; None: found
    min_snr: float = USUAL_SNR                      # both: least height / noise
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
    moved: dict[int, tuple[float, ...]] = field(default_factory=dict)   # number: ppm
    labels: dict[int, str] = field(default_factory=dict)
    unsaved: bool = False                     # corrected since last written out
    # scores that came with the candidates, where no ranker makes them
    given: np.ndarray | None = None
    left_out: int = 0                         # weaker maxima that were not judged
    point: Point | None = None                # its place in a series, once saved so
    adapted: set[int] = field(default_factory=set)     # of moved: not by hand
    check: dict[int, str] = field(default_factory=dict)     # peak: why to look at it
    # signed heights the peaks came with, in the spectrum of their list
    heights: dict[int, float] = field(default_factory=dict)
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
        if self.given is not None:
            self.scores = self.given
        elif ranker is None:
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

    def _considered(self) -> np.ndarray:
        """Candidates the settings allow, whatever their score."""
        c, s = self.candidates, self.settings
        ok: np.ndarray = np.abs(c.heights) >= s.min_snr * c.noise
        if s.signs != "both":
            ok &= (c.heights > 0) == (s.signs == "positive")
        for d, high, low in s.excluded:
            ok &= ~((self._ppm[:, d] <= max(high, low))
                    & (self._ppm[:, d] >= min(high, low)))
        return ok

    @property
    def cut(self) -> float:
        """The least score in use: the one set by hand, or this spectrum's own."""
        if self.settings.cut is not None:
            return self.settings.cut
        if self.method == ARTINA:
            return ARTINA_CUT
        # from all that could be a peak, so that the other settings don't move it
        c = self.candidates
        return automatic_cut(self.scores[np.abs(c.heights) >= USUAL_SNR * c.noise])

    def shown(self) -> np.ndarray:
        """Which candidates are peaks now."""
        ok = self._considered()
        if self.method in JUDGED:
            ok &= self.scores >= self.cut
        ok[list(self.kept)] = True
        ok[list(self.removed)] = False
        return ok

    def doubtful(self) -> np.ndarray:
        """Candidates left out by their score alone, and only just."""
        if self.method not in JUDGED or not len(self.candidates.at):
            return np.zeros(0, dtype=int)
        ok = self._considered() & ~self.shown()
        ok[list(self.removed)] = False
        # the score whose odds are DOUBT times smaller than those of the cut
        odds = self.cut / max(1 - self.cut, 1e-9) / DOUBT
        ok &= self.scores >= odds / (1 + odds)
        return np.flatnonzero(ok)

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
        found = [replace(p, ppm=self.moved[p.ident],
                         origin=ADAPTED if p.ident in self.adapted else HAND,
                         height=self._height(self.moved[p.ident]))
                 if p.ident in self.moved else p for p in found]
        return PeakList(tuple(a.nucleus for a in self.spectrum.axes), found,
                        self.noise, str(self.spectrum.path),
                        self.spectrum.pulse_program,
                        tuple(a.mhz for a in self.spectrum.axes), self.point)

    # -- corrections, each undoable ---------------------------------------

    def _remember(self) -> None:
        self.unsaved = True
        self._history.append((set(self.removed), set(self.kept), list(self.added),
                              dict(self.labels), dict(self.moved),
                              set(self.adapted), dict(self.check)))

    def undo(self) -> bool:
        if not self._history:
            return False
        (self.removed, self.kept, self.added, self.labels,
         self.moved, self.adapted, self.check) = self._history.pop()
        self.unsaved = True
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    @property
    def corrections(self) -> int:
        by_hand = ({i + 1 for i in self.kept} | set(self.moved)
                   | {p.ident for p in self.added if p.origin == HAND})
        return len(self.removed) + len(by_hand - self.adapted)

    def remove(self, idents: Iterable[int]) -> None:
        self._remember()
        for ident in idents:
            self.moved.pop(ident, None)
            self.check.pop(ident, None)
            i = ident - 1
            if i < len(self.candidates.at):
                self.removed.add(i)
                self.kept.discard(i)
            else:
                self.added = [p for p in self.added if p.ident != ident]

    def _height(self, ppm: Sequence[float]) -> float:
        place = [int(np.clip(round(float(a.point(x))), 0, a.size - 1))
                 for a, x in zip(self.spectrum.axes, ppm, strict=True)]
        return float(self.spectrum.data[tuple(place)])

    def move(self, ident: int, ppm: Sequence[float]) -> None:
        """Put a peak exactly there; its number and label stay."""
        self._remember()
        self._put({ident: ppm})

    def _put(self, new: dict[int, Sequence[float]]) -> None:
        for ident, ppm in new.items():
            self.moved[ident] = tuple(float(x) for x in ppm)
            self.adapted.discard(ident)
            self.check.pop(ident, None)                    # somebody looked at it
            if ident <= len(self.candidates.at):         # stays, whatever the score
                self.kept.add(ident - 1)

    def looked_at(self, idents: Iterable[int]) -> None:
        """Right where they are: no longer marked for checking."""
        done = set(idents) & self.check.keys()
        if done:
            self._remember()
            for ident in done:
                del self.check[ident]

    def adapt(self, idents: Iterable[int], reach: float,
              further: bool = False) -> dict[str, int]:
        """Put these peaks on tops within ``reach`` (ppm of 1H), all at once.

        ``further``: peaks that were pointed at. One with no top in reach looks
        further away, see ``peak_adapt``.

        One undo step. Returns how many were "moved", left "gone" and are to
        "check" (the gone ones included).
        """
        shown = {p.ident: p for p in self.peaks().peaks}
        mine = [i for i in shown if i in set(idents)]
        if not mine:
            return {"moved": 0, "gone": 0, "check": 0}
        tops, size = self._tops()
        # From the whole list: a few peaks in a box, moved all of them, would be
        # measured against the strongest tops of the spectrum.
        came = [i for i in shown if i in self.heights]
        ratio = height_ratio(
            np.array([shown[i].ppm for i in came]).reshape(-1, tops.shape[1]),
            np.array([self.heights[i] for i in came]), tops, size, self.scale)
        others = np.array([p.ppm for i, p in shown.items() if i not in set(mine)])
        if len(others) and len(tops):
            near = np.linalg.norm((tops[:, None] - others[None]) / self.scale, axis=2)
            free = near.min(axis=1) > SAME_TOP
            tops, size = tops[free], size[free]
        at = np.array([shown[i].ppm for i in mine])
        known = np.array([self._expected(i, ratio) for i in mine])
        nuclei = [a.nucleus for a in self.spectrum.axes]
        if self.settings.signs == "positive" and not (known < 0).any():
            tops, size = tops[size > 0], size[size > 0]
        by_hand = [i in self.moved and i not in self.adapted for i in mine]
        answer = adapt(at, known, tops, size, reach, weights(nuclei), self.scale,
                       further, by_hand)
        self._remember()
        count = {"moved": 0, "gone": 0, "check": 0}
        for ident, place, (top, why) in zip(mine, at, answer, strict=True):
            self.check.pop(ident, None)
            if top >= 0:
                if (np.abs(tops[top] - place) > 0.05 * self.scale).any():
                    count["moved"] += 1
                # one put there by hand and already on its top stays "by hand"
                if ident not in self.moved or (tops[top] != place).any():
                    self._put({ident: tops[top]})
                    self.adapted.add(ident)
            else:
                count["gone"] += 1
            if why:
                self.check[ident] = why
                count["check"] += 1
        return count

    def _expected(self, ident: int, ratio: float) -> float:
        """Signed height a peak should have on its top in this spectrum."""
        if ident in self.heights:
            return ratio * self.heights[ident]
        if ident <= len(self.candidates.at):
            return float(self.candidates.heights[ident - 1])
        return math.nan

    def _tops(self) -> tuple[np.ndarray, np.ndarray]:
        """(ppm, signed height) of every top above the least height / noise."""
        data = self.spectrum.data
        at = local_maxima(np.abs(data), max(2.0, self.settings.min_snr) * self.noise)
        if len(at) > MOST_TOPS:
            raise PeakError(f"{len(at)} tops: raise Height / noise first")
        fine = refine(np.abs(data), at) if len(at) else np.zeros((0, data.ndim))
        tops = np.column_stack([a.ppm(fine[:, d])
                                for d, a in enumerate(self.spectrum.axes)])
        size = data[tuple(at.T)]
        # a ripple on a peak's side is no top of its own
        keep = np.ones(len(at), dtype=bool)
        for i in range(len(at)):
            beside = np.linalg.norm((tops - tops[i]) / self.scale, axis=1) < SNAP_WIDTHS
            keep[i] = abs(size[i]) >= np.abs(size[beside]).max()
        return tops[keep], size[keep]

    def to_top(self, idents: Iterable[int]) -> list[int]:
        """np: put peaks on the nearest top; returns those that changed place.

        One undo step for all. A peak stays where it is when it is on a top
        already, or when no top without a peak of its own is close.
        """
        shown = {p.ident: np.array(p.ppm) for p in self.peaks().peaks}
        new = {}
        for ident in sorted(set(idents) & shown.keys()):
            others = [at for i, at in shown.items() if i != ident]
            top = self._nearest_top(shown[ident], np.array(others),
                                    self._is_negative(ident, tuple(shown[ident])))
            if top is not None and (np.abs(top - shown[ident]) > 0.05 * self.scale).any():
                new[ident] = shown[ident] = top
        if new:
            self._remember()
            self._put(new)
        return list(new)

    def _is_negative(self, ident: int, ppm: Sequence[float]) -> bool:
        if ident <= len(self.candidates.at):       # wherever it has been moved to
            return bool(self.candidates.heights[ident - 1] < 0)
        if ident in self.heights:
            return self.heights[ident] < 0
        return self._height(ppm) < -self.floor * self.noise

    def _nearest_top(self, ppm: np.ndarray, others: np.ndarray,
                     negative: bool) -> np.ndarray | None:
        data, axes = self.spectrum.data, self.spectrum.axes
        widths = np.asarray(self.candidates.widths, dtype=float)
        at = np.array([float(a.point(x)) for a, x in zip(axes, ppm, strict=True)])
        reach = np.ceil(widths * TOP_WIDTHS).astype(int) + 1
        middle = np.round(at).astype(int)
        low = np.maximum(middle - reach, 0)
        high = np.minimum(middle + reach + 1, data.shape)
        if (high - low < 3).any():
            return None
        box = data[tuple(slice(a, b) for a, b in zip(low, high, strict=True))]
        size = np.maximum(-box if negative else box, 0)
        tops = local_maxima(size, self.floor * self.noise)
        # the rim of the box is no top: it may rise further outside
        edge = ((tops == 0) & (low > 0)) | ((tops == np.array(box.shape) - 1)
                                            & (high < data.shape))
        tops = tops[~edge.any(axis=1)]
        if not len(tops):
            return None
        strength = size[tuple(tops.T)]
        fine = refine(size, tops) + low
        found = np.column_stack([a.ppm(fine[:, d]) for d, a in enumerate(axes)])
        for i in np.argsort(np.linalg.norm((fine - at) / widths, axis=1)):
            if np.linalg.norm((fine[i] - at) / widths) > TOP_WIDTHS:
                break
            # a ripple on a peak's side: the peak itself is meant
            beside = np.linalg.norm((fine - fine[i]) / widths, axis=1) < SNAP_WIDTHS
            best = int(np.argmax(np.where(beside, strength, 0)))
            if not len(others) or (np.linalg.norm(
                    (others - found[best]) / self.scale, axis=1) > 0.3).all():
                top: np.ndarray = found[best]
                return top
        return None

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
        judged = self._considered()
        judged[list(self.kept | self.removed)] = True
        for ident, ppm in self.moved.items():
            # moved off its candidate: that place is no peak, nor surely none
            i = ident - 1
            if i < len(judged) and np.linalg.norm(
                    (self._ppm[i] - ppm) / self.scale) > SNAP_WIDTHS / 2:
                judged[i] = False
        return self.candidates.features[judged], self.shown()[judged]


def start_from(spectrum: Any, peaks: PeakList, settings: Settings) -> Session:
    """A list, of this spectrum or of another one of the series, to go on with:
    same numbers and labels, at the places it gives."""
    if peaks.ndim != spectrum.data.ndim:
        raise PeakListError(f"a {peaks.ndim}D peak list cannot be used on a "
                            f"{spectrum.data.ndim}D")
    found = _simple_candidates(spectrum.data, settings)        # for noise and widths
    none = replace(found, **{name: getattr(found, name)[:0] for name in
                             ("points", "at", "heights", "probability", "features")})
    session = Session(spectrum, none, settings, None, FROM_LIST,
                      max(2.0, settings.min_snr))
    session.added = [replace(p, height=session._height(p.ppm), origin=LIST)
                     for p in peaks.peaks]
    session.labels = {p.ident: p.label for p in peaks.peaks if p.label}
    session.heights = {p.ident: p.height for p in peaks.peaks if p.height}
    session._added_ident = peaks.next_ident()
    return session


def start(spectrum: Any, settings: Settings, ranker: Ranker | None = None,
          progress: Callable[[float], None] | None = None,
          artina: artina_net.Weights | None = None,
          deep: np.ndarray | None = None) -> Session:
    """Pick a spectrum from the beginning.

    ``artina``: the weights for ARTINA. ``deep``: what DEEP Picker found, a row
    per peak: point in each dimension, height, confidence.
    """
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
    if settings.method == ARTINA:
        return _with_artina(spectrum, settings, artina, progress)
    if settings.method == DEEP:
        return _with_deep_picker(spectrum, settings, deep)
    return Session(spectrum, _simple_candidates(data, settings), settings, None, SIMPLE,
                   max(2.0, settings.min_snr))


def _with_artina(spectrum: Any, settings: Settings, weights: artina_net.Weights | None,
                 progress: Callable[[float], None] | None) -> Session:
    """Every maximum, judged by ARTINA's network as its authors use it."""
    if weights is None:
        raise PeakError("ARTINA's trained model is not installed")
    planes, steps = artina_planes(spectrum.axes)
    candidates = _simple_candidates(spectrum.data, settings)       # strongest first
    found = len(candidates.at)
    answers = []
    for i, axis in enumerate(planes):
        def report(part: float, i: int = i) -> None:
            if progress is not None:
                progress((i + part) / len(planes))
        answers.append(artina_net.log_odds(spectrum.data, candidates.at[:ARTINA_MOST],
                                           steps, axis, weights, report))
    scores = 1 / (1 + np.exp(-np.clip(np.mean(answers, axis=0), -60, 60)))
    order = np.argsort(-scores, kind="stable")        # surest first, as for MR-Ai
    candidates = replace(candidates, **{
        name: getattr(candidates, name)[order]
        for name in ("points", "at", "heights", "probability", "features")})
    return Session(spectrum, candidates, settings, None, ARTINA,
                   max(2.0, settings.min_snr), given=scores[order],
                   left_out=found - len(order))


def _with_deep_picker(spectrum: Any, settings: Settings,
                      found: np.ndarray | None) -> Session:
    if found is None:
        raise PeakError("DEEP Picker is not installed")
    data = spectrum.data
    points = found[:, :-2]
    inside = ((points > -0.5) & (points < np.array(data.shape) - 0.5)).all(axis=1)
    found, points = found[inside], points[inside]
    if not len(found):
        raise PeakError("DEEP Picker found no peaks")
    noise = noise_level(data)
    floor = max(2.0, settings.min_snr)
    heights = found[:, -2]
    strength = np.abs(heights) / noise
    scores = np.clip(found[:, -1], 0, 1) * strength / (strength + DEEP_HALF)
    order = np.argsort(-scores, kind="stable")
    maxima = local_maxima(np.abs(data), floor * noise)
    candidates = Candidates(
        points=points[order], at=np.round(points[order]).astype(int),
        heights=heights[order],
        probability=np.full(len(order), np.nan, dtype=np.float32),
        features=np.zeros((len(order), len(FEATURES)), dtype=np.float32), noise=noise,
        widths=typical_widths(data, maxima) if len(maxima) else np.ones(data.ndim))
    return Session(spectrum, candidates, settings, None, DEEP, floor,
                   given=scores[order])


def artina_planes(axes: Sequence[Any]) -> tuple[list[int], list[float]]:
    """Which planes ARTINA looks at, and the points of the spectrum per point
    of its picture, in each dimension."""
    if axes[-1].nucleus not in ("1H", ""):
        raise PeakError("ARTINA was trained only on spectra detected on 1H, not on "
                        f"{axes[-1].nucleus}. Use MR-Ai here.")
    ppm = [*(ARTINA_STEPS.get(a.nucleus, ARTINA_STEPS["13C"]) for a in axes[:-1]),
           ARTINA_DIRECT]
    steps = [p * a.size / a.width for p, a in zip(ppm, axes, strict=True)]
    return list(range(len(axes) - 1)), steps


def _simple_candidates(data: np.ndarray, settings: Settings) -> Candidates:
    """Plain local maxima above the noise: no network, no judgement."""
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


__all__ = ["ARTINA", "DEEP", "JUDGED", "MR_AI", "SIMPLE", "Session", "Settings",
           "start", "start_from"]
