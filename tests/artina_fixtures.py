"""ARTINA's network with made-up weights: the real ones may not be passed on."""

from __future__ import annotations

import numpy as np

from helspin.domain.artina_net import LONG, SHORT, needed


def made_up_weights(seed: int = 3) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    out = {}
    for name, shape in sorted(needed().items()):
        part = name.split("/")[1]
        if part == "kernel":
            values = rng.normal(0, 1.4 / np.sqrt(np.prod(shape[:-1])), shape)
        elif part in ("gamma", "moving_variance"):
            values = rng.uniform(0.5, 1.5, shape)
        else:
            values = rng.normal(0, 0.1, shape)
        out[name] = values.astype(np.float32)
    out["classification_layer_fc/kernel"] *= 0.002         # unsure, not certain
    return out


def made_up_pieces() -> np.ndarray:
    return np.random.default_rng(4).uniform(0, 20, (3, LONG, SHORT)).astype(np.float32)


def write_keras_file(path, weights) -> None:
    """The layout of the authors' .h5 files."""
    import h5py

    with h5py.File(path, "w") as handle:
        group = handle.create_group("model_weights")
        for name, values in weights.items():
            layer, part = name.split("/")
            group[f"{layer}/{layer}/{part}:0"] = values
