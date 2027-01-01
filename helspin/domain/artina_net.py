"""ARTINA's peak picking network (pp-ResNet), run with numpy alone.

Klukowski, Riek, Guentert, Nat. Commun. 13, 6151 (2022). The network looks at
a 256 x 32 piece of a plane around each maximum: 32 points along the direct
1H dimension and 256 along 13C or 15N, so that it sees what else lies on the
same line. It answers with the probability that the maximum is a real peak.

HelSpin does not contain the trained weights: nmrtist.org does not allow
passing them on. ``infrastructure/artina_model.py`` reads them from the
authors' own file. ``tests/test_artina.py`` compares these functions with what
Keras makes of the same kind of network.

Names of the weights are ``"<layer>/<part>"`` as Keras calls them, for example
``"002_bottlenect_conv1/kernel"`` (the spelling is the authors').
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import numpy as np

Weights = Mapping[str, np.ndarray]

LONG, SHORT = 256, 32                     # points of a piece: 13C/15N, direct 1H
BLOCKS = range(2, 10)                     # residual blocks "002" ... "009"
EPSILON = 1e-5                            # of the batch normalisation layers
BATCH = 32
LEVEL = 100.0                             # the median |intensity| it was trained at


def _conv(x: np.ndarray, kernel: np.ndarray, bias: np.ndarray | None = None,
          stride: int = 1) -> np.ndarray:
    """2D convolution with Keras' "same" padding; x is (n, rows, columns, channels)."""
    k, shape = kernel.shape[0], x.shape[:3]
    if k == 1:
        pieces = x
    else:
        pad = []
        for size in x.shape[1:3]:
            total = max((-(-size // stride) - 1) * stride + k - size, 0)
            pad.append((total // 2, total - total // 2))
        wide = np.pad(x, ((0, 0), *pad, (0, 0)))
        rows, columns = (-(-s // stride) for s in x.shape[1:3])
        shape, c = (len(x), rows, columns), x.shape[3]
        pieces = np.empty((*shape, k * k * c), dtype=np.float32)
        for at in range(k * k):
            i, j = divmod(at, k)
            pieces[..., at * c:(at + 1) * c] = wide[
                :, i:i + stride * (rows - 1) + 1:stride,
                j:j + stride * (columns - 1) + 1:stride]
    # one matrix product over all points is far quicker than one per row
    table = kernel.reshape(-1, kernel.shape[3])
    out = pieces.reshape(-1, len(table)) @ table
    if bias is not None:
        out += bias
    result: np.ndarray = out.reshape(*shape, -1)
    return result


def _relu_normalised(x: np.ndarray, weights: Weights, name: str) -> np.ndarray:
    spread = np.sqrt(weights[f"{name}/moving_variance"] + EPSILON)
    scale = weights[f"{name}/gamma"] / spread
    shift = weights[f"{name}/beta"] - weights[f"{name}/moving_mean"] * scale
    out: np.ndarray = x * scale.astype(np.float32)
    out += shift.astype(np.float32)
    np.maximum(out, 0, out=out)
    return out


def _block(x: np.ndarray, weights: Weights, number: int) -> np.ndarray:
    """Even blocks change the number of channels, odd ones halve the size."""
    name = f"{number:03d}_bottlenect"
    start = _relu_normalised(x, weights, f"{name}_bn")
    y = _conv(start, weights[f"{name}_conv1/kernel"])
    y = _relu_normalised(y, weights, f"{name}_conv1_bn")
    y = _conv(y, weights[f"{name}_conv2/kernel"], stride=1 + number % 2)
    y = _relu_normalised(y, weights, f"{name}_conv2_bn")
    y = _conv(y, weights[f"{name}_conv3/kernel"], weights[f"{name}_conv3/bias"])
    if number % 2:
        y += x[:, ::2, ::2]
        return y
    short = f"{number:03d}_shortcut"
    y += _conv(start, weights[f"{short}/kernel"], weights[f"{short}/bias"])
    return y


def network(pieces: np.ndarray, weights: Weights) -> np.ndarray:
    """(n, 256, 32) pieces as ``piece`` makes them -> (n,) log-odds of a peak."""
    x = pieces[..., None].astype(np.float32, copy=False)
    x = _conv(x, weights["001_inp_con_00/kernel"], weights["001_inp_con_00/bias"])
    n, rows, columns, channels = x.shape
    x = x.reshape(n, rows // 2, 2, columns // 2, 2, channels).max(axis=(2, 4))
    for number in BLOCKS:
        x = _block(x, weights, number)
    last = x.reshape(n, -1) @ weights["classification_layer_fc/kernel"]
    out: np.ndarray = last[:, 0] + weights["classification_layer_fc/bias"][0]
    return out


def needed() -> dict[str, tuple[int, ...]]:
    """Names and shapes of all weights, to check a file before using it."""
    wide = {2: 32, 3: 32, 4: 64, 5: 64, 6: 128, 7: 128, 8: 128, 9: 128}
    shapes: dict[str, tuple[int, ...]] = {
        "001_inp_con_00/kernel": (7, 7, 1, 32), "001_inp_con_00/bias": (32,),
        "classification_layer_fc/kernel": (4096, 1), "classification_layer_fc/bias": (1,)}
    before = 32
    for number, inner in wide.items():
        name, after = f"{number:03d}_bottlenect", 4 * inner
        for layer, size in (("bn", before), ("conv1_bn", inner), ("conv2_bn", inner)):
            for part in ("gamma", "beta", "moving_mean", "moving_variance"):
                shapes[f"{name}_{layer}/{part}"] = (size,)
        shapes[f"{name}_conv1/kernel"] = (1, 1, before, inner)
        shapes[f"{name}_conv2/kernel"] = (3, 3, inner, inner)
        shapes[f"{name}_conv3/kernel"] = (1, 1, inner, after)
        shapes[f"{name}_conv3/bias"] = (after,)
        if number % 2 == 0:
            shapes[f"{number:03d}_shortcut/kernel"] = (1, 1, before, after)
            shapes[f"{number:03d}_shortcut/bias"] = (after,)
        before = after
    return shapes


def level(data: np.ndarray) -> float:
    """What the spectrum is multiplied by: its median |intensity| becomes 100.

    Exact zeros (blanked regions) say nothing about the level.
    """
    step = max(1, data.size // 4_000_000)
    values = np.abs(data.ravel()[::step])
    values = values[values > 0]
    return LEVEL / float(np.median(values)) if len(values) else 1.0


def piece(plane: np.ndarray, at: Sequence[float], steps: tuple[float, float],
          ) -> np.ndarray:
    """(256, 32) around one point of a (13C or 15N, 1H) plane.

    ``steps`` are the points of the plane per point of the piece. Beyond its
    edges the spectrum goes on at the other side, as an aliased one does; the
    network was trained like this, and zeros there make it reject everything.
    """
    places = []
    for middle, step, size in zip(at, steps, (LONG, SHORT), strict=True):
        where = middle + (np.arange(size) - (size - 1) / 2) * step
        low = np.floor(where).astype(int)
        places.append((low, (where - low).astype(np.float32)))
    (row, down), (column, right) = places
    rows, columns = plane.shape
    down, right = down[:, None], right[None, :]
    upper, lower = plane[row % rows], plane[(row + 1) % rows]
    next_ = (column + 1) % columns
    column = column % columns
    above = (1 - right) * upper[:, column] + right * upper[:, next_]
    below = (1 - right) * lower[:, column] + right * lower[:, next_]
    out: np.ndarray = (1 - down) * above + down * below
    return out


def log_odds(data: np.ndarray, at: np.ndarray, steps: Sequence[float], axis: int,
             weights: Weights, progress: Callable[[float], None] | None = None
             ) -> np.ndarray:
    """The network's answer for maxima ``at`` in the planes of ``axis`` and 1H.

    ``data`` has the direct dimension last; ``steps`` holds, per dimension, the
    points of the spectrum per point of a piece.
    """
    factor = level(data)
    out = np.zeros(len(at), dtype=np.float32)
    pieces = np.zeros((BATCH, LONG, SHORT), dtype=np.float32)
    for start in range(0, len(at), BATCH):
        part = at[start:start + BATCH]
        for i, point in enumerate(part):
            index: list[int | slice] = [int(x) for x in point]
            index[axis] = index[-1] = slice(None)
            pieces[i] = piece(data[tuple(index)], (point[axis], point[-1]),
                              (steps[axis], steps[-1]))
        shown = np.maximum(np.log(np.abs(pieces[:len(part)]) * factor + 1e-5)
                           / np.log(1.4), 0)
        out[start:start + BATCH] = network(shown, weights)
        if progress is not None:
            progress(min(1.0, (start + BATCH) / len(at)))
    return out
