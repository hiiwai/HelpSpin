"""Deciding which candidates are peaks.

A logistic regression on the thirteen measurements of ``peaks.FEATURES``, one
set of numbers for 2D and one for 3D, in ``resources/mrai/ranker.json``. It was
fitted to expert-edited lists of 13 spectra of three proteins (BMRB 6128, 6176
and 7007). HANDOFF.md says how, and what it scored on proteins left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .peaks import FEATURES


@dataclass(frozen=True)
class Ranker:
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray                     # one per feature, then the bias

    def probability(self, features: np.ndarray) -> np.ndarray:
        z = design(features, self.mean, self.scale) @ self.weights
        out: np.ndarray = 1.0 / (1.0 + np.exp(-np.clip(z, -60, 60)))
        return out

    def to_dict(self) -> dict[str, list[Any]]:
        return {"features": list(FEATURES), "mean": self.mean.tolist(),
                "scale": self.scale.tolist(), "weights": self.weights.tolist()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Ranker:
        if list(data["features"]) != list(FEATURES):
            raise ValueError("this model was made for other measurements")
        arrays = [np.asarray(data[k], dtype=float) for k in ("mean", "scale", "weights")]
        n = len(FEATURES)
        if [len(a) for a in arrays] != [n, n, n + 1] or not all(
                np.isfinite(a).all() for a in arrays):
            raise ValueError("damaged model")
        return cls(*arrays)


def design(features: np.ndarray, mean: np.ndarray, scale: np.ndarray) -> np.ndarray:
    z = np.clip((np.asarray(features, dtype=float) - mean) / scale, -8, 8)
    return np.column_stack([z, np.ones(len(z))])


USUAL_CUT, LOWEST_CUT, HIGHEST_CUT = 0.35, 0.002, 0.99
SURE = 0.5                # never cut away by itself: more likely a peak than not


def automatic_cut(scores: np.ndarray) -> float:
    """The score that best parts one spectrum's candidates into two groups.

    Peaks and noise form two heaps of log-odds; the cut goes where the spread
    between the heaps is largest (Otsu's rule for splitting a histogram). It
    needs no fixed level, which matters for weak spectra: there every score is
    low, and the usual 0.35 would keep next to nothing (HANDOFF.md has the
    comparison).
    """
    p = np.clip(np.asarray(scores, dtype=float), 1e-5, 1 - 1e-5)
    z = np.sort(np.clip(np.log(p / (1 - p)), -6, 6))
    n = len(z)
    if n < 8:                                     # too few to see two heaps
        return USUAL_CUT
    low = np.arange(3, n - 3)                     # at least three on each side
    total = np.cumsum(z)
    below = total[low - 1] / low
    above = (total[-1] - total[low - 1]) / (n - low)
    k = int(low[np.argmax(low * (n - low) * (below - above) ** 2)])
    middle = (z[k - 1] + z[k]) / 2
    return float(np.clip(1 / (1 + np.exp(-middle)), LOWEST_CUT, SURE))
