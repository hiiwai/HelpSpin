"""Dedicated CEST panel: nutation calibration and Z-spectrum display.

A window of its own rather than a canvas mode. The main canvas overlays whole
spectra against a shared ppm axis; both CEST experiments instead reduce a
pseudo-2D series to ONE number per row and plot that against a quantity the
main axis cannot express -- pulse duration in milliseconds, or saturation
offset. Sharing the canvas would have meant a ppm axis that means something
different in each mode.

The panel builds its widgets in __init__ and shows nothing by itself, so a
test can construct it, drive it and read results back without any modal
`exec` ever running. That is the same split HANDOFF.md records for the other
dialogs: QDialog.exec on a Shiboken-wrapped class cannot be monkeypatched
reliably, so construction and showing stay separate.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import re
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..domain.cest import (
    CestError,
    carrier_ppm,
    choose_nutation_model,
    corrected_power,
    dip_candidates,
    find_peak_ppm,
    find_peaks_ppm,
    measure_rows,
    nearest_peak_ppm,
    normalise_z,
    power_ratio_db,
    remove_dip,
    row_noise,
    window_indices,
)
from ..domain.paths import dataset_name, split_procno
from ..infrastructure.cest_reader import (
    classify,
    load_pseudo_2d,
    nominal_nutation_field,
    nutation_axis,
    read_offsets,
)
from ..services.cest_fit import fit_dip, fit_two_dips, polish_nutation
from .dataset_model import MIME_DATASET
from .figure_export import EXPORT_FILTERS, copy_figure_to_clipboard, save_figure

MEASURE_MODES = (("Integral", "integral"), ("Peak height", "height"),
                 ("Fixed point", "fixed"))

# Distinguishable at a glance and safe for the common colour-vision
# deficiencies -- an overlay of five Z-spectra is unreadable otherwise.
OVERLAY_COLOURS = (
    "#1b6ca8", "#d1495b", "#3f8f52", "#8b5fbf", "#e0a458",
    "#00838f", "#a8442a", "#5a6b7c",
)

# The SAME format list and writer as the main canvas's "Save image"
# (figure_export.py). Every format is written by matplotlib (TIFF/JPEG via
# Pillow) or python-pptx -- no platform library, identical on Windows and macOS.
IMAGE_FILTERS = tuple(EXPORT_FILTERS)
IMAGE_SUFFIXES = {f".{ext}" for _, ext in IMAGE_FILTERS} | {".tiff", ".jpeg"}
IMAGE_DPI = 300

# Same defaults as the main canvas's markers; the main window passes its
# current (Preferences) style in, so both canvases look alike.
DEFAULT_MARKER_STYLE = {"color": "#888888", "width": 0.6, "dash": "--", "alpha": 0.8}


class _PlotTools:
    """Crosshair, markers, wheel zoom and drag pan for ONE set of axes.

    Mixed into ``_Plot`` (a canvas with one plot) and into the TRACT
    Overview's panels (two plots sharing one canvas), so the gestures are the
    same everywhere. The host supplies ``axes``, ``figure``, ``draw_idle``,
    ``mpl_connect`` and the usual widget geometry, and a ``zoomed`` signal.
    """

    residual_axes = None

    def _init_tools(self, wheel_zoom: bool) -> None:
        self._wheel_zoom = wheel_zoom
        if wheel_zoom:
            self.setFocusPolicy(Qt.WheelFocus)
        # Pinned markers in DATA coordinates, as on the main canvas, so they
        # stay on the feature through zoom and redraw.
        self.markers: list[tuple[str, float]] = []
        self.marker_style = dict(DEFAULT_MARKER_STYLE)
        self.x_format = "{:.3f}"
        self.y_format = "{:.3f}"
        self.context_point: tuple[float, float] | None = None
        self._marker_artists: list = []
        # Left-drag pans the view (plots that zoom only). Nothing else on
        # these plots uses a left drag, so the gesture is unambiguous.
        self._pan = None
        if wheel_zoom:
            self.mpl_connect("button_press_event", self._pan_start)
            self.mpl_connect("motion_notify_event", self._pan_move)
            self.mpl_connect("button_release_event", self._pan_end)
        # Crosshair with value readouts, as on the main spectrum canvas.
        self.crosshair_enabled = True
        self._crosshair: list = []
        self.mpl_connect("motion_notify_event", self._crosshair_move)
        self.mpl_connect("axes_leave_event", self._crosshair_leave)
        self.mpl_connect("figure_leave_event", self._crosshair_leave)

    # ---------------------------------------------------------- crosshair

    def clear_crosshair(self, redraw: bool = True) -> None:
        if not self._crosshair:
            return
        for artist in self._crosshair:
            with contextlib.suppress(ValueError, NotImplementedError, AttributeError):
                artist.remove()
        self._crosshair = []
        if redraw:
            self.draw_idle()

    def _crosshair_leave(self, _event=None) -> None:
        self.clear_crosshair()

    def _crosshair_move(self, event) -> None:
        if (self._pan is not None or not self.crosshair_enabled
                or event.inaxes is not self.axes or event.xdata is None
                or event.ydata is None or not self._has_data()):
            self.clear_crosshair()
            return
        self.clear_crosshair(redraw=False)
        x, y = float(event.xdata), float(event.ydata)
        # Same look as the main canvas crosshair.
        line = dict(color="#888888", linewidth=0.6, linestyle="--", alpha=0.8)
        # Readouts sit just INSIDE the frame on a pale box: these figures
        # use constrained layout with no spare margin, so text outside the
        # frame is cut off by the canvas edge.
        text = dict(fontsize=8, color="#333333", clip_on=True,
                    bbox=dict(boxstyle="round,pad=0.15", fc="white",
                              ec="none", alpha=0.8))
        artists = [
            self.axes.axvline(x, **line),
            self.axes.axhline(y, **line),
            self.axes.text(x, 0.995, self.x_format.format(x),
                           transform=self.axes.get_xaxis_transform(),
                           ha="center", va="top", **text),
            self.axes.text(0.997, y, self.y_format.format(y),
                           transform=self.axes.get_yaxis_transform(),
                           ha="right", va="bottom", **text),
        ]
        for artist in artists:
            # Out of the layout: with constrained layout a readout outside
            # the frame would otherwise resize the axes on every mouse move.
            artist.set_in_layout(False)
        self._crosshair = artists
        self.draw_idle()

    def _has_data(self) -> bool:
        """Content other than the crosshair itself."""
        own = {id(a) for a in self._crosshair}
        axes = self.axes
        return any(id(a) not in own for a in axes.lines) or bool(
            axes.collections or axes.patches)

    # ---------------------------------------------------------------- pan

    def _pan_start(self, event) -> None:
        if (event.button != 1 or getattr(event, "dblclick", False)
                or event.inaxes is not self.axes or not self.has_content()
                or event.x is None or event.y is None):
            return
        # The transform is FROZEN at the press: converting each motion with
        # the live transform would feed every step back into the next one
        # and the view would run away from the pointer.
        self._pan = (event.x, event.y, self.axes.get_xlim(),
                     self.axes.get_ylim(),
                     self.axes.transData.inverted().frozen())
        self.setCursor(Qt.ClosedHandCursor)

    def _pan_move(self, event) -> None:
        if self._pan is None or event.x is None or event.y is None:
            return
        x0, y0, xlim, ylim, inverse = self._pan
        start = inverse.transform((x0, y0))
        now = inverse.transform((event.x, event.y))
        dx, dy = float(now[0] - start[0]), float(now[1] - start[1])
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return
        # Subtracting keeps the point under the pointer under the pointer;
        # the transform already knows the x axis is inverted.
        self.axes.set_xlim(xlim[0] - dx, xlim[1] - dx)
        self.axes.set_ylim(ylim[0] - dy, ylim[1] - dy)
        self.clear_crosshair(redraw=False)
        self.draw_idle()
        self.zoomed.emit()

    def _pan_end(self, event) -> None:
        if self._pan is not None:
            self._pan = None
            self.unsetCursor()

    def zoom_by_wheel(self, event) -> None:
        """Zoom x about the cursor; with Shift held, zoom y instead.

        Anchored on the cursor rather than the axis centre so the feature
        under the pointer stays put -- centre-anchored zoom walks the thing
        you are looking at off the edge.
        """
        delta = event.angleDelta().y()
        if not delta:
            return
        # 0.85 per notch: brisk enough to cross a Z-spectrum in a few turns,
        # gentle enough to settle on a dip.
        factor = 0.85 if delta > 0 else 1.0 / 0.85

        position = event.position()
        height = max(self.height(), 1)
        width = max(self.width(), 1)
        inside = self.axes.get_position()
        # Qt y grows downward, matplotlib figure coordinates grow upward.
        fx = position.x() / width
        fy = 1.0 - position.y() / height
        if not (inside.x0 <= fx <= inside.x1 and inside.y0 <= fy <= inside.y1):
            return                      # outside the axes: not our gesture

        vertical = bool(event.modifiers() & Qt.ShiftModifier)
        if vertical:
            low, high = self.axes.get_ylim()
            frac = (fy - inside.y0) / max(inside.y1 - inside.y0, 1e-9)
        else:
            low, high = self.axes.get_xlim()
            frac = (fx - inside.x0) / max(inside.x1 - inside.x0, 1e-9)
        anchor = low + (high - low) * frac
        new_low = anchor + (low - anchor) * factor
        new_high = anchor + (high - anchor) * factor
        if new_low == new_high:
            return
        if vertical:
            self.axes.set_ylim(new_low, new_high)
        else:
            # Preserve the axis direction: on the Z-spectrum x is inverted
            # for NMR convention, and set_xlim would silently undo it.
            self.axes.set_xlim(new_low, new_high)
        self.draw_idle()
        self.zoomed.emit()
        event.accept()

    def clear(self):
        """Clear the drawing. Markers are kept and redrawn by draw_markers."""
        self.axes.clear()
        if self.residual_axes is not None:
            self.residual_axes.clear()
        self._marker_artists = []
        self._crosshair = []

    def has_content(self) -> bool:
        return self._has_data()

    # ------------------------------------------------------------ markers

    def data_point_at(self, pos):
        """Widget position -> data coordinates of the main axes, or None.

        Qt measures y from the top and in LOGICAL pixels; matplotlib from
        the bottom in DEVICE pixels. Flip and scale by the pixel ratio, or
        markers land mirrored -- or off by 2x on a Retina screen.
        """
        if not self.has_content():
            return None
        ratio = float(self.devicePixelRatioF() or 1.0)
        point = (pos.x() * ratio, self.figure.bbox.height - pos.y() * ratio)
        if not self.axes.bbox.contains(*point):
            return None
        x, y = self.axes.transData.inverted().transform(point)
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        return float(x), float(y)

    def add_marker(self, orientation: str, value: float | None = None) -> bool:
        """Pin a marker; value defaults to the last right-click position."""
        if orientation not in ("vertical", "horizontal"):
            raise ValueError(f"unknown marker orientation {orientation!r}")
        if value is None:
            if self.context_point is None:
                return False
            value = self.context_point[0 if orientation == "vertical" else 1]
        if not math.isfinite(value):
            return False
        self.markers.append((orientation, float(value)))
        self.draw_markers()
        return True

    def remove_nearest_marker(self) -> bool:
        """Drop the marker nearest the last right-click, in AXES fractions."""
        if not self.markers or self.context_point is None:
            return False
        x, y = self.context_point
        left, right = self.axes.get_xlim()
        bottom, top = self.axes.get_ylim()
        span_x = abs(right - left) or 1.0
        span_y = abs(top - bottom) or 1.0

        def distance(marker):
            orientation, value = marker
            if orientation == "vertical":
                return abs(value - x) / span_x
            return abs(value - y) / span_y

        self.markers.remove(min(self.markers, key=distance))
        self.draw_markers()
        return True

    def clear_markers(self) -> None:
        if self.markers:
            self.markers.clear()
            self.draw_markers()

    def set_marker_style(self, style: dict) -> None:
        for key in ("color", "width", "dash", "alpha"):
            if style and style.get(key) is not None:
                self.marker_style[key] = style[key]
        self.draw_markers()

    def draw_markers(self) -> None:
        """(Re)draw every marker, labelled with its value, on the main axes."""
        for artist in self._marker_artists:
            with contextlib.suppress(ValueError, NotImplementedError, AttributeError):
                artist.remove()
        self._marker_artists = []
        if self.has_content():
            style = self.marker_style
            line = dict(color=style["color"], linewidth=style["width"],
                        linestyle=style["dash"], alpha=style["alpha"])
            for orientation, value in self.markers:
                if orientation == "vertical":
                    self._marker_artists += [
                        self.axes.axvline(value, **line),
                        self._marker_label(
                            self.x_format.format(value), (value, 0.5), (value, 1.005),
                            self.axes.get_xaxis_transform(),
                            ha="center", va="bottom", color=style["color"],
                        ),
                    ]
                else:
                    self._marker_artists += [
                        self.axes.axhline(value, **line),
                        self._marker_label(
                            self.y_format.format(value), (0.5, value), (1.002, value),
                            self.axes.get_yaxis_transform(),
                            ha="left", va="center", color=style["color"],
                        ),
                    ]
        self.draw_idle()

    def _marker_label(self, text, on_line, position, transform, **style):
        """A value label just outside the frame, beside its marker line.

        An annotation, because annotation_clip hides it while its marker is
        zoomed or panned out of view. A plain text stayed where the marker
        would have been: outside the axes, squeezing the plot -- and, with two
        plots in one figure, on top of the neighbour.
        """
        return self.axes.annotate(
            text, xy=on_line, xycoords=transform, xytext=position,
            textcoords=transform, annotation_clip=True, clip_on=False,
            fontsize=8, **style)


class _Plot(_PlotTools, FigureCanvasQTAgg):
    """Small matplotlib canvas with an optional residual strip.

    Wheel scrolling zooms the x axis about the cursor. Typing numbers into
    range boxes is fine for a precise window but hopeless for hunting, which
    is what the Z-spectrum is actually for -- the reader wants to sweep along
    the baseline looking for a dip, not compute two bounds each time.
    """

    zoomed = Signal()

    def __init__(self, residuals: bool = False, wheel_zoom: bool = False):
        figure = Figure(figsize=(5.4, 3.8), layout="constrained")
        super().__init__(figure)
        if residuals:
            self.axes = figure.add_subplot(4, 1, (1, 3))
            self.residual_axes = figure.add_subplot(4, 1, 4, sharex=self.axes)
        else:
            self.axes = figure.add_subplot(1, 1, 1)
        # Right-click menu, as on the main spectrum canvas. The panel builds
        # the menu, because only it knows which actions apply.
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self._init_tools(wheel_zoom)

    def wheelEvent(self, event):
        if self._wheel_zoom:
            self.zoom_by_wheel(event)
        else:
            super().wheelEvent(event)


class CestPanel(QWidget):
    """Load one pseudo-2D experiment and analyse it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("CEST")
        self.resize(1040, 720)
        self._data = None
        self._offsets = None
        self._fit = None
        self._n_series = None
        self._z = None
        self._z_fitted = None
        self._z_display = None
        self._peaks: list[tuple[float, float]] = []
        self._carrier_ppm = 0.0
        self._peak_curves: list[tuple[str, object]] = []
        # Kept Z-spectra, each already normalised to ITS OWN I0 so that
        # experiments with different receiver gain, scan count or
        # concentration are still comparable on one axis. Storing the
        # normalised curve rather than the raw rows also means an overlay
        # entry survives its dataset being unloaded.
        self._overlays: list[tuple[str, object]] = []
        self._data_path = None
        self._last_image_dir: Path | None = None

        self._path_label = QLabel("No experiment loaded")
        self._path_label.setWordWrap(True)
        self._source = QComboBox()
        self._source.addItem("Automatic (raw ser unless pdata is complete)", "auto")
        self._source.addItem("Raw ser", "ser")
        self._source.addItem("Processed 2rr", "2rr")

        open_button = QPushButton("Open experiment\u2026")
        open_button.clicked.connect(self._choose)
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self._reload)
        # One button for both tabs: it saves whichever plot is showing.
        self._save_image_button = QPushButton("Save image\u2026")
        self._save_image_button.setToolTip(
            "Save the plot on the current tab (PNG, JPEG, TIFF, SVG, PDF,\n"
            f"EPS, PS or PowerPoint; raster at {IMAGE_DPI} dpi). Also on the\n"
            "plot's right-click menu."
        )
        self._save_image_button.setShortcut(QKeySequence.StandardKey.Save)
        self._save_image_button.clicked.connect(lambda: self._save_image())

        # One setting for both tabs. A fit you have hidden on one plot you
        # almost always want hidden on the other -- the reason to hide it is
        # to look at the measured points, and that intent does not change
        # between the nutation and the Z-spectrum.
        self._show_fits = QCheckBox("Show fitted curves")
        self._show_fits.setChecked(True)
        self._show_fits.setToolTip(
            "Hides the fitted lines on both tabs and leaves the measured\n"
            "points. The fit still runs and the numbers are still reported;\n"
            "only the drawn curve goes."
        )
        self._show_fits.toggled.connect(self._refresh_plots)

        # Use only the first N rows of the pseudo-2D -- to drop trailing
        # increments that carry no signal (a nutation run past the useful
        # range, a CEST list with blank tail rows). 0 means all rows.
        # A row range (1-based, inclusive): "from row N to row M" or
        # "from row N to the end". Default from 1 to end = every row.
        tip = (
            "Use only rows FROM..TO (t1 increments, counted from 1) of the\n"
            "pseudo-2D, for both tabs and for added experiments -- e.g. to\n"
            "drop blank rows at the start or the end. In CEST the matching\n"
            "saturation offsets are dropped with them, and the nutation\n"
            "pulse lengths keep their true values."
        )
        self._row_first = QSpinBox()
        self._row_first.setRange(1, 100000)
        self._row_first.setPrefix("from row ")
        self._row_first.setValue(1)
        self._row_first.setKeyboardTracking(False)
        self._row_first.setToolTip(tip)
        self._row_first.valueChanged.connect(self._on_row_limit_changed)
        self._row_limit = QSpinBox()
        self._row_limit.setRange(0, 100000)
        self._row_limit.setSpecialValueText("to end")
        self._row_limit.setPrefix("to row ")
        self._row_limit.setValue(0)
        self._row_limit.setKeyboardTracking(False)
        self._row_limit.setToolTip(tip)
        self._row_limit.valueChanged.connect(self._on_row_limit_changed)

        header = QHBoxLayout()
        header.addWidget(open_button)
        header.addWidget(reload_button)
        header.addWidget(self._save_image_button)
        header.addWidget(QLabel("Source:"))
        header.addWidget(self._source, 1)
        header.addWidget(QLabel("Rows:"))
        header.addWidget(self._row_first)
        header.addWidget(self._row_limit)
        header.addWidget(self._show_fits)

        self._notes = QPlainTextEdit()
        self._notes.setReadOnly(True)
        self._notes.setMaximumHeight(74)
        self._notes.setPlaceholderText(
            "Warnings about the loaded dataset appear here."
        )

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_nutation_tab(), "Calibration (nutation)")
        self._tabs.addTab(self._build_z_tab(), "Z-spectrum")

        for plot in (self._n_plot, self._z_plot):
            plot.customContextMenuRequested.connect(
                lambda pos, plot=plot: self._on_plot_menu(plot, pos)
            )
        # Datasets dragged from the browser can be dropped anywhere on the
        # panel, as on the main canvas. Qt delivers a drop to the nearest
        # ancestor that accepts drops, so the plot needs nothing itself.
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(self._path_label)
        layout.addWidget(self._notes)
        layout.addWidget(self._tabs, 1)

    # ---------------------------------------------------------------- build

    def _build_nutation_tab(self) -> QWidget:
        self._n_centre = QDoubleSpinBox()
        self._n_centre.setRange(-2000.0, 2000.0)
        self._n_centre.setDecimals(4)
        self._n_centre.setSuffix(" ppm")
        self._n_half = QDoubleSpinBox()
        self._n_half.setRange(0.0005, 50.0)
        self._n_half.setDecimals(4)
        self._n_half.setSingleStep(0.01)
        # Measured optimum on 19F nutation data: residuals fell from 7.0% at
        # +/-0.20 ppm to 3.9% at +/-0.03, then rose again at +/-0.02 as
        # signal was discarded.
        self._n_half.setValue(0.03)
        self._n_half.setSuffix(" ppm")
        self._n_half.setToolTip(
            "Half-width: the window runs centre MINUS this to centre PLUS\n"
            "this. Narrow is better here -- on 19F data residuals fell from\n"
            "7.0% at ±0.20 ppm to 3.9% at ±0.03 ppm."
        )
        self._n_span = QLabel("—")
        self._n_centre.valueChanged.connect(self._update_n_span)
        self._n_half.valueChanged.connect(self._update_n_span)
        self._n_mode = QComboBox()
        for label, value in MEASURE_MODES:
            self._n_mode.addItem(label, value)
        self._n_mode.setToolTip(
            "Integration is preferred for a nutation: it averages noise over a\n"
            "peak whose SIGN carries the measurement."
        )
        self._n_model = QComboBox()
        self._n_model.addItem("Automatic (AICc)", "auto")
        self._n_model.addItem("Plain sine", "plain")
        self._n_model.addItem("Damped sine", "damped")
        self._n_baseline = QCheckBox("Subtract flanking baseline")
        self._n_target = QDoubleSpinBox()
        self._n_target.setRange(0.1, 100000.0)
        self._n_target.setDecimals(2)
        self._n_target.setValue(60.0)
        self._n_target.setSuffix(" Hz")
        self._n_target.setToolTip(
            "Field you want. Need not equal the nominal field of this\n"
            "calibration: power scales as B1 squared, so the correction\n"
            "factor transfers between them."
        )

        form = QFormLayout()
        form.addRow("Peak centre", self._n_centre)
        form.addRow("Half-width (±)", self._n_half)
        form.addRow("Window", self._n_span)
        form.addRow("Measurement", self._n_mode)
        form.addRow("Model", self._n_model)
        form.addRow("", self._n_baseline)
        form.addRow("Target field", self._n_target)

        fit_button = QPushButton("Fit nutation")
        fit_button.clicked.connect(self._fit_nutation)
        pick_button = QPushButton("Find peak")
        pick_button.clicked.connect(self._pick_nutation_peak)
        export_button = QPushButton("Export record\u2026")
        export_button.clicked.connect(self._export_nutation)
        buttons = QHBoxLayout()
        buttons.addWidget(pick_button)
        buttons.addWidget(fit_button)
        buttons.addWidget(export_button)

        self._n_result = QPlainTextEdit()
        self._n_result.setReadOnly(True)
        self._n_result.setPlaceholderText("Fit results appear here.")

        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.addLayout(form)
        controls_layout.addLayout(buttons)
        controls_layout.addWidget(QLabel("Result"))
        controls_layout.addWidget(self._n_result, 1)

        self._n_plot = _Plot(residuals=True)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(controls)
        split.addWidget(self._n_plot)
        split.setStretchFactor(1, 1)
        split.setSizes([330, 700])

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.addWidget(split)
        return page

    def _build_z_tab(self) -> QWidget:
        self._z_centre = QDoubleSpinBox()
        self._z_centre.setRange(-2000.0, 2000.0)
        self._z_centre.setDecimals(4)
        self._z_centre.setSuffix(" ppm")
        self._z_half = QDoubleSpinBox()
        self._z_half.setRange(0.0005, 50.0)
        self._z_half.setDecimals(4)
        self._z_half.setSingleStep(0.01)
        self._z_half.setValue(0.12)
        self._z_half.setSuffix(" ppm")
        self._z_half.setToolTip(
            "Half-width: the window runs centre MINUS this to centre PLUS\n"
            "this, and every row is measured over exactly the same span."
        )
        self._z_span = QLabel("—")
        self._z_span.setToolTip("Resulting window, and how many points it covers.")
        self._z_centre.valueChanged.connect(self._update_z_span)
        self._z_half.valueChanged.connect(self._update_z_span)
        self._z_mode = QComboBox()
        for label, value in (("Peak height", "height"), ("Integral", "integral"),
                             ("Fixed point", "fixed")):
            self._z_mode.addItem(label, value)
        self._z_mode.setToolTip(
            "Peak height is preferred for a Z-spectrum. A saturated peak sits\n"
            "on a drifting baseline that an integral accumulates without\n"
            "bound; on 19F test data repeated reference offsets scattered by\n"
            "0.007 using height against 0.090 using the integral."
        )
        self._z_ref = QDoubleSpinBox()
        self._z_ref.setRange(0.0, 1e6)
        self._z_ref.setDecimals(0)
        self._z_ref.setValue(0.0)
        self._z_ref.setSuffix(" Hz")
        self._z_ref.setSpecialValueText("Automatic")
        self._z_ref.setToolTip(
            "Offsets at least this far out are treated as unsaturated and\n"
            "averaged to give I0. Zero picks them automatically."
        )
        self._z_ppm = QCheckBox("Plot offset in ppm")
        self._z_ppm.setChecked(True)
        # The range boxes hold values in the CURRENT unit, so switching unit
        # must reseed them -- otherwise a ppm window is applied as Hz.
        self._z_ppm.toggled.connect(self._on_z_units_changed)
        self._z_dips = QCheckBox("Fit deepest dip (Lorentzian)")
        self._z_dips.setChecked(True)
        self._z_errors = QCheckBox("Error bars from spectrum noise")
        self._z_errors.setChecked(True)
        self._z_errors.setToolTip(
            "One sigma per point, measured from the signal-free part of that\n"
            "row's own spectrum and propagated through the I0 division."
        )
        self._z_two = QCheckBox("Fit two dips together")
        self._z_two.setToolTip(
            "Fits the deepest dip and the best other candidate at the same\n"
            "time, so the major dip's wings do not bias the minor depth.\n"
            "Reports positions, widths and a depth ratio -- NOT a population."
        )
        self._z_residual = QCheckBox("Subtract fitted dip (reveal second dip)")
        self._z_residual.setToolTip(
            "Direct saturation is far deeper than any exchange feature and\n"
            "its wings hide small dips nearby. Removing the fitted profile\n"
            "flattens them. A display aid for LOCATING a dip, not a\n"
            "quantitative correction."
        )
        self._z_sigma = QDoubleSpinBox()
        self._z_sigma.setRange(1.0, 20.0)
        self._z_sigma.setDecimals(1)
        self._z_sigma.setSingleStep(0.5)
        self._z_sigma.setValue(3.0)
        self._z_sigma.setPrefix("report dips above ")
        self._z_sigma.setSuffix(" sigma")
        self._z_ymin = QDoubleSpinBox()
        self._z_ymin.setRange(-10.0, 10.0)
        self._z_ymin.setDecimals(3)
        self._z_ymin.setSingleStep(0.01)
        self._z_ymax = QDoubleSpinBox()
        self._z_ymax.setRange(-10.0, 10.0)
        self._z_ymax.setDecimals(3)
        self._z_ymax.setSingleStep(0.01)
        # Three decimals because these boxes show ppm as well as Hz, and one
        # decimal cannot express a ppm offset -- it would round the wheel's
        # position away and make the readout disagree with the plot.
        self._z_xmin = QDoubleSpinBox()
        self._z_xmin.setRange(-1e6, 1e6)
        self._z_xmin.setDecimals(3)
        self._z_xmax = QDoubleSpinBox()
        self._z_xmax.setRange(-1e6, 1e6)
        self._z_xmax.setDecimals(3)
        for box in (self._z_xmin, self._z_xmax, self._z_ymin, self._z_ymax):
            box.valueChanged.connect(self._apply_z_limits)
        self._z_full = QPushButton("Full range")
        self._z_full.clicked.connect(self._reset_z_limits)

        form = QFormLayout()
        form.addRow("Peak centre", self._z_centre)
        form.addRow("Half-width (±)", self._z_half)
        form.addRow("Window", self._z_span)
        form.addRow("Measurement", self._z_mode)
        form.addRow("Reference from", self._z_ref)
        form.addRow("", self._z_ppm)
        form.addRow("", self._z_errors)
        form.addRow("", self._z_dips)
        form.addRow("", self._z_two)
        form.addRow("", self._z_residual)
        form.addRow("", self._z_sigma)
        zoom_x = QHBoxLayout()
        zoom_x.addWidget(self._z_xmin)
        zoom_x.addWidget(self._z_xmax)
        form.addRow("X range", zoom_x)
        zoom_y = QHBoxLayout()
        zoom_y.addWidget(self._z_ymin)
        zoom_y.addWidget(self._z_ymax)
        form.addRow("Y range", zoom_y)
        form.addRow("", self._z_full)

        self._peak_snr = QDoubleSpinBox()
        self._peak_snr.setRange(2.0, 200.0)
        self._peak_snr.setDecimals(1)
        self._peak_snr.setValue(8.0)
        self._peak_snr.setPrefix("detect above ")
        self._peak_snr.setSuffix(" x noise")
        self._peak_snr.setToolTip(
            "Lower this to list weaker resonances. There is no universal\n"
            "value: on one 19F sample the main peak was 55x noise and a\n"
            "genuine second resonance only 6x."
        )
        self._peak_snr.valueChanged.connect(self._detect_peaks)

        self._peak_list = QListWidget()
        self._peak_list.setMaximumHeight(110)
        self._peak_list.setToolTip(
            "Resonances found in the least-saturated row. The MAIN peak is\n"
            "the one nearest the carrier and is always measured; tick others\n"
            "to build a Z-spectrum for them as well."
        )
        self._peak_list.itemChanged.connect(self._on_peak_toggled)
        self._peak_list.itemDoubleClicked.connect(self._make_peak_main)

        self._overlay_list = QListWidget()
        self._overlay_list.setMaximumHeight(96)
        self._overlay_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._overlay_list.setToolTip(
            "Kept Z-spectra, drawn together with the current one.\n"
            "Each keeps its own I0 normalisation, so experiments with\n"
            "different gain, scans or concentration stay comparable."
        )
        add_button = QPushButton("Add experiment\u2026")
        add_button.setToolTip(
            "Load another CEST experiment straight onto this plot, measured\n"
            "with the current half-width, measurement and reference\n"
            "settings. The experiment already loaded stays as it is."
        )
        add_button.clicked.connect(self._choose_overlay)
        keep_button = QPushButton("Keep on plot")
        keep_button.setToolTip("Keep the current Z-spectrum as an overlay.")
        keep_button.clicked.connect(self._keep_overlay)
        drop_button = QPushButton("Remove")
        drop_button.clicked.connect(self._drop_overlay)
        clear_button = QPushButton("Clear all")
        clear_button.clicked.connect(self._clear_overlays)
        # Two rows: four buttons side by side would set the minimum width
        # of the whole control column.
        overlay_buttons = QVBoxLayout()
        top_row, bottom_row = QHBoxLayout(), QHBoxLayout()
        top_row.addWidget(add_button)
        top_row.addWidget(keep_button)
        bottom_row.addWidget(drop_button)
        bottom_row.addWidget(clear_button)
        overlay_buttons.addLayout(top_row)
        overlay_buttons.addLayout(bottom_row)

        build_button = QPushButton("Build Z-spectrum")
        build_button.clicked.connect(self._build_z)
        pick_button = QPushButton("Find peak")
        pick_button.clicked.connect(self._pick_z_peak)
        export_button = QPushButton("Export CSV\u2026")
        export_button.clicked.connect(self._export_z)
        buttons = QHBoxLayout()
        buttons.addWidget(pick_button)
        buttons.addWidget(build_button)
        buttons.addWidget(export_button)

        self._z_result = QPlainTextEdit()
        self._z_result.setReadOnly(True)
        self._z_result.setPlaceholderText("Z-spectrum summary appears here.")
        self._z_result.setMinimumHeight(160)

        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.addLayout(form)
        controls_layout.addLayout(buttons)
        controls_layout.addWidget(QLabel("Resonances"))
        controls_layout.addWidget(self._peak_snr)
        controls_layout.addWidget(self._peak_list)
        controls_layout.addWidget(QLabel("Compare (overlaid Z-spectra)"))
        controls_layout.addWidget(self._overlay_list)
        controls_layout.addLayout(overlay_buttons)
        controls_layout.addWidget(QLabel("Result"))
        controls_layout.addWidget(self._z_result, 1)

        # Scrollable, so the controls stay reachable on a laptop screen
        # instead of squeezing the result box to nothing.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(controls)
        # A scroll area reports a tiny minimum width, so the splitter would
        # otherwise crop the controls; pin it to what they actually need.
        scroll.setMinimumWidth(
            controls.minimumSizeHint().width()
            + scroll.verticalScrollBar().sizeHint().width()
        )

        self._z_plot = _Plot(wheel_zoom=True)
        self._z_plot.zoomed.connect(self._sync_z_limit_boxes)
        # Documented since 0.7 but never connected until 0.9.5.
        self._z_plot.mpl_connect("button_press_event", self._on_z_click)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(scroll)
        split.addWidget(self._z_plot)
        split.setStretchFactor(1, 1)
        split.setSizes([330, 700])

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.addWidget(split)
        return page

    def _refresh_plots(self) -> None:
        """Redraw both tabs from the LAST fit rather than refitting.

        Toggling visibility must not re-run a fit: on a 32-row nutation the
        global grid search is not free, and repeating it could in principle
        report a different number for a plot the user only meant to look at
        differently.
        """
        if self._fit is not None and getattr(self, "_n_series", None) is not None:
            t, y = self._n_series
            self._draw_nutation(t, y, self._fit)
        self._redraw_z()

    def _span_text(self, centre: float, half: float) -> str:
        """The window a centre and half-width actually produce.

        Shown because "Half-width 0.12" does not tell you the span is 0.24 ppm
        wide, nor how many points that is -- and the point count is what
        decides whether an integral is averaging noise or accumulating
        baseline.
        """
        low, high = centre - half, centre + half
        if self._data is None:
            return f"{low:+.4f} to {high:+.4f} ppm"
        try:
            lo, hi = window_indices(self._data.ppm, centre, half)
        except CestError:
            return f"{low:+.4f} to {high:+.4f} ppm"
        return f"{low:+.4f} to {high:+.4f} ppm  ({hi - lo} pts)"

    def _update_z_span(self) -> None:
        self._z_span.setText(
            self._span_text(self._z_centre.value(), self._z_half.value())
        )

    def _update_n_span(self) -> None:
        self._n_span.setText(
            self._span_text(self._n_centre.value(), self._n_half.value())
        )

    # ----------------------------------------------------------------- load

    def _choose(self) -> None:                            # pragma: no cover
        directory = QFileDialog.getExistingDirectory(
            self, "Choose a CEST or nutation experiment (the expno folder)"
        )
        if directory:
            self.load(Path(directory))

    def _reload(self) -> None:                            # pragma: no cover
        if self._data is not None:
            self.load(Path(self._data_path))

    def load(self, expno: Path) -> None:
        """Load an experiment and pre-fill both tabs from what it is.

        ``expno`` may also name one procno (".../41/pdata/2", a procno row
        dragged from the browser): its 2rr is read, the rest from the
        experiment."""
        source = Path(expno)
        expno, procno = split_procno(source)
        try:
            data = load_pseudo_2d(expno, procno=procno,
                                  prefer=self._source.currentData())
        except Exception as exc:
            self._notes.setPlainText(f"Could not load {expno}: {exc}")
            QMessageBox.warning(self, "CEST", f"Could not load this experiment:\n{exc}")
            return

        self._data_full = data
        self._data = self._limited(data)
        data = self._data
        self._data_path = source
        self._offsets = None
        self._offsets_full = None
        self._fit = None
        self._n_series = None
        self._z = None
        # Nothing drawn from the previous experiment may survive the load:
        # "Show fitted curves" or "Save image" would otherwise redraw or
        # save the OLD dataset under the new one's name. Kept overlays are
        # independent of the loaded rows and stay.
        self._z_display = None
        self._z_fitted = None
        self._peak_curves = []
        self._n_plot.clear()
        self._n_plot.draw_idle()
        self._redraw_z(reseed=True)

        kind = classify(str(data.acqus.get("PULPROG", "")))
        notes = list(data.notes)
        if kind == "cest":
            try:
                offsets, list_path = read_offsets(expno, data.sfo1_mhz)
                self._offsets_full = offsets
                self._offsets = self._limited_offsets(
                    offsets, self._data_full.n_rows)
                if offsets is not None:
                    notes.append(
                        f"{offsets.size} saturation offsets from "
                        f"{list_path.name}: {offsets.min():+.0f} to "
                        f"{offsets.max():+.0f} Hz"
                    )
            except CestError as exc:
                notes.append(f"frequency list unreadable: {exc}")
            if self._offsets is None:
                notes.append(
                    "No FQ1LIST found in this experiment; the Z-spectrum "
                    "cannot be built without saturation offsets."
                )

        used = self._row_label(data.n_rows, self._data_full.n_rows,
                               self._row_start())
        problem = self._row_range_problem(self._data_full.n_rows)
        if problem:
            notes.append(problem)
        self._path_label.setText(
            f"{expno}  \u2014  {used} from {data.source}, "
            f"PULPROG {str(data.acqus.get('PULPROG', '?')).strip('<>')} "
            f"({kind})"
        )
        try:
            self._carrier_ppm = carrier_ppm(
                data.sfo1_mhz, float(data.procs.get("SF", 0.0) or 0.0)
            )
        except CestError:
            self._carrier_ppm = 0.0
        centre = find_peak_ppm(data.rows[0], data.ppm)
        if kind == "cest":
            peaks = find_peaks_ppm(
                data.rows[int(np.argmax(np.abs(data.rows).sum(axis=1)))], data.ppm,
                min_snr=self._peak_snr.value(),
            )
            nearest = nearest_peak_ppm(peaks, self._carrier_ppm)
            if nearest is not None:
                centre = nearest
            notes.append(
                f"carrier at {self._carrier_ppm:.4f} ppm; {len(peaks)} "
                f"resonance(s) found, main peak {centre:+.4f} ppm "
                f"({centre - self._carrier_ppm:+.3f} from carrier)"
            )
        if kind == "nutation":
            strongest = int(np.argmax(np.abs(data.rows).sum(axis=1)))
            centre = find_peak_ppm(data.rows[strongest], data.ppm)
            self._n_mode.setCurrentIndex(0)
            nominal = nominal_nutation_field(data)
            if nominal > 0:
                self._n_target.setValue(nominal)
        self._notes.setPlainText("\n".join(notes) if notes else "No warnings.")
        self._n_centre.setValue(centre)
        self._z_centre.setValue(centre)
        self._detect_peaks()
        self._update_z_span()
        self._update_n_span()
        self._tabs.setCurrentIndex(0 if kind == "nutation" else 1)

    # ------------------------------------------------------------ row limit

    def _row_range(self, n_rows: int):
        """(start, stop) as 0-based slice bounds, or None for "every row".

        stop is None for "to the end". None is also returned for a range
        that selects nothing for this experiment (FROM beyond its rows, or
        FROM after TO); `_row_range_problem` says so in the notes.
        """
        first = int(self._row_first.value())
        last = int(self._row_limit.value())          # 0 = to the end
        if first <= 1 and (last == 0 or last >= n_rows):
            return None
        start = first - 1
        stop = None if last == 0 else last
        if start >= (n_rows if stop is None else min(stop, n_rows)):
            return None
        return start, stop

    def _row_range_problem(self, n_rows: int) -> str:
        first = int(self._row_first.value())
        last = int(self._row_limit.value())
        if first <= 1 and last == 0:
            return ""
        if self._row_range(n_rows) is None and not (
                first <= 1 and (last == 0 or last >= n_rows)):
            to = "end" if last == 0 else str(last)
            return (f"Row range {first}..{to} selects nothing from "
                    f"{n_rows} rows; every row is used instead.")
        return ""

    def _row_label(self, used: int, total: int, start: int) -> str:
        if used >= total:
            return f"{total} rows"
        return f"rows {start + 1}\u2013{start + used} of {total}"

    def _limited(self, data):
        """`data` cut to the row range; the same object when no cut applies."""
        bounds = self._row_range(data.n_rows)
        if bounds is None:
            return data
        start, stop = bounds
        return dataclasses.replace(data, rows=data.rows[start:stop])

    def _limited_offsets(self, offsets, n_rows: int):
        """Offsets cut to the SAME rows as `_limited` cuts the data.

        "To the end" keeps every offset after FROM, so a run that stopped
        early is still reported as PARTIAL rather than hidden by the cut.
        """
        bounds = self._row_range(n_rows)
        if offsets is None or bounds is None:
            return offsets
        start, stop = bounds
        return offsets[start:stop]

    def _row_start(self) -> int:
        full = getattr(self, "_data_full", None)
        if full is None:
            return 0
        bounds = self._row_range(full.n_rows)
        return 0 if bounds is None else bounds[0]

    def _on_row_limit_changed(self, _value=None) -> None:
        """Re-cut the loaded experiment and redo whatever was already built.

        Overlays keep the cut they were measured with: re-measuring them
        silently would change curves the user has already compared.
        """
        full = getattr(self, "_data_full", None)
        if full is None or self._data_path is None:
            return
        had_fit = self._fit is not None
        had_z = self._z_display is not None
        self._data = self._limited(full)
        self._offsets = self._limited_offsets(
            getattr(self, "_offsets_full", None), full.n_rows)
        data = self._data
        label = self._path_label.text()
        head, sep, tail = label.partition("  \u2014  ")
        if sep:
            rest = tail.split(" from ", 1)[-1]
            used = self._row_label(data.n_rows, full.n_rows, self._row_start())
            self._path_label.setText(f"{head}{sep}{used} from {rest}")
        problem = self._row_range_problem(full.n_rows)
        if problem:
            self._append_note(problem)
        self._fit = None
        self._n_series = None
        self._z = None
        self._z_display = None
        self._z_fitted = None
        self._peak_curves = []
        self._n_plot.clear()
        self._n_plot.draw_idle()
        self._detect_peaks()
        self._update_z_span()
        self._update_n_span()
        if had_fit:
            self._fit_nutation()
        if had_z:
            self._build_z()
        else:
            self._redraw_z(reseed=True)

    # ------------------------------------------------------------- nutation

    def _pick_nutation_peak(self) -> None:
        if self._data is None:
            return
        strongest = int(np.argmax(np.abs(self._data.rows).sum(axis=1)))
        self._n_centre.setValue(find_peak_ppm(self._data.rows[strongest], self._data.ppm))

    def _fit_nutation(self) -> None:
        if self._data is None:
            self._n_result.setPlainText("Load an experiment first.")
            return
        data = self._data
        try:
            # Pulse lengths of the SELECTED rows: computed for every row and
            # then cut, so skipping the first rows does not relabel row 9 as
            # the shortest pulse.
            start = self._row_start()
            full = getattr(self, "_data_full", None) or data
            t = nutation_axis(full)[start:start + data.n_rows]
            y = measure_rows(
                data.rows, data.ppm, self._n_centre.value(), self._n_half.value(),
                mode=self._n_mode.currentData(), baseline=self._n_baseline.isChecked(),
            )
            nominal = nominal_nutation_field(data)
            choice = self._n_model.currentData()
            if choice == "auto":
                plain, damped, use_damped = choose_nutation_model(
                    t, y, nominal_hz=nominal
                )
                seed = damped if use_damped else plain
                reason = (
                    f"damped preferred (AICc {damped.aicc:.1f} vs "
                    f"{plain.aicc:.1f})" if use_damped else
                    f"plain preferred (AICc {plain.aicc:.1f} vs "
                    f"{damped.aicc:.1f})"
                )
            else:
                from ..domain.cest import search_nutation

                seed = search_nutation(
                    t, y, nominal_hz=nominal, damped=(choice == "damped")
                )
                reason = "model chosen manually"
            fit = polish_nutation(t, y, seed)
        except CestError as exc:
            self._n_result.setPlainText(f"Fit failed: {exc}")
            return

        self._fit = fit
        self._n_series = (t, y)
        target = self._n_target.value()
        lines = [
            f"B1 (fitted)     {fit.field_hz:.2f}"
            + (f" +/- {fit.field_error_hz:.2f} Hz" if math.isfinite(fit.field_error_hz)
               else " Hz (no error bar: polish did not converge)"),
            f"Nominal (CNST)  {nominal:.2f} Hz"
            + (f"   ratio {fit.field_hz / nominal:.4f}" if nominal else ""),
            f"Model           {'damped sine' if fit.damped else 'plain sine'}"
            f"  \u2014 {reason}",
        ]
        if fit.t2_s:
            lines.append(f"T2 effective    {fit.t2_s * 1e3:.1f} ms")
        lines += [
            f"Residual RMS    {100 * fit.residual_fraction:.2f}% of amplitude",
            f"Points          {fit.n_points}",
            "",
        ]

        plw8 = _get_float(data.acqus, "PLW", 8)
        plw1 = _get_float(data.acqus, "PLW", 1)
        p1 = _get_float(data.acqus, "P", 1)
        if plw8 > 0 and nominal > 0:
            try:
                # Two DIFFERENT factors, kept apart on purpose. The
                # calibration correction (nominal/fitted)^2 is the transferable
                # one: it says how wrong the probe's power calibration is, and
                # multiplies any nominal power on the same probe and tuning.
                # Retuning to a different field additionally scales by
                # (target/nominal)^2, which is not a correction at all.
                # Reporting only their product invites it being applied to a
                # power that was already computed for the target field.
                correction = (nominal / fit.field_hz) ** 2
                at_nominal = corrected_power(plw8, nominal, fit.field_hz)
                ratio = fit.field_hz / nominal
                lines += [
                    f"PLW8 as set     {plw8:.6g} W  (nominal {nominal:.1f} Hz)",
                    f"PLW8 corrected  {at_nominal:.6g} W  for a true "
                    f"{nominal:.1f} Hz"
                    f"   ({power_ratio_db(at_nominal, plw8):+.3f} dB)",
                    "",
                    f"CORRECTION FACTOR  {correction:.4f}"
                    f"   = ({nominal:.1f}/{fit.field_hz:.2f})^2",
                    f"The probe delivers {ratio:.4f}x the nominal field. "
                    "Multiply any NOMINAL power on this probe and tuning by "
                    "the factor above; it transfers to a CEST experiment run "
                    "at a different field, because it corrects the "
                    "calibration rather than the field.",
                ]
                # The spectrometer-ready numbers. Both sequences derive their
                # pulse and power from a CNST, so asking for a LOWER nominal
                # field is the whole adjustment -- and in 19f_cest it is the
                # only one available, because that sequence recomputes plw25
                # unconditionally and overwrites anything typed into it.
                lines += ["", "TO SET ON THE SPECTROMETER", ""]
                lines.append(
                    f"  {'true field':>10}   {'set CNST':>9}   "
                    f"{'-> pulse':>10}   {'-> PLW':>12}"
                )
                wanted = sorted({nominal, target, 30.0, 60.0, 100.0})
                for true_hz in wanted:
                    cnst = true_hz / ratio
                    pulse_us = 1e6 / (4.0 * cnst)
                    marker = "  <-- target" if abs(true_hz - target) < 1e-9 else ""
                    lines.append(
                        f"  {true_hz:>7.1f} Hz   {cnst:>9.2f}   "
                        f"{pulse_us:>7.1f} us   {plw1_for(p1, plw1, pulse_us):>12.6g} W"
                        f"{marker}"
                    )
                lines += [
                    "",
                    f"  Calibration re-check: set CNST8 = {nominal / ratio:.2f} "
                    f"and refit; B1 should come back near {nominal:.1f} Hz.",
                    f"  CEST: set CNST25 = {target / ratio:.2f} for a true "
                    f"{target:.1f} Hz saturation field.",
                    "  Record the TRUE field in the title -- acqus will show "
                    "the lowered CNST, not the field you actually applied.",
                ]
            except CestError as exc:
                lines.append(f"Power correction unavailable: {exc}")
        else:
            lines.append("PLW8 not set in acqus; no power correction possible.")

        if fit.warnings:
            lines += [""] + [f"WARNING: {note}" for note in fit.warnings]
        self._n_result.setPlainText("\n".join(lines))
        self._draw_nutation(t, y, fit)

    def _draw_nutation(self, t, y, fit) -> None:
        from ..domain.cest import nutation_model

        plot = self._n_plot
        plot.clear()
        axes, residual_axes = plot.axes, plot.residual_axes
        axes.plot(t * 1e3, y, "o", ms=4, color="#1b6ca8", label="measured")
        if self._show_fits.isChecked():
            dense = np.linspace(float(t[0]), float(t[-1]), 600)
            axes.plot(
                dense * 1e3,
                nutation_model(dense, fit.offset, fit.amplitude, fit.field_hz,
                               fit.phase_rad, fit.t2_s),
                "-", color="#d1495b", lw=1.5,
                label=("damped sine" if fit.damped else "plain sine"),
            )
        axes.axhline(0.0, color="k", lw=0.5)
        axes.set_ylabel("signal (a.u.)")
        axes.set_title(
            f"B1 = {fit.field_hz:.2f} Hz"
            + (
                f" \u00b1 {fit.field_error_hz:.2f}"
                if math.isfinite(fit.field_error_hz) else ""
            )
            + f"   residual {100 * fit.residual_fraction:.2f}%"
        )
        axes.legend(loc="upper right", frameon=False, fontsize=8)
        residual = y - nutation_model(
            t, fit.offset, fit.amplitude, fit.field_hz, fit.phase_rad, fit.t2_s
        )
        residual_axes.axhline(0.0, color="k", lw=0.5)
        residual_axes.plot(t * 1e3, residual, "o-", ms=3, lw=0.8, color="#777")
        residual_axes.set_xlabel("pulse duration (ms)")
        residual_axes.set_ylabel("resid")
        plot.x_format, plot.y_format = "{:.2f} ms", "{:.4g}"
        plot.draw_markers()

    # ------------------------------------------------------------ Z-spectrum

    def _reference_row(self):
        """The least-saturated row, for locating peaks.

        The row with the most total signal rather than row 0. Row 0 is only
        unsaturated when the frequency list happens to START with a remote
        offset -- yours does, but a list beginning at -1800 Hz would have its
        first row partly saturated, and peak detection would then run on a
        suppressed spectrum and could miss the very resonance being measured.
        """
        return self._data.rows[int(np.argmax(np.abs(self._data.rows).sum(axis=1)))]

    def _detect_peaks(self) -> None:
        """Find resonances and list them, main peak first and always ticked."""
        self._peak_list.blockSignals(True)
        self._peak_list.clear()
        self._peaks = []
        if self._data is None:
            self._peak_list.blockSignals(False)
            return
        try:
            self._peaks = find_peaks_ppm(
                self._reference_row(), self._data.ppm,
                min_snr=self._peak_snr.value(),
            )
            if len(self._peaks) >= 20:
                self._peak_snr.setToolTip(
                    "At this threshold the list is full and is probably\n"
                    "showing baseline ripple. Raise it until only real\n"
                    "resonances remain."
                )
        except CestError:
            self._peaks = []

        # The spin box stores 4 decimals, so a peak read straight from the
        # spectrum never compares equal to it. Match within half a step of
        # that precision instead of exactly, or the main peak is never
        # flagged and never ticked.
        main = self._z_centre.value()
        tolerance = 10 ** -self._z_centre.decimals() / 2 + 1e-12
        for ppm, height in self._peaks:
            item = QListWidgetItem(
                f"{ppm:+.4f} ppm   {ppm - self._carrier_ppm:+.3f} from carrier"
                f"   h={height:.3g}"
            )
            item.setData(Qt.UserRole, ppm)
            is_main = abs(ppm - main) <= tolerance
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if is_main else Qt.Unchecked)
            if is_main:
                item.setText("MAIN  " + item.text())
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self._peak_list.addItem(item)
        self._peak_list.blockSignals(False)

    def _on_peak_toggled(self, item) -> None:
        """Rebuild so a newly ticked peak appears straight away."""
        if self._z is not None:
            self._build_z()

    def _make_peak_main(self, item) -> None:
        """Double-click promotes a peak to the one that is analysed."""
        ppm = item.data(Qt.UserRole)
        if ppm is None:
            return
        self._z_centre.setValue(float(ppm))
        self._detect_peaks()
        self._build_z()

    def _checked_peaks(self) -> list[float]:
        """Ticked peaks other than the main one."""
        main = self._z_centre.value()
        found = []
        for row in range(self._peak_list.count()):
            item = self._peak_list.item(row)
            ppm = item.data(Qt.UserRole)
            if (
                item.checkState() == Qt.Checked
                and ppm is not None
                and abs(float(ppm) - main) > 10 ** -self._z_centre.decimals()
            ):
                found.append(float(ppm))
        return found

    def _pick_z_peak(self) -> None:
        """Select the peak nearest the CARRIER, not the tallest.

        The carrier is where the saturation offsets are measured from, so the
        resonance beside it is the one the experiment is about. Picking the
        tallest instead would silently choose a different resonance on a
        sample where an impurity or reference is stronger than the analyte.
        """
        if self._data is None:
            return
        peaks = find_peaks_ppm(
            self._reference_row(), self._data.ppm, min_snr=self._peak_snr.value()
        )
        nearest = nearest_peak_ppm(peaks, self._carrier_ppm)
        if nearest is None:
            nearest = find_peak_ppm(self._reference_row(), self._data.ppm)
        self._z_centre.setValue(nearest)
        self._detect_peaks()

    def _build_z(self) -> None:
        if self._data is None:
            self._z_result.setPlainText("Load an experiment first.")
            return
        if self._offsets is None:
            self._z_result.setPlainText(
                "No saturation offsets available.\n\n"
                "This experiment has no FQ1LIST under lists/f1/. Without it "
                "the row order carries no frequency information and a "
                "Z-spectrum cannot be built."
            )
            return
        data = self._data
        offsets = self._offsets
        rows = data.rows
        partial_note = None
        if rows.shape[0] != offsets.size:
            if rows.shape[0] > offsets.size:
                # More rows than offsets: nothing says which offset each
                # extra row belongs to, so any pairing would be invented.
                self._z_result.setPlainText(
                    f"{rows.shape[0]} rows but only {offsets.size} offsets in "
                    f"the frequency list.\n\n"
                    "There is no way to know which offset the extra rows were "
                    "acquired at, so they cannot be plotted. Check that "
                    f"{'the list is the one this experiment used'}."
                )
                return
            if rows.shape[0] < 2:
                self._z_result.setPlainText(
                    f"Only {rows.shape[0]} row available; a Z-spectrum needs "
                    "at least two.\n\n"
                    "Switch Source to 'Raw ser', which always holds every row."
                )
                return
            # Fewer rows than offsets is recoverable. F1QF steps the list in
            # order, so row i IS offset i -- the pairing stays correct and
            # only the tail is absent. Plotting the rows that exist is more
            # useful than refusing, provided the loss is stated plainly.
            lost = offsets[rows.shape[0]:]
            offsets = offsets[:rows.shape[0]]
            partial_note = (
                f"PARTIAL: {rows.shape[0]} of {self._offsets.size} offsets. "
                f"Missing {lost.min():+.0f} to {lost.max():+.0f} Hz "
                f"({lost.size} offsets). Switch Source to 'Raw ser' for all "
                f"of them."
            )
        try:
            centre, half = self._z_centre.value(), self._z_half.value()
            mode = self._z_mode.currentData()
            threshold = self._z_ref.value() or None
            z = self._measure_z(rows, data.ppm, offsets, data.sfo1_mhz, centre)
        except CestError as exc:
            self._z_result.setPlainText(f"Could not build the Z-spectrum: {exc}")
            return

        self._z = z
        n_ref = int(z.reference_mask.sum())
        lines = []
        if partial_note:
            lines += [partial_note, ""]
        lines += [
            f"Offsets         {z.offsets_hz.size}"
            f"   ({z.offsets_hz.min():+.0f} to {z.offsets_hz.max():+.0f} Hz)",
            f"I0              {z.i0:.4g}   from {n_ref} reference offset"
            + ("s" if n_ref != 1 else ""),
        ]
        if math.isfinite(z.i0_scatter):
            lines.append(
                f"Reference sd    {z.i0_scatter:.4f} in I/I0"
                "   \u2014 this is the noise on every point"
            )
        else:
            lines.append(
                "Reference sd    unavailable (one reference offset only; "
                "two or more give a direct noise estimate)"
            )
        if n_ref > 1 and (
            np.all(z.offsets_hz[z.reference_mask] > 0)
            or np.all(z.offsets_hz[z.reference_mask] < 0)
        ):
            lines.append(
                "  All references lie on ONE side of the carrier, so I0 "
                "carries any baseline tilt across the spectrum."
            )
        lines.append(f"Lowest I/I0     {z.intensity.min():.3f}")
        if z.intensity.min() < -0.05:
            lines.append(
                "  Negative I/I0 is unphysical and indicates baseline drift "
                "in the measurement window \u2014 try Peak height."
            )

        sigma = z.noise
        if math.isfinite(sigma):
            lines.append(f"Noise (1 sigma) {sigma:.4f} in I/I0")

        fitted = None
        display = z
        if self._z_dips.isChecked():
            floor = self._z_sigma.value()
            candidates = dip_candidates(z, min_sigma=floor)
            if not candidates:
                lines += ["", f"No dip reaching {floor:.1f} sigma "
                              f"({floor * sigma:.4f} in I/I0)."]
            else:
                try:
                    fitted = fit_dip(z, candidates[0][0])
                    lines += [
                        "",
                        f"Dip centre      {fitted.centre_hz:+.1f} "
                        f"\u00b1 {fitted.centre_error_hz:.1f} Hz"
                        f"   = {fitted.centre_ppm:+.4f} ppm from the carrier",
                        f"Dip depth       {fitted.depth:.3f}",
                        f"Dip FWHM        {fitted.width_hz:.0f} Hz "
                        f"({fitted.width_ppm:.3f} ppm)",
                    ]
                    if abs(fitted.centre_hz) < 2.0 * fitted.width_hz:
                        lines.append(
                            "  This dip sits on the carrier, so it is most "
                            "likely DIRECT saturation of the observed "
                            "resonance rather than exchange."
                        )
                except CestError as exc:
                    lines += ["", f"Dip fit failed: {exc}"]

            # Everything else that clears the threshold, with its
            # significance, so a candidate can be judged rather than guessed
            # at. This is the list to look at when hunting a bound state.
            others = [c for c in candidates
                      if fitted is None
                      or abs(c[0] - fitted.centre_hz) > max(fitted.width_hz, 1.0)]
            if others:
                lines += ["", f"OTHER CANDIDATE DIPS ({len(others)})",
                          "   offset        depth   significance"]
                for offset_hz, depth, significance in others[:8]:
                    lines.append(
                        f"  {offset_hz:+8.0f} Hz  {depth:7.4f}   "
                        f"{significance:5.1f} sigma"
                        f"   ({offset_hz / z.sfo1_mhz:+.3f} ppm)"
                    )
                if fitted is not None:
                    lines.append(
                        "  Tick 'Subtract fitted dip' to flatten the direct-"
                        "saturation wings under these."
                    )
            elif fitted is not None:
                lines += ["", "No other candidate above the threshold. Lower "
                              "the sigma setting, or improve the noise with "
                              "more scans, to look deeper."]

        if (
            self._z_two.isChecked()
            and fitted is not None
            and self._z_dips.isChecked()
        ):
            others = [c for c in dip_candidates(z, min_sigma=self._z_sigma.value())
                      if abs(c[0] - fitted.centre_hz) > max(fitted.width_hz, 1.0)]
            if not others:
                lines += ["", "Two-dip fit skipped: no second candidate above "
                              "the threshold."]
            else:
                try:
                    pair = fit_two_dips(z, fitted.centre_hz, others[0][0])
                    d_major, c_major, w_major = pair.major
                    d_minor, c_minor, w_minor = pair.minor
                    lines += [
                        "",
                        "TWO-DIP FIT",
                        f"  major   {c_major:+8.1f} Hz "
                        f"({c_major / z.sfo1_mhz:+.4f} ppm)"
                        f"   depth {d_major:.4f}   fwhm {w_major:.0f} Hz",
                        f"  minor   {c_minor:+8.1f} Hz "
                        f"({c_minor / z.sfo1_mhz:+.4f} ppm)"
                        f"   depth {d_minor:.4f}   fwhm {w_minor:.0f} Hz",
                        f"  separation  {pair.separation_hz:+.1f} Hz "
                        f"= {pair.separation_ppm:+.4f} ppm",
                        f"  minor share of total depth  "
                        f"{100 * pair.minor_fraction:.1f}%",
                        f"  fit residual {pair.residual_rms:.4f} "
                        f"({pair.residual_rms / sigma:.1f} sigma)"
                        if math.isfinite(sigma) and sigma > 0 else
                        f"  fit residual {pair.residual_rms:.4f}",
                        "",
                        "  The percentage is a DEPTH RATIO, not a populated "
                        "fraction. Dip depth depends on the exchange rate, "
                        "the saturation field, D18 and both states' "
                        "relaxation as well as on population, so a small "
                        "population in fast exchange can dig deeper than a "
                        "larger one in slow exchange. It is reproducible and "
                        "comparable between experiments run under IDENTICAL "
                        "conditions -- a titration or a control series -- "
                        "but a real population needs Bloch-McConnell fitting "
                        "against several saturation fields.",
                    ]
                except CestError as exc:
                    lines += ["", f"Two-dip fit failed: {exc}"]

        if self._z_residual.isChecked() and fitted is not None:
            display = remove_dip(z, fitted.baseline, fitted.depth,
                                 fitted.centre_hz, fitted.width_hz)
            lines += ["", "SHOWING RESIDUAL after removing the fitted dip. "
                          "Depths here are relative to the flattened "
                          "baseline; the fitted dip itself is gone by "
                          "construction."]

        self._z_result.setPlainText("\n".join(lines))
        # Ticked peaks get their own Z-spectrum on the same axes. Each is
        # normalised to ITS OWN I0, so a weak resonance is comparable with a
        # strong one instead of being flattened against it.
        self._peak_curves = []
        for extra in self._checked_peaks():
            try:
                values = measure_rows(rows, data.ppm, extra, half, mode=mode)
                curve = normalise_z(
                    values, offsets, sfo1_mhz=data.sfo1_mhz,
                    reference_min_hz=threshold,
                )
            except CestError:
                continue
            self._peak_curves.append((f"peak {extra:+.4f} ppm", curve))

        self._z_display = display
        self._z_fitted = None if display is not z else fitted
        self._redraw_z(reseed=True)

    def _measure_z(self, rows, ppm, offsets, sfo1_mhz, centre):
        """One Z-spectrum with the panel's current settings.

        Shared by the loaded experiment and by "Add experiment", so an
        overlay is measured exactly the way the current curve is -- a
        comparison made with two different windows or modes would show a
        difference that is in the settings, not the sample.
        """
        half = self._z_half.value()
        mode = self._z_mode.currentData()
        intensity = measure_rows(rows, ppm, centre, half, mode=mode)
        errors = None
        if self._z_errors.isChecked():
            with contextlib.suppress(CestError):
                exclude = max(4.0 * half, half + 0.05)
                sigma = row_noise(rows, ppm, centre, exclude)
                if mode == "integral":
                    # An integral of n points accumulates n independent
                    # noise samples, so its error grows as sqrt(n) --
                    # using the per-point sigma unchanged would understate
                    # it by an order of magnitude on a wide window.
                    lo, hi = window_indices(ppm, centre, half)
                    sigma = sigma * math.sqrt(max(hi - lo, 1))
                errors = sigma
        return normalise_z(
            intensity, offsets, sfo1_mhz=sfo1_mhz,
            reference_min_hz=self._z_ref.value() or None,
            intensity_error=errors,
        )

    def _redraw_z(self, reseed: bool = False) -> None:
        """Draw whatever the Z tab currently holds.

        The current curve with its overlays, or the overlays alone when no
        Z-spectrum is built for the loaded experiment -- a comparison must
        not vanish just because the experiment on top of it changed. With
        nothing at all, the plot is emptied rather than left stale.
        """
        if self._z_display is None and not self._overlays:
            self._z_axes_ready = False
            self._z_plot.clear()
            self._z_plot.draw_idle()
            return
        if reseed:
            self._seed_z_limits(self._z_display)
        self._draw_z(self._z_display, self._z_fitted)

    def _on_z_units_changed(self, to_ppm: bool = True) -> None:
        """Convert vertical markers to the new unit, then redraw.

        A marker is a position in DATA units; left alone, a marker at
        -0.07 ppm would become -0.07 Hz. Offsets are relative to each
        experiment's own carrier, so one spectrometer frequency converts
        them all; without any curve there is nothing to convert with, and
        the vertical markers are dropped rather than left meaningless.
        """
        curves = ([self._z_display] if self._z_display is not None else []) \
            + [c for _, c in self._overlays]
        sfo1 = next((c.sfo1_mhz for c in curves if c.sfo1_mhz > 0), 0.0)
        plot = self._z_plot
        converted = []
        for orientation, value in plot.markers:
            if orientation == "vertical":
                if sfo1 <= 0:
                    continue
                value = value / sfo1 if to_ppm else value * sfo1
            converted.append((orientation, value))
        plot.markers = converted
        self._redraw_z(reseed=True)

    def _draw_z(self, z, fitted) -> None:
        from ..domain.cest import lorentzian_dip

        plot = self._z_plot
        plot.clear()
        axes = plot.axes
        use_ppm = self._z_ppm.isChecked()
        show_errors = self._z_errors.isChecked()

        # Kept spectra first, so the current one draws on top of them.
        for index, (name, kept) in enumerate(self._overlays):
            kx = kept.offsets_ppm if use_ppm else kept.offsets_hz
            keep_interior = ~kept.reference_mask
            colour = OVERLAY_COLOURS[index % len(OVERLAY_COLOURS)]
            kerr = kept.error
            if (show_errors and kerr is not None
                    and np.any(np.isfinite(kerr[keep_interior]))):
                axes.errorbar(
                    kx[keep_interior], kept.intensity[keep_interior],
                    yerr=kerr[keep_interior], fmt="o-", ms=3, lw=1.0,
                    elinewidth=0.7, capsize=0, alpha=0.8, color=colour,
                    ecolor=colour, label=name,
                )
            else:
                axes.plot(
                    kx[keep_interior], kept.intensity[keep_interior],
                    "o-", ms=3, lw=1.0, alpha=0.8, color=colour, label=name,
                )

        if z is None:
            self._finish_z_axes(axes, use_ppm)
            return
        x = z.offsets_ppm if use_ppm else z.offsets_hz
        interior = ~z.reference_mask
        errors = z.error if show_errors else None

        for index, (name, curve) in enumerate(self._peak_curves):
            cx = curve.offsets_ppm if use_ppm else curve.offsets_hz
            inner = ~curve.reference_mask
            axes.plot(
                cx[inner], curve.intensity[inner], "--", lw=1.0, alpha=0.85,
                color=OVERLAY_COLOURS[
                    (index + len(self._overlays)) % len(OVERLAY_COLOURS)
                ],
                label=name,
            )

        current_label = (
            f"main {self._z_centre.value():+.4f} ppm"
            if (self._overlays or self._peak_curves) else "I/I$_0$"
        )
        if errors is not None and np.any(np.isfinite(errors)):
            axes.errorbar(
                x[interior], z.intensity[interior],
                yerr=errors[interior], fmt="o-", ms=4, lw=1.0, elinewidth=0.9,
                capsize=2, color="#111111", ecolor="#111111",
                label=current_label,
            )
        else:
            axes.plot(x[interior], z.intensity[interior], "o-", ms=4, lw=1.0,
                      color="#111111", label=current_label)
        if z.reference_mask.any():
            axes.plot(x[z.reference_mask], z.intensity[z.reference_mask], "s",
                      ms=6, color="#e0a458", label="I$_0$ reference")
        if fitted is not None and self._show_fits.isChecked() and interior.any():
            dense = np.linspace(float(x[interior].min()), float(x[interior].max()), 500)
            centre = fitted.centre_ppm if use_ppm else fitted.centre_hz
            width = fitted.width_ppm if use_ppm else fitted.width_hz
            axes.plot(dense, lorentzian_dip(dense, fitted.baseline, fitted.depth,
                                            centre, width),
                      "-", color="#d1495b", lw=1.4, label="Lorentzian dip")
        # A one-sigma band makes a marginal dip readable at a glance: a point
        # dipping below it is worth a second look, one inside it is not.
        sigma = z.noise
        if (not self._overlays and not self._peak_curves
                and math.isfinite(sigma) and sigma > 0 and interior.any()):
            baseline = float(np.median(z.intensity[interior]))
            axes.axhspan(baseline - sigma, baseline + sigma,
                         color="#999", alpha=0.15, lw=0, label="\u00b11 sigma")
        self._finish_z_axes(axes, use_ppm)

    def _finish_z_axes(self, axes, use_ppm: bool) -> None:
        """Guides, labels, legend and limits common to every Z plot."""
        axes.axhline(1.0, color="k", lw=0.5, ls=":")
        axes.axvline(0.0, color="k", lw=0.5, ls=":")
        # NMR convention: frequency increases to the LEFT.
        axes.invert_xaxis()
        axes.set_xlabel(
            "saturation offset from carrier (ppm)" if use_ppm
            else "saturation offset from carrier (Hz)"
        )
        axes.set_ylabel("I / I$_0$")
        axes.legend(loc="lower right", frameon=False,
                    fontsize=7 if (self._overlays or self._peak_curves) else 8)
        self._z_axes_ready = True
        self._apply_z_limits()
        self._z_plot.x_format = "{:.3f} ppm" if use_ppm else "{:.0f} Hz"
        self._z_plot.y_format = "{:.3f}"
        self._z_plot.draw_markers()

    def _seed_z_limits(self, z) -> None:
        """Fill the range boxes from the data without triggering a redraw loop.

        Seeded rather than left at zero because a range control whose default
        is meaningless has to be discovered before it can be used. Signals are
        blocked while setting: each setValue would otherwise fire
        valueChanged, and four of those would redraw the plot four times.
        """
        use_ppm = self._z_ppm.isChecked()
        curves = ([z] if z is not None else []) + [c for _, c in self._overlays]
        curves += [c for _, c in self._peak_curves]
        if not curves:
            return
        x = np.concatenate([c.offsets_ppm if use_ppm else c.offsets_hz
                            for c in curves])
        y = np.concatenate([c.intensity for c in curves])
        x, y = x[np.isfinite(x)], y[np.isfinite(y)]
        if x.size == 0 or y.size == 0:
            return
        pad_y = 0.05 * (float(np.ptp(y)) or 1.0)
        for box, value in (
            (self._z_xmin, float(np.min(x))), (self._z_xmax, float(np.max(x))),
            (self._z_ymin, float(np.min(y)) - pad_y),
            (self._z_ymax, float(np.max(y)) + pad_y),
        ):
            blocked = box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(blocked)

    def _apply_z_limits(self) -> None:
        """Apply the range boxes, ignoring an empty or inverted range."""
        if not getattr(self, "_z_axes_ready", False):
            return
        axes = self._z_plot.axes
        lo_x, hi_x = self._z_xmin.value(), self._z_xmax.value()
        if hi_x > lo_x:
            # The axis is inverted for NMR convention, so high ppm goes on
            # the left; set_xlim must be given the pair in that order or the
            # inversion is silently undone.
            axes.set_xlim(hi_x, lo_x)
        lo_y, hi_y = self._z_ymin.value(), self._z_ymax.value()
        if hi_y > lo_y:
            axes.set_ylim(lo_y, hi_y)
        self._z_plot.draw_idle()

    def _sync_z_limit_boxes(self) -> None:
        """Write the axes' limits back into the range boxes after a wheel zoom.

        Without this the boxes still show the pre-zoom numbers, and the next
        keystroke in one of them would snap the view back to where the wheel
        started. Signals are blocked so writing them does not re-apply and
        fight the zoom that just happened.
        """
        low_x, high_x = self._z_plot.axes.get_xlim()
        low_y, high_y = self._z_plot.axes.get_ylim()
        # x is displayed inverted, so the axis reports (high, low).
        pairs = (
            (self._z_xmin, min(low_x, high_x)), (self._z_xmax, max(low_x, high_x)),
            (self._z_ymin, min(low_y, high_y)), (self._z_ymax, max(low_y, high_y)),
        )
        for box, value in pairs:
            blocked = box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(blocked)

    def _keep_overlay(self) -> None:
        """Add the current Z-spectrum to the overlay set."""
        if self._z is None:
            self._z_result.setPlainText("Build a Z-spectrum before keeping it.")
            return
        self._add_overlay(self._overlay_label(self._data_path, self._data.acqus),
                          self._z)

    def _overlay_label(self, path, acqus) -> str:
        label = dataset_name(path)
        # A field and duration suffix, because the usual reason to overlay is
        # a power or saturation-time series and the expno alone does not say
        # which is which.
        field = _get_float(acqus, "CNST", 25)
        d18 = _get_float(acqus, "D", 18)
        if field > 0:
            label += f"  {field:.0f} Hz"
        if d18 > 0:
            label += f" / {d18:g} s"
        return label

    def _add_overlay(self, label: str, z) -> str:
        """Append one curve, with a legend label no other overlay has."""
        taken = {existing for existing, _ in self._overlays}
        unique, n = label, 2
        while unique in taken:
            unique = f"{label} ({n})"
            n += 1
        self._overlays.append((unique, z))
        self._overlay_list.addItem(QListWidgetItem(unique))
        # Show the result: with nothing loaded yet the panel sits on the
        # calibration tab, where the new curve would be invisible.
        self._tabs.setCurrentIndex(1)
        # Redraw only: keeping a curve must not refit the current one or
        # rewrite its result text.
        self._redraw_z(reseed=True)
        return unique

    def add_overlay_from(self, expno: Path) -> str:
        """Measure another CEST experiment and overlay it; return a message.

        The loaded experiment is left alone. The peak measured is the one
        nearest the current main peak when there is one (same sample, same
        resonance), otherwise the one nearest that experiment's own carrier.
        Offsets stay relative to each experiment's own carrier, which is
        what makes Z-spectra from different sessions comparable.
        """
        source = Path(expno)
        expno, procno = split_procno(source)
        try:
            data = load_pseudo_2d(expno, procno=procno,
                                  prefer=self._source.currentData())
        except Exception as exc:
            return f"{expno.name}: could not load ({exc})"
        kind = classify(str(data.acqus.get("PULPROG", "")))
        if kind != "cest":
            return f"{expno.name}: not a CEST experiment ({kind})"
        try:
            offsets, _ = read_offsets(expno, data.sfo1_mhz)
        except CestError as exc:
            return f"{expno.name}: frequency list unreadable ({exc})"
        if offsets is None:
            return f"{expno.name}: no FQ1LIST, cannot build a Z-spectrum"
        full_rows = data.n_rows
        bounds = self._row_range(full_rows)
        data = self._limited(data)
        offsets = self._limited_offsets(offsets, full_rows)
        rows = data.rows
        if rows.shape[0] > offsets.size:
            return (f"{expno.name}: {rows.shape[0]} rows but only "
                    f"{offsets.size} offsets; not overlaid")
        if rows.shape[0] < 2:
            return f"{expno.name}: fewer than two rows; switch Source to 'Raw ser'"
        note = ""
        if rows.shape[0] < offsets.size:
            note = f" (PARTIAL: {rows.shape[0]} of {offsets.size} offsets)"
            offsets = offsets[:rows.shape[0]]
        try:
            reference = rows[int(np.argmax(np.abs(rows).sum(axis=1)))]
            try:
                carrier = carrier_ppm(
                    data.sfo1_mhz, float(data.procs.get("SF", 0.0) or 0.0)
                )
            except CestError:
                carrier = 0.0
            peaks = find_peaks_ppm(reference, data.ppm,
                                   min_snr=self._peak_snr.value())
            target = self._z_centre.value() if self._data is not None else carrier
            centre = nearest_peak_ppm(peaks, target)
            if centre is None:
                centre = find_peak_ppm(reference, data.ppm)
            z = self._measure_z(rows, data.ppm, offsets, data.sfo1_mhz, centre)
        except CestError as exc:
            return f"{expno.name}: could not build the Z-spectrum ({exc})"
        label = self._overlay_label(source, data.acqus)
        if bounds is not None:
            first = bounds[0] + 1
            label += f" [rows {first}\u2013{first + data.n_rows - 1}]"
        label = self._add_overlay(label, z)
        return f"added {label}, peak {centre:+.4f} ppm{note}"

    def compare(self, expnos) -> None:
        """Load the first experiment and overlay the rest on its Z-spectrum."""
        # Deduplicated in order: a selection can report one row per column.
        expnos = list(dict.fromkeys(Path(p) for p in expnos))
        if not expnos:
            return
        # A fresh comparison replaces the previous one; reopening the panel
        # on the same selection must not stack a second copy of every curve.
        self._overlays.clear()
        self._overlay_list.clear()
        self.load(expnos[0])
        if self._data is not None and self._offsets is not None:
            self._build_z()
        messages = [self.add_overlay_from(p) for p in expnos[1:]]
        if messages:
            self._append_note("\n".join(messages))

    def _append_note(self, text: str) -> None:
        current = self._notes.toPlainText()
        self._notes.setPlainText(f"{current}\n{text}" if current else text)

    def _choose_overlay(self) -> None:                    # pragma: no cover
        directory = QFileDialog.getExistingDirectory(
            self, "Choose a CEST experiment to overlay (the expno folder)"
        )
        if directory:
            self._append_note(self.add_overlay_from(Path(directory)))

    def _drop_overlay(self) -> None:
        rows = sorted(
            {self._overlay_list.row(item)
             for item in self._overlay_list.selectedItems()},
            reverse=True,
        )
        if not rows:
            return
        # Highest first, so removing one never shifts the next index.
        for row in rows:
            self._overlay_list.takeItem(row)
            del self._overlays[row]
        self._redraw_z(reseed=True)

    def _clear_overlays(self) -> None:
        self._overlays.clear()
        self._overlay_list.clear()
        self._redraw_z(reseed=True)

    def _on_z_scroll(self, event) -> None:
        """Wheel zooms X about the cursor; shift-wheel zooms Y.

        Anchored on the pointer rather than the axis centre, so the feature
        being examined stays under the cursor instead of sliding away -- the
        behaviour every plotting tool has trained the hand for.
        """
        axes = self._z_plot.axes
        if event.inaxes is not axes or not event.step:
            return
        factor = 0.85 ** event.step
        shift = bool(getattr(event, "key", None) and "shift" in str(event.key))
        if shift:
            anchor = event.ydata
            low, high = axes.get_ylim()
            if anchor is None:
                return
            axes.set_ylim(anchor + (low - anchor) * factor,
                          anchor + (high - anchor) * factor)
        else:
            anchor = event.xdata
            low, high = axes.get_xlim()
            if anchor is None:
                return
            # The X axis is INVERTED for NMR convention, so low > high here.
            # Scaling both ends about the anchor preserves that ordering;
            # sorting them would silently flip the spectrum.
            axes.set_xlim(anchor + (low - anchor) * factor,
                          anchor + (high - anchor) * factor)
        self._sync_z_boxes()
        self._z_plot.draw_idle()

    def _on_z_click(self, event) -> None:
        """Double-click anywhere on the plot returns to the full range."""
        if getattr(event, "dblclick", False) and getattr(event, "button", 1) == 1:
            self._reset_z_limits()

    def _sync_z_boxes(self) -> None:
        """Make the range boxes follow the wheel, without redrawing again."""
        axes = self._z_plot.axes
        high_x, low_x = axes.get_xlim()      # inverted axis
        low_y, high_y = axes.get_ylim()
        for box, value in (
            (self._z_xmin, low_x), (self._z_xmax, high_x),
            (self._z_ymin, low_y), (self._z_ymax, high_y),
        ):
            blocked = box.blockSignals(True)
            box.setValue(float(value))
            box.blockSignals(blocked)

    def _reset_z_limits(self) -> None:
        """Back to the full data range."""
        if self._z_display is None and not self._overlays:
            return
        self._seed_z_limits(self._z_display)
        self._apply_z_limits()

    # ---------------------------------------------------------------- image

    def _current_plot(self) -> _Plot:
        return self._n_plot if self._tabs.currentIndex() == 0 else self._z_plot

    @staticmethod
    def _plot_has_content(plot: _Plot) -> bool:
        # Marker lines alone are not a plot: they only exist on top of data.
        return plot.has_content()

    def default_image_name(self, plot=None) -> str:
        """expno-based name, safe on Windows as well as macOS."""
        plot = plot if plot is not None else self._current_plot()
        kind = "nutation" if plot is self._n_plot else "zspectrum"
        if self._data_path is not None:
            path = Path(self._data_path)
            stem = f"{path.parent.name}_{path.name}_{kind}" if path.parent.name \
                else f"{path.name}_{kind}"
        else:
            stem = f"cest_{kind}"
        # Characters Windows forbids in file names, plus whitespace.
        stem = re.sub(r'[<>:"/\\|?*\s]+', "_", stem).strip("._") or "cest"
        return stem + ".png"

    def save_image(self, path, dpi: int = IMAGE_DPI, plot=None) -> Path:
        """Write a plot to `path`; return the path written.

        `plot` defaults to the one on the current tab. The format follows the
        suffix; a missing or unknown suffix gets .png rather than failing.
        Vector formats keep text editable, as on the main canvas. Raises
        CestError when nothing is plotted or the file cannot be written.
        """
        plot = plot if plot is not None else self._current_plot()
        if not self._plot_has_content(plot):
            raise CestError("nothing is plotted on this tab yet")
        path = Path(path)
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            path = path.with_name(path.name + ".png")
        try:
            # White background, figure written at its on-screen size and
            # limits: the same writer the main canvas uses.
            # The crosshair is a pointer aid, not part of the figure.
            plot.clear_crosshair(redraw=False)
            save_figure(plot.figure, path, dpi=dpi)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            raise CestError(f"could not write {path}: {exc}") from exc
        return path

    def copy_image(self, plot=None, dpi: int = IMAGE_DPI, clipboard=None) -> None:
        """Put a plot on the clipboard -- the same picture save_image writes.

        `plot` defaults to the one on the current tab. Raises CestError when
        nothing is plotted or the copy fails, like save_image.
        """
        plot = plot if plot is not None else self._current_plot()
        if not self._plot_has_content(plot):
            raise CestError("nothing is plotted on this tab yet")
        try:
            plot.clear_crosshair(redraw=False)
            copy_figure_to_clipboard(plot.figure, dpi=dpi, clipboard=clipboard)
        except (OSError, ValueError, RuntimeError) as exc:
            raise CestError(f"could not copy the image: {exc}") from exc

    def _copy_image(self, plot=None) -> None:
        """Menu handler: copy, and say so if it could not be done."""
        try:
            self.copy_image(plot)
        except CestError as exc:
            QMessageBox.warning(self, "CEST", str(exc))

    def _save_image(self, plot=None) -> None:            # pragma: no cover
        plot = plot if plot is not None else self._current_plot()
        if not self._plot_has_content(plot):
            QMessageBox.information(self, "CEST", "Nothing is plotted yet.")
            return
        start = self._last_image_dir or (
            Path(self._data_path).parent if self._data_path is not None
            else Path.home()
        )
        name, chosen = QFileDialog.getSaveFileName(
            self, "Save plot image",
            str(start / self.default_image_name(plot)),
            ";;".join(label for label, _ in IMAGE_FILTERS),
        )
        if not name:
            return
        path = Path(name)
        # Some dialogs return a name without the suffix of the chosen filter.
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            ext = dict(IMAGE_FILTERS).get(chosen, "png")
            path = path.with_name(f"{path.name}.{ext}")
        try:
            written = self.save_image(path, plot=plot)
        except CestError as exc:
            QMessageBox.warning(self, "CEST", str(exc))
            return
        self._last_image_dir = written.parent

    # ---------------------------------------------------------- right-click

    def build_plot_menu(self, plot) -> QMenu:
        """Menu construction only -- never calls exec(), so tests can drive it.

        Same split as the main canvas: QMenu.exec on a Shiboken-wrapped class
        cannot be monkeypatched reliably.
        """
        menu = QMenu(self)
        has_content = self._plot_has_content(plot)
        save = menu.addAction("Save image\u2026", lambda: self._save_image(plot))
        save.setEnabled(has_content)
        copy = menu.addAction("Copy image", lambda: self._copy_image(plot))
        copy.setEnabled(has_content)
        if plot is self._z_plot:
            menu.addSeparator()
            full = menu.addAction("Full range", self._reset_z_limits)
            full.setEnabled(has_content)
        # Marker entries worded and ordered exactly as on the main canvas.
        menu.addSeparator()
        point = plot.context_point
        vertical = menu.addAction("Add vertical marker here",
                                  lambda: plot.add_marker("vertical"))
        horizontal = menu.addAction("Add horizontal marker here",
                                    lambda: plot.add_marker("horizontal"))
        # Greyed, not hidden, when the click was outside the axes, so the
        # menu keeps its shape.
        vertical.setEnabled(point is not None)
        horizontal.setEnabled(point is not None)
        remove = menu.addAction("Remove nearest marker", plot.remove_nearest_marker)
        remove.setEnabled(bool(plot.markers) and point is not None)
        clear_markers = menu.addAction("Clear all markers", plot.clear_markers)
        clear_markers.setEnabled(bool(plot.markers))
        if plot is self._z_plot:
            menu.addSeparator()
            menu.addAction("Add CEST experiment to plot\u2026",
                           self._choose_overlay)
            keep = menu.addAction("Keep current Z-spectrum on plot",
                                  self._keep_overlay)
            keep.setEnabled(self._z is not None)
            clear = menu.addAction("Remove all overlays", self._clear_overlays)
            clear.setEnabled(bool(self._overlays))
        return menu

    def set_marker_style(self, style: dict) -> None:
        """Apply the main canvas's marker style (Preferences) to both plots."""
        for plot in (self._n_plot, self._z_plot):
            plot.set_marker_style(style)

    def _on_plot_menu(self, plot, pos) -> None:
        # Captured on the click that opens the menu: the menu itself has no
        # idea where the pointer was.
        plot.context_point = plot.data_point_at(pos)
        self._exec_menu(self.build_plot_menu(plot), plot.mapToGlobal(pos))

    @staticmethod
    def _exec_menu(menu, where) -> None:                  # pragma: no cover
        menu.exec(where)

    # --------------------------------------------------------- drag & drop
    #
    # dragEnterEvent MUST accept or dropEvent never fires.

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
        """Overlay every dropped expno on the Z-spectrum.

        With nothing loaded, the first dropped experiment is loaded and
        built as the main curve and the rest are overlaid. With a CEST
        experiment loaded, every dropped one is overlaid on it.
        """
        if not mime.hasFormat(MIME_DATASET):
            return False
        try:
            payload = json.loads(bytes(mime.data(MIME_DATASET)).decode("utf-8"))
            paths = [Path(item["path"]) for item in payload]
        except (ValueError, UnicodeDecodeError, TypeError, KeyError):
            return False
        paths = list(dict.fromkeys(paths))
        if not paths:
            return False
        if self._data is None:
            self.load(paths[0])
            paths = paths[1:]
        if self._data is not None and self._z is None and self._offsets is not None:
            self._build_z()
        messages = [self.add_overlay_from(p) for p in paths]
        if messages:
            self._append_note("\n".join(messages))
        self._tabs.setCurrentIndex(1)
        return True

    # --------------------------------------------------------------- export

    def nutation_record(self) -> str:
        """Part 8.1 record sheet as text."""
        if self._data is None or self._fit is None:
            return ""
        data, fit = self._data, self._fit
        nominal = nominal_nutation_field(data)
        try:
            plw8 = float(data.acqus.get("PLW", [])[8])
        except (IndexError, TypeError, ValueError):
            plw8 = 0.0
        target = self._n_target.value()
        rows = [
            ("Experiment", str(self._data_path)),
            ("Pulse programme", str(data.acqus.get("PULPROG", "")).strip("<>")),
            ("Data source", data.source),
            ("Rows", f"{data.n_rows}"),
            ("P1 / PLW1", f"{_get(data.acqus, 'P', 1)} us / "
                          f"{_get(data.acqus, 'PLW', 1)} W"),
            ("Nominal field (CNST8)", f"{nominal:.2f} Hz"),
            ("Nominal PLW8", f"{plw8:.6g} W"),
            ("Measurement", f"{self._n_mode.currentText()}, "
                            f"{self._n_centre.value():.4f} "
                            f"+/- {self._n_half.value():.4f} ppm"),
            ("Model", "damped sine" if fit.damped else "plain sine"),
            ("Fitted B1", f"{fit.field_hz:.3f} Hz"
                          + (f" +/- {fit.field_error_hz:.3f}"
                             if math.isfinite(fit.field_error_hz) else "")),
            ("Residual RMS", f"{100 * fit.residual_fraction:.2f}% of amplitude"),
            ("Target field", f"{target:.2f} Hz"),
        ]
        if plw8 > 0 and nominal > 0:
            ratio = fit.field_hz / nominal
            rows += [
                ("Probe delivers", f"{ratio:.4f} x nominal"),
                ("Correction factor", f"{(nominal / fit.field_hz) ** 2:.4f}"),
                ("SET CNST for a true "
                 f"{nominal:.0f} Hz", f"{nominal / ratio:.2f}"),
                ("SET CNST for a true "
                 f"{target:.0f} Hz", f"{target / ratio:.2f}"),
            ]
            with contextlib.suppress(CestError):
                rows += [
                    ("PLW8 corrected to nominal",
                     f"{corrected_power(plw8, nominal, fit.field_hz):.6g} W"),
                    ("PLW8 for target field",
                     f"{corrected_power(plw8, target, fit.field_hz):.6g} W"),
                ]
        width = max(len(name) for name, _ in rows)
        return "\n".join(f"{name.ljust(width)}  {value}" for name, value in rows)

    def _export_nutation(self) -> None:                   # pragma: no cover
        text = self.nutation_record()
        if not text:
            QMessageBox.information(self, "CEST", "Fit a nutation series first.")
            return
        name, _ = QFileDialog.getSaveFileName(
            self, "Save calibration record", "cest_calibration.txt",
            "Text (*.txt);;All files (*)"
        )
        if name:
            Path(name).write_text(text + "\n", encoding="utf-8")

    def z_csv(self) -> str:
        """Z-spectrum as CSV, offsets in both Hz and ppm."""
        if self._z is None:
            return ""
        z = self._z
        lines = ["offset_hz,offset_ppm,intensity_over_i0,is_reference"]
        for hz, ppm, value, reference in zip(
            z.offsets_hz, z.offsets_ppm, z.intensity, z.reference_mask, strict=True
        ):
            lines.append(f"{hz:.4f},{ppm:.6f},{value:.6f},{int(bool(reference))}")
        return "\n".join(lines)

    def _export_z(self) -> None:                          # pragma: no cover
        text = self.z_csv()
        if not text:
            QMessageBox.information(self, "CEST", "Build a Z-spectrum first.")
            return
        name, _ = QFileDialog.getSaveFileName(
            self, "Save Z-spectrum", "z_spectrum.csv", "CSV (*.csv);;All files (*)"
        )
        if name:
            Path(name).write_text(text + "\n", encoding="utf-8")


def plw1_for(p1_us: float, plw1_w: float, pulse_us: float) -> float:
    """plw = plw1*(p1/pulse)^2 -- the relation both pulse programs use.

    19f_calib_nut computes plw8 this way from p8, and 19f_cest computes
    plw25 from p25. Reproducing it lets the panel show exactly what the
    spectrometer will derive from a given CNST, so the value can be checked
    in eda rather than taken on trust.
    """
    if pulse_us <= 0 or p1_us <= 0 or plw1_w <= 0:
        return float("nan")
    return plw1_w * (p1_us / pulse_us) ** 2


def _get_float(acqus: dict, key: str, index: int) -> float:
    """A numeric acqus array entry, 0.0 when absent or unparsable."""
    try:
        return float(acqus.get(key, [])[index])
    except (IndexError, TypeError, ValueError, KeyError):
        return 0.0


def _get(acqus: dict, key: str, index: int) -> str:
    try:
        return str(acqus.get(key, [])[index])
    except (IndexError, TypeError, ValueError, KeyError):
        return "?"
