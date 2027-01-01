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
NEARER = 0.5                  # below 1: of two peaks the nearer one takes a top
PUSHED = 0.35                 # no further on than this when its top is taken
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
          reach: float, weight: np.ndarray, width: np.ndarray, ratio: float = 1.0
          ) -> list[tuple[int, str]]:
    """For every peak the number of its top, -1 for none, and why it should be
    looked at ("" when there is no reason).

    at, tops        (n, ndim), (m, ndim) in ppm; tops taken already left out
    heights         signed, as in the list; NaN where not known
    reach           the furthest a peak may go, in ppm of 1H
    width           typical peak width in ppm, per dimension
    """
    from scipy.optimize import linear_sum_assignment  # not at start-up

    n, m = len(at), len(tops)
    if not n:
        return []
    step = at[:, None] - tops[None]
    far = np.linalg.norm(step * weight, axis=2)
    widths_off = np.linalg.norm(step / width, axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        other = np.abs(np.log(np.abs(top_heights[None] / (ratio * heights[:, None]))))
    other = np.where(np.isfinite(other), other, 0.0)
    cost = (far / reach) ** 2 + HEIGHT_COUNTS * np.minimum(other / math.log(4), 1) ** 2
    never = 1e6
    allowed = far <= reach
    signs = np.sign(heights)[:, None] * np.sign(top_heights)[None]
    allowed &= ~(signs < 0)
    cost = np.where(allowed, cost, never)
    alone = np.full((n, n), never)                          # or stay where it is
    # Where the nearest top is needed by another peak, the two overlap: better
    # to stay near it than to be pushed on to a top far away.
    lowest = np.min(np.where(allowed, cost, np.inf), axis=1, initial=np.inf)
    np.fill_diagonal(alone, np.minimum(NEARER * lowest + PUSHED, 1.0 + HEIGHT_COUNTS))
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
    answer = []
    for i, t in enumerate(map(int, chosen)):
        if t < 0:
            answer.append((-1, SHARED if allowed[i].any() else GONE))
            continue
        why = ""
        if heights[i] and other[i, t] > math.log(4) and (
                abs(top_heights[t]) < abs(ratio * heights[i])):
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
