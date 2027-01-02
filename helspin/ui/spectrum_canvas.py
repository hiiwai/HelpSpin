"""The main canvas: drop spectra straight onto it and see them.

Deliberately simple, replacing the earlier layout-first flow (define a figure
with N slots, then fill the slots). Here you just drag one or more datasets
from the browser onto the canvas and they are loaded and drawn. Arrangement
(overlay vs stacked) is a control you flip afterwards, not a decision you have
to make up front.

Loading happens on a worker thread: reading processed data off a network share
is slow enough to freeze the GUI if done inline. Each spectrum is drawn as it
arrives, so dropping several does not block on the slowest one.
"""

from __future__ import annotations

import contextlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

import contourpy
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import is_color_like
from matplotlib.contour import ContourSet
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.patheffects import withStroke
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import QFileDialog, QMenu, QVBoxLayout, QWidget

from ..domain.contour_colours import contour_pair
from ..domain.paths import processed_dir
from ..domain.project import DEFAULT_PALETTE as PALETTE
from .dataset_model import MIME_DATASET
from .figure_export import EXPORT_FILTERS, copy_figure_to_clipboard, save_figure

# Okabe-Ito is already the domain palette; reuse it so on-screen colours match
# whatever an eventual export produces.
# Yellow (#F0E442) is deliberately absent: it is nearly invisible as a thin
# line on white. Order puts high-contrast colours first so a two-spectrum
# comparison -- by far the common case -- is black against strong blue.
_FALLBACK_PALETTE = [
    "#000000", "#0072B2", "#D55E00", "#009E73",
    "#CC79A7", "#56B4E9", "#E69F00", "#8C564B",
]


# Real spectra in one figure can differ by many orders of magnitude (a 5 mM
# reference next to a 50 uM sample is ~1000x on its own), so the scale range
# has to span far more than a few decades. A 1000x ceiling silently clamped
# autoscale and made strong/weak pairs impossible to compare.
MIN_Y_SCALE = 1e-9
MAX_Y_SCALE = 1e9

# How far the pointer must travel, in logical screen pixels, before a press on
# the plot counts as a DRAG (a zoom box, or moving the selected spectrum)
# rather than a click. Measured in pixels, never in data units: a trackpad
# click moves a pixel or two, which in ppm is any size at all. The old guard
# was 1e-9 ppm, so an ordinary click in X zoom zoomed into a 0.02 ppm sliver
# -- the reported "click on the canvas gives a nonsense x range".
CLICK_SLOP_PIXELS = 5

LINE_STYLES = {
    "Solid": "-",
    "Dashed": "--",
    "Dotted": ":",
    "Dash-dot": "-.",
}


def _hex_colour(color) -> str:
    """Any matplotlib colour ('red', '#abc', (r, g, b)) as '#rrggbb'.

    The contour-pair rules work on hex; a colour matplotlib cannot read is
    passed through unchanged and left for matplotlib to report.
    """
    try:
        from matplotlib.colors import to_hex

        return to_hex(color)
    except (ValueError, TypeError):
        return color


def _slot_negative(slot: dict) -> str | None:
    """A slot's 2D negative colour, or None for automatic (the complement).
    Slots saved before 0.9.30 have no such key."""
    value = slot.get("neg_color")
    return value if isinstance(value, str) and value else None


def _palette() -> list[str]:
    try:
        return list(PALETTE) or _FALLBACK_PALETTE
    except Exception:  # noqa: BLE001 - palette shape is not load-bearing here
        return _FALLBACK_PALETTE


class _PlotCanvas(FigureCanvasQTAgg):
    """Canvas subclass that guarantees mouse tracking.

    The wheel is handled through matplotlib's own ``scroll_event``, which the
    backend emits from FigureCanvasQT.wheelEvent. An earlier version tried to
    override that by assigning ``canvas.wheelEvent = fn`` on the INSTANCE --
    Qt dispatches virtuals through the class, so the assignment was silently
    ignored AND it shadowed the backend's own handler, killing scroll_event
    too. Hence: no wheel override here, just tracking so motion events arrive
    without a button held down.
    """

    def __init__(self, figure, owner):
        super().__init__(figure)
        self._owner = owner
        self.setMouseTracking(True)


# Grid points kept beyond each edge of the view when a 2D map is cropped for
# contouring. Marching squares works cell by cell, so one point beyond the
# edge already makes every line inside the view identical to contouring the
# whole matrix; two is margin for rounding at the edge.
CONTOUR_CROP_MARGIN = 2


def _within(axis: np.ndarray, value: float) -> bool:
    """Is ``value`` inside the span of a ppm axis (either direction)?"""
    if axis.size == 0 or not math.isfinite(value):
        return False
    return float(np.nanmin(axis)) <= value <= float(np.nanmax(axis))


def _nearest(axis: np.ndarray, value: float) -> int:
    """Index of the axis point nearest ``value``."""
    return int(np.nanargmin(np.abs(axis - value)))


def crop_slice(axis: np.ndarray, high: float, low: float,
               margin: int = CONTOUR_CROP_MARGIN) -> slice:
    """Index range of a monotonic ppm axis that covers [low, high].

    Includes the point at or just beyond each edge plus ``margin`` more, so
    a cell straddling the edge is always contoured -- even a view narrower
    than one point spacing. Works for descending (the usual ppm order) and
    ascending axes. A view outside the data gives a few edge points, whose
    contours the axes clip away.
    """
    n = int(axis.size)
    if n < 2:
        return slice(0, n)
    high, low = max(high, low), min(high, low)
    ascending = bool(axis[-1] > axis[0])
    values = axis if ascending else axis[::-1]
    first = int(np.searchsorted(values, low, side="right")) - 1 - margin
    last = int(np.searchsorted(values, high, side="left")) + margin
    first, last = max(first, 0), min(last, n - 1)
    if last < first:
        first, last = 0, n - 1
    if ascending:
        return slice(first, last + 1)
    return slice(n - 1 - last, n - first)


@dataclass
class PeakMarks:
    """Peaks of one 2D spectrum to draw as crosses on its map.

    Positions are fractional POINTS (F1, F2), not ppm: the plot and the peak
    list turn points into ppm by slightly different rules, and a cross has to
    sit on the contours it belongs to.
    """

    points: np.ndarray                     # (n, 2)
    idents: list
    by_hand: np.ndarray                    # (n,) bool
    chosen: np.ndarray                     # (n,) bool
    names: list                            # written beside the cross; "" = nothing
    other: np.ndarray | None = None        # (m, 2) of a list compared with these
    ppm: list | None = None                # (F1, F2) as the peak list gives them
    doubtful: np.ndarray | None = None     # (k, 2) left out, but only just
    doubtful_names: list | None = None
    check: np.ndarray | None = None        # (n,) bool: to be looked at


@dataclass
class PeakLayer:
    """One peak list shown, not edited, on a 2D map: see ui/peak_lists.py."""

    title: str                             # in the key on the plot
    points: np.ndarray                     # (n, 2), as in PeakMarks
    colour: str
    marker: str
    names: list                            # "" = nothing beside the peak


class _MapStats:
    """Noise and range of one 2D matrix: what the contour ladder needs.

    Computed ONCE per matrix. Two medians over a million-point map cost
    ~60 ms, and they were recomputed for every spectrum on every redraw --
    each spin-box step, colour change or zoom -- although they depend on the
    data alone. A reload replaces the matrix object, which is what makes a
    new one of these.
    """

    __slots__ = ("empty", "sigma", "peak", "low", "high", "masked")

    def __init__(self, data: np.ndarray):
        finite_mask = np.isfinite(data)
        self.masked = not bool(finite_mask.all())
        finite = data[finite_mask] if self.masked else data.ravel()
        self.empty = finite.size == 0
        if self.empty:
            self.sigma = self.peak = self.low = self.high = 0.0
            return
        median = float(np.median(finite))
        mad = float(np.median(np.abs(finite - median))) * 1.4826
        self.sigma = mad if mad > 0 else float(np.nanstd(finite))
        self.peak = float(np.nanmax(np.abs(finite)))
        self.low, self.high = float(np.min(finite)), float(np.max(finite))


class _ContourCache:
    """Everything about one 2D trace's contours that the style does not
    change: its statistics, and the lines of each level in the current view.

    Lines are kept per LEVEL for the cropped window they were made for, so a
    redraw that changes nothing geometric (colour, opacity, line style,
    Pos / Neg / Both, labels, selection, markers) generates no contours, and
    a change of the contour count computes only the levels that are new.
    Moving the view to another window starts the lines afresh.
    """

    __slots__ = ("trace", "matrix", "ppm_f1", "ppm_f2", "stats",
                 "window", "lines")

    def __init__(self, trace):
        self.trace = trace
        self.matrix = trace.matrix
        self.ppm_f1 = trace.ppm_f1
        self.ppm_f2 = trace.ppm_f2
        self.stats = _MapStats(np.asarray(trace.matrix))
        self.window = None
        self.lines: dict = {}

    def matches(self, trace) -> bool:
        # Identity, not equality: a reload assigns new arrays, and comparing
        # a million values to find that out would cost more than it saves.
        return (self.trace is trace and self.matrix is trace.matrix
                and self.ppm_f1 is trace.ppm_f1
                and self.ppm_f2 is trace.ppm_f2)


@dataclass
class Trace:
    """One loaded 1D spectrum on the canvas.

    y_scale and y_offset are per-trace so a weak spectrum can be brought up to
    a strong one without touching the others -- adjusted with the scroll wheel
    over the plot, or typed exactly. line_width and color are per-trace too so
    a preference change can apply to all while still allowing overrides.
    """

    path: Path
    label: str
    ppm: np.ndarray
    intensity: np.ndarray
    color: str
    visible: bool = True
    y_scale: float = 1.0
    y_offset: float = 0.0
    # Horizontal shift in PPM, for lining up spectra that were referenced
    # slightly differently, or for skewing a stack into a cascade.
    #
    # This one is different in kind from y_offset and is treated with more
    # care because of it. Moving a trace vertically changes nothing a reader
    # would interpret; moving it horizontally moves it along the CHEMICAL
    # SHIFT axis, and chemical shift is data. A shifted trace is therefore
    # marked in the spectrum list and in the legend, so a figure never claims
    # a peak sits somewhere it does not. Peak readout always reports true,
    # unshifted ppm.
    x_offset: float = 0.0
    # Where this spectrum was dropped, so a load that finishes
    # out of order still lands in the right place. See
    # _insert_trace.
    load_position: int = -1
    # Counts drops and never goes back, unlike load_position, which starts
    # again from the number of spectra left after some were removed.
    drop_order: int = -1
    line_width: float = 0.8
    line_style: str = "-"      # matplotlib style: '-', '--', ':', '-.'
    # 2D spectra carry a matrix plus both ppm axes. ppm/intensity stay empty
    # for these; is_2d is what the drawing code branches on.
    is_2d: bool = False
    matrix: np.ndarray | None = None
    ppm_f1: np.ndarray | None = None
    ppm_f2: np.ndarray | None = None
    contour_levels: int = 12
    # Ratio between successive contour levels. NMR peaks span orders of
    # magnitude, so levels climb geometrically; this is the "multiplication
    # factor" a spectroscopist expects to set directly.
    contour_factor: float = 1.3
    # Multiple of the noise estimate for the LOWEST contour. Below ~3 the
    # plot fills with noise contours.
    contour_base_sigma: float = 4.0
    # Colour of the NEGATIVE contours, or None for automatic: the complement
    # of ``color``, so the pair follows a colour change. Set only when the
    # user picks one explicitly. See domain/contour_colours.py.
    color_negative: str | None = None
    # Whether this spectrum's negative contours are drawn at all, on top of
    # the canvas-wide Pos / Neg / Both choice: Neg colour -> Hide in the
    # spectrum list. A spectrum with only artefacts below zero (t1 noise,
    # a baseline offset) can hide them while another keeps its real ones.
    show_negative: bool = True
    # Label position in AXES fractions, so dragging a name moves it and it
    # still does not drift when the spectrum is rescaled.
    label_pos: tuple[float, float] | None = None
    pulse_program: str = ""
    nucleus: str = ""
    # Number of scans and receiver gain. Bruker intensities scale linearly
    # with both, so two spectra acquired with different values are simply not
    # comparable as raw numbers -- NS 16/RG 101 against NS 512/RG 2050 is a
    # factor of ~640 before any chemistry is involved.
    ns: int = 0
    rg: float = 0.0
    label_offset: tuple[float, float] = (0.0, 0.0)
    label_base_pos: tuple[float, float] | None = None
    # Vestigial: a second, older label-offset mechanism whose setter was
    # shadowed by the label_offset one below and so never ran. Kept at 0.0
    # and still added when drawing, because the undo snapshot and saved
    # sessions from earlier versions carry the field; removing it would make
    # an old .helspin file fail to restore. Do not wire anything new to it.
    label_dx: float = 0.0     # always 0; see note above
    label_dy: float = 0.0
    is_difference: bool = False
    # How a derived trace was made. A difference has no file behind it, so
    # this recipe -- the two source paths, the operator, and the scales the
    # sources had AT THE TIME -- is what lets a session rebuild it. Recording
    # the scales matters: the arrays on screen were computed with the values
    # in force when Subtract was pressed, and re-deriving with whatever the
    # sources are scaled to later would silently produce a different result
    # from the one that was saved.
    source_a: Path | None = None
    source_b: Path | None = None
    operation: str = ""              # '-' or '+'
    source_scales: tuple[float, float] = (1.0, 1.0)

    def display_label(self, show_pulprog: bool = True) -> str:
        """Name as drawn on the plot.

        A non-zero x_offset is stated here, on the figure itself, and that is
        deliberate. A vertical offset is presentation; a horizontal one moves
        the trace along the chemical shift axis, so its peaks no longer read
        at their true values. A figure that has been aligned by hand should
        say so where the figure is looked at, not only in the application that
        made it.
        """
        name = self.label
        if show_pulprog and self.pulse_program:
            name = f"{name}  ({self.pulse_program})"
        if self.x_offset:
            name = f"{name}  [{self.x_offset:+.3f} ppm]"
        return name


# The processed files a plotted spectrum is read from. Their (size, mtime)
# at load time is kept with the trace; Refresh All re-reads a trace only when
# they differ -- i.e. when TopSpin (or a copy) has rewritten the spectrum.
STAMP_FILES = ("1r", "2rr", "procs", "proc2s")


def processed_stamp(path, procno: int = 1) -> tuple:
    """(name, mtime_ns, size) of the processed files of an experiment.
    WORKER-SAFE; a handful of stats, no reads. ``path`` may name a procno
    (".../41/pdata/2"); the experiment's own path is whichever procno the
    reader would load (see domain.paths.processed_dir)."""
    pdata = processed_dir(path, procno)
    out = []
    for name in STAMP_FILES:
        try:
            st = (pdata / name).stat()
        except OSError:
            continue
        out.append((name, st.st_mtime_ns, st.st_size))
    return tuple(out)


class _LoadSignals(QObject):
    # path, stamp of its processed files -- emitted BEFORE loaded/loaded2d
    stamped = Signal(object, object)
    unchanged = Signal(object)                    # path: a reload found no change
    loaded = Signal(object, object, object, str, object)
    # path, ppm, intensity, label, (ns, rg) -- the acquisition
    # parameters have to cross with the data or they are lost: the
    # drag payload cannot know them, they only exist once the
    # spectrum has been read.
    loaded2d = Signal(object, object, str)         # path, payload dict, label
    failed = Signal(object, str)                   # path, message


def _payload_2d(spec) -> dict:
    """The contour payload, built in one place so the known-dimensionality
    path and the resolve-it-yourself path cannot diverge."""
    return {
        "is_2d": True,
        "matrix": np.asarray(spec.real, dtype=np.float64),
        "ppm_f1": np.asarray(spec.axis_f1.ppm_scale(), dtype=np.float64),
        "ppm_f2": np.asarray(spec.axis_f2.ppm_scale(), dtype=np.float64),
    }


class _LoadTask(QRunnable):
    """Reads one spectrum off the GUI thread.

    Pure I/O plus numpy: touches no Qt model state, so it is safe on a worker.
    The result is handed back by signal and applied on the GUI thread.
    """

    def __init__(self, reader, path: Path, label: str, dimensionality: int,
                 reload_from=None):
        super().__init__()
        # reload_from: the stamp the plotted copy was read with. If the files
        # still match it, nothing is read again (``unchanged``). None means
        # "not a reload" -- or a reload whose old stamp is unknown, which then
        # always reads.
        self._reload = reload_from is not None
        self._old_stamp = reload_from
        # The canvas holds this task in _inflight until its result arrives.
        # Qt's default is to delete a QRunnable the moment run() returns, so
        # that reference would then point at freed memory and dropping it
        # would free it again -- a double free, i.e. a segfault with no
        # traceback. Python owns the task; Qt must not.
        self.setAutoDelete(False)
        self._reader = reader
        self._path = path
        self._label = label
        self._dim = dimensionality
        self.signals = _LoadSignals()

    def run(self) -> None:
        try:
            # Stamp BEFORE reading: if TopSpin rewrites the files while they
            # are read, the next Refresh sees a newer stamp and reads again.
            stamp = processed_stamp(self._path)
            if self._reload and self._old_stamp and stamp == self._old_stamp:
                self.signals.unchanged.emit(self._path)
                return
            self.signals.stamped.emit(self._path, stamp)
            dim = self._dim
            if dim not in (1, 2):
                # 0 means the browser row was dropped before anything had
                # established whether it is 1D or 2D -- which is now the
                # normal case for a fresh row on a slow share, because rows
                # are draggable the moment they appear. Settling it here costs
                # a few stats on a worker thread; refusing the drop instead
                # (the old behaviour) cost the user the drag entirely.
                dim, spec = self._reader.read_auto(self._path)
                if dim == 2:
                    self.signals.loaded2d.emit(
                        self._path, _payload_2d(spec), self._label
                    )
                    return
                self.signals.loaded.emit(
                    self._path,
                    np.asarray(spec.axis.ppm_scale(), dtype=np.float64),
                    np.asarray(spec.real, dtype=np.float64),
                    self._label,
                    (getattr(spec, "ns", 0), getattr(spec, "rg", 0.0)),
                )
                return
            if dim == 2:
                spec = self._reader.read_2d(self._path)
                payload = {
                    "is_2d": True,
                    "matrix": np.asarray(spec.real, dtype=np.float64),
                    "ppm_f1": np.asarray(
                        spec.axis_f1.ppm_scale(), dtype=np.float64
                    ),
                    "ppm_f2": np.asarray(
                        spec.axis_f2.ppm_scale(), dtype=np.float64
                    ),
                }
                self.signals.loaded2d.emit(self._path, payload, self._label)
                return
            spec = self._reader.read_1d(self._path)
            ppm = np.asarray(spec.axis.ppm_scale(), dtype=np.float64)
            intensity = np.asarray(spec.real, dtype=np.float64)
            self.signals.loaded.emit(
                self._path, ppm, intensity, self._label,
                (getattr(spec, "ns", 0), getattr(spec, "rg", 0.0)),
            )
        except Exception as exc:  # noqa: BLE001 - one bad file must not kill the drop
            self.signals.failed.emit(self._path, str(exc))


def combine_arrays(ppm_a, int_a, scale_a, ppm_b, int_b, scale_b, op):
    """A op B on a common ppm axis. Returns (ppm, values) or None.

    Both spectra are INTERPOLATED onto a shared axis first. Subtracting
    index-by-index is the classic silent error here: two spectra rarely have
    identical point counts or sweep widths, so index subtraction quietly
    compares different chemical shifts and produces convincing nonsense.

    Module-level and array-only so the canvas and the session restore run the
    identical calculation -- a re-derived difference that did not match the
    one that was saved would be worse than not restoring it at all.
    """
    ppm_a = np.asarray(ppm_a, dtype=np.float64)
    ppm_b = np.asarray(ppm_b, dtype=np.float64)
    if ppm_a.size == 0 or ppm_b.size == 0:
        return None

    lo = max(float(np.nanmin(ppm_a)), float(np.nanmin(ppm_b)))
    hi = min(float(np.nanmax(ppm_a)), float(np.nanmax(ppm_b)))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return None

    points = max(ppm_a.size, ppm_b.size)
    common = np.linspace(hi, lo, points)      # descending, as ppm axes are

    def resample(ppm, values, scale):
        # np.interp needs ascending x, so both are flipped and flipped back.
        order = np.argsort(ppm)
        return np.interp(
            common[::-1],
            np.asarray(ppm)[order],
            np.asarray(values, dtype=np.float64)[order] * scale,
        )[::-1]

    ya = resample(ppm_a, int_a, scale_a)
    yb = resample(ppm_b, int_b, scale_b)
    return common, (ya + yb if op == "+" else ya - yb)


def _common_axis(axis_a, axis_b):
    """The shared axis over the overlap of two ppm axes, by the 1D rule.

    Descending, as ppm axes are, spanning only the ppm range both cover, with
    as many points as the longer of the two -- what combine_arrays does for
    one dimension. None when they do not overlap or an axis is too short to
    contour (fewer than two points).
    """
    a = np.asarray(axis_a, dtype=np.float64)
    b = np.asarray(axis_b, dtype=np.float64)
    if a.size < 2 or b.size < 2:
        return None
    lo = max(float(np.nanmin(a)), float(np.nanmin(b)))
    hi = min(float(np.nanmax(a)), float(np.nanmax(b)))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return None
    return np.linspace(hi, lo, max(a.size, b.size))


def _resample_along(values, axis, new_axis, along: int):
    """Linear interpolation of a 2D array along one axis (0 rows, 1 columns).

    Two of these, one per dimension, are exact bilinear interpolation. A new
    point that coincides with an old one gets that point's value unchanged
    (weight 0), so resampling onto the same grid changes nothing.
    ``new_axis`` must lie within ``axis``: callers pass a common axis built
    from the overlap, never extrapolating.
    """
    axis = np.asarray(axis, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    if axis[0] > axis[-1]:                 # np.interp needs ascending
        axis = axis[::-1]
        values = np.flip(values, axis=along)
    n = axis.size
    position = np.interp(np.asarray(new_axis, dtype=np.float64), axis,
                         np.arange(n, dtype=np.float64))
    lower = np.clip(np.floor(position).astype(np.intp), 0, n - 2)
    weight = position - lower
    first = np.take(values, lower, axis=along)
    second = np.take(values, lower + 1, axis=along)
    shape = [1, 1]
    shape[along] = weight.size
    weight = weight.reshape(shape)
    return first * (1.0 - weight) + second * weight


def combine_maps(f1_a, f2_a, map_a, scale_a, f1_b, f2_b, map_b, scale_b, op):
    """A op B for two 2D maps. Returns (ppm_f1, ppm_f2, matrix) or None.

    The 2D form of combine_arrays, by the same rules: each map is multiplied
    by its own Y scale first, so the result reflects what is on screen; both
    are put on a common grid covering only the ppm region they BOTH span, in
    F1 and in F2, with as many points per axis as the larger map. Never index
    by index -- two maps rarely share a grid, and that would subtract
    different chemical shifts.

    Two maps on the SAME grid -- a titration series, acquired and processed
    alike -- are combined point by point on that grid, with no interpolation
    at all. Module-level and array-only so the canvas, a session restore and
    a Refresh run the identical calculation. None when the maps do not
    overlap in both dimensions, or a map is not two-dimensional.
    """
    f1_a = np.asarray(f1_a, dtype=np.float64)
    f2_a = np.asarray(f2_a, dtype=np.float64)
    f1_b = np.asarray(f1_b, dtype=np.float64)
    f2_b = np.asarray(f2_b, dtype=np.float64)
    map_a = np.asarray(map_a, dtype=np.float64)
    map_b = np.asarray(map_b, dtype=np.float64)
    if (map_a.ndim != 2 or map_b.ndim != 2
            or map_a.shape != (f1_a.size, f2_a.size)
            or map_b.shape != (f1_b.size, f2_b.size)):
        return None
    if np.array_equal(f1_a, f1_b) and np.array_equal(f2_a, f2_b):
        if f1_a.size < 2 or f2_a.size < 2:
            return None
        part_a, part_b = map_a * scale_a, map_b * scale_b
        return (f1_a.copy(), f2_a.copy(),
                part_a + part_b if op == "+" else part_a - part_b)
    f1 = _common_axis(f1_a, f1_b)
    f2 = _common_axis(f2_a, f2_b)
    if f1 is None or f2 is None:
        return None

    def on_common_grid(f1_axis, f2_axis, values, scale):
        rows = _resample_along(values, f1_axis, f1, along=0)
        return _resample_along(rows, f2_axis, f2, along=1) * scale

    part_a = on_common_grid(f1_a, f2_a, map_a, scale_a)
    part_b = on_common_grid(f1_b, f2_b, map_b, scale_b)
    return f1, f2, (part_a + part_b if op == "+" else part_a - part_b)


class SpectrumCanvas(QWidget):
    """A matplotlib canvas that accepts dataset drops and plots them.

    Public surface kept small on purpose: drop things on it, call
    set_arrangement / set_ppm_range / clear. No figure-layout model, no slots.
    """

    spectrumAdded = Signal(str)      # label
    loadFailed = Signal(str, str)    # path, message
    # Refresh: plotted spectra re-read because their processed files changed.
    reloadFailed = Signal(str, str)              # path, message (old data kept)
    reloadFinished = Signal(int, int, int)       # reloaded, unchanged, failed
    tracesChanged = Signal()
    cursorMoved = Signal(float, float)    # ppm, intensity under the cursor
    imageSaved = Signal(str)              # path written
    imageCopied = Signal()                # figure put on the clipboard
    # A save or copy that failed, as a sentence for the status bar. Not
    # loadFailed: that one names a DATASET -- it said "Could not load" for
    # an image file, and greyed out a browser row for it.
    exportFailed = Signal(str)
    modeChanged = Signal(str)             # '1D' or '2D'
    dimensionalityRefused = Signal(str)   # message
    viewChanged = Signal()                # ranges changed from the plot
    historyChanged = Signal()             # undo/redo availability changed
    mapsDrawn = Signal()                  # the 2D view was redrawn
    peakClicked = Signal(object, int, bool)        # path, peak (0: none), add
    peakWanted = Signal(object, float, float)      # path, F1 point, F2 point
    peakUndoWanted = Signal()
    peakMoveWanted = Signal(object, int, float, float)   # path, peak, F1, F2 point
    peakTopWanted = Signal(object, int)            # path, peak (0: the chosen ones)
    peakBoxDrawn = Signal(object, object)          # path, the peaks inside the box
    peakBoxWaiting = Signal(bool)                  # the next drag draws that box
    peaksRight = Signal(object, int)               # path, peak (0: the chosen ones)
    peakMoving = Signal(int)                       # waits for its new place; 0: no more
    peakUnwanted = Signal(object, int)             # path, peak (0: the chosen ones)

    ARRANGEMENT_OVERLAY = "overlay"
    ARRANGEMENT_STACKED = "stacked"

    # Which contour signs 2D maps draw. One setting for the whole canvas,
    # driven by the Pos / Neg / Both toolbar buttons.
    CONTOUR_BOTH = "both"
    CONTOUR_POSITIVE = "positive"
    CONTOUR_NEGATIVE = "negative"
    CONTOUR_SIGNS = (CONTOUR_BOTH, CONTOUR_POSITIVE, CONTOUR_NEGATIVE)

    # 1D slices through the 2D maps at the cursor (0.9.34): right-click ->
    # Trace F2 (row) / Trace F1 (column) / Trace F1 + F2.
    TRACE_OFF = "off"
    TRACE_F2 = "f2"          # the row at the cursor's F1, drawn along F2
    TRACE_F1 = "f1"          # the column at the cursor's F2, drawn along F1
    TRACE_BOTH = "both"
    TRACE_MODES = (TRACE_OFF, TRACE_F2, TRACE_F1, TRACE_BOTH)
    # The tallest |intensity| x Y scale of the maps inside the view reaches
    # this fraction of the plot's height (row) or width (column).
    TRACE_HEIGHT = 0.25
    TRACE_HEIGHT_STEP = 1.5
    TRACE_HEIGHT_LIMITS = (0.02, 20.0)
    # How every cursor trace is drawn (0.9.35): ONE colour for all maps, set
    # with width, line style and opacity in Preferences. Default since
    # 0.9.38 (requested): blue, solid, width 1.0, 95 % opacity. 0.9.35-0.9.37
    # used black, dotted, 0.5, 75 % -- see settings.OLD_TRACE_DEFAULT.
    TRACE_STYLE_DEFAULT = {"color": "#0072b2", "width": 1.0, "dash": "-",
                           "alpha": 0.95}

    def __init__(self, reader=None, pool: QThreadPool | None = None, parent=None):
        super().__init__(parent)
        if reader is None:
            from ..infrastructure.nmrglue_reader import NmrglueReader

            reader = NmrglueReader()
        self._reader = reader
        self._pool = pool or QThreadPool.globalInstance()
        self._traces: list[Trace] = []
        self._arrangement = self.ARRANGEMENT_OVERLAY
        self._ppm_range: tuple[float, float] | None = None
        self._inflight: set = set()
        self._selected_index: int | None = None
        self._drops = 0
        self._default_line_width = 0.8
        self._palette_override: list[str] | None = None
        # Appearance per SLOT (1st spectrum loaded, 2nd, ...), set from
        # Preferences. Kept here so a newly dropped spectrum picks up its
        # slot's colour/style/width immediately.
        from .preferences_dialog import default_styles
        self._slot_styles = default_styles()
        # Y limits are held FIXED once established. Without this matplotlib
        # autoscales, so multiplying a trace's intensity just rescales the
        # axis and the spectrum looks completely unchanged -- the reported
        # 'Y scale does nothing' bug.
        self._y_limits: tuple[float, float] | None = None
        # The stacked lane height, remembered so that scaling one
        # spectrum does not re-lay the whole stack. Cleared wherever
        # _y_limits is, because the two describe one layout.
        self._stack_step: float | None = None
        self._zoom_mode = False
        self._y_zoom_mode = False
        # An EXPLICIT vertical window, set by the user with the Y zoom wheel
        # or a drag. Deliberately NOT stored in _y_limits, which is a cache of
        # the automatic frame and is cleared on almost every event (load,
        # remove, arrangement change, x zoom) to force a recompute. A user's
        # zoom must survive all of those, exactly as _ppm_range survives them
        # on the horizontal axis. Putting the two in one field would mean
        # every new spectrum silently threw the zoom away.
        self._y_range: tuple[float, float] | None = None
        # Display gain for STACKED mode only: a multiplier on every trace's
        # drawn amplitude, applied at draw time and never written into the
        # data. This is what the Y zoom wheel drives in a stack.
        #
        # Zooming the axis WINDOW is wrong in stacked mode. The lanes sit at
        # fixed positions, so narrowing the window about the cursor slides it
        # off the lower lanes and the bottom spectra vanish entirely -- the
        # reported fault. A stack is a fixed grid of lanes; zooming it means
        # making the traces taller in their lanes, not moving the lanes.
        self._stack_gain: float = 1.0
        # (axes, x0, y0, Rectangle) while a zoom box is being dragged.
        self._zoom_band = None
        self._opacity = 1.0
        # id(trace) -> _ContourCache. See _contour_cache_for.
        self._contour_cache: dict = {}
        # Digits after the point in the cursor readouts. Two is enough to
        # place a peak and keeps the numbers short; four filled the status
        # bar and the plot margin for no extra information.
        self._cursor_decimals = 2
        # Whether the spectrum names are drawn on the plot. On by default:
        # an overlay of unlabelled traces is unreadable. Off matters for a
        # figure whose caption names the spectra, and for a crowded 2D map
        # where the names sit over the data.
        self._labels_visible = True
        # Positive AND negative contours by default: a negative peak (an
        # edited-HSQC CH2, a folded peak, a difference map) that is simply not
        # drawn is indistinguishable from no peak at all. Until 0.9.29 only
        # positive levels existed, so negative peaks were invisible.
        self._contour_sign = self.CONTOUR_BOTH
        self._undo: list = []
        self._redo: list = []
        self._last_undo_key = None
        self._last_undo_at = 0.0
        self._show_grid = False
        # Grid spacing in ppm. None = let matplotlib choose.
        self._grid_spacing_ppm = None
        self._grid_spacing_y = None      # F1 in 2D, intensity in 1D
        # Decimal places on the ppm axis labels. None = matplotlib default.
        self._x_decimals = None
        # Relative size of the on-plot spectrum names. Larger values also
        # space them further apart, so a long list does not overlap the
        # traces it is labelling.
        self._label_scale = 1.0
        self._show_pulprog = True
        self._crosshair = None
        self._crosshair_enabled = True
        # The axes a 2D map is drawn on, each with the maps drawn there:
        # [(axes, [trace, ...])]. Overlay has one entry, side-by-side one per
        # panel, 1D none. Filled by the 2D redraws; what the cursor traces
        # and the crosshair use to know where a map is.
        self._map_axes: list = []
        # Crosses, by spectrum path; the peak window fills them. The target is
        # the one spectrum whose peaks a click or the menu acts on.
        self._peak_marks: dict[Path, PeakMarks] = {}
        self._peak_layers: dict[Path, list[PeakLayer]] = {}
        self._peak_target: Path | None = None
        self._peak_artists: list = []
        self._context_axes = None
        self._peak_press = None
        self._peak_box = False                         # the next drag is a box
        self._peak_moving = 0                          # "mp" chosen for this peak
        self._peak_just_moved = False
        self._peak_drag: tuple | None = None           # (peak, axes, offset to pointer)
        self._trace_mode = self.TRACE_OFF
        self._trace_height = self.TRACE_HEIGHT
        self._trace_reference_cache = None   # (key, reference intensity)
        self._cursor_trace_style = dict(self.TRACE_STYLE_DEFAULT)
        # Pinned markers: (orientation, value) in DATA coordinates, so they
        # stay on the feature through pan, zoom and rescale rather than on a
        # fixed part of the screen -- a marker that drifts off the peak it
        # was placed on is worse than none.
        self._markers: list[tuple[str, float]] = []
        # Defaults deliberately match the crosshair: a marker is a pinned
        # cursor position, so it should look like one until told otherwise.
        self._marker_style = {
            "color": "#888888",
            "width": 0.6,
            "dash": "--",
            "alpha": 0.8,
        }
        # Where the last right-click landed, in data coordinates. The context
        # menu has no idea where the pointer was, so it is captured on the
        # press that opens it.
        self._context_point: tuple[float, float] | None = None
        self._drag_start = None
        # False until the pointer has moved past CLICK_SLOP_PIXELS, so a
        # plain click on the plot never nudges the selected spectrum.
        self._drag_moved = False
        self._label_artists = []
        self._label_drag = None
        self._pending_meta = {}
        self._stamps: dict = {}          # path -> stamp, between stamped and loaded
        self._reloading: set = set()     # paths being re-read for a refresh
        self._reload_counts = [0, 0, 0]  # reloaded, unchanged, failed
        self._f1_range = None
        self._f2_range = None
        self._last_mode = "1D"

        self._figure = Figure(figsize=(6, 4), tight_layout=False, facecolor="white")
        self._canvas = _PlotCanvas(self._figure, self)
        self._axes = self._figure.add_subplot(111)
        self._axes.set_facecolor("white")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

        self.setAcceptDrops(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        # Scroll wheel over the plot scales the SELECTED trace vertically.
        self._canvas.setFocusPolicy(Qt.WheelFocus)
        # matplotlib's own scroll event rather than overriding Qt's
        # wheelEvent: assigning an instance attribute over a C++ virtual
        # is not reliably dispatched by the Shiboken binding.
        self._canvas.mpl_connect("scroll_event", self._on_scroll)
        # Crosshair + drag-to-move use matplotlib's own event system rather
        # than Qt's, so the coordinates arrive already in DATA space.
        self._canvas.mpl_connect("motion_notify_event", self._on_mouse_move)
        self._canvas.mpl_connect("button_press_event", self._on_mouse_press)
        self._canvas.mpl_connect("button_release_event", self._on_mouse_release)
        self._canvas.mpl_connect("axes_leave_event", self._on_mouse_leave)
        self._canvas.mpl_connect("button_press_event", self._on_peak_press)
        self._canvas.mpl_connect("button_release_event", self._on_peak_release)
        self._canvas.mpl_connect("key_press_event", self._on_peak_key)
        self._redraw()

    # -- public state --------------------------------------------------------

    @property
    def traces(self) -> list[Trace]:
        return list(self._traces)

    def arrangement(self) -> str:
        return self._arrangement

    def set_arrangement(self, arrangement: str) -> None:
        if arrangement not in (self.ARRANGEMENT_OVERLAY, self.ARRANGEMENT_STACKED):
            return
        self.push_undo()
        self._arrangement = arrangement
        self._y_limits = None   # stacking changes the frame entirely
        self._stack_step = None
        self._redraw()
        # Frame what the new arrangement actually drew. Switching layout is an
        # explicit "show me it this way", and the offsets that suit one layout
        # do not suit the other: after bottoming a stack, the offsets are
        # large, and the overlay frame -- which is built from raw data and
        # ignores offsets by design -- left the traces outside it. That is the
        # same disappearing-spectrum fault as the stacked one, in the other
        # direction.
        self.fit_to_drawn()

    def set_ppm_range(self, left: float, right: float) -> None:
        """ppm axes descend, so left must be the HIGHER value."""
        if left <= right:
            return
        self.push_undo("range")
        self._ppm_range = (left, right)
        # The vertical frame is derived from the data in view, so a new
        # horizontal window means a new vertical one. Without this, zooming
        # into a quiet region kept the scale set by peaks outside it and the
        # region of interest stayed a flat line.
        self._y_limits = None
        self._stack_step = None
        self._redraw()

    def full_range(self) -> None:
        """Show everything: the union of every trace's span, in every axis.

        The 2D ranges are cleared too. Only _ppm_range was reset before, so in
        2D mode -- where the view is driven by _f1_range and _f2_range -- the
        Full button cleared a value nothing was reading and appeared to do
        nothing at all. Union rather than intersection, so a spectrum with a
        wider sweep is shown in full rather than cropped to its neighbour.
        """
        self.push_undo()
        self._ppm_range = None
        self._f1_range = None
        self._f2_range = None
        self._y_limits = None   # the vertical frame follows the window
        self._stack_step = None
        self._redraw()
        self.viewChanged.emit()

    HALVES = ("left", "right")

    def half_range(self, side: str) -> bool:
        """Show the left or right half of the full ppm span (F2 in 2D).

        The Left / Right buttons beside Full: the same span Full shows, cut at
        its midpoint, so on a 1H axis Left lands on the amide/aromatic region
        (a 15N HSQC) and Right on the aliphatic/methyl region (a methyl HMQC).
        A half of the DATA rather than fixed ppm limits, so it works for any
        nucleus and sweep width without a setting.

        In 2D the indirect dimension (F1) is shown in full, as Full does: the
        button chooses a half of the map, not a zoom of the current view. The
        vertical frame is refitted like any new ppm window.

        Returns False, changing nothing, when there is no span to halve.
        """
        if side not in self.HALVES:
            raise ValueError(f"side must be 'left' or 'right', not {side!r}")
        two_d = self.mode() == "2D"
        bounds = self.f2_bounds() if two_d else self.ppm_bounds()
        if bounds is None:
            return False
        high, low = bounds
        if not (np.isfinite(high) and np.isfinite(low) and high > low):
            return False
        middle = (high + low) / 2.0
        half = (high, middle) if side == "left" else (middle, low)
        self.push_undo()
        if two_d:
            self._f2_range = half
            self._f1_range = None
        else:
            self._ppm_range = half
        self._y_limits = None   # the vertical frame follows the window
        self._stack_step = None
        self._redraw()
        self.viewChanged.emit()
        return True

    def _visible_1d(self) -> list:
        """Visible traces that actually carry 1D data.

        2D traces keep empty ppm/intensity arrays -- their data lives in
        matrix/ppm_f1/ppm_f2 -- so any 1D-only operation must filter them out.
        Passing an empty array to np.nanmax raises "zero-size array to
        reduction operation", which crashed the app the moment a 2D spectrum
        was dropped. Every 1D-only routine goes through this.
        """
        return [
            t for t in self._traces
            if t.visible and not t.is_2d and t.ppm.size and t.intensity.size
        ]

    def ppm_range(self):
        """The range currently displayed, or None when showing everything."""
        return self._ppm_range

    def f1_range(self):
        return self._f1_range

    def f2_range(self):
        return self._f2_range

    def ppm_bounds(self) -> tuple[float, float] | None:
        """Union of every visible trace's ppm span, or None if nothing loaded.

        Union rather than intersection: the range control should be able to
        show everything that exists, not only the overlap.
        """
        visible = self._visible_1d()
        if not visible:
            return None
        left = max(float(np.nanmax(t.ppm)) for t in visible)
        right = min(float(np.nanmin(t.ppm)) for t in visible)
        return (left, right)

    def clear(self) -> None:
        """Reset the canvas completely -- traces, selection, and ppm range.

        A true "start over", not just removing the lines: leaving a stale ppm
        range or selection behind after clearing is what makes the next drop
        appear on a nonsensical axis.
        """
        self.push_undo()   # clearing the canvas must be reversible
        self._traces.clear()
        self._ppm_range = None
        self._f1_range = None
        self._f2_range = None
        self._selected_index = None
        self._y_limits = None
        self._y_range = None    # an empty canvas has nothing to stay zoomed on
        self._stack_gain = 1.0
        self._redraw()
        self._emit_mode_if_changed()
        self.tracesChanged.emit()

    # -- selection and per-trace vertical scaling ----------------------------

    def selected_index(self) -> int | None:
        return self._selected_index

    def select_trace(self, index: int | None) -> None:
        """Select which trace the wheel / y-scale controls act on.

        None means 'nothing selected'; out-of-range indexes are ignored rather
        than raising, since a selection can outlive the trace it referred to.
        """
        if index is None:
            self._selected_index = None
        elif 0 <= index < len(self._traces):
            self._selected_index = index
        else:
            return
        # Deliberately does NOT emit tracesChanged: that rebuilds the spectra
        # list, which would wipe a multi-selection the moment a second
        # spectrum was picked -- exactly what stopped Subtract working.
        self._redraw()

    def selected_trace(self) -> Trace | None:
        if self._selected_index is None:
            return None
        if not (0 <= self._selected_index < len(self._traces)):
            return None
        return self._traces[self._selected_index]

    def set_y_scale(self, index: int, scale: float) -> None:
        """Set one trace's vertical scale. Non-positive values are refused --
        a zero or negative scale would flatten or invert the spectrum, which
        is never what a scale control is meant to do."""
        if not (0 <= index < len(self._traces)):
            return
        if scale <= 0 or not np.isfinite(scale):
            return
        scale = max(MIN_Y_SCALE, min(float(scale), MAX_Y_SCALE))
        self.push_undo(("scale", index))
        self._traces[index].y_scale = scale
        # NOT cleared for stacked mode. Re-fitting on every scale change made
        # turning one spectrum up shrink all the others, because the frame
        # grew to contain it. Holding the frame lets the scaled spectrum grow
        # into -- and past -- its lane and be clipped at the canvas edge,
        # leaving its neighbours exactly where they were. Fit Y re-fits.
        self._redraw()
        self.tracesChanged.emit()

    def nudge_y_scale(self, index: int, factor: float) -> None:
        """Multiply a trace's scale (wheel steps). Clamped to a sane range so
        a fast scroll cannot drive it to zero or to a value that overflows."""
        if not (0 <= index < len(self._traces)):
            return
        current = self._traces[index].y_scale
        new = current * float(factor)
        # Clamped to a range where the spectrum stays findable. The old
        # ceiling of 1e9 let a few scroll notches launch a trace far off
        # screen with no obvious way back.
        new = max(MIN_Y_SCALE, min(new, MAX_Y_SCALE))
        self.set_y_scale(index, new)

    def set_y_offset(self, index: int, offset: float) -> None:
        if not (0 <= index < len(self._traces)):
            return
        if not np.isfinite(offset):
            return
        self.push_undo(("offset", index))
        self._traces[index].y_offset = float(offset)
        # Offset moves the spectrum within the existing frame and NOTHING
        # else. It must not clear _y_limits: doing so recomputed the whole
        # frame from the lane positions, which rescaled the view so that every
        # spectrum appeared to resize when only one was moved. Offset is a
        # translation, not a zoom. The frame is fixed by the lane layout (see
        # _stacked_frame), which is deliberately built to hold offsets up to
        # the range the spin box allows, so a trace cannot be moved out of it.
        self._redraw()
        self.tracesChanged.emit()

    def nudge_y_offset(self, index: int, delta: float) -> None:
        if not (0 <= index < len(self._traces)):
            return
        self.set_y_offset(index, self._traces[index].y_offset + float(delta))

    def set_x_offset(self, index: int, offset: float) -> None:
        """Shift one spectrum along the ppm axis. Pure translation.

        The same rule as set_y_offset, for the same reason: this must NOT
        clear _ppm_range. Re-fitting the x limits to include the shifted trace
        would widen the frame every time one spectrum was nudged, so every
        OTHER spectrum would appear to slide and compress while the user was
        adjusting a single one. That regression was fixed once already on the
        y axis; it is exactly as wrong here.

        The consequence is deliberate: shift far enough and the trace runs off
        the edge of the view, rather than the view chasing it. The spin box is
        bounded to a fraction of the spectrum width so that cannot happen by
        accident.
        """
        if not (0 <= index < len(self._traces)):
            return
        if not np.isfinite(offset):
            return
        self.push_undo(("x_offset", index))
        self._traces[index].x_offset = float(offset)
        self._redraw()
        self.tracesChanged.emit()

    def nudge_x_offset(self, index: int, delta: float) -> None:
        if not (0 <= index < len(self._traces)):
            return
        self.set_x_offset(index, self._traces[index].x_offset + float(delta))

    def clear_x_offsets(self) -> None:
        """Return every spectrum to its true chemical shift.

        Offered as one action because that is how it is needed: having aligned
        several traces by eye, a user checking whether a difference is real
        wants them all back at once, not one at a time.
        """
        if not any(t.x_offset for t in self._traces):
            return
        self.push_undo(("x_offset_all", None))
        for trace in self._traces:
            trace.x_offset = 0.0
        self._redraw()
        self.tracesChanged.emit()

    def drawn_ppm(self, trace) -> np.ndarray:
        """The ppm axis AS DRAWN for this trace, shift included.

        A single place where the shift is applied, so the plot, the exports
        and the frame calculation cannot disagree about where a trace is.
        """
        if not trace.x_offset:
            return trace.ppm
        return np.asarray(trace.ppm, dtype=float) + float(trace.x_offset)

    def _on_scroll(self, event) -> None:
        """Wheel over the plot: zoom, or scale the selected trace.

        Three jobs on one wheel, resolved by the two zoom toggles:

        * either toggle on  -> zoom the view (both axes if both are on)
        * neither on        -> scale the SELECTED trace vertically

        The zoom checks come FIRST, and before the selection check, because
        zooming applies to the whole view and must not require a spectrum to
        be selected -- an earlier ordering would have made the new Y zoom
        silently dead until the user happened to click a trace.

        With no selection and no zoom mode the wheel does nothing, rather than
        scaling an arbitrary trace: guessing which spectrum was meant would be
        worse than requiring a click first.
        """
        step = getattr(event, "step", 0) or 0
        if step == 0:
            button = getattr(event, "button", None)
            step = 1 if button == "up" else (-1 if button == "down" else 0)
        if step == 0:
            return
        # ~10% per notch, direction following the scroll.
        factor = 1.1 if step > 0 else (1.0 / 1.1)
        if self._zoom_mode or self._y_zoom_mode:
            # Scrolling up magnifies, so the RANGE shrinks.
            self._zoom_about(event, 1.0 / factor)
            return
        index = self._selected_index
        if index is None:
            return
        self.nudge_y_scale(index, factor)

    # -- undo / redo ---------------------------------------------------------
    #
    # Snapshots record the STATE OF THE VIEW, not the data: the trace objects
    # themselves are held by reference, and only their mutable display fields
    # are copied. Undo therefore never re-reads a spectrum -- which rules out
    # the obvious alternative of reusing session_state()/restore_session(),
    # since that reloads every file from disk and would make undoing a scale
    # change cost a round trip per spectrum on a network share.
    #
    # Holding the removed Trace objects alive in the stack is also what makes
    # undoing a Remove instant and exact, data included.

    UNDO_DEPTH = 40

    # Space kept clear on the right for the crosshair's y-value label. It is
    # drawn OUTSIDE the axes, and tight_layout cannot know about an artist
    # added after it runs -- so without reserving this, the label was placed
    # correctly and then clipped off at the figure edge.
    RIGHT_MARGIN = 0.93

    def _snapshot(self) -> dict:
        return {
            "traces": [
                (t, t.y_scale, t.y_offset, t.x_offset, t.visible, t.color,
                 t.line_width, t.line_style, t.label_pos, t.label_offset,
                 t.color_negative, t.show_negative)
                for t in self._traces
            ],
            "contour_sign": self._contour_sign,
            "ppm": self._ppm_range,
            "f1": self._f1_range,
            "f2": self._f2_range,
            "arrangement": self._arrangement,
            "selected": self._selected_index,
            "y_limits": self._y_limits,
            "y_range": self._y_range,
            "stack_step": self._stack_step,
            "stack_gain": self._stack_gain,
        }

    def _apply_snapshot(self, snap: dict) -> None:
        self._traces = [entry[0] for entry in snap["traces"]]
        for (trace, scale, offset, x_offset, visible, color, width, style,
             label_pos, label_offset, color_negative,
             show_negative) in snap["traces"]:
            trace.y_scale, trace.y_offset, trace.visible = scale, offset, visible
            trace.x_offset = x_offset
            trace.color, trace.line_width, trace.line_style = color, width, style
            trace.label_pos, trace.label_offset = label_pos, label_offset
            trace.color_negative = color_negative
            trace.show_negative = show_negative
        self._ppm_range = snap["ppm"]
        self._f1_range = snap["f1"]
        self._f2_range = snap["f2"]
        self._arrangement = snap["arrangement"]
        self._selected_index = snap["selected"]
        self._y_limits = snap["y_limits"]
        # .get, not [], so a snapshot taken before this field existed (one
        # already on the undo stack when a session was restored) still applies
        # instead of raising KeyError halfway through an undo.
        self._y_range = snap.get("y_range")
        self._stack_step = snap["stack_step"]
        # .get with a default, for snapshots taken before this existed.
        self._stack_gain = snap.get("stack_gain", 1.0)
        self._contour_sign = snap.get("contour_sign", self._contour_sign)
        self._redraw()
        self.tracesChanged.emit()
        self.viewChanged.emit()
        self.historyChanged.emit()

    # Bounds on the stacked display gain. Not decoration: without a floor a
    # few notches down flatten every trace to an invisible line, and without a
    # ceiling a few notches up put them so far past the frame that the canvas
    # shows nothing but vertical strokes -- both look like the spectra have
    # been lost, and both are reached in a couple of seconds of scrolling.

    COALESCE_SECONDS = 1.0

    def push_undo(self, key=None) -> None:
        """Record the current state before something changes it.

        ``key`` groups a burst of changes into ONE undo step. A spin box emits
        valueChanged on every keystroke, so typing "21.114" fired five
        separate changes and pushed five snapshots -- one undo then moved the
        scale from 21.114 to 21.11, which is indistinguishable from undo doing
        nothing at all. That was the reported fault. Repeated changes carrying
        the same key within a second are folded into the snapshot already
        taken, which is the state before the burst began, so one undo reverts
        the whole edit.

        Any new action clears the redo stack: once history has branched, the
        old forward path no longer describes anything reachable, and offering
        Redo for it would restore a state the user never returns to.
        """
        now = time.monotonic()
        if (key is not None and key == self._last_undo_key
                and now - self._last_undo_at < self.COALESCE_SECONDS):
            self._last_undo_at = now      # still typing: keep the burst open
            return
        self._last_undo_key, self._last_undo_at = key, now
        self._undo.append(self._snapshot())
        del self._undo[:-self.UNDO_DEPTH]
        if self._redo:
            self._redo.clear()
        self.historyChanged.emit()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        # End any open burst, so the next edit starts its own step rather than
        # being folded into the one just undone.
        self._last_undo_key = None
        self._redo.append(self._snapshot())
        self._apply_snapshot(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._apply_snapshot(self._redo.pop())
        return True

    # -- zooming -------------------------------------------------------------

    def set_zoom_mode(self, enabled: bool) -> None:
        """Wheel zooms about the cursor and dragging selects a box to zoom to.

        A mode rather than a modifier key: scaling the selected trace with the
        wheel and zooming with the wheel are both wanted often, and holding a
        key while scrolling is awkward. Off by default, so the wheel keeps the
        meaning it already had.
        """
        self._zoom_mode = bool(enabled)
        self._cancel_zoom_band()
        self._rest_cursor()

    def zoom_mode(self) -> bool:
        return self._zoom_mode

    def set_y_zoom_mode(self, enabled: bool) -> None:
        """Wheel zooms the VERTICAL range, all spectra together; dragging
        selects a band of heights to zoom to.

        Independent of the horizontal toggle rather than exclusive with it:
        with both on the wheel zooms both axes at once, which is what the 2D
        view has always done and is the obvious reading of two separate
        switches. Turning this on does not disturb any zoom already applied.

        Distinct from the wheel's default job of scaling the SELECTED trace.
        That scales one spectrum against the others and changes their
        relationship; this magnifies the whole view and changes nothing
        between them.
        """
        self._y_zoom_mode = bool(enabled)
        self._cancel_zoom_band()
        self._rest_cursor()

    def _rest_cursor(self) -> None:
        """A cross while a drag on the plot selects a region."""
        zooming = self._zoom_mode or self._y_zoom_mode
        self._canvas.setCursor(Qt.CrossCursor if zooming else Qt.ArrowCursor)

    def _only_heights(self) -> bool:
        """Y zoom alone: the dragged box spans the plot from side to side."""
        return self._y_zoom_mode and not self._zoom_mode and not self._peak_box

    def y_zoom_mode(self) -> bool:
        return self._y_zoom_mode

    def stack_gain(self) -> float:
        """Display magnification of the traces in stacked mode.

        1.0 means unzoomed. Lane positions are never affected by it.
        """
        return self._stack_gain

    def y_range(self) -> tuple[float, float] | None:
        """The explicit vertical window, or None when it is automatic."""
        return self._y_range

    def set_y_range(self, low: float, high: float) -> None:
        """Pin the vertical window explicitly.

        Rejects an inverted or degenerate pair rather than applying it: a
        zero-height axis renders as a blank plot with no obvious way back,
        which reads as the application having crashed.
        """
        try:
            low, high = float(low), float(high)
        except (TypeError, ValueError):
            return
        if not (np.isfinite(low) and np.isfinite(high)):
            return
        if high <= low:
            return
        self.push_undo("y_zoom")
        self._y_range = (low, high)
        self._redraw()
        self.viewChanged.emit()

    def reset_y_zoom(self) -> None:
        """Hand the vertical axis back to automatic framing."""
        if self._y_range is None and self._stack_gain == 1.0:
            return
        self.push_undo("y_zoom")
        self._y_range = None
        self._y_limits = None
        self._stack_gain = 1.0
        self._redraw()
        self.viewChanged.emit()

    def set_trace_opacity(self, opacity: float) -> None:
        """Alpha for every plotted line and contour.

        Superimposed 2D maps hide each other where they overlap, which is
        precisely where the interesting comparison is; partial opacity lets
        both be read at a crossing.
        """
        if not np.isfinite(opacity):
            return
        self._opacity = max(0.05, min(float(opacity), 1.0))
        self._redraw()

    def trace_opacity(self) -> float:
        return self._opacity

    def set_cursor_decimals(self, digits: int) -> None:
        self._cursor_decimals = max(0, min(int(digits), 6))

    def cursor_decimals(self) -> int:
        return self._cursor_decimals

    def _zoom_axis(self, low: float, high: float, centre: float,
                   factor: float) -> tuple:
        """Scale a range about `centre`. Order of the pair is preserved, so
        this works unchanged on a descending ppm axis."""
        return (
            centre + (low - centre) * factor,
            centre + (high - centre) * factor,
        )

    def _zoom_about(self, event, factor: float) -> None:
        """Zoom the visible range about the cursor.

        Keeping the point under the cursor fixed is the whole point: zooming
        about the centre of the plot walks the peak of interest off the edge
        and turns one gesture into three.
        """
        if event.xdata is None and event.ydata is None:
            return
        self.push_undo("zoom")
        if self.mode() == "2D":
            self._zoom_2d(event, factor)
        else:
            self._zoom_1d(event, factor)
        self._redraw()
        self.viewChanged.emit()

    def _zoom_2d(self, event, factor: float) -> None:
        """Both ppm axes. F1 is the vertical one here, so the Y toggle drives
        it -- but the horizontal toggle has always zoomed BOTH in 2D and that
        is left exactly as it was, or turning Y zoom off would silently remove
        behaviour people already rely on."""
        f2 = self._f2_range or self.f2_bounds()
        f1 = self._f1_range or self.f1_bounds()
        if self._zoom_mode and f2 is not None and event.xdata is not None:
            self._f2_range = self._zoom_axis(
                f2[0], f2[1], float(event.xdata), factor
            )
        if (self._zoom_mode or self._y_zoom_mode) and f1 is not None \
                and event.ydata is not None:
            self._f1_range = self._zoom_axis(
                f1[0], f1[1], float(event.ydata), factor
            )

    def _zoom_1d(self, event, factor: float) -> None:
        """The ppm window and/or the intensity window, per the two toggles."""
        if self._zoom_mode and event.xdata is not None:
            current = self._ppm_range or self.ppm_bounds()
            if current is not None:
                left, right = self._zoom_axis(
                    current[0], current[1], float(event.xdata), factor
                )
                # A descending axis that has collapsed or flipped would draw
                # an empty plot; refusing leaves the view as it was.
                if left > right:
                    self._ppm_range = (left, right)
                    # The horizontal window changing means the vertical
                    # AUTOMATIC frame must be recomputed -- but an explicit
                    # Y zoom is a stated intention and outranks that.
                    if self._y_range is None:
                        self._y_limits = None
                        self._stack_step = None
        if self._y_zoom_mode and self._arrangement == self.ARRANGEMENT_STACKED:
            # Stacked mode magnifies the traces instead of moving the window.
            # Nothing here touches _y_range, _y_limits or _stack_step, so the
            # lanes and the frame stay exactly where they are and no spectrum
            # can be zoomed out of sight.
            #
            # factor < 1 means "zoom in" (the caller inverts it), so the gain
            # is the reciprocal.
            if factor > 0:
                gain = self._stack_gain / factor
                # No ceiling and no floor. A weak signal beside a strong one
                # can need magnification of many orders of magnitude to read
                # at all, and a limit there just stops the wheel doing
                # anything with no explanation. The only rejection is a value
                # that is not a usable number: infinity or zero would draw a
                # blank plot with no way back, which is not a big zoom, it is
                # a broken one.
                if np.isfinite(gain) and gain > 0:
                    self._stack_gain = gain
            return
        if self._y_zoom_mode and event.ydata is not None:
            low, high = self._current_y_window()
            if low is not None:
                new_low, new_high = self._zoom_axis(
                    low, high, float(event.ydata), factor
                )
                if new_high > new_low and np.isfinite(new_low) \
                        and np.isfinite(new_high):
                    self._y_range = (new_low, new_high)

    def _current_y_window(self):
        """The vertical window in force, explicit or as drawn.

        Falls back to the axes' own limits so the first wheel notch zooms
        about what the user can actually see, rather than about a frame that
        has not been computed yet.
        """
        if self._y_range is not None:
            return self._y_range
        if self._y_limits is not None:
            return self._y_limits
        try:
            low, high = self._axes.get_ylim()
        except (AttributeError, ValueError):   # pragma: no cover
            return (None, None)
        if not (np.isfinite(low) and np.isfinite(high)) or high <= low:
            return (None, None)
        return (float(low), float(high))

    def _click_slop(self) -> float:
        """CLICK_SLOP_PIXELS in matplotlib's display units.

        matplotlib's display coordinates are physical pixels: on a Retina or
        a scaled Windows display there are two (or 1.5) per logical pixel, and
        an unscaled threshold would be half as far on screen there.
        """
        try:
            ratio = float(getattr(self._canvas, "device_pixel_ratio", 1.0))
        except (TypeError, ValueError):   # pragma: no cover - defensive
            ratio = 1.0
        if not math.isfinite(ratio) or ratio <= 0:
            ratio = 1.0
        return CLICK_SLOP_PIXELS * ratio

    def _pixel_distance(self, axes, a, b):
        """|dx|, |dy| in display pixels between two DATA points on ``axes``."""
        (x0, y0), (x1, y1) = axes.transData.transform([a, b])
        return abs(float(x1) - float(x0)), abs(float(y1) - float(y0))

    def _begin_zoom_band(self, event) -> bool:
        axes = event.inaxes
        if axes is None or event.xdata is None or event.ydata is None:
            return False
        # A box already open means its release was never seen (released over
        # another window, say). Drop it rather than orphan its rectangle.
        self._cancel_zoom_band()
        self._clear_crosshair()
        # Not drawn by matplotlib (animated): each step of the drag would
        # render every contour and peak list again, and the box would trail
        # behind the pointer. Qt draws it over the picture.
        rect = Rectangle((float(event.xdata), float(event.ydata)), 0, 0,
                         fill=False, animated=True)
        axes.add_patch(rect)
        self._zoom_band = (axes, float(event.xdata), float(event.ydata), rect)
        return True

    def _band_point(self, event):
        """The pointer in the zoom box's OWN data coordinates, kept inside its
        frame -- or None if there is no usable position.

        Computed from the pixel position rather than event.xdata: outside the
        frame xdata is None (the old code then cancelled the zoom, so dragging
        past the edge to zoom up to the edge did nothing), and over another
        2D panel it is in that panel's coordinates.
        """
        if self._zoom_band is None:
            return None
        axes = self._zoom_band[0]
        x_pix, y_pix = getattr(event, "x", None), getattr(event, "y", None)
        if x_pix is None or y_pix is None:
            return None
        try:
            x, y = axes.transData.inverted().transform(
                (float(x_pix), float(y_pix))
            )
        except (TypeError, ValueError):   # pragma: no cover - defensive
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        x_low, x_high = sorted(axes.get_xlim())
        y_low, y_high = sorted(axes.get_ylim())
        return (min(max(float(x), x_low), x_high),
                min(max(float(y), y_low), y_high))

    def _update_zoom_band(self, event) -> None:
        point = self._band_point(event)
        if point is None:
            return
        axes, x0, y0, rect = self._zoom_band
        x1, y1 = point
        if self._only_heights():
            x0, x1 = axes.get_xlim()
        rect.set_bounds(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        (left, a), (right, b) = axes.transData.transform([(x0, y0), (x1, y1)])
        height = self._figure.bbox.height
        self._canvas.drawRectangle([left, height - a, right - left, a - b])

    def _cancel_zoom_band(self) -> None:
        if self._zoom_band is None:
            return
        rect = self._zoom_band[3]
        try:
            rect.remove()
        except (ValueError, NotImplementedError):   # already gone in a redraw
            pass
        self._zoom_band = None
        self._canvas.drawRectangle(None)

    def _finish_zoom_band(self, event) -> None:
        """Apply the dragged box. A click is never a zoom.

        Each axis of the box is applied only if the pointer travelled at
        least CLICK_SLOP_PIXELS along it on screen. Both short: it was a
        click, and the view is left exactly as it was -- the range last
        applied stays. One short: a flat or thin box zooms the other axis
        only, instead of the old all-or-nothing rule that ignored a purely
        horizontal drag and accepted any 1-pixel tremor.
        """
        if self._zoom_band is None:
            return
        axes, x0, y0, _rect = self._zoom_band
        end = self._band_point(event)
        self._cancel_zoom_band()
        # The axes can have been replaced by a redraw during the drag (a
        # spectrum finishing loading, a 2D re-layout); its limits are then
        # stale and a box measured against them would be meaningless.
        if end is None or axes not in self._figure.axes:
            return
        x1, y1 = end
        dx, dy = self._pixel_distance(axes, (x0, y0), (x1, y1))
        slop = self._click_slop()
        wide, tall = dx >= slop and not self._only_heights(), dy >= slop
        if not (wide or tall):
            return

        high_x, low_x = max(x0, x1), min(x0, x1)
        low_y, high_y = min(y0, y1), max(y0, y1)
        if self.mode() == "2D":
            # F1 (vertical) and F2 (horizontal) are both chemical shifts.
            self.push_undo()
            if wide:
                self._f2_range = (high_x, low_x)
            if tall:
                self._f1_range = (high_y, low_y)
        else:
            stacked = self._arrangement == self.ARRANGEMENT_STACKED
            # Only the HEIGHT of the box can be used with Y zoom on, and only
            # in overlay: in stacked mode an explicit vertical window crops
            # the fixed lanes and whole spectra vanish (HANDOFF 4.r).
            use_height = tall and self._y_zoom_mode and not stacked
            magnify = tall and stacked and self._only_heights()
            if not (wide or use_height or magnify):
                return
            self.push_undo()
            if magnify:
                # As the wheel does: the lanes stay, the spectra grow, by as
                # much as the box would have to grow to fill the plot.
                bottom, top = sorted(axes.get_ylim())
                gain = self._stack_gain * (top - bottom) / (high_y - low_y)
                if np.isfinite(gain):
                    self._stack_gain = gain
            if wide:
                self._ppm_range = (high_x, low_x)
            if use_height:
                # With Y zoom on, a dragged box means the box.
                self._y_range = (low_y, high_y)
            elif wide and self._y_range is None:
                # A new horizontal window re-frames the AUTOMATIC vertical
                # frame -- but never an explicit Y zoom, which only Fit Y,
                # reset_y_zoom and Clear may discard (HANDOFF 4.s). The old
                # code set _y_range = None here, so an X box zoom silently
                # threw a Y zoom away.
                self._y_limits = None
                self._stack_step = None
        self._redraw()
        self.viewChanged.emit()

    # -- appearance preferences ---------------------------------------------

    def set_default_line_width(self, width: float) -> None:
        """Applies to every trace, including ones already drawn."""
        if width <= 0 or not np.isfinite(width):
            return
        self._default_line_width = float(width)
        for trace in self._traces:
            trace.line_width = float(width)
        self._redraw()

    def default_line_width(self) -> float:
        return self._default_line_width

    def set_trace_line_width(self, index: int, width: float) -> None:
        if not (0 <= index < len(self._traces)):
            return
        if width <= 0 or not np.isfinite(width):
            return
        self._traces[index].line_width = float(width)
        self._redraw()

    def set_trace_color(self, index: int, color: str) -> None:
        if not (0 <= index < len(self._traces)):
            return
        if not color:
            return
        self._traces[index].color = color
        self._redraw()
        self.tracesChanged.emit()

    def set_palette(self, colors: list[str]) -> None:
        """Replace the colour cycle and recolour existing traces in order."""
        if not colors:
            return
        self._palette_override = list(colors)
        for i, trace in enumerate(self._traces):
            trace.color = colors[i % len(colors)]
            # The pair follows the new colour: an explicit negative colour
            # chosen against the OLD one would no longer be its partner.
            trace.color_negative = None
        self._redraw()
        self.tracesChanged.emit()

    def _active_palette(self) -> list[str]:
        return self._palette_override or _palette()

    def set_trace_visible(self, index: int, visible: bool) -> None:
        if not (0 <= index < len(self._traces)):
            return
        self._traces[index].visible = bool(visible)
        # Deliberately does NOT refit the frame. Hiding a spectrum is a
        # viewing action, not a change to the data being framed: refitting
        # made everything jump in scale the moment a box was unticked, and
        # re-ticking it did not restore the previous view. Only adding or
        # removing spectra, or switching arrangement, re-fits.
        self._redraw()
        self.tracesChanged.emit()

    def remove_trace(self, path: Path) -> None:
        # Snapshot BEFORE the removal, so the discarded Trace object stays
        # alive in the undo stack and coming back costs nothing -- no re-read
        # of the file, which on a share is the difference between instant and
        # a second per spectrum.
        snapshot = self._snapshot()
        before = len(self._traces)
        self._traces = [t for t in self._traces if t.path != Path(path)]
        if len(self._traces) != before:
            self._undo.append(snapshot)
            del self._undo[:-self.UNDO_DEPTH]
            self._redo.clear()
            self.historyChanged.emit()
            self._y_limits = None   # trace set changed -> refit
            self._redraw()
            self.tracesChanged.emit()

    # -- loading -------------------------------------------------------------

    def add_dataset(self, path, label: str, dimensionality: int = 1,
                    pulse_program: str = "", nucleus: str = "") -> None:
        """Queue one dataset for loading and drawing."""
        path = Path(path)
        if any(t.path == path for t in self._traces):
            # Already shown: not a duplicate -- but re-read it if TopSpin has
            # rewritten it since (it used to be ignored, so a reprocessed
            # spectrum could not be brought in without removing it first).
            self.reload_plotted([path])
            return

        # Mixing dimensionalities in one figure is refused with an explicit
        # message. A 2D contour map and a 1D trace share no meaningful vertical
        # axis, so silently accepting the drop would produce a figure that
        # looks fine and means nothing.
        # Only checked when the dimensionality is already known. A row
        # dropped before anything read it reports 0, and is treated exactly
        # like the several-at-once case below: dropping a 1D and a 2D in one
        # go is deliberately allowed and draws a panel each, so refusing this
        # one on arrival would contradict that.
        existing = [t for t in self._traces if t.visible]
        if existing and dimensionality in (1, 2):
            current_2d = any(t.is_2d for t in existing)
            incoming_2d = dimensionality == 2
            if current_2d != incoming_2d:
                self.dimensionalityRefused.emit(
                    f"Canvas is in {'2D' if current_2d else '1D'} mode. "
                    f"Clear it before adding a "
                    f"{'2D' if incoming_2d else '1D'} spectrum."
                )
                return
        # The position this dataset will occupy, decided NOW, at queue time.
        #
        # Loads run on a thread pool and finish in whatever order the
        # filesystem and scheduler produce, so appending on arrival ordered
        # the traces by completion, not by what the user dropped. Dropping
        # four spectra could list them in any order -- and because the colour
        # comes from the position, give them different colours each time. On a
        # network share, where read times vary, the same drop could come out
        # differently twice in a row.
        #
        # In flight plus already loaded is exactly the index this dataset
        # would have had if loading were instantaneous.
        position = len(self._traces) + len(self._inflight)
        self._drops += 1
        self._pending_meta[Path(path)] = {
            "pulse_program": pulse_program, "nucleus": nucleus,
            "position": position, "drop_order": self._drops,
        }
        task = _LoadTask(self._reader, path, label, dimensionality)
        task.signals.stamped.connect(self._on_stamped)
        task.signals.loaded.connect(self._on_loaded)
        task.signals.loaded2d.connect(self._on_loaded_2d)
        task.signals.failed.connect(self._on_failed)
        # Hold a reference: QThreadPool does not keep the Python object alive,
        # and losing it mid-flight would silently discard the result.
        self._inflight.add(task)
        self._pool.start(task)

    # -- reloading -------------------------------------------------------------

    def reload_plotted(self, paths=None) -> int:
        """Re-read plotted spectra whose processed files changed on disk.

        Refresh All calls this for every plotted spectrum (``paths`` None).
        Each check is a few stats on a worker; only a spectrum whose 1r/2rr
        or procs changed (TopSpin reprocessed it, a copy brought a new one)
        is read again. Its data are replaced IN PLACE: colour, scale,
        offsets, visibility, label and the view stay as they were.
        Returns how many checks were started; reloadFinished reports the
        outcome when the last one is done.
        """
        wanted = None if paths is None else {Path(p) for p in paths}
        started = 0
        for trace in self._traces:
            if wanted is not None and trace.path not in wanted:
                continue
            if trace.path in self._reloading:
                continue
            if trace.is_difference:
                # No file behind it: reading "a::-::b" failed and Refresh
                # reported a difference as unreadable. It is recomputed when
                # a source it was made from is re-read (_replace_data).
                continue
            old = getattr(trace, "source_stamp", None)
            task = _LoadTask(self._reader, trace.path, trace.label,
                             2 if trace.is_2d else 1, reload_from=old or ())
            task.signals.stamped.connect(self._on_stamped)
            task.signals.unchanged.connect(self._on_unchanged)
            task.signals.loaded.connect(self._on_loaded)
            task.signals.loaded2d.connect(self._on_loaded_2d)
            task.signals.failed.connect(self._on_failed)
            self._reloading.add(trace.path)
            self._inflight.add(task)
            self._pool.start(task)
            started += 1
        return started

    def _on_stamped(self, path, stamp) -> None:
        self._stamps[Path(path)] = stamp

    def _reload_done(self, path, outcome: int) -> None:
        self._reloading.discard(path)
        self._reload_counts[outcome] += 1
        if not self._reloading:
            reloaded, unchanged, failed = self._reload_counts
            self._reload_counts = [0, 0, 0]
            self.reloadFinished.emit(reloaded, unchanged, failed)

    def _on_unchanged(self, path) -> None:
        path = Path(path)
        self._inflight = {t for t in self._inflight if t._path != path}
        self._reload_done(path, 1)

    def _replace_data(self, path, **fields) -> None:
        trace = next((t for t in self._traces if t.path == path), None)
        if trace is not None:
            for name, value in fields.items():
                setattr(trace, name, value)
            trace.source_stamp = self._stamps.pop(path, None)
            self._rebuild_derived_from(trace.path)
            self._stack_step = None      # lane spacing follows the data
            self._redraw()
            self.tracesChanged.emit()
        self._reload_done(path, 0)

    def _insert_trace(self, trace, position: int) -> int:
        """Place a freshly loaded trace at the position it was DROPPED in.

        Traces already present carry their own position, so a load that
        overtakes an earlier one still lands behind it. Returns the index the
        trace ended up at.
        """
        trace.load_position = position
        index = len(self._traces)
        for i, existing in enumerate(self._traces):
            if getattr(existing, "load_position", -1) > position:
                index = i
                break
        self._traces.insert(index, trace)
        if index < len(self._traces) - 1:
            # This trace went AHEAD of traces that are already on screen, so
            # the column numbering below it is now wrong. Auto-assigned label
            # positions are cached on first draw from the then-current index;
            # without clearing them, a trace drawn alone at index 0 keeps
            # 0.985 and the trace inserted before it takes 0.985 too, so two
            # names land on top of each other. Only positions the user has
            # not touched are cleared -- a dragged or session-restored label
            # carries a label_offset and must stay exactly where it was put.
            for existing in self._traces[index + 1:]:
                if (
                    getattr(existing, "label_base_pos", None) is not None
                    and getattr(existing, "label_offset", (0.0, 0.0)) == (0.0, 0.0)
                ):
                    existing.label_pos = None
                    existing.label_base_pos = None
        return index

    def _select_added(self, selected, index: int) -> None:
        """Which spectrum is selected after the one at `index` was added.

        The first spectrum dropped becomes the selection, so the wheel and
        y-scale controls work immediately without an extra click; later ones
        leave it alone. `selected` is the trace selected before the insert.

        Except TRACT (0.9.44): the TRACT… button opens the selected spectrum,
        so with one selected, dropping a second and pressing TRACT… silently
        analysed the first again. A newly added TRACT experiment is selected;
        of several dropped together, the last one, whatever order they load in.
        """
        from ..domain.tract import is_tract_program

        if self._selected_index is None:
            self._selected_index = index
            return
        added = self._traces[index]
        if is_tract_program(added.pulse_program) and (
                selected is None
                or not is_tract_program(selected.pulse_program)
                or added.drop_order >= selected.drop_order):
            self._selected_index = index
        elif selected is not None and is_tract_program(selected.pulse_program):
            # The new one was inserted ahead: stay on the same spectrum.
            self._selected_index = next(
                i for i, trace in enumerate(self._traces) if trace is selected)

    def _slot_for(self, position: int) -> dict:
        """Style for a drop position, so colour does not depend on load order.

        Keyed on the position rather than on how many traces happen to have
        arrived, or two spectra that overtake each other end up sharing a
        colour.
        """
        return self._slot_styles[position % len(self._slot_styles)]

    def _on_loaded(self, path, ppm, intensity, label: str,
                   acquisition=None) -> None:
        path = Path(path)
        self._inflight = {t for t in self._inflight if t._path != path}
        if path in self._reloading:
            fields = {"ppm": ppm, "intensity": intensity}
            if acquisition:
                fields["ns"] = int(acquisition[0] or 0)
                fields["rg"] = float(acquisition[1] or 0.0)
            self._replace_data(path, **fields)
            return
        if any(t.path == path for t in self._traces):
            return
        meta = self._pending_meta.pop(path, {})
        position = meta.get("position", len(self._traces))
        slot = self._slot_for(position)
        trace = Trace(
            path=path, label=label, ppm=ppm, intensity=intensity,
            color=slot["color"], line_width=slot["width"],
            line_style=slot["style"],
        )
        trace.source_stamp = self._stamps.pop(path, None)
        trace.pulse_program = meta.get("pulse_program", "")
        trace.drop_order = meta.get("drop_order", self._drops)
        selected = self.selected_trace()
        index = self._insert_trace(trace, position)
        trace.nucleus = meta.get("nucleus", "")
        if acquisition:
            trace.ns = int(acquisition[0] or 0)
            trace.rg = float(acquisition[1] or 0.0)
        self._y_limits = None   # new trace -> recompute the frame
        self._stack_step = None
        # Autoscale on every drop. Pinning the y range at the FIRST drop
        # (an earlier mistake) meant a spectrum loaded afterwards with a
        # much smaller intensity was drawn as a flat line at zero, because
        # the axis was still scaled to the first one. Limits are recomputed
        # whenever the set of traces changes, and only held fixed while the
        # user adjusts scale/offset -- which is what makes those
        # adjustments visible.
        self._y_limits = None
        self._select_added(selected, index)
        self._redraw()
        self._emit_mode_if_changed()
        self.spectrumAdded.emit(label)
        self.tracesChanged.emit()

    def _on_loaded_2d(self, path, payload, label: str) -> None:
        path = Path(path)
        self._inflight = {t for t in self._inflight if t._path != path}
        if path in self._reloading:
            self._replace_data(path, matrix=payload["matrix"],
                               ppm_f1=payload["ppm_f1"], ppm_f2=payload["ppm_f2"])
            return
        if any(t.path == path for t in self._traces):
            return
        meta = self._pending_meta.pop(path, {})
        position = meta.get("position", len(self._traces))
        slot = self._slot_for(position)
        trace = Trace(
            path=path, label=label,
            ppm=np.asarray([]), intensity=np.asarray([]),
            color=slot["color"], line_width=slot["width"],
            line_style=slot["style"],
            color_negative=_slot_negative(slot),
            is_2d=True,
            matrix=payload["matrix"],
            ppm_f1=payload["ppm_f1"],
            ppm_f2=payload["ppm_f2"],
        )
        trace.source_stamp = self._stamps.pop(path, None)
        trace.pulse_program = meta.get("pulse_program", "")
        trace.drop_order = meta.get("drop_order", self._drops)
        selected = self.selected_trace()
        index = self._insert_trace(trace, position)
        trace.nucleus = meta.get("nucleus", "")
        self._y_limits = None
        self._select_added(selected, index)
        self._redraw()
        self._emit_mode_if_changed()
        self.spectrumAdded.emit(label)
        self.tracesChanged.emit()

    def _on_failed(self, path, message: str) -> None:
        path = Path(path)
        self._inflight = {t for t in self._inflight if t._path != path}
        self._stamps.pop(path, None)
        if path in self._reloading:
            # The plotted copy is still valid: keep it, say why the new one
            # could not be read (TopSpin still writing it, say), and do not
            # grey the explorer row -- the next Refresh simply tries again.
            self.reloadFailed.emit(str(path), message)
            self._reload_done(path, 2)
            return
        # The metadata stashed for this drop must go too. Leaving it meant a
        # failed load kept an entry keyed on that path for the rest of the
        # session, and the next successful load of the SAME dataset picked up
        # the stale PULPROG/nucleus from the attempt that failed.
        self._pending_meta.pop(path, None)
        self.loadFailed.emit(str(path), message)

    # -- drawing -------------------------------------------------------------

    def _redraw(self) -> None:
        # Every redraw, 1D ones included: removing the last 2D map switches
        # the canvas to 1D, and its matrix must not stay alive in the cache.
        self._prune_contour_cache()
        self._map_axes = []
        # 2D spectra get their own panel layout: contours cannot share an axis
        # with 1D traces meaningfully, and comparing 2D spectra means putting
        # them side by side.
        if any(t.visible and t.is_2d for t in self._traces):
            self._redraw_2d()
            return
        self._restore_single_axes()
        self._axes.clear()

        # Guard on VISIBLE traces, not merely on any traces existing: with
        # spectra loaded but all of them unchecked, the drawing code below has
        # nothing to take a max() over and previously raised ValueError,
        # crashing the redraw. Both "nothing loaded" and "all hidden" show the
        # empty state.
        visible_traces = [t for t in self._traces if t.visible]
        if not visible_traces:
            self._axes.set_xticks([])
            self._axes.set_yticks([])
            for spine in self._axes.spines.values():
                spine.set_visible(False)
            self._axes.text(
                0.5, 0.5,
                "Drag spectra here" if not self._traces
                else "All spectra hidden",
                ha="center", va="center", fontsize=13, color="#999999",
                transform=self._axes.transAxes,
            )
            self._canvas.draw_idle()
            return

        for spine in self._axes.spines.values():
            spine.set_visible(True)

        visible = visible_traces
        offset_step = 0.0
        if self._arrangement == self.ARRANGEMENT_STACKED and visible:
            # Measure the SCALED span: if a trace has been scaled up, the
            # stack spacing must grow with it or it overlaps its neighbour.
            # Measured over the VISIBLE window: a peak outside the view has
            # no business deciding how tall a lane is on screen.
            if self._stack_step is None:
                spans = []
                for t in visible:
                    seen = self._window_values(t)
                    if seen.size:
                        spans.append(
                            (float(np.nanmax(seen)) - float(np.nanmin(seen)))
                            * t.y_scale
                        )
                tallest = max(spans) if spans else 0.0
                self._stack_step = tallest * 1.05 if tallest > 0 else 1.0
            # The lane grid is REMEMBERED, not recomputed on every redraw.
            # Deriving it from the tallest scaled span each time meant turning
            # one spectrum up moved every other spectrum: scaling the middle
            # of three by 20 grew the frame 13-fold and squashed its
            # neighbours from 29% of the canvas to 2%. A stack is a fixed set
            # of lanes; scaling a spectrum makes it taller within its lane and,
            # past a point, clipped by the canvas -- which is what a stacked
            # display is expected to do. Fit Y re-establishes the grid.
            offset_step = self._stack_step

        selected = self.selected_trace()
        drawn = []
        for i, trace in enumerate(visible):
            # Per-trace vertical scale and offset, then the stacking offset.
            y = ((trace.intensity * trace.y_scale * self._stack_gain)
                 + trace.y_offset + (offset_step * i))
            width = trace.line_width
            if selected is not None and trace is selected and len(visible) > 1:
                width = width * 1.9   # make the selected trace obvious
            self._axes.plot(
                self.drawn_ppm(trace), y, color=trace.color, linewidth=width,
                linestyle=trace.line_style, label=trace.label,
                alpha=self._opacity,
            )
            drawn.append((trace, y))

        # ppm axes are conventionally DESCENDING (high ppm on the left).
        if self._ppm_range is not None:
            left, right = self._ppm_range
        else:
            left = max(float(np.nanmax(t.ppm)) for t in visible)
            right = min(float(np.nanmin(t.ppm)) for t in visible)
        self._axes.set_xlim(left, right)

        # Y limits come from the RAW data envelope (no per-trace scale or
        # offset applied), giving a STABLE frame that scaling is visible
        # against: scale a trace up and its peaks grow within the frame.
        #
        # An earlier version pinned the limits to whatever was first drawn and
        # never recomputed them. That made scaling visible but broke badly in
        # both directions -- scale down and the spectrum shrank to an invisible
        # line, scale up and it shot off the top with no way back. The frame is
        # now recomputed whenever the SET of traces changes (load, remove,
        # clear, arrangement) but deliberately NOT when scale or offset change.
        # An explicit Y zoom outranks every automatic frame. Checked before
        # the cache so that the recompute below is skipped entirely: running
        # it and then overriding would waste the work and, in stacked mode,
        # would also re-lay the lanes underneath a user who had zoomed in.
        if self._y_range is not None:
            self._axes.set_ylim(*self._y_range)
        elif self._y_limits is None:
            if self._arrangement == self.ARRANGEMENT_STACKED:
                # Stacked framing has to use the DRAWN positions. The overlay
                # rule -- frame the raw envelope, ignore scale and offset --
                # cannot work here, because the lane spacing is itself a
                # SCALED quantity. Mixing the two put the frame on one scale
                # and the traces on another: with y_scale 21 and y_offset
                # -2.04e12 the frame came out as -1.9e11..2.5e12 while the
                # lower trace was drawn at -2.04e12..7.1e10, entirely below
                # it. That is the "one spectrum is gone in stacked" report.
                self._y_limits = self._stacked_frame(visible, offset_step)
            else:
                self._y_limits = self._frame_y_limits(visible, offset_step)
            if self._y_limits is not None:
                self._axes.set_ylim(*self._y_limits)
        elif self._y_limits is not None:
            self._axes.set_ylim(*self._y_limits)

        self._axes.set_xlabel("ppm")
        if self._x_decimals is not None:
            from matplotlib.ticker import FormatStrFormatter

            self._axes.xaxis.set_major_formatter(
                FormatStrFormatter(f"%.{self._x_decimals}f")
            )
        if self._arrangement == self.ARRANGEMENT_STACKED:
            self._axes.set_yticks([])

        if self._show_grid:
            self._apply_grid(
                self._axes,
                # A horizontal grid is drawn in OVERLAY only. Stacked mode
                # gives every spectrum its own offset and scale, so a y value
                # means something different for each one; ruling lines across
                # them would imply a shared scale that does not exist. Say so
                # rather than drawing something misleading.
                horizontal=self._arrangement != self.ARRANGEMENT_STACKED,
            )
        else:
            self._axes.grid(False)

        # Each spectrum's name sits at its own top-left, anchored in DATA
        # coordinates on x but pinned relative to its own trace on y, so the
        # label travels with its spectrum when stacked -- and is not dragged
        # around by y-scaling the way a legend entry would be.
        self._draw_trace_labels(drawn, left, right)
        # After the traces, so a marker sits on top of the data it marks;
        # before tight_layout, so its value label is inside the figure and
        # does not get cropped from a saved image.
        self._draw_markers()

        self._figure.tight_layout(rect=(0, 0, self.RIGHT_MARGIN, 1))
        self._canvas.draw_idle()

    def _restore_single_axes(self) -> None:
        """Back to one axes, after a 2D multi-panel layout."""
        if len(self._figure.axes) != 1 or self._axes not in self._figure.axes:
            self._figure.clear()
            self._axes = self._figure.add_subplot(111)
            self._axes.set_facecolor("white")

    def _redraw_2d(self) -> None:
        """2D layout, following the SAME arrangement setting as 1D.

        Overlay superimposes the contour maps on one set of axes, each in its
        own colour; Stacked puts them in adjacent panels. Until 0.4.9 both
        settings drew panels, so "Overlay" and "Stacked" were the same thing
        and there was no way to superimpose at all -- which is the comparison
        that matters most in 2D. Chemical-shift perturbation work (apo against
        ligand-bound, the case in the report) is read by looking at how far
        each peak MOVED, and that only shows when the two maps share axes.
        Adjacent panels are still the right answer for maps too crowded to
        superimpose, which is why both exist.
        """
        if self._arrangement == self.ARRANGEMENT_OVERLAY:
            self._redraw_2d_overlay()
            return
        self._redraw_2d_panels()

    def _redraw_2d_overlay(self) -> None:
        """Every 2D map on one set of axes, in its own colour."""
        self._figure.clear()
        self._crosshair = None
        maps = [t for t in self._traces if t.visible and t.is_2d]
        one_d = [t for t in self._traces if t.visible and not t.is_2d]

        if one_d:
            # A 1D trace cannot share a vertical axis with a contour map: one
            # is intensity, the other is ppm. It keeps its own panel.
            axes_list = self._figure.subplots(1, 2, squeeze=False)[0]
            self._axes, one_d_axes = axes_list[0], axes_list[1]
        else:
            self._axes = self._figure.add_subplot(111)
            one_d_axes = None

        self._axes.set_facecolor("white")
        if maps:
            f2 = self._f2_range or (
                max(float(np.nanmax(t.ppm_f2)) for t in maps),
                min(float(np.nanmin(t.ppm_f2)) for t in maps),
            )
            f1 = self._f1_range or (
                max(float(np.nanmax(t.ppm_f1)) for t in maps),
                min(float(np.nanmin(t.ppm_f1)) for t in maps),
            )
            for trace in maps:
                self._draw_contours(self._axes, trace, f2, f1)
            self._axes.set_xlim(*f2)   # descending, NMR convention
            self._axes.set_ylim(*f1)
            self._map_axes = [(self._axes, list(maps))]
        self._axes.set_xlabel("F2 (ppm)")
        self._axes.set_ylabel("F1 (ppm)")
        if self._show_grid:
            # Both axes here: in 2D they are both chemical shifts, and reading
            # a peak position off a contour map is exactly what a grid helps
            # with.
            self._apply_grid(self._axes)

        # Superimposed maps have no titles to tell them apart, so each is
        # named in the corner in its own colour -- the same device the 1D
        # overlay uses, and for the same reason.
        for row, trace in enumerate(maps if self._labels_visible else []):
            name = self._axes.text(
                0.01, 0.99 - row * 0.045, trace.label,
                transform=self._axes.transAxes,
                ha="left", va="top", color=self._name_colour_2d(trace),
                fontsize=8 * self._label_scale,
            )
            self._add_sign_key(self._axes, name, trace, 8 * self._label_scale)

        if one_d_axes is not None:
            one_d_axes.set_facecolor("white")
            for trace in one_d:
                y = (trace.intensity * trace.y_scale) + trace.y_offset
                one_d_axes.plot(
                    self.drawn_ppm(trace), y, color=trace.color,
                    linewidth=trace.line_width, linestyle=trace.line_style,
                    label=trace.label,
                )
            one_d_axes.set_xlabel("ppm")

        # Pinned markers on the contour axes -- both F1 and F2 markers are
        # meaningful on a 2D map.
        self._draw_markers(self._axes)
        self._draw_peak_marks()

        self._figure.tight_layout(rect=(0, 0, self.RIGHT_MARGIN, 1))
        self._canvas.draw_idle()
        self.mapsDrawn.emit()

    def _redraw_2d_panels(self) -> None:
        """One panel per 2D spectrum, side by side, sharing the ppm axes.

        The right answer when the maps are too crowded to superimpose. Shared
        axes mean zooming one moves all, so peaks stay aligned.
        """
        self._figure.clear()
        self._crosshair = None

        panels = [t for t in self._traces if t.visible and t.is_2d]
        one_d = [t for t in self._traces if t.visible and not t.is_2d]
        total = len(panels) + (1 if one_d else 0)
        if total == 0:
            self._axes = self._figure.add_subplot(111)
            self._axes.set_facecolor("white")
            self._canvas.draw_idle()
            return

        axes_list = self._figure.subplots(
            1, total, sharex=True, sharey=True, squeeze=False
        )[0]
        self._axes = axes_list[0]

        for ax, trace in zip(axes_list, panels):
            ax.set_facecolor("white")
            f2 = self._f2_range or (
                float(np.nanmax(trace.ppm_f2)), float(np.nanmin(trace.ppm_f2))
            )
            f1 = self._f1_range or (
                float(np.nanmax(trace.ppm_f1)), float(np.nanmin(trace.ppm_f1))
            )
            self._draw_contours(ax, trace, f2, f1)
            title = ax.set_title(
                trace.label, fontsize=8 * self._label_scale,
                color=self._name_colour_2d(trace),
            )
            self._add_sign_key(ax, title, trace, 8 * self._label_scale)
            ax.set_xlabel("F2 (ppm)")
            if self._show_grid:
                self._apply_grid(ax)
            ax.set_xlim(*f2)   # descending, NMR convention
            ax.set_ylim(*f1)
        axes_list[0].set_ylabel("F1 (ppm)")
        self._map_axes = [(ax, [trace])
                          for ax, trace in zip(axes_list, panels, strict=False)]

        # Markers on every 2D panel so a shared F1/F2 line is visible across
        # all of them; the value is written once, on the first panel, rather
        # than repeated over each.
        for index, ax in enumerate(axes_list[:len(panels)]):
            self._draw_markers(ax, label=(index == 0))

        if one_d:
            ax = axes_list[-1]
            ax.set_facecolor("white")
            for trace in one_d:
                y = (trace.intensity * trace.y_scale) + trace.y_offset
                ax.plot(
                    self.drawn_ppm(trace), y, color=trace.color,
                    linewidth=trace.line_width,
                    linestyle=trace.line_style, label=trace.label,
                )
            ax.set_xlabel("ppm")

        self._draw_peak_marks()
        self._figure.tight_layout(rect=(0, 0, self.RIGHT_MARGIN, 1))
        self._canvas.draw_idle()
        self.mapsDrawn.emit()

    # ------------------------------------------------------------ peak crosses

    PEAK_COLOUR, PEAK_CHOSEN, PEAK_OTHER = "#D62728", "#FF9900", "#1B9E77"
    PEAK_DOUBTFUL, PEAK_CHECK = "#8A8A8A", "#7B3FE4"
    PEAK_PICK_PIXELS = 12
    PEAK_GRAB_PIXELS = 20

    def set_peak_marks(self, path, marks: PeakMarks | None) -> None:
        """Show (or, with None, drop) the peaks of one spectrum. Only the
        crosses are redrawn, never the contours."""
        path = Path(path)
        if marks is None:
            self._peak_marks.pop(path, None)
        else:
            self._peak_marks[path] = marks
        self._refresh_peak_marks()

    def set_peak_layers(self, layers: dict[Path, list[PeakLayer]]) -> None:
        """The peak lists shown on each spectrum, drawn in this order."""
        self._peak_layers = {Path(path): found for path, found in layers.items()}
        self._refresh_peak_marks()

    def set_peak_target(self, path) -> None:
        """The spectrum whose peaks are edited, or None while nothing edits."""
        target = None if path is None else Path(path)
        if target != self._peak_target:
            self.move_peak(0)
            self.want_peak_box(False)
        self._peak_target = target
        self._refresh_peak_marks()

    def _refresh_peak_marks(self) -> None:
        for artist in self._peak_artists:
            # already gone when the figure was cleared
            with contextlib.suppress(ValueError, NotImplementedError, AttributeError):
                artist.remove()
        self._draw_peak_marks()
        self._canvas.draw_idle()

    def _peak_ppm(self, trace, points: np.ndarray) -> np.ndarray:
        """(n, 2) F1, F2 in the plot's own ppm."""
        out = np.empty((len(points), 2))
        for d, scale in enumerate((trace.ppm_f1, trace.ppm_f2)):
            step = (float(scale[-1]) - float(scale[0])) / max(len(scale) - 1, 1)
            out[:, d] = float(scale[0]) + points[:, d] * step
        return out

    def _peak_maps(self):
        """(axes, trace, marks) of every drawn map that has peaks."""
        for ax, maps in self._map_axes:
            for trace in maps:
                if trace.path is not None and not trace.is_difference:
                    marks = self._peak_marks.get(Path(trace.path))
                    if marks is not None:
                        yield ax, trace, marks

    def _name_peak(self, ax, name: str, y: float, x: float, colour: str) -> None:
        text = ax.annotate(name, (x, y), xytext=(4, 4), textcoords="offset points",
                           fontsize=7, color=colour, clip_on=True,
                           annotation_clip=True, zorder=4.5,
                           path_effects=[withStroke(linewidth=2, foreground="white")])
        text.set_in_layout(False)
        self._peak_artists.append(text)

    def _draw_peak_layers(self) -> None:
        for ax, maps in self._map_axes:
            key = []
            for trace in maps:
                if trace.path is None or trace.is_difference:
                    continue
                for layer in self._peak_layers.get(Path(trace.path), ()):
                    at = self._peak_ppm(trace, layer.points)
                    drawn = ax.plot(
                        at[:, 1], at[:, 0], linestyle="none", marker=layer.marker,
                        markersize=8, markerfacecolor="none", color=layer.colour,
                        label=layer.title, scalex=False, scaley=False, zorder=5)
                    self._peak_artists += drawn
                    key += drawn
                    for (y, x), name in zip(at, layer.names, strict=True):
                        if name:
                            self._name_peak(ax, name, y, x, layer.colour)
            if len(key) > 1 and self._labels_visible:
                box = ax.legend(handles=key, loc="upper right", framealpha=0.85,
                                fontsize=6 * self._label_scale, handletextpad=0.1,
                                labelspacing=0.2, borderpad=0.3, markerscale=0.7)
                box.set_in_layout(False)
                self._peak_artists.append(box)

    def _draw_peak_marks(self) -> None:
        self._peak_artists = []
        self._draw_peak_layers()
        for ax, trace, marks in self._peak_maps():
            at = self._peak_ppm(trace, marks.points)
            target = Path(trace.path) == self._peak_target
            colour = self.PEAK_COLOUR if target else self.contour_colours(trace)[0]

            def put(which, at=at, ax=ax, **style):
                if which.any():
                    self._peak_artists += ax.plot(
                        at[which, 1], at[which, 0], linestyle="none",
                        scalex=False, scaley=False, **style)

            put(~marks.by_hand, marker="+", markersize=8, color=colour, zorder=5)
            put(marks.by_hand, marker="x", markersize=7, color=colour, zorder=5)
            if target and marks.other is not None:
                there = self._peak_ppm(trace, marks.other)
                put(np.ones(len(there), dtype=bool), at=there, marker="s", markersize=9,
                    markerfacecolor="none", color=self.PEAK_OTHER, zorder=4)
            if target and marks.doubtful is not None:
                there = self._peak_ppm(trace, marks.doubtful)
                put(np.ones(len(there), dtype=bool), at=there, marker="+", markersize=7,
                    color=self.PEAK_DOUBTFUL, zorder=4.8)
                for (y, x), name in zip(there, marks.doubtful_names or (), strict=False):
                    if name:
                        self._name_peak(ax, name, y, x, self.PEAK_DOUBTFUL)
            if target and marks.check is not None:
                put(marks.check, marker="D", markersize=12, markerfacecolor="none",
                    markeredgewidth=1.4, color=self.PEAK_CHECK, zorder=5.5)
            if target:
                put(marks.chosen, marker="o", markersize=13, markerfacecolor="none",
                    markeredgewidth=1.8, color=self.PEAK_CHOSEN, zorder=6)
                for (y, x), name in zip(at, marks.names, strict=True):
                    if name:
                        self._name_peak(ax, name, y, x, "#333333")

    def _target_on(self, ax):
        """The map being edited if it is drawn on these axes, else None."""
        for axes, maps in self._map_axes:
            if axes is ax:
                for trace in maps:
                    if (trace.path is not None and not trace.is_difference
                            and Path(trace.path) == self._peak_target):
                        return trace
        return None

    def _peak_place(self, ax, ident: int) -> tuple[float, float]:
        """(F1, F2) ppm of one of the target's peaks."""
        marks = self._peak_marks[self._peak_target]
        at = self._peak_ppm(self._target_on(ax), marks.points)[marks.idents.index(ident)]
        return float(at[0]), float(at[1])

    def _take_peak(self, event) -> bool:
        """Ctrl (Cmd on a Mac) held on a peak: a drag moves it, not the map.

        Qt calls the Mac's Cmd key Control; its own Ctrl + click is a right
        click there, which opens the menu with "mp" in it.
        """
        self._peak_drag = None
        if (self._target_on(event.inaxes) is None or event.guiEvent is None
                or not event.guiEvent.modifiers() & Qt.ControlModifier):
            return False
        ident = self._peak_near(event.inaxes, float(event.xdata), float(event.ydata),
                                self.PEAK_GRAB_PIXELS)
        if ident:
            f1, f2 = self._peak_place(event.inaxes, ident)
            self._peak_drag = (ident, event.inaxes, f2 - event.xdata, f1 - event.ydata)
        return True                          # beside every peak: nothing moves

    def _drag_peak(self, event) -> None:
        """The ring goes along with the pointer."""
        _, ax, dx, dy = self._peak_drag
        if event.inaxes is not ax:
            return
        self._clear_crosshair()
        ring = ax.plot([event.xdata + dx], [event.ydata + dy], marker="o", markersize=13,
                       markerfacecolor="none", markeredgewidth=1.8, scalex=False,
                       scaley=False, color=self.PEAK_CHOSEN, zorder=7)
        cross = ax.plot([event.xdata + dx], [event.ydata + dy], marker="+", markersize=10,
                        scalex=False, scaley=False, color=self.PEAK_CHOSEN, zorder=7)
        self._crosshair = (*ring, *cross)
        self._canvas.draw_idle()

    def _peak_near(self, ax, x: float, y: float, pixels: int = 0) -> int:
        """Number of the target's peak under the pointer, 0 when there is none."""
        trace = self._target_on(ax)
        marks = self._peak_marks.get(self._peak_target) if trace is not None else None
        if marks is None or not len(marks.points):
            return 0
        at = self._peak_ppm(trace, marks.points)
        far = np.hypot(*(ax.transData.transform(at[:, ::-1])
                         - ax.transData.transform((x, y))).T)
        i = int(np.argmin(far))
        ratio = float(self._canvas.devicePixelRatioF() or 1.0)
        reach = (pixels or self.PEAK_PICK_PIXELS) * ratio
        return marks.idents[i] if far[i] <= reach else 0

    def want_peak_box(self, on: bool = True) -> None:
        """The next drag draws a box around peaks, whatever the zoom switches say."""
        if on == self._peak_box:
            return
        if on:
            self.move_peak(0)
        self._peak_box = on
        self._cancel_zoom_band()
        if on:
            self._canvas.setCursor(Qt.CrossCursor)
            self._canvas.setFocus()                    # so that Esc reaches the plot
        else:
            self._rest_cursor()
        self.peakBoxWaiting.emit(on)

    def _finish_peak_box(self, event) -> None:
        axes, x0, y0, _rect = self._zoom_band
        end = self._band_point(event)
        self._cancel_zoom_band()
        if end is None or axes not in self._figure.axes:
            return
        if min(self._pixel_distance(axes, (x0, y0), end)) < self._click_slop():
            return                                     # a click: still waiting
        self.want_peak_box(False)
        marks = self._peak_marks.get(self._peak_target)
        if marks is None:
            return
        at = self._peak_ppm(self._target_on(axes), marks.points)
        low, high = np.minimum((y0, x0), end[::-1]), np.maximum((y0, x0), end[::-1])
        inside = ((at >= low) & (at <= high)).all(axis=1)
        self.peakBoxDrawn.emit(self._peak_target,
                               {n for n, yes in zip(marks.idents, inside, strict=True)
                                if yes})

    def move_peak(self, ident: int) -> None:
        """The next click is where this peak goes; 0 gives up."""
        if ident == self._peak_moving:
            return
        self._peak_moving = ident
        if ident:
            self._canvas.setCursor(Qt.CrossCursor)
            self.peakClicked.emit(self._peak_target, ident, False)
            self._canvas.setFocus()                    # so that Esc reaches the plot
        else:
            self._rest_cursor()
        self.peakMoving.emit(ident)

    def _want_peak(self, ax, x: float, y: float, moving: int = 0) -> None:
        trace = self._target_on(ax)
        if trace is None:
            return
        point = []
        for scale, ppm in ((trace.ppm_f1, y), (trace.ppm_f2, x)):
            step = (float(scale[-1]) - float(scale[0])) / max(len(scale) - 1, 1)
            point.append((ppm - float(scale[0])) / step)
        marks = self._peak_marks.get(self._peak_target)
        if not moving and marks is not None and marks.doubtful is not None:
            # on or near a grey one: that one is meant, not a new peak beside it
            at = self._peak_ppm(trace, marks.doubtful)
            far = np.hypot(*(ax.transData.transform(at[:, ::-1])
                             - ax.transData.transform((x, y))).T)
            i = int(np.argmin(far))
            ratio = float(self._canvas.devicePixelRatioF() or 1.0)
            if far[i] <= self.PEAK_PICK_PIXELS * ratio:
                point = [float(v) for v in marks.doubtful[i]]
        if moving:
            self.peakMoveWanted.emit(self._peak_target, moving, *point)
        else:
            self.peakWanted.emit(self._peak_target, *point)

    def _on_peak_press(self, event) -> None:
        self._peak_press = None
        if (event.button != 1 or self._peak_box
                or self._target_on(event.inaxes) is None):
            return
        if event.dblclick:
            if not self._peak_just_moved:    # else the first click placed a peak
                self._want_peak(event.inaxes, float(event.xdata), float(event.ydata))
        else:
            self._peak_press = (event.x, event.y)

    def _on_peak_release(self, event) -> None:
        press, self._peak_press = self._peak_press, None
        drag, self._peak_drag = self._peak_drag, None
        if (drag is not None and press is not None and event.inaxes is drag[1]
                and math.dist(press, (event.x, event.y)) >= self._click_slop()):
            self._clear_crosshair()
            self._want_peak(event.inaxes, float(event.xdata) + drag[2],
                            float(event.ydata) + drag[3], drag[0])
            return
        if (press is None or event.xdata is None
                or math.dist(press, (event.x, event.y)) >= self._click_slop()):
            return
        moving, self._peak_just_moved = self._peak_moving, bool(self._peak_moving)
        if moving:
            self.move_peak(0)
            self._want_peak(event.inaxes, float(event.xdata), float(event.ydata), moving)
            return
        held = event.guiEvent.modifiers() if event.guiEvent is not None else None
        more = held is not None and bool(held & (Qt.ControlModifier | Qt.ShiftModifier))
        self._canvas.setFocus()                   # so that Delete reaches the plot
        self.peakClicked.emit(
            self._peak_target,
            self._peak_near(event.inaxes, float(event.xdata), float(event.ydata)), more)

    def _on_peak_key(self, event) -> None:
        if event.key == "escape":
            if self._peak_drag is not None:
                self._peak_drag = self._peak_press = None
                self._clear_crosshair()
            self.move_peak(0)
            self.want_peak_box(False)
        elif event.key in ("delete", "backspace") and self._peak_target is not None:
            self.peakUnwanted.emit(self._peak_target, 0)

    def _add_peak_actions(self, menu) -> None:
        """At the top of the right-click menu while peaks are being edited."""
        point = self._context_point
        ax = self._context_axes
        if point is None or self._target_on(ax) is None:
            return
        menu.addAction("hp: add peak here", lambda: self._want_peak(ax, *point))
        near = self._peak_near(ax, *point)
        name = ""
        if near:
            marks = self._peak_marks[self._peak_target]
            f1, f2 = (self._peak_place(ax, near) if marks.ppm is None
                      else marks.ppm[marks.idents.index(near)])
            name = f" {near} ({f2:.3f}, {f1:.2f})"
        menu.addAction(f"mp: move peak{name}",
                       lambda: self.move_peak(near)).setEnabled(bool(near))
        marks = self._peak_marks.get(self._peak_target)
        chosen = int(marks.chosen.sum()) if marks is not None else 0
        many = chosen > 1 and (not near or marks.chosen[marks.idents.index(near)])
        menu.addAction(
            f"np: {chosen} selected peaks to their nearest top" if many
            else f"np: peak{name} to the nearest top",
            lambda: self.peakTopWanted.emit(self._peak_target, 0 if many else near)
        ).setEnabled(many or bool(near))
        menu.addAction("Adapt region\u2026 (drag a box)", self.want_peak_box)
        if marks is not None and marks.check is not None and marks.check.any():
            menu.addAction(
                f"Right as it is: {f'{chosen} selected peaks' if many else f'peak{name}'}",
                lambda: self.peaksRight.emit(self._peak_target, 0 if many else near)
            ).setEnabled(many or bool(near))
        menu.addAction(f"dp: delete peak{name}", lambda: self.peakUnwanted.emit(
            self._peak_target, near)).setEnabled(bool(near))
        menu.addAction("Undo last peak change", self.peakUndoWanted.emit)
        menu.addSeparator()

    def map_view(self) -> tuple | None:
        """((F2 left, right), (F1 top, bottom)) as drawn, or None without a map."""
        if not self._map_axes:
            return None
        ax = self._map_axes[0][0]
        return tuple(map(float, ax.get_xlim())), tuple(map(float, ax.get_ylim()))

    def set_map_view(self, f2: tuple, f1: tuple) -> None:
        """Both ranges in one redraw and one undo step."""
        self.push_undo("map view")
        self._f2_range = (max(f2), min(f2))
        self._f1_range = (max(f1), min(f1))
        self._redraw()
        self.viewChanged.emit()

    # What makes two canvases show one map alike: of the spectrum, of the canvas.
    _ALIKE_TRACE = ("label", "color", "color_negative", "show_negative", "line_width",
                    "line_style", "y_scale", "contour_levels", "contour_factor",
                    "contour_base_sigma", "label_pos")
    _ALIKE_CANVAS = ("_contour_sign", "_opacity", "_show_grid", "_grid_spacing_ppm",
                     "_grid_spacing_y", "_x_decimals", "_label_scale", "_labels_visible",
                     "_crosshair_enabled", "_cursor_decimals")

    def _plotted_map(self, path):
        for trace in self._traces:
            if (trace.is_2d and not trace.is_difference and trace.path is not None
                    and Path(trace.path) == path):
                return trace
        return None

    def map_state(self, path) -> tuple | None:
        """(spectrum settings, canvas settings, view) of one plotted 2D."""
        trace = self._plotted_map(path)
        if trace is None or self.map_view() is None:
            return None
        return (tuple(getattr(trace, name) for name in self._ALIKE_TRACE),
                tuple(getattr(self, name) for name in self._ALIKE_CANVAS),
                self.map_view())

    def take_map_state(self, path, state: tuple) -> None:
        """Show that 2D as another canvas does: one redraw, one undo step."""
        now = self.map_state(path)
        if now is None or (now[:2] == state[:2]
                           and np.allclose(now[2], state[2], rtol=0, atol=1e-9)):
            return
        trace = self._plotted_map(path)
        self.push_undo("linked map")
        for name, value in zip(self._ALIKE_TRACE, state[0], strict=True):
            setattr(trace, name, value)
        for name, value in zip(self._ALIKE_CANVAS, state[1], strict=True):
            setattr(self, name, value)
        if not np.allclose(now[2], state[2], rtol=0, atol=1e-9):
            self._f2_range, self._f1_range = state[2]
        self._redraw()
        self.tracesChanged.emit()
        self.viewChanged.emit()

    def show_only(self, trace: Trace) -> None:
        """Replace everything by one 2D spectrum, selected, in full."""
        self._traces = [trace]
        self._selected_index = 0
        self._f1_range = self._f2_range = None
        self._undo.clear()
        self._redo.clear()
        self._redraw()
        self._emit_mode_if_changed()

    def contour_levels_for(self, trace) -> tuple[list, list]:
        """(positive, negative) contour levels for one 2D spectrum.

        A geometric ladder from a noise-based floor: NMR peaks span orders of
        magnitude, so evenly spaced levels either drown the plot in noise
        contours or show only the tallest peak. A geometric series starting
        just above the noise is what NMR displays use; y_scale doubles as the
        usual "contour level" control.

        The negative ladder is the positive one mirrored through zero -- same
        floor, same factor, same count -- so a negative peak of the same size
        as a positive one gets the same number of rings. The noise estimate
        (MAD) is symmetric about the median, so one floor serves both signs.

        Only levels strictly INSIDE the data range are returned. A level no
        data reaches draws nothing, and older matplotlib answered a list of
        nothing-but-unreachable levels with a warning and a stray contour at
        the data minimum -- which is what a map with no negative peaks would
        otherwise ask for on every redraw.
        """
        data = trace.matrix
        if data is None or data.size == 0:
            return [], []
        stats = self._contour_cache_for(trace).stats
        if stats.empty:
            return [], []
        sigma, peak = stats.sigma, stats.peak
        base = sigma * float(trace.contour_base_sigma or 4.0)
        base = base / max(trace.y_scale, 1e-9)
        if base <= 0 or peak <= base:
            base = peak / 20.0 if peak > 0 else 1.0
        n = max(2, int(trace.contour_levels))
        ratio = float(trace.contour_factor)
        if not np.isfinite(ratio) or ratio <= 1.0:
            # A factor of 1 or less would repeat the same level forever.
            ratio = 1.3
        ladder = sorted({
            float(base * (ratio ** i)) for i in range(n)
            if np.isfinite(base * (ratio ** i))
        })
        low, high = stats.low, stats.high
        positive = [v for v in ladder if low < v < high]
        negative = sorted(-v for v in ladder if low < -v < high)
        return positive, negative

    def lowest_contour(self, trace) -> float | None:
        """Height of the contour nearest to zero, as the wheel has left it, in
        the spectrum's own units; None when nothing reaches a contour."""
        positive, negative = self.contour_levels_for(trace)
        return min((abs(v) for v in (*positive, *negative)), default=None)

    def contour_colours(self, trace) -> tuple[str, str]:
        """(positive, negative) colours a 2D spectrum is DRAWN in.

        The negative one is the complement of the trace colour unless the
        user chose one; both are darkened if needed so neither vanishes on
        the white plot. See domain/contour_colours.py.
        """
        return contour_pair(_hex_colour(trace.color),
                            _hex_colour(trace.color_negative)
                            if trace.color_negative else None)

    def contour_sign(self) -> str:
        return self._contour_sign

    def set_contour_sign(self, sign: str) -> None:
        """Positive contours only, negative only, or both. Undoable, like the
        arrangement: it is a choice about how the figure looks."""
        if sign not in self.CONTOUR_SIGNS or sign == self._contour_sign:
            return
        self.push_undo()
        self._contour_sign = sign
        self._redraw()

    def set_negative_color(self, index: int, color: str | None) -> None:
        """Explicit colour for one spectrum's negative contours.

        None (or "") returns it to automatic -- the complement of the
        spectrum's colour -- so the pair follows that colour again.
        """
        if not (0 <= index < len(self._traces)):
            return
        self._traces[index].color_negative = color or None
        self._redraw()
        self.tracesChanged.emit()

    def set_negative_visible(self, index: int, shown: bool) -> None:
        """Draw one spectrum's negative contours, or not.

        Per spectrum, and on top of Pos / Neg / Both: negatives are drawn
        only where the canvas setting AND the spectrum both allow them.
        """
        if not (0 <= index < len(self._traces)):
            return
        self._traces[index].show_negative = bool(shown)
        self._redraw()
        self.tracesChanged.emit()

    def _draws_positive(self, trace=None) -> bool:
        return self._contour_sign in (self.CONTOUR_BOTH, self.CONTOUR_POSITIVE)

    def _draws_negative(self, trace=None) -> bool:
        if trace is not None and not getattr(trace, "show_negative", True):
            return False
        return self._contour_sign in (self.CONTOUR_BOTH, self.CONTOUR_NEGATIVE)

    def _contour_cache_for(self, trace) -> _ContourCache:
        entry = self._contour_cache.get(id(trace))
        if entry is None or not entry.matches(trace):
            entry = _ContourCache(trace)
            self._contour_cache[id(trace)] = entry
        return entry

    def _prune_contour_cache(self) -> None:
        """Forget traces no longer on the canvas (hidden ones are kept)."""
        live = {id(t) for t in self._traces}
        for key in [k for k in self._contour_cache if k not in live]:
            del self._contour_cache[key]

    def _contour_lines(self, trace, levels, f2_view, f1_view) -> dict:
        """level -> (points, codes) for one trace, inside the view.

        Only the part of the matrix under the view (plus CONTOUR_CROP_MARGIN
        points) is contoured: zoomed into a region, or showing a Left/Right
        half, that is a fraction of the work, and the lines inside the view
        are exactly those of the whole map. It also keeps exported vector
        files (SVG, PDF, EPS) to what is visible.

        contourpy's serial generator is the one matplotlib's own contour()
        uses, called directly: the same lines, without matplotlib re-doing
        its argument checks and masking on every call.
        """
        entry = self._contour_cache_for(trace)
        rows = crop_slice(np.asarray(trace.ppm_f1), *f1_view)
        cols = crop_slice(np.asarray(trace.ppm_f2), *f2_view)
        window = (rows.start, rows.stop, cols.start, cols.stop)
        if entry.window != window:
            entry.window = window
            entry.lines = {}
        missing = [level for level in levels if level not in entry.lines]
        if missing:
            z = np.asarray(trace.matrix)[rows, cols]
            if z.shape[0] < 2 or z.shape[1] < 2:
                empty = (np.empty((0, 2)), np.empty(0, dtype=np.uint8))
                for level in missing:
                    entry.lines[level] = empty
            else:
                if entry.stats.masked:
                    z = np.ma.masked_invalid(z)
                generator = contourpy.contour_generator(
                    np.asarray(trace.ppm_f2)[cols],
                    np.asarray(trace.ppm_f1)[rows], z,
                    name="serial", corner_mask=True,
                    line_type=contourpy.LineType.ChunkCombinedCode,
                )
                for level in missing:
                    points, codes = generator.lines(level)
                    points = [p for p in points if p is not None]
                    codes = [c for c in codes if c is not None]
                    entry.lines[level] = (
                        np.concatenate(points) if points
                        else np.empty((0, 2)),
                        np.concatenate(codes) if codes
                        else np.empty(0, dtype=np.uint8),
                    )
        # Keep only what this redraw asked for: the cache stays the size of
        # one figure, however many factors or counts were tried before.
        wanted = set(levels)
        for level in [k for k in entry.lines if k not in wanted]:
            del entry.lines[level]
        return {level: entry.lines[level] for level in levels}

    def _draw_contours(self, ax, trace, f2_view, f1_view) -> None:
        """One 2D spectrum's contours: positive and/or negative, each in its
        own colour of the pair, for the view (f2 high/low, f1 high/low)."""
        positive, negative = self.contour_levels_for(trace)
        colour_pos, colour_neg = self.contour_colours(trace)
        sets = [
            (levels, colour)
            for levels, colour, wanted in (
                (positive, colour_pos, self._draws_positive(trace)),
                (negative, colour_neg, self._draws_negative(trace)),
            )
            if wanted and levels
        ]
        if not sets:
            return
        lines = self._contour_lines(
            trace, [level for levels, _c in sets for level in levels],
            f2_view, f1_view,
        )
        for levels, colour in sets:
            segments = [[lines[level][0]] for level in levels]
            kinds = [[lines[level][1]] for level in levels]
            if not any(seg[0].size for seg in segments):
                continue   # nothing at these levels inside the view
            # linestyles is passed explicitly, so matplotlib's own habit of
            # dashing negative levels of a one-colour contour does not apply:
            # the sign is carried by colour, and the line style stays the
            # user's.
            ContourSet(
                ax, levels, segments, kinds,
                colors=colour, linewidths=trace.line_width,
                linestyles=trace.line_style, alpha=self._opacity,
            )

    def _name_colour_2d(self, trace) -> str:
        """Colour of a 2D spectrum's name: the colour of what is drawn."""
        colour_pos, colour_neg = self.contour_colours(trace)
        if self._draws_negative(trace) and not self._draws_positive(trace):
            return colour_neg
        return colour_pos

    def _add_sign_key(self, ax, anchor, trace, fontsize: float) -> None:
        """'+' and '\u2212' in the pair's two colours, just after a 2D name.

        Only with both signs drawn: then one name colour cannot say which
        lines are which, and this key does, on the figure itself. Anchored to
        the name's own extent (annotation coordinates relative to an artist),
        so it follows the name wherever the name is drawn or dragged.
        """
        if not (self._draws_positive(trace) and self._draws_negative(trace)):
            return
        colour_pos, colour_neg = self.contour_colours(trace)
        plus = ax.annotate(
            "+", xy=(1.0, 0.0), xycoords=anchor, xytext=(4, 0),
            textcoords="offset points", ha="left", va="bottom",
            color=colour_pos, fontsize=fontsize, fontweight="bold",
        )
        ax.annotate(
            "\u2212", xy=(1.0, 0.0), xycoords=plus, xytext=(2, 0),
            textcoords="offset points", ha="left", va="bottom",
            color=colour_neg, fontsize=fontsize, fontweight="bold",
        )

    def _stacked_frame(self, visible, offset_step: float):
        """The frame for stacked mode: the union of the drawn lanes.

        Every term that positions a trace on screen is included -- y_scale,
        y_offset and the stack step -- so a lane cannot fall outside the
        frame. That is the whole contract of stacked mode: N spectra, N lanes,
        all of them on the canvas.

        With the step set to the tallest scaled span, the lanes come out
        evenly spaced, so "to bottom" on the second of two spectra puts its
        baseline halfway up, on the third of three a third of the way up, and
        so on -- which is what a stack is.
        """
        lows, highs = [], []
        for i, trace in enumerate(visible):
            data = self._window_values(trace)
            if data.size == 0:
                continue
            base = trace.y_offset + offset_step * i
            # The Y-zoom gain is deliberately NOT included.
            #
            # It used to be, on the reasoning that no lane should fall outside
            # the frame. But this frame is recomputed on load, remove and
            # window change, so including the gain meant the frame grew to
            # swallow the magnification the moment any of those happened:
            # zoom in, drop in one more spectrum, and the peaks silently
            # shrank back towards their original size. The magnification
            # appeared to undo itself for no reason the user could see.
            #
            # Excluding it makes the frame a property of the LANES alone --
            # baselines and the unmagnified envelope -- so it does not move
            # when the gain changes, and the gain is a stable magnification
            # rather than one the next load renegotiates. Magnified peaks
            # overflow their lane and can run off the canvas entirely, which
            # is intended: that is what turning the intensity up in a stacked
            # plot does, and it is the caller's business how far to go.
            scale = trace.y_scale
            lows.append(float(np.nanmin(data)) * scale + base)
            highs.append(float(np.nanmax(data)) * scale + base)
        if not lows:
            return None
        low, high = min(lows), max(highs)
        if not np.isfinite(low) or not np.isfinite(high):
            return None
        if high == low:
            pad = 1.0 if high == 0 else abs(high) * 0.1
        else:
            pad = (high - low) * 0.04
        return (low - pad, high + pad)

    def _frame_y_limits(self, visible, offset_step: float):
        """The stable vertical frame, from RAW intensities.

        Deliberately ignores each trace's y_scale and y_offset: those are what
        the user adjusts *within* the frame, so folding them in here would
        cancel out the very effect they are meant to have.
        """
        if not visible:
            return None
        lows, highs = [], []
        for i, trace in enumerate(visible):
            data = self._window_values(trace)
            if data.size == 0:
                continue
            base = offset_step * i
            lows.append(float(np.nanmin(data)) + base)
            highs.append(float(np.nanmax(data)) + base)
        if not lows:
            return None
        low, high = min(lows), max(highs)
        if not np.isfinite(low) or not np.isfinite(high):
            return None
        if high == low:
            pad = 1.0 if high == 0 else abs(high) * 0.1
        else:
            pad = (high - low) * 0.08
        return (low - pad, high + pad)

    def set_labels_visible(self, visible: bool) -> None:
        self._labels_visible = bool(visible)
        self._redraw()

    def labels_visible(self) -> bool:
        return self._labels_visible

    def _lane_label_positions(self, drawn):
        """Axes-fraction position for each stacked lane's name, or None.

        None means "not stacked": in overlay every trace shares one baseline,
        so there is no per-spectrum height to sit beside and the column at the
        top-left remains the only sensible arrangement.

        The anchor is the lane baseline converted through the CURRENT y
        limits, so the names track their traces through a zoom. Deliberately
        not the trace's data maximum -- that moves when a spectrum is scaled,
        which is what made labels wander in an earlier version.
        """
        if self._arrangement != "stacked":
            return None
        low, high = self._axes.get_ylim()
        span = high - low
        if not np.isfinite(span) or span <= 0:
            return None            # degenerate frame: fall back to the column
        step = self._stack_step or 0.0
        positions = []
        for i, (trace, _y) in enumerate(drawn):
            baseline = trace.y_offset + step * i
            # A little above the baseline, so the text clears the trace
            # instead of sitting on top of it.
            fraction = (baseline - low) / span + 0.045 * self._label_scale
            positions.append((0.015, min(max(fraction, 0.02), 1.0)))
        return positions

    def _draw_trace_labels(self, drawn, left: float, right: float) -> None:
        """Name each spectrum at a FIXED position, top-left, one per line.

        Anchored in AXES-FRACTION coordinates, not data coordinates. An
        earlier version placed each label at its trace's data maximum, which
        meant scaling a spectrum dragged its label around the plot -- the
        reported bug. Fraction coordinates pin the labels to the corner of the
        axes regardless of scale, offset, or zoom.
        """
        if not drawn or not self._labels_visible:
            return
        line_height = 0.045 * self._label_scale
        self._label_artists = []
        lanes = self._lane_label_positions(drawn)
        for i, (trace, _y) in enumerate(drawn):
            if lanes is not None:
                # Stacked: sit each name beside ITS OWN trace rather than in a
                # column at the top, where the reader has to match colours to
                # work out which name belongs to which spectrum.
                #
                # Recomputed every draw, not cached into label_pos, so the
                # name follows its lane when the frame changes. It is anchored
                # to the lane BASELINE, which does not move when a spectrum is
                # scaled or magnified -- that is what keeps this clear of the
                # old bug where scaling dragged labels around the plot.
                base = lanes[i]
                trace.label_base_pos = base
                dx, dy = trace.label_offset
                trace.label_pos = (
                    min(max(base[0] + dx, 0.0), 0.98),
                    min(max(base[1] + dy, 0.02), 1.0),
                )
            elif trace.label_pos is None:
                base = (0.015, 0.985 - i * line_height)
                trace.label_base_pos = base
                dx, dy = trace.label_offset
                trace.label_pos = (
                    min(max(base[0] + dx, 0.0), 0.98),
                    min(max(base[1] + dy, 0.02), 1.0),
                )
            lx, ly = trace.label_pos
            lx += trace.label_dx
            ly += trace.label_dy
            lx = min(max(lx, -0.05), 1.05)
            ly = min(max(ly, -0.05), 1.05)
            artist = self._axes.text(
                lx, ly, trace.display_label(self._show_pulprog),
                color=trace.color, fontsize=8 * self._label_scale,
                ha="left", va="top",
                transform=self._axes.transAxes,   # <- fixed, not data coords
                clip_on=False,
            )
            self._label_artists.append((artist, trace))

    def autoscale_traces(self, target_fraction: float = 0.9) -> None:
        """Scale each spectrum individually so they are all actually visible.

        Without this, one spectrum three orders of magnitude stronger than
        another forces the weak one to a flat line -- the frame has to fit the
        strong one. Each trace is scaled so its own peak reaches the same
        fraction of the frame, which is what makes a comparison legible. The
        scales stay adjustable afterwards; this only sets a sane starting
        point.
        """
        visible = self._visible_1d()
        if not visible:
            return
        frame = self._frame_y_limits(visible, 0.0)
        if frame is None:
            return
        span = frame[1] - frame[0]
        if span <= 0:
            return
        # In stacked mode each trace also gets an offset slot, so the share
        # of the frame available to any one of them is a fraction of the whole.
        divisor = len(visible) if self._arrangement == self.ARRANGEMENT_STACKED else 1
        target = (span * target_fraction) / divisor
        for trace in visible:
            peak = float(np.nanmax(np.abs(trace.intensity)))
            if peak > 0 and np.isfinite(peak):
                trace.y_scale = max(MIN_Y_SCALE, min(target / peak, MAX_Y_SCALE))
        self._redraw()
        # Then pin the frame around what is now actually drawn, so every
        # spectrum sits inside the canvas rather than running off the top.
        self.fit_to_drawn()
        self.tracesChanged.emit()

    def fit_to_drawn(self) -> None:
        """Frame exactly what is currently plotted, including scale and offset.

        Distinct from reset_y_limits(), which returns to the neutral raw-data
        frame. This one guarantees everything visible is inside the canvas --
        what "fit all spectra" means to a reader.

        In stacked mode it also re-establishes the lane grid. Scaling a
        spectrum deliberately leaves the grid alone (so its neighbours do not
        move and it clips instead), which means the lanes eventually need
        re-laying to suit the new heights -- and Fit Y is the button a reader
        reaches for when the view needs sorting out. Re-laying and then
        fitting has to happen in that order, or the frame is fitted to
        positions the redraw is about to change.
        """
        # Fit means fit: an explicit Y zoom is exactly what the user is
        # asking to be replaced, so it goes before anything is measured. Left
        # in place, the zoom would be re-applied by the redraw below and the
        # fitted limits discarded -- the button would appear to do nothing.
        self._y_range = None
        if (self._arrangement == self.ARRANGEMENT_STACKED
                and self._stack_step is not None):
            self._stack_step = None
            self._y_limits = None
            self._redraw()

        window = self._visible_ppm_window()
        lows, highs = [], []
        for line in self._axes.lines:
            data = line.get_ydata()
            if data is None or len(data) == 0:
                continue
            arr = np.asarray(data, dtype=float)
            if window is not None:
                # Restricted to the visible ppm range for the same reason as
                # everything else here: fitting to a peak that is off-screen
                # flattens the part being looked at.
                x = np.asarray(line.get_xdata(), dtype=float)
                if x.size == arr.size:
                    inside = (x >= window[0]) & (x <= window[1])
                    if np.any(inside):
                        arr = arr[inside]
            if not np.any(np.isfinite(arr)):
                continue
            lows.append(float(np.nanmin(arr)))
            highs.append(float(np.nanmax(arr)))
        if not lows:
            return
        low, high = min(lows), max(highs)
        if not np.isfinite(low) or not np.isfinite(high):
            return
        pad = (high - low) * 0.06 if high > low else (abs(high) * 0.1 or 1.0)
        self._y_limits = (low - pad, high + pad)
        self._axes.set_ylim(*self._y_limits)
        self._canvas.draw_idle()

    def _visible_ppm_window(self):
        """(low, high) ppm currently on screen, or None for "all of it"."""
        if self._ppm_range:
            left, right = self._ppm_range
            return (min(left, right), max(left, right))
        return None

    def _window_values(self, trace):
        """This trace's intensities WITHIN the visible ppm window.

        Every vertical calculation has to go through here. A 19F spectrum runs
        from -29 to -180 ppm and is routinely examined over a 10 ppm slice; a
        strong peak a hundred ppm outside the view was still setting the frame
        height, the stack lane height and the fit, so the data actually on
        screen was compressed into a flat line -- measured at 0.9% of the
        canvas. Vertical scale must be decided by what is being looked at.

        Falls back to the full array when nothing is in the window, so a
        spectrum scrolled out of view degrades to its old behaviour rather
        than to an exception.
        """
        data = np.asarray(trace.intensity, dtype=float)
        if data.size == 0:
            return data
        window = self._visible_ppm_window()
        if window is None:
            return data
        ppm = np.asarray(trace.ppm, dtype=float)
        if ppm.size != data.size:
            return data
        inside = (ppm >= window[0]) & (ppm <= window[1])
        return data[inside] if np.any(inside) else data

    def _displayed_floor(self, trace) -> float | None:
        """The lowest point of this trace AS DRAWN, within the visible window.

        Two corrections over taking nanmin of the whole array:

        * **scale is applied**, because that is what is on screen. Without it,
          a trace scaled up by "Same noise" (which readily produces factors of
          20 or more) was positioned by its unscaled minimum and ended up far
          off the bottom of the canvas -- reported as "I cannot bottom other
          spectra, nothing shows".
        * **only the visible ppm window counts.** A 19F spectrum displayed
          from -120 to -130 ppm may span -29 to -180 ppm in full, and the
          global minimum can be an artefact hundreds of ppm away from anything
          being looked at. Aligning to a baseline that is not on screen puts
          the visible part somewhere arbitrary.
        """
        data = self._window_values(trace)
        if data.size == 0:
            return None
        floor = float(np.nanmin(data))
        if not np.isfinite(floor):
            return None
        # The gain is applied in stacked mode, so the drawn floor includes
        # it. Without this, "to bottom" positioned a zoomed stack by its
        # unzoomed minimum and put the baseline in the wrong place.
        if self._arrangement == self.ARRANGEMENT_STACKED:
            return floor * trace.y_scale * self._stack_gain
        return floor * trace.y_scale

    def _bottom_anchor(self) -> float | None:
        """The y value a bottomed baseline is placed on.

        Taken from the RAW-data frame, not from the current axis limits.
        Anchoring to the axis meant every press moved the trace to wherever
        the last press had left the frame -- so "To bottom" crept downwards
        each time, and "Bottom All" gave each spectrum a different offset
        because the frame shifted underneath the loop. The raw frame does not
        move when offsets change, which is exactly what makes this repeatable.
        """
        frame = self._frame_y_limits(self._visible_1d(), 0.0)
        return None if frame is None else frame[0]

    def move_to_bottom(self, index: int) -> None:
        """Sit one spectrum's baseline on the bottom of the frame."""
        if not (0 <= index < len(self._traces)):
            return
        trace = self._traces[index]
        if trace.is_2d:
            return   # a contour panel has no baseline to move
        anchor = self._bottom_anchor()
        floor = self._displayed_floor(trace)
        if anchor is None or floor is None:
            return
        self.push_undo()
        trace.y_offset = anchor - floor
        # In stacked mode the drawing adds the stack step for this trace's
        # position, so this lands it on the bottom of ITS OWN lane -- the
        # canvas floor for the first spectrum, halfway up for the second of
        # two, a third of the way for the second of three. No special case is
        # needed here, and adding one would double-count the step.
        if self._arrangement == self.ARRANGEMENT_STACKED:
            self._y_limits = None
            self._stack_step = None
        self._redraw()
        # Then frame what is actually drawn. A scaled-up trace extends far
        # beyond the raw envelope, so without this it lands correctly and is
        # still invisible.
        self.fit_to_drawn()
        self.tracesChanged.emit()

    def move_all_to_bottom(self) -> None:
        """Every spectrum on a common baseline -- what 'overlay' means once
        offsets have been used.

        The anchor is computed ONCE and applied to all of them. Calling
        move_to_bottom in a loop redrew and refitted between traces, so each
        one was aligned to a frame the previous one had just changed: the
        offsets came out different and the baselines did not line up.
        """
        anchor = self._bottom_anchor()
        if anchor is None:
            return
        self.push_undo()
        moved = False
        for trace in self._traces:
            if trace.is_2d:
                continue
            floor = self._displayed_floor(trace)
            if floor is None:
                continue
            trace.y_offset = anchor - floor
            moved = True
        if not moved:
            return
        if self._arrangement == self.ARRANGEMENT_STACKED:
            self._y_limits = None
            self._stack_step = None
        self._redraw()
        self.fit_to_drawn()
        self.tracesChanged.emit()

    # -- right-click export ---------------------------------------------

    # One list for every canvas; see figure_export.py.
    EXPORT_FILTERS = EXPORT_FILTERS

    def build_context_menu(self):
        """Menu construction only -- never calls exec().

        Split out so tests can trigger the actions without entering a real
        modal loop, which blocks forever in a test run.
        """
        menu = QMenu(self)
        self._add_peak_actions(menu)
        menu.addAction("Save image\u2026", self.request_save_image)
        menu.addAction("Copy image", self.copy_image)
        menu.addSeparator()
        menu.addAction("Auto scale Y", self.autoscale_traces)
        menu.addAction("Fit Y to data", self.fit_to_drawn)
        menu.addAction("All to bottom", self.move_all_to_bottom)
        menu.addSeparator()
        point = self._context_point
        vertical = menu.addAction(
            "Add vertical marker here", lambda: self.add_marker("vertical")
        )
        horizontal = menu.addAction(
            "Add horizontal marker here", lambda: self.add_marker("horizontal")
        )
        # Greyed rather than hidden when the click was outside the axes, so
        # the menu keeps the same shape and the entries stay findable.
        vertical.setEnabled(point is not None)
        horizontal.setEnabled(point is not None)
        remove = menu.addAction("Remove nearest marker", self.remove_nearest_marker)
        remove.setEnabled(bool(self._markers) and point is not None)
        clear = menu.addAction("Clear all markers", self.clear_markers)
        clear.setEnabled(bool(self._markers))
        if self.mode() == "2D":
            # Direct, checkable items: one click shows a trace, a second
            # click on the checked one hides it again.
            menu.addSeparator()
            for mode, text in ((self.TRACE_F2, "Trace F2 (row)"),
                               (self.TRACE_F1, "Trace F1 (column)"),
                               (self.TRACE_BOTH, "Trace F1 + F2")):
                # *_args absorbs QAction's `checked`: PySide passes it to a
                # slot that can take an argument, and it would overwrite m.
                action = menu.addAction(
                    text, lambda *_args, m=mode: self._toggle_trace_mode(m))
                action.setCheckable(True)
                action.setChecked(self._trace_mode == mode)
            # An explicit way out (0.9.35), ticked while no trace is shown.
            off = menu.addAction("Trace off",
                                 lambda *_args: self.set_trace_mode(self.TRACE_OFF))
            off.setCheckable(True)
            off.setChecked(self._trace_mode == self.TRACE_OFF)
            height = menu.addMenu("Trace height")
            height.addAction("Taller", lambda: self._rescale_trace_from_menu(
                self.TRACE_HEIGHT_STEP))
            height.addAction("Shorter", lambda: self._rescale_trace_from_menu(
                1.0 / self.TRACE_HEIGHT_STEP))
            height.addAction("Reset", lambda: self._rescale_trace_from_menu(None))
            height.setEnabled(self._trace_mode != self.TRACE_OFF)
        return menu

    # ------------------------------------------------------------- markers

    def markers(self) -> list:
        """Pinned markers as (orientation, value)."""
        return list(self._markers)

    def marker_style(self) -> dict:
        return dict(self._marker_style)

    def set_marker_style(self, **style) -> None:
        """Override colour, width, dash or alpha; unknown keys are ignored."""
        for key in ("color", "width", "dash", "alpha"):
            if key in style and style[key] is not None:
                self._marker_style[key] = style[key]
        self._redraw()

    def add_marker(self, orientation: str, value: float | None = None) -> bool:
        """Pin a marker. value defaults to the last right-click position."""
        if orientation not in ("vertical", "horizontal"):
            raise ValueError(f"unknown marker orientation {orientation!r}")
        if value is None:
            if self._context_point is None:
                return False
            value = self._context_point[0 if orientation == "vertical" else 1]
        if not math.isfinite(value):
            return False
        self._markers.append((orientation, float(value)))
        self._redraw()
        return True

    def remove_nearest_marker(self) -> bool:
        """Drop the marker closest to the last right-click.

        Distance is measured in AXES fractions, not data units: a ppm axis
        and an intensity axis have wildly different scales, so comparing raw
        differences would make the vertical markers always look nearer.
        """
        if not self._markers or self._context_point is None:
            return False
        x, y = self._context_point
        left, right = self._axes.get_xlim()
        bottom, top = self._axes.get_ylim()
        span_x = abs(right - left) or 1.0
        span_y = abs(top - bottom) or 1.0

        def distance(marker):
            orientation, value = marker
            if orientation == "vertical":
                return abs(value - x) / span_x
            return abs(value - y) / span_y

        self._markers.remove(min(self._markers, key=distance))
        self._redraw()
        return True

    def clear_markers(self) -> None:
        if self._markers:
            self._markers.clear()
            self._redraw()

    def _draw_markers(self, axes=None, label: bool = True) -> None:
        """Draw pinned markers on ``axes`` (the primary axes by default).

        Takes an explicit axes so the 2D paths can draw markers too: the 1D
        redraw calls this on its single axes, 2D overlay on the map axes, and
        2D side-by-side panels on every panel (``label`` suppressed on all but
        the first, so the value is written once instead of over every panel).
        Markers used to be drawn only in the 1D path, so they vanished the
        moment a 2D spectrum was shown -- the reported regression.
        """
        ax = axes if axes is not None else self._axes
        style = self._marker_style
        digits = self._cursor_decimals
        for orientation, value in self._markers:
            if orientation == "vertical":
                ax.axvline(
                    value, color=style["color"], linewidth=style["width"],
                    linestyle=style["dash"], alpha=style["alpha"],
                )
                if label:
                    ax.text(
                        value, 1.005, f"{value:.{digits}f}",
                        transform=ax.get_xaxis_transform(),
                        ha="center", va="bottom", fontsize=8,
                        color=style["color"], clip_on=False,
                    )
            else:
                ax.axhline(
                    value, color=style["color"], linewidth=style["width"],
                    linestyle=style["dash"], alpha=style["alpha"],
                )
                if label:
                    ax.text(
                        1.002, value, f"{value:.{digits}f}",
                        transform=ax.get_yaxis_transform(),
                        ha="left", va="center", fontsize=8,
                        color=style["color"], clip_on=False,
                    )

    def _on_context_menu(self, pos) -> None:
        if not self._traces:
            return
        self._context_point = self._data_point_at(pos)
        self._context_axes = self._axes
        self.build_context_menu().exec(self.mapToGlobal(pos))

    def _data_point_at(self, pos):
        """Widget position -> data coordinates, or None if outside the axes.

        Three conversions have to line up, and getting any of them wrong
        silently disables the marker menu rather than failing loudly:

        1. `pos` is relative to THIS widget, but the figure lives in a child
           FigureCanvas, so it is mapped across first. SpectrumCanvas is a
           QWidget wrapping a canvas, not a canvas itself -- there is no
           `self.figure`.
        2. Qt measures y from the TOP, matplotlib from the bottom, so y is
           flipped or every marker lands mirrored.
        3. The figure's bbox is in DISPLAY pixels while Qt reports LOGICAL
           ones, which differ by the device pixel ratio on a HiDPI screen.
           Scaling by it keeps a Retina display honest.
        """
        canvas = self._canvas
        local = canvas.mapFrom(self, pos)
        ratio = float(canvas.devicePixelRatioF() or 1.0)
        height = canvas.figure.bbox.height
        point = (local.x() * ratio, height - local.y() * ratio)
        x, y = self._axes.transData.inverted().transform(point)
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        # Outside the plotting area means there is nothing to mark.
        if not self._axes.bbox.contains(*point):
            return None
        return float(x), float(y)

    def request_save_image(self) -> None:
        """Ask for a path and write the figure exactly as displayed."""
        filters = ";;".join(f for f, _ in self.EXPORT_FILTERS)
        path, chosen = QFileDialog.getSaveFileName(
            self, "Save spectrum image", "", filters
        )
        if not path:
            return
        # If the typed name has no extension, take it from the chosen filter
        # rather than silently writing a PNG named "figure".
        #
        # Path().suffix, not a manual rsplit on "/": Qt returns native
        # separators, so on Windows the whole string came back as the
        # "filename" and any dot anywhere in the path -- "OneDrive - Company
        # Corp", a versioned folder, a dotted user name -- read as an
        # extension already being present, and the figure was written with no
        # extension at all.
        if not Path(path).suffix:
            ext = next(
                (e for f, e in self.EXPORT_FILTERS if f == chosen), "png"
            )
            path = f"{path}.{ext}"
        try:
            self.save_image(path)
        except Exception as exc:  # noqa: BLE001 -- report, never crash
            self.exportFailed.emit(f"Could not save {path}: {exc}")
            return
        self.imageSaved.emit(path)

    def save_image(self, path, transparent: bool = False, dpi: int = 300) -> None:
        """Save exactly what is on screen.

        The tight-bounding-box save option is deliberately NOT used, and the
        layout is not altered: those silently re-crop and re-scale the figure,
        so the file would not match the canvas. The figure is written at its
        current size and limits, which is what "what you see is what you get"
        has to mean. (The banned keyword is enforced by test_architecture.py.)

        Vector formats (svg, pdf, eps, ps) keep text as editable text rather
        than outlines, so labels can be adjusted downstream.
        """
        # The crosshair is a UI overlay, not part of the figure. Leaving it in
        # bakes a stray cursor line into every exported image.
        self._clear_crosshair()
        save_figure(self._figure, path, transparent=transparent, dpi=dpi)

    def copy_image(self, dpi: int = 300, clipboard=None) -> bool:
        """Put the figure on the clipboard, to paste into another application.

        The same picture Save image writes (white background, on-screen size
        and limits, 300 dpi), without the crosshair. Returns False -- and
        leaves the clipboard alone -- when nothing is loaded; a failure is
        reported through exportFailed, never raised.
        """
        if not self._traces:
            return False
        self._clear_crosshair()
        try:
            copy_figure_to_clipboard(self._figure, dpi=dpi, clipboard=clipboard)
        except Exception as exc:  # noqa: BLE001 -- report, never crash
            self.exportFailed.emit(f"Could not copy the image: {exc}")
            return False
        self.imageCopied.emit()
        return True

    def _save_pptx(self, path: str, dpi: int = 300) -> None:
        from .figure_export import _save_pptx

        _save_pptx(self._figure, str(path), dpi=dpi)

    def add_spectra(self, index_a: int, index_b: int, label: str | None = None) -> bool:
        """Add a sum spectrum (A + B) as a new trace. Same rules as subtract."""
        return self._combine(index_a, index_b, "+", label)

    def subtract(self, index_a: int, index_b: int, label: str | None = None) -> bool:
        """Add a difference spectrum (A - B) as a new trace.

        The two spectra are INTERPOLATED onto a common ppm axis before
        subtracting. Subtracting index-by-index is the classic silent error
        here: two spectra rarely have identical point counts or sweep widths,
        and index subtraction then quietly compares different chemical shifts
        and produces convincing nonsense.

        Their y_scale is applied first, so a difference taken after using
        "Same noise" or manual scaling reflects what is actually on screen.
        Returns False if the spectra do not overlap in ppm at all.
        """
        return self._combine(index_a, index_b, "-", label)

    def _combine(self, index_a: int, index_b: int, op: str,
                 label: str | None = None) -> bool:
        """A op B as a new derived trace; False (and combine_refusal says
        why) when it cannot be made."""
        n = len(self._traces)
        if not (0 <= index_a < n and 0 <= index_b < n) or index_a == index_b:
            self.combine_refusal = "pick two different spectra"
            return False
        a, b = self._traces[index_a], self._traces[index_b]
        if a.is_2d != b.is_2d:
            self.combine_refusal = "a 1D and a 2D spectrum cannot be combined"
            return False
        if a.is_2d:
            return self._combine_2d(a, b, op, label)

        # y_scale is applied first, so a difference taken after "Same noise"
        # or manual scaling reflects what is actually on screen.
        result = combine_arrays(
            a.ppm, a.intensity, a.y_scale, b.ppm, b.intensity, b.y_scale, op
        )
        if result is None:
            self.combine_refusal = "the two spectra do not overlap in ppm"
            return False   # no overlap in ppm at all
        common, combined = result
        self.push_undo()

        symbol = "+" if op == "+" else "\u2212"
        slot = self._slot_styles[len(self._traces) % len(self._slot_styles)]
        self._traces.append(
            Trace(
                path=Path(f"{a.path}::{op}::{b.path}"),
                label=label or f"\u0394  {a.label}  {symbol}  {b.label}",
                ppm=common,
                intensity=combined,
                color=slot["color"],
                line_width=slot["width"],
                line_style=slot["style"],
                # Marked as derived so the legend, and the session, can tell a
                # difference apart from a measured spectrum.
                is_difference=True,
                source_a=a.path,
                source_b=b.path,
                operation=op,
                source_scales=(a.y_scale, b.y_scale),
            )
        )
        self._y_limits = None
        self._redraw()
        self.tracesChanged.emit()
        return True

    # Why the last Subtract / Add was refused, as the end of a sentence for
    # the status bar ("Could not subtract: <this>").
    combine_refusal = ""

    def _combine_2d(self, a, b, op: str, label: str | None) -> bool:
        """A op B for two 2D maps: a derived map with its own contours.

        Each map's Y scale is applied first, as in 1D. A DIFFERENCE map is
        mostly about where it goes negative, so if only positive contours are
        shown the canvas switches to Pos + Neg -- in the same undo step, so a
        single Ctrl+Z takes back both. A sum keeps the sign setting.
        """
        result = combine_maps(
            a.ppm_f1, a.ppm_f2, a.matrix, a.y_scale,
            b.ppm_f1, b.ppm_f2, b.matrix, b.y_scale, op,
        )
        if result is None:
            self.combine_refusal = (
                "the two maps do not overlap in both F1 and F2"
            )
            return False
        f1, f2, combined = result
        self.push_undo()
        self.combine_showed_negatives = False
        if op == "-" and self._contour_sign == self.CONTOUR_POSITIVE:
            self._contour_sign = self.CONTOUR_BOTH
            self.combine_showed_negatives = True

        symbol = "+" if op == "+" else "\u2212"
        slot = self._slot_styles[len(self._traces) % len(self._slot_styles)]
        self._traces.append(
            Trace(
                path=Path(f"{a.path}::{op}::{b.path}"),
                label=label or f"\u0394  {a.label}  {symbol}  {b.label}",
                ppm=np.asarray([]),
                intensity=np.asarray([]),
                color=slot["color"],
                line_width=slot["width"],
                line_style=slot["style"],
                is_2d=True,
                matrix=combined,
                ppm_f1=f1,
                ppm_f2=f2,
                is_difference=True,
                source_a=a.path,
                source_b=b.path,
                operation=op,
                source_scales=(a.y_scale, b.y_scale),
            )
        )
        self._redraw()
        self.tracesChanged.emit()
        return True

    # Set by a 2D Subtract that switched Pos -> Pos + Neg, so the window can
    # say so and re-light the sign buttons.
    combine_showed_negatives = False

    def _rebuild_derived_from(self, path) -> None:
        """Recompute every difference or sum made from ``path``.

        Called after Refresh re-read that spectrum. The recipe is the one the
        derived trace carries -- sources, operator, and the scales they had
        when it was made, exactly what a session restore uses -- so a
        reprocessed source gives the difference it would have given then.
        Left alone when a source is no longer on the canvas.
        """
        by_path = {t.path: t for t in self._traces if not t.is_difference}
        for derived in self._traces:
            if not derived.is_difference:
                continue
            if path not in (derived.source_a, derived.source_b):
                continue
            a = by_path.get(derived.source_a)
            b = by_path.get(derived.source_b)
            if a is None or b is None or a.is_2d != b.is_2d:
                continue
            scale_a, scale_b = derived.source_scales
            if a.is_2d:
                result = combine_maps(
                    a.ppm_f1, a.ppm_f2, a.matrix, scale_a,
                    b.ppm_f1, b.ppm_f2, b.matrix, scale_b, derived.operation,
                )
                if result is not None:
                    derived.ppm_f1, derived.ppm_f2, derived.matrix = result
            else:
                result = combine_arrays(
                    a.ppm, a.intensity, scale_a,
                    b.ppm, b.intensity, scale_b, derived.operation,
                )
                if result is not None:
                    derived.ppm, derived.intensity = result

    def set_show_pulse_program(self, show: bool) -> None:
        self._show_pulprog = bool(show)
        self._redraw()

    def show_pulse_program(self) -> bool:
        return self._show_pulprog

    def _emit_mode_if_changed(self) -> None:
        current = self.mode()
        if current != self._last_mode:
            self._last_mode = current
            self.modeChanged.emit(current)

    def mode(self) -> str:
        """'2D' when any visible spectrum is 2D, otherwise '1D'.

        Derived from the data rather than being a separate switch the user has
        to remember to flip -- the app already knows each dataset's
        dimensionality.
        """
        return "2D" if any(t.visible and t.is_2d for t in self._traces) else "1D"

    def set_f1_range(self, high: float, low: float) -> None:
        """Indirect-dimension (F1) range, 2D only."""
        if high == low:
            return
        high, low = max(high, low), min(high, low)
        self._f1_range = (high, low)
        self._redraw()

    def set_f2_range(self, high: float, low: float) -> None:
        """Direct-dimension (F2) range, 2D only."""
        if high == low:
            return
        high, low = max(high, low), min(high, low)
        self._f2_range = (high, low)
        self._redraw()

    def f1_bounds(self):
        panels = [t for t in self._traces if t.visible and t.is_2d]
        if not panels:
            return None
        return (
            max(float(np.nanmax(t.ppm_f1)) for t in panels),
            min(float(np.nanmin(t.ppm_f1)) for t in panels),
        )

    def f2_bounds(self):
        panels = [t for t in self._traces if t.visible and t.is_2d]
        if not panels:
            return None
        return (
            max(float(np.nanmax(t.ppm_f2)) for t in panels),
            min(float(np.nanmin(t.ppm_f2)) for t in panels),
        )

    def display_label(self, trace) -> str:
        """Name shown on the plot: sample/expno plus the pulse programme.

        The pulse programme is what distinguishes two experiments on the same
        sample, which is exactly the case where a bare name is ambiguous.
        """
        if trace.pulse_program:
            return f"{trace.label}  ({trace.pulse_program})"
        return trace.label

    def set_label_offset(self, index: int, dx: float, dy: float) -> None:
        """Move one spectrum's name by an explicit amount, in axes fractions.

        Dragging is available too, but a typed offset is reproducible and
        works even when a name sits underneath a trace and is awkward to
        grab.
        """
        if not (0 <= index < len(self._traces)):
            return
        try:
            dx = float(dx)
            dy = float(dy)
        except (TypeError, ValueError):
            return
        if not (np.isfinite(dx) and np.isfinite(dy)):
            return
        trace = self._traces[index]
        base = trace.label_base_pos or trace.label_pos or (0.015, 0.985)
        trace.label_base_pos = base
        trace.label_offset = (dx, dy)
        trace.label_pos = (
            min(max(base[0] + dx, 0.0), 0.98),
            min(max(base[1] + dy, 0.02), 1.0),
        )
        self._redraw()
        self.tracesChanged.emit()

    def reset_label_positions(self) -> None:
        """Put dragged spectrum names back in the default stacked column."""
        for trace in self._traces:
            trace.label_pos = None
            trace.label_offset = (0.0, 0.0)
            trace.label_base_pos = None
            trace.label_dx = 0.0
            trace.label_dy = 0.0
        self._redraw()

    def set_label_scale(self, scale: float) -> None:
        """Size of the on-plot spectrum names, relative to default."""
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            return
        if not np.isfinite(scale) or not (0.3 <= scale <= 4.0):
            return
        self._label_scale = scale
        self._redraw()

    def label_scale(self) -> float:
        return self._label_scale

    def set_x_decimals(self, decimals) -> None:
        """Decimal places on the ppm axis (0 -> "1", 2 -> "1.00"). None =
        let matplotlib choose."""
        if decimals is not None:
            try:
                decimals = int(decimals)
            except (TypeError, ValueError):
                return
            if decimals < 0 or decimals > 6:
                return
        self._x_decimals = decimals
        self._redraw()

    def x_decimals(self):
        return self._x_decimals

    def normalise_to_noise(self, target_snr_reference: int = 0) -> bool:
        """Scale every spectrum so their NOISE levels match.

        Equalising noise is what makes peak heights comparable between spectra
        acquired with different numbers of scans or receiver gain -- a peak
        twice as tall then genuinely means twice the signal-to-noise, which is
        the comparison a reader actually wants to make.

        Noise is estimated robustly as the median absolute deviation of the
        whole trace. MAD is used rather than the standard deviation because
        the peaks themselves are outliers: a plain sigma is dominated by the
        signal and would be a measure of peak height, not noise.

        Returns False when the noise cannot be estimated (e.g. a perfectly
        flat trace), rather than silently scaling by a meaningless factor.
        """
        visible = self._visible_1d()
        if len(visible) < 1:
            return False
        if not (0 <= target_snr_reference < len(visible)):
            target_snr_reference = 0

        def noise_of(trace) -> float:
            data = np.asarray(trace.intensity, dtype=float)
            if data.size == 0:
                return 0.0
            median = float(np.nanmedian(data))
            mad = float(np.nanmedian(np.abs(data - median)))
            # 1.4826 converts MAD to a Gaussian-equivalent sigma.
            return mad * 1.4826

        noises = [noise_of(t) for t in visible]
        reference = noises[target_snr_reference]
        if reference <= 0 or not np.isfinite(reference):
            return False

        for trace, noise in zip(visible, noises):
            if noise <= 0 or not np.isfinite(noise):
                continue
            factor = reference / noise
            trace.y_scale = max(MIN_Y_SCALE, min(factor, MAX_Y_SCALE))
        self._redraw()
        self.fit_to_drawn()
        self.tracesChanged.emit()
        return True

    # -- session state ------------------------------------------------------

    SESSION_FORMAT = 1

    def session_state(self) -> dict:
        """Everything needed to rebuild this view later.

        Spectra are stored as PATHS, not as their data: the arrays are large,
        they already exist on disk, and re-reading them keeps a saved session
        honest if the underlying processing is redone. A difference has no
        file behind it, so what is stored is the RECIPE -- which two spectra,
        which operator, and the scales they carried when it was made -- and
        restore re-derives it. Same principle, one level up. Everything the user
        adjusted -- scale, offset, colour, style, label position, ranges,
        contour settings -- is stored, because that is the part that cannot be
        recovered by re-reading.
        """
        return {
            "format": self.SESSION_FORMAT,
            "arrangement": self._arrangement,
            "ppm_range": list(self._ppm_range) if self._ppm_range else None,
            "y_range": list(self._y_range) if self._y_range else None,
            "stack_gain": self._stack_gain,
            "f1_range": list(self._f1_range) if self._f1_range else None,
            "f2_range": list(self._f2_range) if self._f2_range else None,
            "grid": self._show_grid,
            "grid_spacing_ppm": self._grid_spacing_ppm,
            "grid_spacing_y": self._grid_spacing_y,
            "x_decimals": self._x_decimals,
            "label_scale": self._label_scale,
            "slot_styles": self.slot_styles(),
            "selected_index": self._selected_index,
            "spectra": [
                {
                    "path": str(t.path),
                    "label": t.label,
                    "is_2d": t.is_2d,
                    "is_difference": t.is_difference,
                    "source_a": str(t.source_a) if t.source_a else None,
                    "source_b": str(t.source_b) if t.source_b else None,
                    "operation": t.operation,
                    "source_scales": list(t.source_scales),
                    "pulse_program": t.pulse_program,
                    "nucleus": t.nucleus,
                    "ns": t.ns,
                    "rg": t.rg,
                    "color": t.color,
                    "line_width": t.line_width,
                    "line_style": t.line_style,
                    "visible": t.visible,
                    "y_scale": t.y_scale,
                    "y_offset": t.y_offset,
                    "x_offset": t.x_offset,
                    "label_pos": list(t.label_pos) if t.label_pos else None,
                    "label_offset": list(t.label_offset),
                    "contour_levels": t.contour_levels,
                    "contour_factor": t.contour_factor,
                    "contour_base_sigma": t.contour_base_sigma,
                    # None = automatic complement of "color".
                    "color_negative": t.color_negative,
                    "show_negative": t.show_negative,
                }
                for t in self._traces
            ],
            "contour_sign": self._contour_sign,
        }

    def restore_session(self, state: dict) -> list:
        """Rebuild a saved view. Returns the labels that could not be reloaded.

        Derived spectra (differences and sums) are RE-DERIVED from their
        recorded recipe, in place, so a session round-trips exactly what was
        on screen. They used to be skipped, which silently threw away the
        result of every Subtract the moment a session was saved.

        Order is preserved by filling a slot per saved entry and only then
        compacting: a difference can sit anywhere in the list (Bottom All
        reorders traces), so its sources are not necessarily above it.

        Missing files are reported rather than silently dropped -- a session
        that quietly loses half its spectra is worse than one that says so.
        """
        if not isinstance(state, dict):
            raise ValueError("session file is not a HelSpin session")
        if int(state.get("format", 0)) != self.SESSION_FORMAT:
            raise ValueError(
                f"unsupported session format {state.get('format')!r}"
            )

        self.clear()
        failed = []
        entries = list(state.get("spectra", []))
        slots: list = [None] * len(entries)
        derived: list = []
        for position, entry in enumerate(entries):
            if entry.get("is_difference"):
                derived.append((position, entry))
                continue
            path = Path(entry["path"])
            try:
                if entry.get("is_2d"):
                    spec = self._reader.read_2d(path)
                    trace = Trace(
                        path=path, label=entry["label"],
                        ppm=np.asarray([]), intensity=np.asarray([]),
                        color=entry["color"], is_2d=True,
                        matrix=np.asarray(spec.real, dtype=np.float64),
                        ppm_f1=np.asarray(spec.axis_f1.ppm_scale(), dtype=np.float64),
                        ppm_f2=np.asarray(spec.axis_f2.ppm_scale(), dtype=np.float64),
                    )
                else:
                    spec = self._reader.read_1d(path)
                    trace = Trace(
                        path=path, label=entry["label"],
                        ppm=np.asarray(spec.axis.ppm_scale(), dtype=np.float64),
                        intensity=np.asarray(spec.real, dtype=np.float64),
                        color=entry["color"],
                    )
            except Exception as exc:   # noqa: BLE001 - report, never abort
                failed.append(f"{entry.get('label', path)}: {exc}")
                continue

            trace.line_width = float(entry.get("line_width", 0.8))
            trace.line_style = entry.get("line_style", "-")
            trace.visible = bool(entry.get("visible", True))
            trace.y_scale = float(entry.get("y_scale", 1.0))
            trace.y_offset = float(entry.get("y_offset", 0.0))
            # Absent from sessions written before this feature existed; 0.0 is
            # the correct reading of an older file, which carried no shift.
            trace.x_offset = float(entry.get("x_offset", 0.0))
            pos = entry.get("label_pos")
            trace.label_pos = tuple(pos) if pos else None
            trace.label_offset = tuple(entry.get("label_offset", (0.0, 0.0)))
            trace.pulse_program = entry.get("pulse_program", "")
            trace.nucleus = entry.get("nucleus", "")
            trace.ns = int(entry.get("ns", 0) or 0)
            trace.rg = float(entry.get("rg", 0.0) or 0.0)
            trace.contour_levels = int(entry.get("contour_levels", 12))
            trace.contour_factor = float(entry.get("contour_factor", 1.3))
            trace.contour_base_sigma = float(entry.get("contour_base_sigma", 4.0))
            negative = entry.get("color_negative")
            trace.color_negative = (
                negative if isinstance(negative, str) and negative else None
            )
            # Absent before 0.9.30: every spectrum's negatives were drawn.
            trace.show_negative = entry.get("show_negative", True) is not False
            slots[position] = trace

        for position, entry in derived:
            trace = self._rederive(entry, slots)
            if trace is None:
                failed.append(
                    f"{entry.get('label', 'difference')}: "
                    "its source spectra are not in this session"
                )
                continue
            slots[position] = trace

        self._traces = [t for t in slots if t is not None]

        # Opening a session starts a new document, so its history starts
        # empty. Leaving the previous stack in place meant a second Ctrl+Z
        # after opening a file swapped the whole restored session out for
        # whatever had been on the canvas beforehand.
        self._undo.clear()
        self._redo.clear()
        self._last_undo_key = None
        self.historyChanged.emit()

        styles = state.get("slot_styles")
        if styles:
            self._slot_styles = list(styles)
        self._arrangement = state.get("arrangement", self.ARRANGEMENT_OVERLAY)
        rng = state.get("ppm_range")
        self._ppm_range = tuple(rng) if rng else None
        # Absent in sessions written before Y zoom existed. Absent means
        # automatic framing, which is what those files actually had.
        yr = state.get("y_range")
        self._y_range = tuple(yr) if yr else None
        # Absent in sessions written before stacked Y zoom existed; 1.0
        # is the correct reading of a file that carried no gain.
        try:
            gain = float(state.get("stack_gain", 1.0))
        except (TypeError, ValueError):
            gain = 1.0
        if not np.isfinite(gain) or gain <= 0:
            gain = 1.0
        # Accepted at whatever magnification it was saved at -- see the wheel
        # handler: there is no ceiling. Already rejected above if it is not a
        # finite positive number.
        self._stack_gain = gain
        f1 = state.get("f1_range")
        self._f1_range = tuple(f1) if f1 else None
        f2 = state.get("f2_range")
        self._f2_range = tuple(f2) if f2 else None
        self._show_grid = bool(state.get("grid", False))
        self._grid_spacing_ppm = state.get("grid_spacing_ppm")
        self._grid_spacing_y = state.get("grid_spacing_y")
        self._x_decimals = state.get("x_decimals")
        self._label_scale = float(state.get("label_scale", 1.0))
        # A session written before 0.9.29 has no contour_sign, and it was made
        # when only POSITIVE contours existed -- so "positive" is the faithful
        # reading of it, not today's default. An unknown value is treated the
        # same way rather than refusing the whole session.
        sign = state.get("contour_sign", self.CONTOUR_POSITIVE)
        self._contour_sign = (
            sign if sign in self.CONTOUR_SIGNS else self.CONTOUR_POSITIVE
        )
        index = state.get("selected_index")
        self._selected_index = (
            index if isinstance(index, int) and 0 <= index < len(self._traces)
            else (0 if self._traces else None)
        )

        # Y limits are intentionally NOT restored: they are derived from the
        # data, and the saved pair could be stale if the files were reprocessed.
        self._y_limits = None
        self._redraw()
        self._emit_mode_if_changed()
        self.tracesChanged.emit()
        return failed

    def _rederive(self, entry: dict, slots: list):
        """Rebuild one saved difference from its sources. None if impossible.

        The sources are matched by path against the traces this session has
        already restored, so a difference survives only alongside the spectra
        it was made from -- which is the honest outcome: without them there is
        nothing to recompute, and inventing an array would be worse.
        """
        source_a = entry.get("source_a")
        source_b = entry.get("source_b")
        if not source_a or not source_b:
            return None        # saved before 0.4.2: no recipe was recorded
        by_path = {
            str(t.path): t for t in slots
            if t is not None and t.is_2d == bool(entry.get("is_2d"))
        }
        a, b = by_path.get(str(source_a)), by_path.get(str(source_b))
        if a is None or b is None:
            return None

        scales = entry.get("source_scales") or [a.y_scale, b.y_scale]
        try:
            scale_a, scale_b = float(scales[0]), float(scales[1])
        except (TypeError, ValueError, IndexError):
            scale_a, scale_b = a.y_scale, b.y_scale

        if entry.get("is_2d"):
            result = combine_maps(
                a.ppm_f1, a.ppm_f2, a.matrix, scale_a,
                b.ppm_f1, b.ppm_f2, b.matrix, scale_b,
                entry.get("operation", "-"),
            )
            if result is None:
                return None
            f1, f2, combined = result
            trace = Trace(
                path=Path(entry["path"]),
                label=entry["label"],
                ppm=np.asarray([]),
                intensity=np.asarray([]),
                color=entry["color"],
                is_2d=True,
                matrix=combined,
                ppm_f1=f1,
                ppm_f2=f2,
                is_difference=True,
                source_a=Path(source_a),
                source_b=Path(source_b),
                operation=entry.get("operation", "-"),
                source_scales=(scale_a, scale_b),
            )
            trace.contour_levels = int(entry.get("contour_levels", 12))
            trace.contour_factor = float(entry.get("contour_factor", 1.3))
            trace.contour_base_sigma = float(
                entry.get("contour_base_sigma", 4.0)
            )
            negative = entry.get("color_negative")
            trace.color_negative = (
                negative if isinstance(negative, str) and negative else None
            )
            trace.show_negative = entry.get("show_negative", True) is not False
        else:
            result = combine_arrays(
                a.ppm, a.intensity, scale_a,
                b.ppm, b.intensity, scale_b,
                entry.get("operation", "-"),
            )
            if result is None:
                return None
            common, combined = result

            trace = Trace(
                path=Path(entry["path"]),
                label=entry["label"],
                ppm=common,
                intensity=combined,
                color=entry["color"],
                is_difference=True,
                source_a=Path(source_a),
                source_b=Path(source_b),
                operation=entry.get("operation", "-"),
                source_scales=(scale_a, scale_b),
            )
        trace.line_width = float(entry.get("line_width", 0.8))
        trace.line_style = entry.get("line_style", "-")
        trace.visible = bool(entry.get("visible", True))
        trace.y_scale = float(entry.get("y_scale", 1.0))
        trace.y_offset = float(entry.get("y_offset", 0.0))
        trace.x_offset = float(entry.get("x_offset", 0.0))
        pos = entry.get("label_pos")
        trace.label_pos = tuple(pos) if pos else None
        trace.label_offset = tuple(entry.get("label_offset", (0.0, 0.0)))
        return trace

    def set_contour_levels(self, index: int, levels: int) -> None:
        """How many contour lines to draw for one 2D spectrum."""
        if not (0 <= index < len(self._traces)):
            return
        try:
            levels = int(levels)
        except (TypeError, ValueError):
            return
        if not (2 <= levels <= 60):
            return
        self._traces[index].contour_levels = levels
        self._redraw()
        self.tracesChanged.emit()

    def set_contour_factor(self, index: int, factor: float) -> None:
        """Ratio between successive contour levels."""
        if not (0 <= index < len(self._traces)):
            return
        try:
            factor = float(factor)
        except (TypeError, ValueError):
            return
        if not np.isfinite(factor) or not (1.01 <= factor <= 5.0):
            return
        self._traces[index].contour_factor = factor
        self._redraw()
        self.tracesChanged.emit()

    def set_contour_base_sigma(self, index: int, sigma: float) -> None:
        """Lowest contour, as a multiple of the noise estimate."""
        if not (0 <= index < len(self._traces)):
            return
        try:
            sigma = float(sigma)
        except (TypeError, ValueError):
            return
        if not np.isfinite(sigma) or not (0.5 <= sigma <= 50.0):
            return
        self._traces[index].contour_base_sigma = sigma
        self._redraw()
        self.tracesChanged.emit()

    def apply_contour_defaults(self, levels: int, factor: float,
                               base_sigma: float) -> None:
        """Apply contour settings to every 2D spectrum at once."""
        for i, trace in enumerate(self._traces):
            if trace.is_2d:
                self.set_contour_levels(i, levels)
                self.set_contour_factor(i, factor)
                self.set_contour_base_sigma(i, base_sigma)

    def _apply_grid(self, axes, horizontal: bool = True) -> None:
        """Faint reference grid on one or both axes.

        Deliberately faint: a grid on a spectrum is a reading aid, not a
        feature of the data, so it must not compete with the peaks.

        Shared by the 1D and both 2D paths. The 2D drawing had no grid code at
        all, so the toolbar toggle silently did nothing there -- the button
        was on, and no grid appeared.
        """
        from matplotlib.ticker import MultipleLocator

        if self._grid_spacing_ppm:
            axes.xaxis.set_major_locator(MultipleLocator(self._grid_spacing_ppm))
        axes.grid(
            True, axis="x", which="major",
            linewidth=0.4, alpha=0.25, linestyle="-",
        )
        if horizontal:
            if self._grid_spacing_y:
                axes.yaxis.set_major_locator(
                    MultipleLocator(self._grid_spacing_y)
                )
            axes.grid(
                True, axis="y", which="major",
                linewidth=0.4, alpha=0.25, linestyle="-",
            )
        else:
            axes.grid(False, axis="y")

    def set_grid_spacing_y(self, spacing) -> None:
        """Spacing for the horizontal grid: F1 ppm in 2D, intensity in 1D.

        Separate from the x spacing because in 2D the two axes cover quite
        different ranges -- 10 ppm of proton against 150 of carbon -- so one
        number cannot suit both.
        """
        try:
            spacing = float(spacing)
        except (TypeError, ValueError):
            return
        self._grid_spacing_y = spacing if spacing > 0 else None
        self._redraw()

    def grid_spacing_y(self):
        return self._grid_spacing_y

    def set_grid_spacing_ppm(self, spacing) -> None:
        """Fixed grid spacing in ppm, or None to let matplotlib choose."""
        if spacing is not None:
            try:
                spacing = float(spacing)
            except (TypeError, ValueError):
                return
            if spacing <= 0 or not np.isfinite(spacing):
                return
        self._grid_spacing_ppm = spacing
        self._redraw()

    def grid_spacing_ppm(self):
        return self._grid_spacing_ppm

    def reset_y_limits(self) -> None:
        """Recompute the y range from what is currently drawn.

        Drops any explicit Y zoom as well. Without that this did nothing at
        all once the user had zoomed -- it cleared the cache, the redraw
        re-applied the zoom on top, and the control looked broken.

        Undoable, but only when there is something to lose. Before Y zoom
        existed this cleared a CACHE, and undoing a cache clear is
        meaningless; now it can discard a vertical window the user set
        deliberately, and one stray click on Fit Y must not be the end of it.
        Pushing unconditionally would be the other error: it would fill the
        undo history with steps that restore nothing visible.

        The key is its own, not "y_zoom". Sharing that key would let a Fit Y
        within the coalescing window fold into the wheel burst that preceded
        it, so a single undo would jump back past both and the intermediate
        zoom -- the state the user is actually trying to recover -- would
        never be reachable.
        """
        if self._y_range is not None or self._stack_gain != 1.0:
            self.push_undo("y_fit")
        self._y_range = None
        self._y_limits = None
        # Fit Y is the single escape hatch for the vertical axis, so it has to
        # clear the stacked gain as well. Leaving it set would make the button
        # appear to do nothing in a stacked view that had been zoomed -- the
        # same fault this method was already fixed for once, with _y_range.
        self._stack_gain = 1.0
        self._redraw()

    def apply_styles(self, styles: list[dict]) -> None:
        """Install per-slot appearance and re-style existing spectra.

        Slot i applies to the i-th loaded spectrum, so the mapping is the same
        before and after anything is dropped.
        """
        if not styles:
            return
        self._slot_styles = list(styles)
        for i, trace in enumerate(self._traces):
            slot = self._slot_styles[i % len(self._slot_styles)]
            trace.color = slot["color"]
            # The slot's 2D negative colour, or None (automatic) when the
            # slot has none -- an explicit negative colour picked against
            # the OLD colour would no longer be its partner.
            trace.color_negative = _slot_negative(slot)
            trace.line_style = slot["style"]
            trace.line_width = slot["width"]
        self._redraw()
        self.tracesChanged.emit()

    def slot_styles(self) -> list[dict]:
        return [dict(s) for s in self._slot_styles]

    def set_grid_visible(self, visible: bool) -> None:
        self._show_grid = bool(visible)
        self._redraw()

    def grid_visible(self) -> bool:
        return self._show_grid

    def set_trace_line_style(self, index: int, style: str) -> None:
        """Solid / dashed / dotted / dash-dot, per trace."""
        if not (0 <= index < len(self._traces)):
            return
        if style not in LINE_STYLES.values():
            return
        self._traces[index].line_style = style
        self._redraw()

    # -- cursor crosshair and drag-to-move -----------------------------------

    def set_crosshair_enabled(self, enabled: bool) -> None:
        self._crosshair_enabled = bool(enabled)
        if not enabled:
            self._clear_crosshair()

    def _clear_crosshair(self) -> None:
        if self._crosshair is not None:
            for artist in self._crosshair:
                try:
                    artist.remove()
                except (ValueError, NotImplementedError):
                    pass
            self._crosshair = None
            self._canvas.draw_idle()

    def _on_mouse_move(self, event) -> None:
        if self._zoom_band is not None:
            self._update_zoom_band(event)
            return
        # Dragging the selected trace takes precedence over the crosshair.
        if self._label_drag is not None:
            self._continue_label_drag(event)
            return
        if self._drag_start is not None and event.inaxes is self._axes:
            self._continue_drag(event)
            return
        if self._peak_drag is not None:
            self._drag_peak(event)
            return
        target = event.inaxes
        on_map = any(target is ax for ax, _maps in self._map_axes)
        if target is None or (target is not self._axes and not on_map):
            self._clear_crosshair()
            return
        crosshair = getattr(self, "_crosshair_enabled", True)
        traces = on_map and self._trace_mode != self.TRACE_OFF
        if not crosshair and not traces:
            return
        self._show_cursor_overlay(target, float(event.xdata),
                                  float(event.ydata), crosshair=crosshair)

    def _show_cursor_overlay(self, ax, x: float, y: float,
                             crosshair: bool = True) -> None:
        """Crosshair and/or cursor traces at (x, y), replacing the last ones.

        Both live in self._crosshair, so every path that clears the crosshair
        -- a redraw, leaving the plot, an export -- clears the traces too.
        """
        self._clear_crosshair()
        artists = []
        if crosshair:
            artists.extend(self._crosshair_artists(ax, x, y))
        if self._trace_mode != self.TRACE_OFF and self._map_axes:
            artists.extend(self._cursor_traces(x, y))
        self._crosshair = tuple(artists) if artists else None
        if crosshair:
            self.cursorMoved.emit(float(x), float(y))
        self._canvas.draw_idle()

    def _crosshair_artists(self, ax, x: float, y: float) -> list:
        """The two dashed lines and their values, on ``ax`` (the hovered
        map panel in side-by-side 2D; before 0.9.34 only the first panel had
        a crosshair at all)."""
        vline = ax.axvline(
            x, color="#888888", linewidth=0.6, linestyle="--", alpha=0.8
        )
        hline = ax.axhline(
            y, color="#888888", linewidth=0.6, linestyle="--", alpha=0.8
        )
        # The ppm value at the cursor, drawn on the plot itself -- reading it
        # off the axis by eye is exactly what a crosshair is meant to avoid.
        # No "ppm" on the plot labels: the axis directly beneath already says
        # it, and the crosshair readouts are where space is tightest.
        digits = self._cursor_decimals
        label = ax.text(
            x, 1.005, f"{x:.{digits}f}",
            # x in DATA coords (follows the cursor), y in AXES coords (pinned
            # just above the frame) -- that is what get_xaxis_transform gives.
            transform=ax.get_xaxis_transform(),
            ha="center", va="bottom", fontsize=8, color="#333333",
            clip_on=False,
        )
        # The same thing for the horizontal line, at the right-hand edge. The
        # vertical line had carried its value since the crosshair existed and
        # the horizontal one had not, so in 2D -- where both are chemical
        # shifts and the indirect dimension is often the one being read -- half
        # the crosshair was decoration. In 1D the second number is an
        # intensity, so it is formatted as one rather than labelled ppm.
        # In 1D the second number is an intensity, not a shift.
        y_text = f"{y:.{digits}f}" if self.mode() == "2D" else f"{y:.4g}"
        y_label = ax.text(
            1.005, y, y_text,
            # Mirror of the above: y in DATA coords so it tracks the line,
            # x in AXES coords so it stays pinned outside the right spine.
            transform=ax.get_yaxis_transform(),
            ha="left", va="center", fontsize=8, color="#333333",
            clip_on=False,
            # A backing box, so the value stays readable if a long number or a
            # narrow window pushes it back over the frame.
            bbox={"facecolor": "white", "edgecolor": "none",
                  "alpha": 0.75, "pad": 1.0},
        )
        return [vline, hline, label, y_label]

    # -- traces at the cursor (2D, 0.9.34) -----------------------------------
    #
    # The 1D slice through every drawn map at the cursor, on the map itself,
    # following the pointer: the row (along F2) at the cursor's F1, the
    # column (along F1) at its F2, or both. Rules:
    #
    # * Each slice sits at the ppm of the row / column it IS (the nearest data
    #   point), not at the raw cursor position, so it steps from row to row.
    # * Positive intensity points UP for a row and LEFT for a column (towards
    #   higher ppm, like TopSpin's F1 projection) -- in screen terms, whatever
    #   the axis direction.
    # * One scale for all maps in the figure: intensity x Y scale, with the
    #   tallest |value| inside the view reaching TRACE_HEIGHT of the plot.
    #   Relative intensities between overlaid maps are therefore true as
    #   scaled -- what a comparison needs -- and the wheel (Y scale of the
    #   selected map) changes its trace as it changes its contours.
    # * A UI overlay: never in an exported image, a session or undo.

    def trace_mode(self) -> str:
        return self._trace_mode

    def set_trace_mode(self, mode: str) -> None:
        if mode not in self.TRACE_MODES:
            raise ValueError(f"unknown trace mode {mode!r}")
        self._trace_mode = mode
        self._clear_crosshair()

    def trace_height(self) -> float:
        return self._trace_height

    def cursor_trace_style(self) -> dict:
        """color / width / dash / alpha of every cursor trace (Preferences)."""
        return dict(self._cursor_trace_style)

    def set_cursor_trace_style(self, **style) -> None:
        """Override colour, width, dash or alpha; unknown or invalid values
        are ignored. Shown traces are redrawn with it at the next move."""
        casts = {"color": str, "width": float, "dash": str, "alpha": float}
        for key, cast in casts.items():
            if style.get(key) is None:
                continue
            try:
                value = cast(style[key])
            except (TypeError, ValueError):
                continue
            if key == "width" and not (math.isfinite(value) and value > 0):
                continue
            if key == "alpha":
                if not math.isfinite(value):
                    continue
                value = min(max(value, 0.05), 1.0)
            if key == "dash" and value not in ("-", "--", ":", "-."):
                continue
            if key == "color" and not is_color_like(value):
                continue        # a bad stored colour must not break drawing
            self._cursor_trace_style[key] = value
        self._clear_crosshair()

    def scale_trace_height(self, factor: float | None) -> None:
        """Multiply the trace height by ``factor``; None resets it."""
        if factor is None:
            self._trace_height = self.TRACE_HEIGHT
            return
        if not (math.isfinite(factor) and factor > 0):
            return
        low, high = self.TRACE_HEIGHT_LIMITS
        self._trace_height = min(max(self._trace_height * factor, low), high)

    def _toggle_trace_mode(self, mode: str) -> None:
        """Menu: a checked item clicked again turns traces off. Shown at
        once at the right-click point, so the click has visible effect."""
        self.set_trace_mode(self.TRACE_OFF if self._trace_mode == mode else mode)
        self._show_at_context_point()

    def _rescale_trace_from_menu(self, factor: float | None) -> None:
        self.scale_trace_height(factor)
        self._show_at_context_point()

    def _show_at_context_point(self) -> None:
        point = self._context_point
        if point is None or self._trace_mode == self.TRACE_OFF:
            return
        if not any(ax is self._axes for ax, _maps in self._map_axes):
            return
        self._show_cursor_overlay(self._axes, point[0], point[1],
                                  crosshair=getattr(self, "_crosshair_enabled",
                                                    True))

    def _trace_reference(self) -> float:
        """max |intensity| x |Y scale| over the drawn maps inside the view.

        Cached on everything it depends on -- the axes (a redraw makes new
        ones), the view, each map's matrix object and Y scale -- so moving
        the pointer costs only the two slices.
        """
        key = tuple(
            (id(ax), tuple(ax.get_xlim()), tuple(ax.get_ylim()),
             tuple((id(t.matrix), float(t.y_scale)) for t in maps))
            for ax, maps in self._map_axes
        )
        cached = self._trace_reference_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        reference = 0.0
        for ax, maps in self._map_axes:
            left, right = ax.get_xlim()
            bottom, top = ax.get_ylim()
            for trace in maps:
                matrix = trace.matrix
                if matrix is None or np.asarray(matrix).size == 0:
                    continue
                rows = crop_slice(np.asarray(trace.ppm_f1), bottom, top, margin=0)
                cols = crop_slice(np.asarray(trace.ppm_f2), left, right, margin=0)
                window = np.abs(np.asarray(matrix)[rows, cols])
                finite = np.isfinite(window)
                if not finite.any():
                    continue
                peak = float(window[finite].max()) * abs(float(trace.y_scale))
                reference = max(reference, peak)
        self._trace_reference_cache = (key, reference)
        return reference

    def _cursor_traces(self, x: float, y: float) -> list:
        """Line2D slices at (x, y) through every drawn map, for the current
        trace mode. Empty when the cursor is outside every map."""
        mode = self._trace_mode
        if mode == self.TRACE_OFF:
            return []
        reference = self._trace_reference()
        if not (math.isfinite(reference) and reference > 0):
            return []          # nothing but zeros (or NaN) in view
        rows_wanted = mode in (self.TRACE_F2, self.TRACE_BOTH)
        cols_wanted = mode in (self.TRACE_F1, self.TRACE_BOTH)
        style = self._cursor_trace_style
        line_style = {"color": style["color"], "linewidth": style["width"],
                      "linestyle": style["dash"], "alpha": style["alpha"]}
        lines = []
        for ax, maps in self._map_axes:
            left, right = ax.get_xlim()
            bottom, top = ax.get_ylim()
            for trace in maps:
                if trace.matrix is None:
                    continue
                matrix = np.asarray(trace.matrix)
                f1 = np.asarray(trace.ppm_f1, dtype=float)
                f2 = np.asarray(trace.ppm_f2, dtype=float)
                if matrix.ndim != 2 or matrix.shape != (f1.size, f2.size):
                    continue
                gain = self._trace_height * abs(float(trace.y_scale)) / reference
                if rows_wanted and _within(f1, y):
                    row = _nearest(f1, y)
                    cols = crop_slice(f2, left, right)
                    values = matrix[row, cols].astype(float)
                    # (top - bottom) is negative on an inverted axis, so
                    # "positive = up the screen" holds either way.
                    ys = f1[row] + values * gain * (top - bottom)
                    (line,) = ax.plot(
                        f2[cols], ys, zorder=6, scalex=False, scaley=False,
                        label="_trace_f2", gid="cursor-trace-f2", **line_style,
                    )
                    lines.append(line)
                if cols_wanted and _within(f2, x):
                    col = _nearest(f2, x)
                    rows = crop_slice(f1, bottom, top)
                    values = matrix[rows, col].astype(float)
                    xs = f2[col] + values * gain * (left - right)
                    (line,) = ax.plot(
                        xs, f1[rows], zorder=6, scalex=False, scaley=False,
                        label="_trace_f1", gid="cursor-trace-f1", **line_style,
                    )
                    lines.append(line)
        return lines

    def _on_mouse_press(self, event) -> None:
        """Begin dragging the selected trace vertically.

        Only in stacked mode and only with a trace selected: dragging in
        overlay would be ambiguous about which spectrum is meant, and moving
        one without a clear selection would feel arbitrary.
        """
        if event.button != 1:
            return
        if self._peak_box:
            if self._target_on(event.inaxes) is not None:
                self._begin_zoom_band(event)
            return
        if self._take_peak(event):
            return
        if self._zoom_mode or self._y_zoom_mode:
            # In zoom mode the drag draws a box; it must not also move a
            # trace, or one gesture would do two things at once. Y zoom alone
            # did move the selected spectrum until 0.10.5 (reported).
            if event.inaxes is not None:
                self._begin_zoom_band(event)
            return
        if event.inaxes is not self._axes:
            return
        # Dragging works in BOTH arrangements. Restricting it to stacked (an
        # earlier decision) meant the control silently did nothing in overlay,
        # which reads as broken rather than as a deliberate limitation. The
        # selection makes the target unambiguous either way.
        # A click on a spectrum NAME drags the name, not the spectrum -- the
        # names are what overlap the data and need moving out of the way.
        hit = self._label_at(event)
        if hit is not None:
            artist, hit_trace = hit
            self._label_drag = (hit_trace, event.x, event.y, hit_trace.label_pos)
            return

        trace = self.selected_trace()
        if trace is None or event.xdata is None or event.ydata is None:
            return
        self._drag_start = (float(event.xdata), float(event.ydata), trace.y_offset)
        self._drag_moved = False

    def _label_at(self, event):
        """The spectrum name under the cursor, if any."""
        for artist, trace in getattr(self, "_label_artists", []):
            try:
                contains, _info = artist.contains(event)
            except (TypeError, AttributeError):
                continue
            if contains:
                return artist, trace
        return None

    def _continue_label_drag(self, event) -> None:
        trace, x0, y0, start_pos = self._label_drag
        if event.x is None or event.y is None:
            return
        width = max(self._canvas.width(), 1)
        height = max(self._canvas.height(), 1)
        dx = (event.x - x0) / width
        dy = (event.y - y0) / height
        nx = min(max(start_pos[0] + dx, 0.0), 0.98)
        ny = min(max(start_pos[1] + dy, 0.02), 1.0)
        trace.label_pos = (nx, ny)
        self._redraw()

    def _continue_drag(self, event) -> None:
        if event.xdata is None or event.ydata is None:
            return
        start_x, start_y, start_offset = self._drag_start
        index = self._selected_index
        if index is None or not (0 <= index < len(self._traces)):
            return
        if not self._drag_moved:
            # A click is not a drag: until the pointer has really moved, the
            # spectrum stays put, so clicking the plot never nudges it.
            dx, dy = self._pixel_distance(
                self._axes, (start_x, start_y),
                (float(event.xdata), float(event.ydata)),
            )
            if max(dx, dy) < self._click_slop():
                return
            # One undo step for the whole drag, taken before the first move.
            self.push_undo()
            self._drag_moved = True
        # Measured from the PRESS point, so crossing the threshold does not
        # leave the spectrum lagging the pointer by the slop distance.
        self._traces[index].y_offset = start_offset + (float(event.ydata) - start_y)
        self._redraw()

    def _on_mouse_release(self, event) -> None:
        if self._peak_box and self._zoom_band is not None:
            self._finish_peak_box(event)
            return
        if self._zoom_band is not None:
            self._finish_zoom_band(event)
            return
        if self._label_drag is not None:
            self._label_drag = None
            self.tracesChanged.emit()
            return
        if self._drag_start is not None:
            moved = self._drag_moved
            self._drag_start = None
            self._drag_moved = False
            if moved:
                self.tracesChanged.emit()

    def _on_mouse_leave(self, event) -> None:
        self._clear_crosshair()

    # -- drag and drop -------------------------------------------------------
    #
    # dragEnterEvent MUST call acceptProposedAction() or dropEvent never fires
    # -- the single most common Qt drag-and-drop mistake.

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_DATASET):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_DATASET):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if self.handle_mime_data(event.mimeData()):
            event.acceptProposedAction()

    def handle_mime_data(self, mime) -> bool:
        """Decode a dataset payload and queue every entry.

        Separate from dropEvent so tests can exercise it with a plain
        QMimeData, without constructing QDropEvent objects whose signature
        varies between Qt versions.
        """
        if not mime.hasFormat(MIME_DATASET):
            return False
        try:
            payload = json.loads(bytes(mime.data(MIME_DATASET)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return False
        if not payload:
            return False
        for item in payload:
            self.add_dataset(
                item["path"],
                item.get("label") or Path(item["path"]).name,
                int(item.get("dimensionality", 1)),
                pulse_program=item.get("pulse_program", ""),
                nucleus=item.get("nucleus", ""),
            )
        return True
