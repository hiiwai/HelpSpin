"""The MR-Ai peak probability (P3) networks, run with numpy alone.

The published package (MRAi_P3, Amir Jahangiri and Vladislav Orekhov, MIT
licence) needs TensorFlow, and its README reports TensorFlow aborting on Apple
M-series Macs. The networks are small stacks of short convolutions, so they
are evaluated here directly; ``tests/test_p3_net.py`` holds outputs of the
original TensorFlow models and checks these functions against them.

Weights are a flat mapping ``"<network>/k<i>"`` / ``"<network>/b<i>"`` of
float32 kernels and biases in the order Keras lists the layers.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

Weights = Mapping[str, np.ndarray]

CROSS = 64                       # P3 looks at 64 points along each dimension
HEAD_LAYERS = 5                  # dense layers turning P3 features into one number


def _layers(weights: Weights, name: str) -> list[tuple[np.ndarray, np.ndarray]]:
    layers: list[tuple[np.ndarray, np.ndarray]] = []
    while f"{name}/k{len(layers)}" in weights:
        i = len(layers)
        layers.append((weights[f"{name}/k{i}"], weights[f"{name}/b{i}"]))
    if not layers:
        raise KeyError(f"no network called {name!r} in the weights")
    return layers


def _sigmoid(x: np.ndarray) -> np.ndarray:
    out: np.ndarray = 1.0 / (1.0 + np.exp(-np.clip(x, -60, 60)))
    return out


def _gated(x: np.ndarray, tanh: tuple[np.ndarray, np.ndarray],
           gate: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    out: np.ndarray = np.tanh(x @ tanh[0] + tanh[1]) * _sigmoid(x @ gate[0] + gate[1])
    return out


def p3_features(cross: np.ndarray, weights: Weights, name: str) -> np.ndarray:
    """(batch, 64 n) normalised crosses of an n-D spectrum -> features.

    The feature count differs between networks (10 or 20 per dimension).
    Six stages of a stride-2, kernel-2 convolution: each is a dense layer on
    neighbouring pairs, which is how it is computed.
    """
    layers = _layers(weights, name)
    ndim = cross.shape[1] // CROSS
    x = np.float32(10.0) * cross.astype(np.float32, copy=False)
    x = x / (1.0 + np.abs(x))
    features = []
    for branch in range(ndim):
        y = x[:, branch * CROSS: (branch + 1) * CROSS, None]
        for stage in range(6):
            pairs = y.reshape(len(y), y.shape[1] // 2, 2 * y.shape[2])
            at = 2 * (ndim * stage + branch)
            (kt, bt), (kg, bg) = layers[at], layers[at + 1]
            y = _gated(pairs, (kt.reshape(-1, kt.shape[2]), bt),
                       (kg.reshape(-1, kg.shape[2]), bg))
        k, b = layers[12 * ndim + branch]
        features.append(y[:, 0] @ k[0] + b)
    return np.concatenate(features, axis=1)


def p3_head(features: np.ndarray, weights: Weights, name: str) -> np.ndarray:
    """Features of ``p3_features`` -> (batch,) probabilities."""
    layers = _layers(weights, name)
    at = len(layers) - HEAD_LAYERS
    y = _gated(features, layers[at], layers[at + 1])
    y = _gated(y, layers[at + 2], layers[at + 3])
    return _sigmoid(y @ layers[at + 4][0] + layers[at + 4][1])[:, 0]
