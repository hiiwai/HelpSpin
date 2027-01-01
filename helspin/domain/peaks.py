"""Finding peaks in 2D and 3D spectra with the MR-Ai peak probability (P3).

Every intensity maximum and every maximum of the peak probability is a
candidate; thirteen measurements are taken of each, and ``peak_ranker`` turns
them into one score. The same code serves 2D and 3D, so a 3D is picked without
being displayed.

Everything here is in points; ``infrastructure/peak_spectrum.py`` has the axes
that turn points into ppm.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from itertools import product

import numpy as np

from .p3_net import CROSS, Weights, p3_features, p3_head

BATCH = 1 << 14
Progress = Callable[[float], None]


class PeakError(ValueError):
    """A spectrum that cannot be picked, with the reason."""


def noise_level(data: np.ndarray) -> float:
    """Noise standard deviation, from the median absolute deviation.

    Estimated in blocks and the median block taken: a strong solvent ridge or
    a crowded region then moves it far less than one global figure would.
    Exact zeros (blanked or zero-filled regions) carry no noise and are left
    out.
    """
    flat = data[data != 0]
    if flat.size == 0:
        raise PeakError("the spectrum is empty (all points are zero)")
    step = max(1, flat.size // 2_000_000)
    flat = flat[::step]
    blocks = np.array_split(flat, max(1, min(200, flat.size // 2000)))
    sigmas = [1.4826 * np.median(np.abs(b - np.median(b))) for b in blocks]
    return float(np.median(sigmas))


def local_maxima(values: np.ndarray, threshold: float) -> np.ndarray:
    """(n, ndim) indices of points above threshold and every neighbour.

    The spectrum is circular in its aliased dimensions, so edges wrap. Equal
    neighbours (a flat top) keep only the first point.
    """
    at = np.argwhere(values > threshold)
    if not len(at):
        return at
    shape = np.array(values.shape)
    here = values[tuple(at.T)]
    keep = np.ones(len(at), dtype=bool)
    for shift in product((-1, 0, 1), repeat=values.ndim):
        if not any(shift):
            continue
        there = values[tuple(((at + shift) % shape).T)]
        later = next(s for s in shift if s) > 0
        keep &= (here >= there) if later else (here > there)
    found: np.ndarray = at[keep]
    return found


def refine(values: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Sub-point positions: a parabola through each maximum, per dimension."""
    shape = np.array(values.shape)
    top = values[tuple(at.T)].astype(float)
    out = at.astype(float)
    for axis in range(values.ndim):
        step = np.zeros(values.ndim, dtype=int)
        step[axis] = 1
        low = values[tuple(((at - step) % shape).T)].astype(float)
        high = values[tuple(((at + step) % shape).T)].astype(float)
        curve = low - 2 * top + high
        safe = np.where(curve < 0, curve, -1.0)
        move = np.where(curve < 0, 0.5 * (low - high) / safe, 0.0)
        out[:, axis] += np.clip(move, -0.5, 0.5)
    return out


def crosses(data: np.ndarray, at: np.ndarray, stride: tuple[int, ...]) -> np.ndarray:
    """(n, 64 ndim) the lines through each point, normalised, as P3 takes them.

    ``stride`` reads every 2nd, 4th ... point: the networks were trained on
    spectra zero-filled once, and a further zero-filled one shows them lines
    several times too wide.
    """
    offsets = np.arange(CROSS) - CROSS // 2
    parts = []
    for axis, step in enumerate(stride):
        index = [np.broadcast_to(at[:, d, None], (len(at), CROSS))
                 for d in range(data.ndim)]
        index[axis] = (at[:, axis, None] + step * offsets) % data.shape[axis]
        parts.append(data[tuple(index)])
    out = np.concatenate(parts, axis=1).astype(np.float32)
    norm = np.sqrt((out ** 2).sum(axis=1, keepdims=True))
    out /= np.where(norm > 0, norm, 1)
    return out


def half_widths(data: np.ndarray, at: np.ndarray, reach: int = CROSS) -> np.ndarray:
    """(n, ndim) full width at half height, in points, through each point.

    Each side is followed until it falls to half the height and interpolated;
    a side that never does so within ``reach`` points counts as ``reach``.
    """
    shape = np.array(data.shape)
    sign = np.sign(data[tuple(at.T)])
    top = np.abs(data[tuple(at.T)]).astype(float)
    out = np.zeros(at.shape)
    for axis in range(data.ndim):
        for side in (-1, 1):
            width = np.full(len(at), float(reach))
            open_ = np.ones(len(at), dtype=bool)
            before = top.copy()
            for k in range(1, reach + 1):
                move = at.copy()
                move[:, axis] = (move[:, axis] + side * k) % shape[axis]
                now = data[tuple(move.T)] * sign
                hit = open_ & (now <= top / 2)
                drop = np.where(before > now, before - now, 1.0)
                width[hit] = (k - 1 + (before - top / 2) / drop)[hit]
                open_ &= ~hit
                before = np.where(open_, now, before)
                if not open_.any():
                    break
            out[:, axis] += width
    return out


# -- candidates and what is measured about each of them ----------------------

FEATURES = (
    "height / noise", "P3 probability", "P3 probability (fine)", "own maximum",
    "dip to stronger neighbour", "stronger neighbour", "distance to neighbour",
    "width, direct", "width, indirect", "background along F2",
    "background along F1", "strongest on F1 line", "height / typical peak",
)
NETWORKS = {2: ("Probability_2D/US/0", "Probability_2D_DZ/US/0"),
            3: ("Probability_3D/0", "Probability_3D_DZ/0")}
# Widths, in points, of the lines the P3 networks were trained on.
NATIVE_WIDTH = (2.2, 4.0)                 # indirect, direct
SAME_PEAK_WIDTHS = 0.5
FEW_MAXIMA = 100
MAX_CANDIDATES = 20_000
MAX_POINTS = 1_500_000


@dataclass
class Candidates:
    """Every place a peak could be, before deciding which are peaks."""

    points: np.ndarray            # (n, ndim) fractional
    at: np.ndarray                # (n, ndim) nearest grid point
    heights: np.ndarray           # signed
    probability: np.ndarray       # P3
    features: np.ndarray          # (n, len(FEATURES))
    noise: float
    widths: np.ndarray            # median peak width per dimension, points


def typical_widths(data: np.ndarray, maxima: np.ndarray) -> np.ndarray:
    """Median width of up to 200 strong maxima, per dimension.

    No more than three from one narrow strip of the direct dimension: on a
    spectrum with a solvent ridge the strongest maxima all sit on it, and its
    width would be taken for that of the peaks.
    """
    strength = np.abs(data[tuple(maxima.T)])
    if len(maxima) < FEW_MAXIMA:          # few peaks: don't let the noise outvote them
        clear = strength >= 2 * strength.min()
        if clear.sum() >= 3:
            maxima, strength = maxima[clear], strength[clear]
    order = np.argsort(-strength, kind="stable")[:20_000]
    strip = maxima[order, -1] // max(4, data.shape[-1] // 128)
    by_strip = np.argsort(strip, kind="stable")       # strongest first in each
    first = np.searchsorted(strip[by_strip], strip[by_strip])
    rank = np.empty(len(order), dtype=int)
    rank[by_strip] = np.arange(len(order)) - first
    best = maxima[order[rank < 3][:400]]
    widths = half_widths(data, best)
    closed = (widths < CROSS / 2).all(axis=1)         # falls off on every side
    if closed.sum() >= 5:
        widths = widths[closed]
    out: np.ndarray = np.maximum(np.median(widths, axis=0), 1.0)
    return out


def strides_for(widths: np.ndarray) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """How to thin the spectrum so its lines look like the training lines.

    The second reading keeps twice as many indirect points, which separates
    close peaks better and ridges worse; the decision uses both.
    """
    native = [*([NATIVE_WIDTH[0]] * (len(widths) - 1)), NATIVE_WIDTH[1]]
    coarse = [max(1, round(float(w) / n)) for w, n in zip(widths, native, strict=True)]
    fine = [max(1, round(c / 2)) for c in coarse[:-1]] + [coarse[-1]]
    return tuple(coarse), tuple(fine)


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    out: np.ndarray = np.log(p / (1 - p))
    return out


def _stronger_neighbour(size: np.ndarray, points: np.ndarray, heights: np.ndarray,
                        widths: np.ndarray, reach: float = 3.0
                        ) -> tuple[np.ndarray, np.ndarray]:
    """For each candidate the nearest stronger one within ``reach`` widths.

    Returns (index or -1, distance in widths). Sorted along the direct
    dimension first, so only candidates that can be near are compared.
    """
    n = len(points)
    scaled = points / widths
    order = np.argsort(scaled[:, -1], kind="stable")
    s, h = scaled[order], heights[order]
    period = size / widths
    best = np.full(n, np.inf)
    found = np.full(n, -1)
    for k in range(1, n):
        gap = s[k:, -1] - s[:-k, -1]
        if not (gap <= reach).any():
            break
        delta = np.abs(s[k:] - s[:-k])
        delta[:, :-1] = np.minimum(delta[:, :-1], period[:-1] - delta[:, :-1])
        far = np.sqrt((delta ** 2).sum(axis=1))
        ok = far <= reach
        low, high = np.arange(n - k), np.arange(k, n)
        for a, b in ((low, high), (high, low)):          # a looks at b
            better = ok & (h[b] > h[a]) & (far < best[a])
            best[a[better]] = far[better]
            found[a[better]] = b[better]
    index = np.full(n, -1)
    distance = np.full(n, reach)
    hit = found >= 0
    index[order[hit]] = order[found[hit]]
    distance[order[hit]] = best[hit]
    return index, distance


def find_candidates(data: np.ndarray, weights: Weights, *, min_snr: float = 4.0,
                    negative: bool = True,
                    progress: Progress | None = None) -> Candidates:
    """All maxima of the intensity and of the peak probability, measured.

    ``data`` has the direct dimension last. Peak probability finds shoulders
    that have no maximum of their own, which plain maxima miss; plain maxima
    find what the network has not learnt. Both are kept and judged later.
    """
    if data.ndim not in NETWORKS:
        raise PeakError(f"peaks can be picked in 2D and 3D spectra, not {data.ndim}D")
    if min(data.shape) < 8:
        raise PeakError(f"the spectrum is too small to pick: {data.shape}")
    noise = noise_level(data)
    size = np.abs(data) if negative else np.maximum(data, 0)
    limit = min_snr * noise
    maxima = local_maxima(size, limit)
    if not len(maxima):
        raise PeakError(f"nothing stands {min_snr:g} times above the noise")
    widths = typical_widths(data, maxima)
    coarse, fine = strides_for(widths)

    region = size > limit
    count = int(region.sum())
    if count > MAX_POINTS:                    # a very noisy or very dense 3D
        cut = np.partition(size[region], count - MAX_POINTS)[count - MAX_POINTS]
        region = size > cut
    inside = np.argwhere(region)
    signs = np.sign(data[region]).astype(np.float32)
    maps = []
    for i, (network, stride) in enumerate(zip(NETWORKS[data.ndim], (coarse, fine),
                                              strict=True)):
        def report(part: float, i: int = i) -> None:
            if progress is not None:
                progress((i + part) / 2)
        values = np.zeros(data.shape, dtype=np.float32)
        values[region] = _signed_p3(data, inside, signs, stride, weights, network, report)
        maps.append(values)

    extra = local_maxima(maps[0], 0.05)
    points, at = _merge(size, maxima, maps[0], extra, widths)
    heights = data[tuple(at.T)]
    strength = np.abs(heights)
    if len(at) > MAX_CANDIDATES:
        keep = np.argsort(-strength, kind="stable")[:MAX_CANDIDATES]
        points, at, heights, strength = (v[keep] for v in (points, at, heights, strength))
    features = _measure(data, size, points, at, strength, maps, widths, noise)
    # The probability can peak a point or two beside the intensity; without a
    # maximum of its own and this close to a stronger one it is the same peak.
    own, distance = (features[:, FEATURES.index(name)]
                     for name in ("own maximum", "distance to neighbour"))
    single = (own > 0) | (distance >= SAME_PEAK_WIDTHS)
    points, at, heights, features = (v[single] for v in (points, at, heights, features))
    return Candidates(points=points, at=at, heights=heights,
                      probability=_near_max(maps[0], at), features=features,
                      noise=noise, widths=widths)


def _signed_p3(data: np.ndarray, inside: np.ndarray, signs: np.ndarray,
               stride: tuple[int, ...], weights: Weights, network: str,
               progress: Progress) -> np.ndarray:
    """P3 with each point made positive: a negative peak is a peak too."""
    out = np.zeros(len(inside), dtype=np.float32)
    for start in range(0, len(inside), BATCH):
        part = slice(start, start + BATCH)
        lines = crosses(data, inside[part], stride) * signs[part, None]
        out[part] = p3_head(p3_features(lines, weights, network), weights, network)
        progress(min(1.0, (start + BATCH) / len(inside)))
    return out


def _merge(size: np.ndarray, maxima: np.ndarray, probability: np.ndarray,
           extra: np.ndarray, widths: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Intensity maxima, plus probability maxima that are not the same peak."""
    shape = np.array(size.shape)
    taken = np.zeros(size.shape, dtype=bool)
    reach = [range(-r, r + 1) for r in np.maximum(1, np.round(widths / 3).astype(int))]
    for shift in product(*reach):
        taken[tuple(((maxima + shift) % shape).T)] = True
    extra = extra[~taken[tuple(extra.T)]]
    points = np.concatenate([refine(size, maxima), refine(probability, extra)])
    return points, np.concatenate([maxima, extra])


def _near_max(values: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Largest value at the point or a direct neighbour."""
    shape = np.array(values.shape)
    out: np.ndarray = values[tuple(at.T)].copy()
    for axis in range(values.ndim):
        for side in (-1, 1):
            move = at.copy()
            move[:, axis] = (move[:, axis] + side) % shape[axis]
            out = np.maximum(out, values[tuple(move.T)])
    return out


def _measure(data: np.ndarray, size: np.ndarray, points: np.ndarray, at: np.ndarray,
             strength: np.ndarray, maps: list[np.ndarray], widths: np.ndarray,
             noise: float) -> np.ndarray:
    shape = np.array(data.shape)
    own = np.ones(len(at), dtype=bool)
    for axis in range(data.ndim):
        for side in (-1, 1):
            move = at.copy()
            move[:, axis] = (move[:, axis] + side) % shape[axis]
            own &= strength >= size[tuple(move.T)]
    index, distance = _stronger_neighbour(shape, points, strength, widths)
    has = index >= 0
    target = at[np.where(has, index, 0)]
    dip = np.ones(len(at))
    way = (target - at + shape // 2) % shape - shape // 2
    signed = np.sign(data[tuple(at.T)])
    for part in np.linspace(0, 1, 13)[1:-1]:
        step = (at + np.round(way * part).astype(int)) % shape
        dip = np.minimum(dip, data[tuple(step.T)] * signed / strength)
    dip = np.where(has, np.clip(dip, -1, 1), -1.0)
    over = np.where(has, np.log(strength[np.where(has, index, 0)] / strength), 0.0)
    width = np.log(np.maximum(half_widths(data, at), 0.5) / widths)
    probability = [_logit(_near_max(m, at)) for m in maps]
    sure = own & (probability[0] > 0) & (probability[1] > 0)
    typical = np.median(strength[sure]) if sure.sum() >= 5 else np.median(strength)

    def along(axis: int, take: Callable[..., np.ndarray]) -> np.ndarray:
        line = take(size, axis=axis)
        out: np.ndarray = line[tuple(np.delete(at, axis, axis=1).T)]
        return out

    def middle(a: np.ndarray, axis: int) -> np.ndarray:
        out: np.ndarray = np.median(a, axis=axis)
        return out

    last = data.ndim - 1
    indirect = range(last)
    return np.column_stack([
        np.log(strength / noise), *probability, own, dip, over, distance,
        width[:, last], width[:, :last].max(axis=1),
        np.log(np.maximum(along(last, middle), noise / 10) / noise),
        np.max([np.log(np.maximum(along(a, middle), noise / 10) / noise)
                for a in indirect], axis=0),
        np.max([np.log(along(a, np.max) / strength) for a in indirect], axis=0),
        np.log(strength / typical),
    ]).astype(np.float32)
