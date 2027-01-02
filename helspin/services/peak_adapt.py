"""Adapt: carry a peak list over to the next spectrum of a series.

Every peak goes to a top near it, all together, so that no two take the same
one and a peak does not take the top its neighbour needs.

WORKER-SAFE: no Qt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

# What 1 ppm of each nucleus counts beside 1 ppm of 1H, as for the combined
# shift change (CSP) of a titration.
WEIGHTS = {"1H": 1.0, "": 1.0, "15N": 0.14, "13C": 0.25, "19F": 1.0, "31P": 0.25}
HEIGHT_COUNTS = 0.3           # a top of quite another height: this much further
NEARER = 0.75                 # below 1: of two peaks the nearer one takes a top
PUSHED = 0.35                 # no further on than this when its top is taken
# A peak without a rival must take its top at any distance allowed: staying has to
# cost more than the dearest top, 1 + HEIGHT_COUNTS. With NEARER at 0.5 it did not,
# and peaks stayed from 84 % of the reach on (0.10.4, reported).
assert NEARER * (1 + HEIGHT_COUNTS) + PUSHED > 1 + HEIGHT_COUNTS
FURTHER = 5.0                 # times the reach, for peaks pointed at
LIKE = 4.0                    # so far only to a top of like height, this factor
SAME_TOP = 0.3                # peak widths: closer than this is the same place
STAYED = 0.5                  # peak widths: no real move, never doubtful

GONE = "no top in reach"
SHARED = "shares a top"
FAR = "moved far"
WEAK = "much weaker"
EITHER = "another top is as close"


def weights(nuclei: Sequence[str]) -> np.ndarray:
    return np.array([WEIGHTS.get(n, 0.25) for n in nuclei])


def height_ratio(at: np.ndarray, heights: np.ndarray, tops: np.ndarray,
                 top_heights: np.ndarray, width: np.ndarray) -> float:
    """This spectrum's peak heights over those the list came with: other
    scans, receiver gain or processing."""
    known = np.flatnonzero(np.isfinite(heights) & (heights != 0))
    if not len(known) or not len(tops):
        return 1.0
    far = np.linalg.norm((at[known, None] - tops[None]) / width, axis=2)
    near = far.argmin(axis=1)
    still = far[np.arange(len(known)), near] < STAYED
    if still.sum() >= 5:
        return float(np.median(np.abs(top_heights[near[still]] / heights[known[still]])))
    strongest = np.sort(np.abs(top_heights))[-len(known):]
    return float(np.median(strongest) / np.median(np.abs(heights[known])))


def adapt(at: np.ndarray, heights: np.ndarray, tops: np.ndarray, top_heights: np.ndarray,
          reach: float, weight: np.ndarray, width: np.ndarray, further: bool = False,
          by_hand: Sequence[bool] = ()) -> list[tuple[int, str]]:
    """For every peak the number of its top, -1 for none, and why it should be
    looked at ("" when there is no reason).

    at, tops        (n, ndim), (m, ndim) in ppm; tops taken already left out
    heights         signed, as expected in this spectrum; NaN where not known
    reach           the furthest a peak may go, in ppm of 1H
    width           typical peak width in ppm, per dimension
    further         a peak with no top in reach goes to a free one of like height up
                    to FURTHER times as far, always to be looked at
    by_hand         put where they are by hand: with ``further``, one of these goes
                    on also when the top beside it belongs to another peak. The
                    others stay there: they overlap (sending them on made three
                    times as many errors in simulated titrations)
    """
    from scipy.optimize import linear_sum_assignment  # not at start-up

    n, m = len(at), len(tops)
    if not n:
        return []
    step = at[:, None] - tops[None]
    far = np.linalg.norm(step * weight, axis=2)
    widths_off = np.linalg.norm(step / width, axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        other = np.abs(np.log(np.abs(top_heights[None] / heights[:, None])))
    other = np.where(np.isfinite(other), other, 0.0)
    cost = (far / reach) ** 2 + HEIGHT_COUNTS * np.minimum(other / math.log(4), 1) ** 2
    never = 1e6
    signs = np.sign(heights)[:, None] * np.sign(top_heights)[None]
    usable = ~(signs < 0)
    allowed = usable & (far <= reach)
    cost = np.where(allowed, cost, never)
    alone = np.full((n, n), never)                          # or stay where it is
    # Where the nearest top is needed by another peak, the two overlap: better
    # to stay near it than to be pushed on to a top far away.
    lowest = np.min(np.where(allowed, cost, np.inf), axis=1, initial=np.inf)
    np.fill_diagonal(alone, np.where(np.isfinite(lowest), NEARER * lowest + PUSHED, 1.0))
    rows, columns = linear_sum_assignment(np.hstack([cost, alone]))
    chosen = np.full(n, -1)
    chosen[rows] = np.where(columns < m, columns, -1)

    # Tops that surely belong to a peak which did not move are no alternative.
    settled = {int(t) for i, t in enumerate(chosen)
               if t >= 0 and widths_off[i, t] < STAYED}
    free = np.array([t not in settled for t in range(m)], dtype=bool)
    # and a top that another peak wanted in vain may be that one's
    wanted = {int(np.argmin(np.where(allowed[i], cost[i], np.inf)))
              for i, t in enumerate(chosen) if t < 0 and allowed[i].any()}
    lost = [i for i in range(n) if chosen[i] < 0
            and (not allowed[i].any() or (len(by_hand) and by_hand[i]))]
    if further and lost:
        left = np.setdiff1d(np.arange(m), chosen)
        near = usable & (far <= FURTHER * reach) & (other <= math.log(LIKE))
        # As many as can be placed, the nearer ones first; no top, no move.
        short = np.where(near, far / (FURTHER * reach), 2.0 * n)[np.array(lost)][:, left]
        for a, b in zip(*linear_sum_assignment(short), strict=True):
            if near[lost[a], left[b]]:
                chosen[lost[a]] = left[b]
    answer = []
    for i, t in enumerate(map(int, chosen)):
        if t < 0:
            if allowed[i].any():
                answer.append((-1, SHARED))
                continue
            left = usable[i] & ~np.isin(np.arange(m), chosen)
            answer.append((-1, f"{GONE}: nearest {far[i, left].min():.2f} ppm"
                           if left.any() else GONE))
            continue
        if far[i, t] > reach:
            answer.append((t, FAR))
            continue
        why = ""
        if heights[i] and other[i, t] > math.log(4) and (
                abs(top_heights[t]) < abs(heights[i])):
            why = WEAK
        elif t in wanted and (allowed[i] & free).sum() > free[t]:
            why = EITHER
        elif widths_off[i, t] >= STAYED:
            rivals = allowed[i] & free
            rivals[t] = False
            if (rivals & (cost[i] < 1.5 * cost[i, t] + 0.02)).any():
                why = EITHER
            elif far[i, t] > 0.6 * reach:
                why = FAR
        answer.append((t, why))
    return answer
