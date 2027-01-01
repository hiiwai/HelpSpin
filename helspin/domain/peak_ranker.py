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
