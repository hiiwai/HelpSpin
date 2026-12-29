"""TRACT window: rotational correlation time from a tractf3gpphwg experiment.

The standalone tract_gui.py, brought into HelSpin as a window of its own (like
CEST), so one program does both. Why it is no longer slow:

* Reading the ser and every analysis run on a worker thread. The window -- and
  the main HelSpin window behind it -- never freezes, even on a network share.
* The analysis is staged and cached (services/tract_analysis.py). Changing the
  CSA preset, the field or S^2 re-runs only the tau_c step (~1 ms); the
  standalone GUI re-processed, re-fitted and re-drew everything.
* Only the plots on the visible tab are drawn; the others are drawn when their
  tab is opened, and only if something they show has changed.
* This module, scipy.optimize and the TRACT code are imported when the window
  is first opened, so HelSpin's start-up costs exactly what it did.

Choices apply as soon as they are made and number boxes on Enter (cached,
fast). The Analyse button (back in 0.9.38) takes every box's text, typed or
not, and recalculates EVERYTHING from the FIDs with nothing reused, then
redraws every plot, the table and the report (0.9.40).
Plots have the same right-click menu as the CEST panel: Save image, Copy image
and markers.

The Overview is ONE figure with two panels (0.9.41), drawn by the standalone
tool's own plot_result (tract_figure.py, 0.9.42), then labelled with the
temperature, field, scans and fast / slow (0.9.43). The decays and the spectra
are saved and copied together, 12 x 4.6 in.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import numpy as np
from matplotlib import rcParams
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from PySide6.QtCore import QEvent, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFont, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..domain.paths import dataset_name
from ..domain.tract import DEFAULT_PRESET, PRESETS, TractError
from ..infrastructure.tract_reader import expno_of, load_tract
from ..services.tract_analysis import (
    Settings,
    TractAnalysis,
    csv_text,
    report_text,
)
from .cest_panel import (
    IMAGE_DPI,
    IMAGE_FILTERS,
    IMAGE_SUFFIXES,
    _Plot,
    _PlotTools,
)
from .dataset_model import MIME_DATASET
from .figure_export import copy_figure_to_clipboard, save_figure
from .tract_figure import add_labels, conditions, pair_names, plot_result

NO_DATA_HINT = (
    "No TRACT experiment loaded. Select a TRACT (tractf3gpphwg) spectrum on the "
    "plot and press TRACT\u2026 on the toolbar, or use Open\u2026 here, or drag "
    "an experiment in from the explorer."
)
RED, BLUE = "C3", "C0"           # 1st / 2nd FID of each pair, as in tract_gui
DEBOUNCE_MS = 120
PLOT_DPI = 100
# The Overview is saved at the size the standalone tract_core drew it, whatever
# the window size, so figures of different experiments are identical in layout.
OVERVIEW_INCHES = (12.0, 4.6)
OVERVIEW_PANEL_INCHES = (6.0, 4.6)      # one panel saved on its own
TITLE_SIZE, LEGEND_SIZE, TITLE_SIZE_MIN = 10.0, 9.0, 4.0     # as in plot_result

# Jobs are owned by Python, not by Qt (setAutoDelete(False)), and the pool keeps
# no Python reference to a running QRunnable. The panel holds each job until its
# result arrives; this module-level set keeps it alive even if the panel goes
# away first, so a job can never be collected mid-run (a segfault with no
# traceback -- see dataset_model.py).
_LIVE_JOBS: set = set()


_DECIMAL_COMMA = re.compile(r"[-+]?\d+,\d+")


def _floats(text: str) -> tuple[list[float], list[str]]:
    """Numbers from a list such as '1.0, 0.9, 0.85'; (values, unreadable tokens).

    Separators are ';', spaces, and commas -- except a comma between digits
    with no dot in the number, which is a decimal comma ('0,85'), as typed on
    a Finnish or German system. '0,85' was read as 0 and 85 before 0.9.39, so
    S2 = 0,85 silently fell back to 1.0.
    """
    values, bad = [], []
    for chunk in re.split(r"[;\s]+", text.strip()):
        chunk = chunk.strip(",")
        if not chunk:
            continue
        if "." not in chunk and _DECIMAL_COMMA.fullmatch(chunk):
            tokens = [chunk.replace(",", ".")]
        else:
            tokens = chunk.split(",")
        for token in tokens:
            if not token:
                continue
            try:
                values.append(float(token))
            except ValueError:
                bad.append(token)
    return values, bad


class _DecimalSpinBox(QDoubleSpinBox):
    """A number box that takes '.' AND ',' as the decimal point.

    Qt follows the system locale: on a Finnish Mac a typed '.' was dropped,
    so '1.02' became 1,000 -- a wrong value used without any sign (0.9.39).
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Keys reach the text either through the box (the usual path) or
        # straight to its line edit; both are translated.
        self.lineEdit().installEventFilter(self)

    def _translated(self, event):
        """The key event with the other decimal sign swapped in, or None."""
        text = event.text()
        point = self.locale().decimalPoint()
        if text in (".", ",") and text != point:
            key = Qt.Key_Comma if point == "," else Qt.Key_Period
            return QKeyEvent(event.type(), key, event.modifiers(), point)
        return None

    def keyPressEvent(self, event):
        super().keyPressEvent(self._translated(event) or event)

    def eventFilter(self, obj, event):
        if obj is self.lineEdit() and event.type() == QEvent.KeyPress:
            swapped = self._translated(event)
            if swapped is not None:
                QApplication.sendEvent(obj, swapped)
                return True
        return super().eventFilter(obj, event)


def _dspin(lo, hi, val, step=0.1, dec=2, suffix=""):
    w = _DecimalSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(dec)
    w.setSingleStep(step)
    w.setValue(val)
    w.setKeyboardTracking(False)        # apply on Enter / focus out, not per key
    if suffix:
        w.setSuffix(suffix)
    return w


class _TractPlot(_Plot):
    """The CEST panel's plot (crosshair, markers, wheel zoom, right-click),
    with a fixed base DPI as in the standalone tract_gui: Qt already scales
    for HiDPI screens, so a high rc ``figure.dpi`` would only make the text
    huge. Saved images still use the export DPI."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        _fix_base_dpi(self)


def _fix_base_dpi(canvas) -> None:
    canvas.figure._original_dpi = PLOT_DPI
    canvas.figure.set_dpi(PLOT_DPI * canvas.device_pixel_ratio)


class _OverviewPanel(_PlotTools, QObject):
    """One panel of the Overview figure: used like a ``_TractPlot`` (axes,
    markers, crosshair, zoom), but drawn on the canvas it shares."""

    zoomed = Signal()

    def __init__(self, canvas, axes, wheel_zoom: bool = False):
        super().__init__(canvas)
        self.canvas = canvas
        self.axes = axes
        self._init_tools(wheel_zoom)

    def attach(self, axes) -> None:
        """Work on newly drawn axes; the markers move over to them."""
        if self._pan is not None:              # redrawn in the middle of a drag
            self._pan = None
            self.unsetCursor()
        self.axes = axes
        self._crosshair = []                   # they went with the old axes
        self._marker_artists = []
        self.draw_markers()

    @property
    def figure(self):
        return self.canvas.figure

    def _crosshair_move(self, event) -> None:
        # A drag that starts in one panel may cross into the other: no
        # crosshair there until the button is released.
        if any(p._pan is not None for p in self.canvas.panels):
            self.clear_crosshair()
            return
        super()._crosshair_move(event)

    # What the shared tools need from a canvas.
    def mpl_connect(self, name, slot):
        return self.canvas.mpl_connect(name, slot)

    def draw_idle(self) -> None:
        self.canvas.draw_idle()

    def width(self) -> int:
        return self.canvas.width()

    def height(self) -> int:
        return self.canvas.height()

    def devicePixelRatioF(self) -> float:                      # noqa: N802 (Qt)
        return self.canvas.devicePixelRatioF()

    def setFocusPolicy(self, policy) -> None:                  # noqa: N802 (Qt)
        self.canvas.setFocusPolicy(policy)

    def setCursor(self, cursor) -> None:                       # noqa: N802 (Qt)
        self.canvas.setCursor(cursor)

    def unsetCursor(self) -> None:                             # noqa: N802 (Qt)
        self.canvas.unsetCursor()

    def mapToGlobal(self, pos):                                # noqa: N802 (Qt)
        return self.canvas.mapToGlobal(pos)


class _OverviewCanvas(FigureCanvasQTAgg):
    """Decays and spectra side by side in one figure, as tract_core drew them.

    Two canvases in a splitter (0.9.36-0.9.40) could not give that figure:
    each was saved on its own, with a gap between them on screen and frames
    of different heights, because each had its own layout.
    """

    def __init__(self):
        figure = Figure(figsize=OVERVIEW_INCHES, layout="tight")
        super().__init__(figure)
        _fix_base_dpi(self)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        # Below this the axis labels no longer fit beside each other.
        self.setMinimumSize(480, 260)
        left, right = figure.subplots(1, 2)
        self.panels: tuple[_OverviewPanel, ...] = ()
        self.panels = (_OverviewPanel(self, left),
                       _OverviewPanel(self, right, wheel_zoom=True))
        self.drawn: tuple | None = None        # what is drawn; see _draw_overview
        self._fitted: tuple | None = None      # figure size the text was fitted to

    def attach(self) -> None:
        """Take over a figure plot_result has just drawn.

        plot_result makes new axes every time. Nothing it drew is moved here;
        this only keeps it right when the window is resized or zoomed.
        """
        # Figure.tight_layout() leaves the figure without a layout engine, so
        # the margins would not follow the window size any more.
        self.figure.set_layout_engine("tight")
        self._fitted = None
        left, right = self.figure.axes
        # The delay labels sit at a fixed ppm: zoomed in, they were drawn over
        # the decay panel. Same place, but tied to the frame's left edge.
        x0, x1 = right.get_xlim()
        for label in right.texts:
            label.set_x((label.get_position()[0] - x0) / (x1 - x0))
            label.set_transform(right.get_yaxis_transform())
            label.set_clip_on(True)
        # In a small window the legend is wider than its frame; it must not
        # push the frames apart. Inside the frame this changes nothing.
        left.get_legend().set_in_layout(False)
        for panel, axes in zip(self.panels, (left, right), strict=True):
            panel.attach(axes)

    def fit_text(self) -> None:
        """Shrink the titles, both alike, when one is wider than its place,
        and the legend when it is wider than its frame.

        Titles are not part of the layout's width, so in a small window, or
        with a long sample name, one was drawn over the other. Each is centred
        on its frame and may reach half way to the next frame, or the edge.
        """
        shown = [p.axes for p in self.panels if p.axes.get_visible()]
        boxes = [axes.get_position() for axes in shown]
        edges = [0.0, *((a.x1 + b.x0) / 2 for a, b in pairwise(boxes)), 1.0]
        renderer, scale = self.get_renderer(), 1.0
        for i, (axes, box) in enumerate(zip(shown, boxes, strict=True)):
            centre = (box.x0 + box.x1) / 2
            room = 2 * min(centre - edges[i], edges[i + 1] - centre)
            axes.title.set_fontsize(TITLE_SIZE)
            width = axes.title.get_window_extent(renderer).width
            if width > 0:
                scale = min(scale, 0.97 * room * self.figure.bbox.width / width)
        for axes in shown:
            axes.title.set_fontsize(max(TITLE_SIZE_MIN, TITLE_SIZE * scale))
            legend = axes.get_legend()
            if legend is None:
                continue
            for text in legend.get_texts():
                text.set_fontsize(LEGEND_SIZE)
            width = legend.get_window_extent(renderer).width
            room = 0.9 * axes.get_position().width * self.figure.bbox.width
            if width > room > 0:
                for text in legend.get_texts():
                    text.set_fontsize(max(TITLE_SIZE_MIN, LEGEND_SIZE * room / width))

    def draw(self) -> None:
        # Measuring text is slow, and the crosshair redraws on every mouse
        # move: fit only a new figure (attach, export) or a new size.
        size = tuple(self.figure.bbox.size)
        if size != self._fitted:
            self._fitted = size
            self.fit_text()
            self.figure.get_layout_engine().execute(self.figure)
            self.fit_text()                      # now with the room it really has
        super().draw()

    def clear(self) -> None:
        """Two empty frames, also after a drawing that failed half way."""
        self.drawn = self._fitted = None
        self.figure.clear()
        axes = self.figure.subplots(1, 2)
        self.figure.set_layout_engine("tight")
        for panel, ax in zip(self.panels, axes, strict=True):
            panel.attach(ax)

    def set_marker_style(self, style: dict) -> None:
        for panel in self.panels:
            panel.set_marker_style(style)

    def panel_at(self, pos) -> _OverviewPanel:
        """The panel under a widget position; between them, the nearer one."""
        x = pos.x() / max(self.width(), 1)

        def distance(panel):
            box = panel.axes.get_position()
            return max(box.x0 - x, x - box.x1, 0.0)

        return min(self.panels, key=distance)

    def wheelEvent(self, event):
        panel = self.panel_at(event.position())
        if panel._wheel_zoom:
            panel.zoom_by_wheel(event)
        else:
            super().wheelEvent(event)

    def has_content(self) -> bool:
        return all(panel.has_content() for panel in self.panels)

    def clear_crosshair(self, redraw: bool = True) -> None:
        for panel in self.panels:
            panel.clear_crosshair(redraw)

    @contextlib.contextmanager
    def export(self, panel: _OverviewPanel | None = None):
        """The figure at its fixed export size: both panels, or `panel` alone.

        The view (zoom, markers) is the one on screen; only the size changes,
        and everything is put back afterwards. The margins are fixed once, at
        PLOT_DPI, as tract_core did: laid out again at each file's own dpi
        they came out a pixel different per format and per screen.
        """
        figure = self.figure
        size, dpi = tuple(figure.get_size_inches()), figure.dpi
        engine = figure.get_layout_engine()
        margins = {k: getattr(figure.subplotpars, k)
                   for k in ("left", "right", "bottom", "top", "wspace", "hspace")}
        slots = [(p.axes, p.axes.get_subplotspec()) for p in self.panels]
        try:
            figure.set_dpi(PLOT_DPI)
            if panel is None:
                figure.set_size_inches(OVERVIEW_INCHES, forward=False)
            else:
                figure.set_size_inches(OVERVIEW_PANEL_INCHES, forward=False)
                for axes, _ in slots:
                    axes.set_visible(axes is panel.axes)
                panel.axes.set_subplotspec(GridSpec(1, 1, figure=figure)[0])
            # From the default margins, not the window's: tight layout depends
            # a little on where it starts, so the window size would show. The
            # first pass only finds the room there is for the titles.
            start = {k: rcParams[f"figure.subplot.{k}"] for k in margins}
            figure.subplots_adjust(**start)
            engine.execute(figure)
            self.fit_text()
            figure.subplots_adjust(**start)
            engine.execute(figure)
            figure.set_layout_engine("none")
            yield figure
        finally:
            figure.set_layout_engine(engine)
            figure.set_dpi(dpi)
            for axes, slot in slots:
                axes.set_visible(True)
                axes.set_subplotspec(slot)
            figure.set_size_inches(size, forward=False)
            figure.subplots_adjust(**margins)
            self._fitted = None
            self.draw_idle()


class _JobSignals(QObject):
    finished = Signal(object, object, object)    # job, analysis, result
    failed = Signal(object, str)                 # job, message


class _Job(QRunnable):
    """Read (if needed) and analyse off the GUI thread. No Qt state touched."""

    def __init__(self, path: Path, vd_file, analysis, settings: Settings,
                 full: bool = False):
        super().__init__()
        self.setAutoDelete(False)
        self.path = path
        self.vd_file = vd_file
        self.analysis = analysis          # None: read the dataset first
        self.settings = settings
        self.full = full                  # Analyse: everything from the FIDs
        self.signals = _JobSignals()

    def run(self) -> None:
        try:
            analysis = self.analysis
            settings = self.settings
            if analysis is None:
                analysis = TractAnalysis(load_tract(self.path, self.vd_file))
                # The group delay and field boxes show 3 decimals; analyse with
                # exactly what they will show, as the standalone GUI did, so a
                # later Analyse with nothing changed gives the same numbers.
                data = analysis.data
                if settings.grpdly is None:
                    settings = replace(settings, grpdly=round(data.grpdly, 3))
                if settings.field_mhz is None:
                    settings = replace(settings, field_mhz=round(data.bf1, 3))
            result = analysis.run(settings)
            self.signals.finished.emit(self, analysis, result)
        except TractError as exc:
            self.signals.failed.emit(self, str(exc))
        except Exception as exc:                          # noqa: BLE001
            self.signals.failed.emit(self, f"{type(exc).__name__}: {exc}")


class TractPanel(QWidget):
    """One TRACT experiment: settings on the left, results in tabs."""

    analysisFinished = Signal()          # a result (or an error) was shown

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("TRACT")
        self.resize(1360, 820)
        self.setAcceptDrops(True)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._path: Path | None = None
        self._vd_override: Path | None = None
        self._analysis: TractAnalysis | None = None
        self.result = None
        self._job: _Job | None = None
        self._want: str | None = None        # None, "analyse" or "load"
        self._closing = False
        self._stale: set = set()
        self._last_dir: Path | None = None
        self.error: str = ""
        self._setting_notes: list[str] = []
        self._runs = 0
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(DEBOUNCE_MS)
        self._debounce.timeout.connect(lambda: self._request("analyse"))
        self._build_ui()
        self._update_mode()

    # ================================================================== UI
    def _build_ui(self) -> None:
        left = QWidget()
        lv = QVBoxLayout(left)

        buttons = QHBoxLayout()
        b_open = QPushButton("Open…")
        b_open.setToolTip("Open a TRACT experiment (expno) folder")
        b_open.clicked.connect(self._choose)
        b_reload = QPushButton("Reload")
        b_reload.setToolTip("Read ser and vd list again -- e.g. while the\n"
                            "experiment is still acquiring")
        b_reload.clicked.connect(self.reload)
        b_vd = QPushButton("vd list…")
        b_vd.setToolTip("Use another vd list than the one found in the experiment")
        b_vd.clicked.connect(self._choose_vd)
        for b in (b_open, b_reload, b_vd):
            buttons.addWidget(b)
        lv.addLayout(buttons)

        g_data = QGroupBox("Data")
        fd = QFormLayout(g_data)
        self.lbl_folder = QLabel("–")
        self.lbl_info = QLabel("–")
        self.lbl_vd = QLabel("–")
        # Explicit short lines, no word wrap: a wrapped label in a form layout
        # inside a scroll area was given too little height and cut off on
        # macOS (0.9.36: "BF1" and the rest missing). Full paths in tooltips.
        for w in (self.lbl_folder, self.lbl_info, self.lbl_vd):
            w.setWordWrap(False)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fd.addRow("Folder", self.lbl_folder)
        fd.addRow("Info", self.lbl_info)
        fd.addRow("vd list", self.lbl_vd)
        lv.addWidget(g_data)

        g_proc = QGroupBox("Processing")
        fp = QFormLayout(g_proc)
        self.sp_lb = _dspin(0, 100, 8.0, 1.0, 1, " Hz")
        self.cb_si = QComboBox()
        self.cb_si.addItems(["2048", "4096", "8192", "16384"])
        self.cb_si.setCurrentText("4096")
        self.chk_auto = QCheckBox("automatic p0")
        self.chk_auto.setChecked(True)
        self.sp_p0 = _dspin(-360, 360, 0.0, 1.0, 1, "°")
        self.sp_p0.setEnabled(False)
        self.sp_p1 = _dspin(-3600, 3600, 0.0, 5.0, 1, "°")
        self.sp_grp = _dspin(0, 1000, 0.0, 1.0, 3, " pts")
        fp.addRow("Line broadening", self.sp_lb)
        fp.addRow("Size (SI)", self.cb_si)
        fp.addRow("", self.chk_auto)
        fp.addRow("Phase p0", self.sp_p0)
        fp.addRow("Phase p1", self.sp_p1)
        fp.addRow("Group delay", self.sp_grp)
        lv.addWidget(g_proc)

        g_int = QGroupBox("Integration")
        fi = QFormLayout(g_int)
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(["Peak windows", "Region"])
        rng = QWidget()
        rl = QHBoxLayout(rng)
        rl.setContentsMargins(0, 0, 0, 0)
        self.sp_lo = _dspin(-5, 20, 7.8, 0.1, 2)
        self.sp_hi = _dspin(-5, 20, 10.5, 0.1, 2)
        rl.addWidget(self.sp_lo)
        rl.addWidget(QLabel("–"))
        rl.addWidget(self.sp_hi)
        rl.addWidget(QLabel("ppm"))
        self.sp_npk = QSpinBox()
        self.sp_npk.setRange(1, 200)
        self.sp_npk.setValue(10)
        self.sp_npk.setKeyboardTracking(False)
        self.sp_hw = _dspin(0.005, 0.5, 0.03, 0.005, 3, " ppm")
        self.sp_snr = _dspin(1, 100, 6.0, 1.0, 1)
        nz = QWidget()
        nl = QHBoxLayout(nz)
        nl.setContentsMargins(0, 0, 0, 0)
        self.sp_nlo = _dspin(-5, 30, 10.8, 0.1, 2)
        self.sp_nhi = _dspin(-5, 30, 12.0, 0.1, 2)
        nl.addWidget(self.sp_nlo)
        nl.addWidget(QLabel("–"))
        nl.addWidget(self.sp_nhi)
        nl.addWidget(QLabel("ppm"))
        self.ed_nodes = QLineEdit("11.6, 11.0, 10.7, 6.2, 5.9")
        self.ed_nodes.setToolTip("Baseline node positions (ppm) for Region mode; "
                                 "empty = none")
        fi.addRow("Mode", self.cb_mode)
        fi.addRow("Range", rng)
        fi.addRow("Peaks (max)", self.sp_npk)
        fi.addRow("Half window", self.sp_hw)
        fi.addRow("Min S/N", self.sp_snr)
        fi.addRow("Noise region", nz)
        fi.addRow("Baseline nodes", self.ed_nodes)
        self.peak_rows = [self.sp_npk, self.sp_hw, self.sp_snr]
        lv.addWidget(g_int)

        g_mod = QGroupBox("τc model")
        fm = QFormLayout(g_mod)
        self.sp_field = _dspin(100, 1500, 600.13, 1.0, 3, " MHz")
        self.cb_preset = QComboBox()
        self.preset_keys = list(PRESETS) + ["custom"]
        for k in PRESETS:
            self.cb_preset.addItem(PRESETS[k][0])
        self.cb_preset.addItem("Custom")
        self.cb_preset.setToolTip("15N CSA magnitude, CSA–NH angle and r(NH) "
                                  "as a matched set")
        _, csa0, th0, r0 = PRESETS[DEFAULT_PRESET]
        self.sp_csa = _dspin(50, 300, csa0, 1.0, 1, " ppm")
        self.sp_theta = _dspin(0, 90, th0, 0.1, 1, "°")
        self.sp_rnh = _dspin(0.9, 1.2, r0, 0.01, 3, " Å")
        self.cb_preset.setCurrentIndex(self.preset_keys.index(DEFAULT_PRESET))
        self.ed_s2 = QLineEdit("1.0, 0.9, 0.85")
        self.ed_s2.setToolTip("Order parameters, comma separated; the first is used\n"
                              "for the plots, the per-peak table and the sliding window")
        self.sp_mc = QSpinBox()
        self.sp_mc.setRange(100, 100000)
        self.sp_mc.setSingleStep(500)
        self.sp_mc.setValue(2000)
        self.sp_mc.setKeyboardTracking(False)
        sw = QWidget()
        sl = QHBoxLayout(sw)
        sl.setContentsMargins(0, 0, 0, 0)
        self.sp_sw = _dspin(0.05, 3, 0.3, 0.05, 2)
        self.sp_ss = _dspin(0.01, 1, 0.1, 0.05, 2)
        sl.addWidget(QLabel("width"))
        sl.addWidget(self.sp_sw)
        sl.addWidget(QLabel("step"))
        sl.addWidget(self.sp_ss)
        fm.addRow("Field (¹H)", self.sp_field)
        fm.addRow("Parameter set", self.cb_preset)
        fm.addRow("¹⁵N CSA", self.sp_csa)
        fm.addRow("θ (CSA–NH)", self.sp_theta)
        fm.addRow("r(NH)", self.sp_rnh)
        fm.addRow("S² values", self.ed_s2)
        fm.addRow("Monte Carlo", self.sp_mc)
        fm.addRow("Sliding (ppm)", sw)
        lv.addWidget(g_mod)

        # Analyse (back in 0.9.38; 0.9.36-0.9.37 relied on auto-apply alone).
        # Choices still apply at once, but a number typed into a box is only
        # taken on Enter or when the box loses focus -- and on macOS clicking
        # a button or a plot does not take focus, so a typed value could sit
        # unused. Analyse takes every box's text first, then recalculates.
        self.btn_run = QPushButton("Analyse")
        self.btn_run.setMinimumHeight(34)
        self.btn_run.setShortcut(QKeySequence("Ctrl+R"))
        self.btn_run.setToolTip("Recalculate with the settings as shown, including\n"
                                "numbers typed but not yet confirmed (Ctrl+R / \u2318R)")
        self.btn_run.clicked.connect(self.analyse_now)
        lv.addWidget(self.btn_run)

        out = QHBoxLayout()
        self.btn_save = QPushButton("Save image…")
        self.btn_save.setToolTip(
            "Save the Overview (decays and spectra in one figure, 12 \u00d7 4.6 in),\n"
            "the shortest-delay spectrum (Spectra) or the sliding window plot: PNG,\n"
            f"JPEG, TIFF, SVG, PDF, EPS, PS or PowerPoint, raster at {IMAGE_DPI} dpi.\n"
            "Every plot's right-click menu saves that plot.")
        self.btn_save.setShortcut(QKeySequence.StandardKey.Save)
        self.btn_save.clicked.connect(lambda: self._save_image())
        self.btn_csv = QPushButton("Export CSV…")
        self.btn_csv.clicked.connect(self._export_csv)
        out.addWidget(self.btn_save)
        out.addWidget(self.btn_csv)
        lv.addLayout(out)
        lv.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(360)

        # --- results ---------------------------------------------------------
        self.overview = _OverviewCanvas()
        self.decay_plot, self.stack_plot = self.overview.panels
        self.decay_plot.x_format = "{:.1f}"
        self.short_plot = _TractPlot(wheel_zoom=True)
        self.long_plot = _TractPlot(wheel_zoom=True)
        self.sliding_plot = _TractPlot()
        self.sliding_plot.x_format = "{:.2f}"
        self.sliding_plot.y_format = "{:.2f}"
        for p in (self.stack_plot, self.short_plot, self.long_plot):
            p.y_format = "{:.3g}"
        self._plots = (self.overview, self.short_plot, self.long_plot,
                       self.sliding_plot)
        self.overview.customContextMenuRequested.connect(
            lambda pos: self._on_plot_menu(self.overview.panel_at(pos), pos))
        for plot in (self.short_plot, self.long_plot, self.sliding_plot):
            plot.customContextMenuRequested.connect(
                lambda pos, plot=plot: self._on_plot_menu(plot, pos))

        spectra = QSplitter(Qt.Vertical)
        spectra.addWidget(self.short_plot)
        spectra.addWidget(self.long_plot)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["¹H ppm", "R 1st (s⁻¹)",
                                              "R 2nd (s⁻¹)", "η (s⁻¹)",
                                              "τc (ns)", "S²"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        mono = QFont("Menlo")
        mono.setStyleHint(QFont.Monospace)
        mono.setFamilies(["Menlo", "Consolas", "DejaVu Sans Mono", "monospace"])
        self.report.setFont(mono)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.overview, "Overview")
        self.tabs.addTab(spectra, "Spectra")
        self.tabs.addTab(self.table, "Per peak")
        self.tabs.addTab(self.sliding_plot, "Sliding window")
        self.tabs.addTab(self.report, "Report")
        self._tab_plots = {0: (self.overview,),
                           1: (self.short_plot, self.long_plot),
                           3: (self.sliding_plot,)}
        self.tabs.currentChanged.connect(self._draw_stale)

        self.summary = QLabel(NO_DATA_HINT)
        self.summary.setWordWrap(True)
        bold = self.summary.font()
        bold.setBold(True)
        self.summary.setFont(bold)
        self.notes = QLabel("")
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet("color: #a03020;")

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.summary)
        rv.addWidget(self.notes)
        rv.addWidget(self.tabs, 1)

        split = QSplitter()
        split.addWidget(scroll)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 980])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(split)

        # --- wiring -----------------------------------------------------------
        for w in (self.sp_lb, self.sp_p0, self.sp_p1, self.sp_grp, self.sp_lo, self.sp_hi,
                  self.sp_npk, self.sp_hw, self.sp_snr, self.sp_nlo, self.sp_nhi,
                  self.sp_field, self.sp_mc, self.sp_sw, self.sp_ss):
            w.valueChanged.connect(self._changed)
        for w in (self.sp_csa, self.sp_theta, self.sp_rnh):
            w.valueChanged.connect(self._preset_edited)
        self.cb_si.currentIndexChanged.connect(self._changed_now)
        self.cb_mode.currentIndexChanged.connect(self._update_mode)
        self.cb_mode.currentIndexChanged.connect(self._changed_now)
        self.cb_preset.currentIndexChanged.connect(self._apply_preset)
        self.chk_auto.toggled.connect(self._auto_toggled)
        self.ed_nodes.editingFinished.connect(self._changed)
        self.ed_s2.editingFinished.connect(self._changed)

    # ------------------------------------------------------------ settings
    def _apply_preset(self, index: int) -> None:
        key = self.preset_keys[index]
        if key in PRESETS:
            _, csa, th, r = PRESETS[key]
            for w, v in ((self.sp_csa, csa), (self.sp_theta, th), (self.sp_rnh, r)):
                w.blockSignals(True)
                w.setValue(v)
                w.blockSignals(False)
        self._changed_now()

    def _preset_edited(self, *_):
        self.cb_preset.blockSignals(True)
        self.cb_preset.setCurrentIndex(len(self.preset_keys) - 1)      # Custom
        self.cb_preset.blockSignals(False)
        self._changed()

    def _auto_toggled(self, on: bool) -> None:
        self.sp_p0.setEnabled(not on)
        self._changed_now()

    def _update_mode(self, *_):
        peaks = self.cb_mode.currentIndex() == 0
        for w in self.peak_rows:
            w.setEnabled(peaks)
        self.ed_nodes.setEnabled(not peaks)

    def settings(self, for_load: bool = False) -> tuple[Settings, list[str]]:
        """Current settings, and notes about entries that could not be read.

        For a fresh load the group delay and the field come from the dataset
        (acqus GRPDLY and BF1), as in the standalone tool.
        """
        notes = []
        s2, bad = _floats(self.ed_s2.text())
        if bad:
            notes.append(f"S² entries not understood: {', '.join(bad)}")
        nodes, bad = _floats(self.ed_nodes.text())
        if bad:
            notes.append(f"baseline nodes not understood: {', '.join(bad)}")
        st = Settings(
            lb=self.sp_lb.value(), size=int(self.cb_si.currentText()),
            p0=None if self.chk_auto.isChecked() else self.sp_p0.value(),
            p1=self.sp_p1.value(),
            grpdly=None if for_load else self.sp_grp.value(),
            mode="peaks" if self.cb_mode.currentIndex() == 0 else "region",
            lo=self.sp_lo.value(), hi=self.sp_hi.value(), n_peaks=self.sp_npk.value(),
            half_width=self.sp_hw.value(), min_snr=self.sp_snr.value(),
            noise_region=(self.sp_nlo.value(), self.sp_nhi.value()),
            baseline_ppm=tuple(nodes),
            field_mhz=None if for_load else self.sp_field.value(),
            preset=self.preset_keys[self.cb_preset.currentIndex()],
            csa_ppm=self.sp_csa.value(), theta_deg=self.sp_theta.value(),
            r_nh=self.sp_rnh.value(), s2_values=tuple(s2) or (1.0,),
            mc_samples=self.sp_mc.value(),
            sliding_width=self.sp_sw.value(), sliding_step=self.sp_ss.value())
        return st, notes

    def _changed(self, *_):
        """Number boxes: wait a moment, so arrow clicks in a row run once."""
        if self._path is not None:
            self._debounce.start()

    def _changed_now(self, *_):
        """A choice (preset, mode, size, automatic p0): run at once."""
        if self._path is not None:
            self._request("analyse")

    # ------------------------------------------------------------- loading
    @property
    def path(self) -> Path | None:
        """The experiment shown (or being read), None before the first load."""
        return self._path

    def shows(self, path) -> bool:
        """True when `path` (expno or procno) is the experiment already open."""
        return self._path is not None and expno_of(path) == self._path

    @property
    def data(self):
        return self._analysis.data if self._analysis is not None else None

    @property
    def busy(self) -> bool:
        """A job is running, queued, or an edit is waiting out the debounce."""
        return (self._job is not None or self._want is not None
                or self._debounce.isActive())

    def load(self, path) -> None:
        """Open an expno (or a procno path inside one) and analyse it."""
        path = expno_of(path)
        if self._path is None or Path(path) != self._path:
            self._vd_override = None          # a new experiment uses its own list
        self._path = Path(path)
        self._last_dir = self._path.parent
        self._request("load")

    def reload(self) -> None:
        if self._path is not None:
            self._request("load")

    def analyse_now(self) -> None:
        """The Analyse button: take every box's text, then recalculate now."""
        for box in self.findChildren(QAbstractSpinBox):
            box.interpretText()          # emits valueChanged if the text changed
        if self._path is None:
            self.summary.setText(NO_DATA_HINT)
            return
        # A full recalculation (0.9.40, requested: "analyse should recalculate,
        # and the report and fitting -- everything -- should be updated"):
        # processing, peak picking, every fit and the Monte Carlo start again
        # from the FIDs, and every plot is redrawn, also on the hidden tabs.
        self._request("full")

    _PRIORITY = {None: 0, "analyse": 1, "full": 2, "load": 3}

    def _request(self, kind: str) -> None:
        """Run now, or after the job in flight. Requests coalesce: only the
        latest settings are ever analysed, so typing never queues a backlog;
        the most thorough kind asked for wins (load > full > analyse)."""
        if self._closing or self._path is None:
            return
        self._debounce.stop()
        if self._PRIORITY[kind] > self._PRIORITY[self._want]:
            self._want = kind
        if self._job is None:
            self._start_next()

    def _start_next(self) -> None:
        kind, self._want = self._want, None
        if kind is None or self._path is None:
            return
        for_load = kind == "load" or self._analysis is None
        full = kind == "full" and not for_load
        st, notes = self.settings(for_load=for_load)
        self._setting_notes = notes
        if for_load:
            analysis = None
        elif full:
            # A fresh analysis object: no cached spectra or fits are reused.
            analysis = TractAnalysis(self._analysis.data)
        else:
            analysis = self._analysis
        job = _Job(self._path, self._vd_override, analysis, st, full=full)
        job.signals.finished.connect(self._on_finished)
        job.signals.failed.connect(self._on_failed)
        self._job = job
        _LIVE_JOBS.add(job)
        self.summary.setText(("Reading and analysing " if for_load else "Analysing ")
                             + dataset_name(self._path) + "…")
        self._pool.start(job)

    def _finish_job(self, job) -> bool:
        """Common bookkeeping; False when the result is no longer wanted."""
        _LIVE_JOBS.discard(job)
        if job is not self._job:
            return False
        self._job = None
        if self._closing:
            return False
        if job.path != self._path:          # another experiment was opened meanwhile
            self._start_next()
            return False
        return True

    def _on_finished(self, job, analysis, result) -> None:
        if not self._finish_job(job):
            return
        try:
            new_data = job.analysis is None
            previous = self.result
            self._analysis = analysis
            self.result = result
            self.error = ""
            self._runs += 1
            if new_data:
                self._show_dataset(analysis.data)
            if self.chk_auto.isChecked():
                self._set_quietly(self.sp_p0, result.p0)
            full = new_data or job.full
            physics_only = (not full and previous is not None
                            and previous.settings.integration_key(analysis.data)
                            == result.settings.integration_key(analysis.data))
            self._show_result(physics_only)
            if job.full:
                self._draw_all()
        except Exception as exc:                          # noqa: BLE001
            # Never let a display error stop later runs: before 0.9.39 an
            # exception here skipped _start_next, so queued edits were lost.
            self.error = f"{type(exc).__name__}: {exc}"
            self.notes.setText(f"Could not show the result: {self.error}")
        finally:
            if self._want is not None:
                self._start_next()
            self.analysisFinished.emit()

    def _on_failed(self, job, message: str) -> None:
        if not self._finish_job(job):
            return
        self.error = message
        if job.analysis is None:
            # The experiment could not be read: nothing on screen belongs to it.
            self._analysis = None
            self.result = None
            self._clear_views()
            self.lbl_folder.setText(dataset_name(job.path))
            self.lbl_folder.setToolTip(str(job.path))
            self.lbl_info.setText("–")
            self.lbl_vd.setText("–")
            self.lbl_vd.setToolTip("")
            self.summary.setText(f"Cannot load {dataset_name(job.path)}")
        else:
            self.summary.setText("Analysis failed – the plots show the previous result.")
        self.notes.setText(message)
        if self._want is not None:
            self._start_next()
        self.analysisFinished.emit()

    def _stamp(self) -> str:
        return f"run {self._runs}, {time.strftime('%H:%M:%S')}"

    @staticmethod
    def _set_quietly(widget, value) -> None:
        widget.blockSignals(True)
        widget.setValue(value)
        widget.blockSignals(False)

    def _show_dataset(self, d) -> None:
        self.lbl_folder.setText(dataset_name(d.folder))
        self.lbl_folder.setToolTip(str(d.folder))
        self.lbl_info.setText(f"{d.pulprog}\nTE {d.temperature:.1f} K, "
                              f"BF1 {d.bf1:.2f} MHz\n"
                              f"{d.fids.shape[0]} FIDs = {d.n_pairs} pairs")
        vd_name = Path(d.vd_file).name if d.vd_file is not None else "–"
        self.lbl_vd.setText(f"{vd_name}\n{d.n_pairs} delays, "
                            f"{d.delays.min()*1e3:g}–{d.delays.max()*1e3:g} ms")
        self.lbl_vd.setToolTip(str(d.vd_file))
        self._set_quietly(self.sp_grp, d.grpdly)
        self._set_quietly(self.sp_field, d.bf1)
        self.setWindowTitle(f"TRACT – {dataset_name(d.folder)}")

    # ------------------------------------------------------------- drawing
    def _visible_plots(self) -> tuple:
        if not self.isVisible():
            return ()
        return self._tab_plots.get(self.tabs.currentIndex(), ())

    def _show_result(self, physics_only: bool = False) -> None:
        r = self.result
        s2 = r.main_s2
        t, e, _ = r.tau_c[s2]
        st = r.settings
        # The model used is stated with the result, and every run is stamped,
        # so a recalculation is visible even when the numbers stay the same.
        # The experiment comes first: two experiments of one sample differ only
        # in their number, and Data -> Folder can be scrolled out of sight.
        self.summary.setText(
            f"{dataset_name(self.data.folder)}    "
            f"{conditions(self.data, r.field_mhz)}\n"
            f"τc = {t:.2f} ± {e:.2f} ns (S² {s2})    η {r.eta:.2f} s⁻¹    "
            f"R(1st) {r.fit_a.rate:.2f} ± {r.fit_a.rate_err:.2f}, "
            f"R(2nd) {r.fit_b.rate:.2f} ± {r.fit_b.rate_err:.2f} s⁻¹\n"
            f"CSA {st.csa_ppm:g} ppm, θ {st.theta_deg:g}°, r(NH) {st.r_nh:g} Å, "
            f"{r.field_mhz:g} MHz    ({self._stamp()})")
        self.notes.setText("\n".join(list(r.messages) + list(self._setting_notes)))
        self._fill_table()
        self.report.setPlainText(report_text(self.data, r))
        changed = {self.overview, self.sliding_plot}
        if not physics_only:
            changed |= {self.short_plot, self.long_plot}
        self._stale |= changed
        self._draw_stale()

    def _draw_stale(self, *_):
        if self.result is None:
            return
        for plot in self._visible_plots():
            if plot in self._stale:
                self._stale.discard(plot)
                self._draw(plot)

    def _draw_all(self) -> None:
        """Redraw every plot now, the hidden tabs included."""
        for plot in self._plots:
            self._stale.discard(plot)
            self._draw(plot)

    def showEvent(self, event):
        super().showEvent(event)
        self._draw_stale()

    def _draw(self, plot) -> None:
        {self.overview: self._draw_overview,
         self.short_plot: lambda: self._draw_extreme(self.short_plot, 0),
         self.long_plot: lambda: self._draw_extreme(self.long_plot, -1),
         self.sliding_plot: self._draw_sliding}[plot]()

    def _clear_views(self) -> None:
        for plot in self._plots:
            plot.clear()
            plot.draw_idle()
        self._stale.clear()
        self.table.setRowCount(0)
        self.report.clear()

    def _draw_overview(self) -> None:
        """The Overview, drawn by the standalone tool's own plot_result."""
        r, canvas, spectra = self.result, self.overview, self.stack_plot
        # Only the tau_c model changed: same spectra, so keep the zoom.
        key = r.settings.integration_key(self.data)
        view = None
        if canvas.drawn is not None and canvas.drawn[0] is r.spec_a \
                and canvas.drawn[1] == key:
            view = spectra.axes.get_xlim(), spectra.axes.get_ylim()
        try:
            plot_result(r, canvas.figure, title=dataset_name(self.data.folder))
            add_labels(canvas.figure, r, self.data)
        except Exception:
            canvas.clear()
            raise
        canvas.attach()
        canvas.drawn = (r.spec_a, key)
        if view is not None:
            spectra.axes.set_xlim(view[0])
            spectra.axes.set_ylim(view[1])

    def _ppm_view(self, extra_low=2.0, extra_high=0.5):
        st, ppm = self.result.settings, self.result.ppm
        low, high = min(st.lo, st.hi) - extra_low, max(st.lo, st.hi) + extra_high
        return (ppm > low) & (ppm < high)

    def _shade(self, ax) -> None:
        r, st, ppm = self.result, self.result.settings, self.result.ppm
        if st.mode == "peaks":
            for p in r.peaks:
                ax.axvspan(ppm[p] - st.half_width, ppm[p] + st.half_width,
                           color="0.85", zorder=0)
        else:
            ax.axvspan(min(st.lo, st.hi), max(st.lo, st.hi), color="0.93", zorder=0)
            for x in st.baseline_ppm:
                ax.axvline(x, color="g", lw=0.6, ls=":")

    def _draw_extreme(self, plot, i: int) -> None:
        r = self.result
        plot.clear()
        ax = plot.axes
        ppm = r.ppm
        view = self._ppm_view(2.5, 1.0)
        amide = self._ppm_view(0.0, 0.0)
        if not view.any():
            view = np.ones_like(ppm, bool)
        if not amide.any():
            amide = view
        top = max(r.spec_a[0][amide].max(), r.spec_b[0][amide].max())
        top = top if top > 0 else 1.0
        first, second = pair_names(r)
        ax.plot(ppm[view], r.spec_a[i][view], color=RED, lw=0.7, label=first)
        ax.plot(ppm[view], r.spec_b[i][view], color=BLUE, lw=0.7, label=second)
        ax.axhline(0, color="k", lw=0.4)
        ax.set_ylim(-0.3 * top, 1.15 * top)
        self._shade(ax)
        lab = "shortest" if i == 0 else "longest"
        ax.set_title(f"{lab} delay: {r.delays[i]*1e3:g} ms", fontsize=10)
        ax.legend(fontsize=8, loc="upper right")
        ax.set_xlim(ppm[view].max(), ppm[view].min())
        ax.set_xlabel("¹H (ppm)")
        plot.draw_markers()

    def _draw_sliding(self) -> None:
        r, plot = self.result, self.sliding_plot
        plot.clear()
        ax = plot.axes
        c, t = np.array(r.sliding["centre"]), np.array(r.sliding["tau_c_ns"])
        st = r.settings
        if c.size:
            ax.plot(c, t, "o-", ms=4)
            ax.set_xlim(c.max() + st.sliding_width / 2, c.min() - st.sliding_width / 2)
        s2 = r.main_s2
        ax.axhline(r.tau_c[s2][0], color=RED, lw=0.8, ls="--", label="global fit")
        ax.set_xlabel("window centre, ¹H (ppm)")
        ax.set_ylabel(f"τc (ns), S² {s2}")
        ax.set_title(f"Sliding window {st.sliding_width} ppm, region integration "
                     "(no baseline nodes)", fontsize=10)
        ax.legend(fontsize=8, loc="upper right")
        plot.draw_markers()

    def _fill_table(self) -> None:
        rows = self.result.per_peak
        s2 = self.result.main_s2
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            vals = [f"{row['ppm']:.3f}",
                    f"{row['R_first']:.1f} ± {row['R_first_err']:.1f}",
                    f"{row['R_second']:.1f} ± {row['R_second_err']:.1f}",
                    f"{row['eta']:.2f}", f"{row['tau_c_ns']:.2f}", f"{s2}"]
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(i, j, item)

    # ----------------------------------------------------- images and menus
    # `plot` below is a plot of its own, one panel of the Overview, or
    # self.overview: both panels as one figure.
    def _current_plot(self):
        return {1: self.short_plot, 3: self.sliding_plot}.get(self.tabs.currentIndex(),
                                                              self.overview)

    def _export_figure(self, plot):
        """Context manager giving the figure to save or copy for `plot`."""
        if plot is self.overview:
            return self.overview.export()
        if plot in self.overview.panels:
            return self.overview.export(plot)
        return contextlib.nullcontext(plot.figure)          # as displayed

    def default_image_name(self, plot=None) -> str:
        plot = plot if plot is not None else self._current_plot()
        kind = {self.overview: "overview",
                self.decay_plot: "decays", self.stack_plot: "spectra_stack",
                self.short_plot: "shortest", self.long_plot: "longest",
                self.sliding_plot: "sliding"}.get(plot, "plot")
        if self._path is not None:
            stem = f"{self._path.parent.name}_{self._path.name}_tract_{kind}"
        else:
            stem = f"tract_{kind}"
        stem = re.sub(r'[<>:"/\\|?*\s]+', "_", stem).strip("._") or "tract"
        return stem + ".png"

    def save_image(self, path, dpi: int = IMAGE_DPI, plot=None) -> Path:
        """Write a plot (default: the current tab's) to `path`; return it."""
        plot = plot if plot is not None else self._current_plot()
        self._ensure_drawn(plot)
        if not plot.has_content():
            raise TractError("nothing is plotted yet")
        path = Path(path)
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            path = path.with_name(path.name + ".png")
        try:
            plot.clear_crosshair(redraw=False)
            with self._export_figure(plot) as figure:
                save_figure(figure, path, dpi=dpi)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            raise TractError(f"could not write {path}: {exc}") from exc
        return path

    def copy_image(self, plot=None, dpi: int = IMAGE_DPI, clipboard=None) -> None:
        plot = plot if plot is not None else self._current_plot()
        self._ensure_drawn(plot)
        if not plot.has_content():
            raise TractError("nothing is plotted yet")
        try:
            plot.clear_crosshair(redraw=False)
            with self._export_figure(plot) as figure:
                copy_figure_to_clipboard(figure, dpi=dpi, clipboard=clipboard)
        except (OSError, ValueError, RuntimeError) as exc:
            raise TractError(f"could not copy the image: {exc}") from exc

    def _ensure_drawn(self, plot) -> None:
        """A plot on a tab never opened is still stale: draw it before export."""
        plot = self.overview if plot in self.overview.panels else plot
        if plot in self._stale and self.result is not None:
            self._stale.discard(plot)
            self._draw(plot)

    def _copy_image(self, plot=None) -> None:
        try:
            self.copy_image(plot)
        except TractError as exc:
            QMessageBox.warning(self, "TRACT", str(exc))

    def _save_image(self, plot=None) -> None:                    # pragma: no cover
        plot = plot if plot is not None else self._current_plot()
        if self.result is None:
            QMessageBox.information(self, "TRACT", "Nothing is plotted yet.")
            return
        start = self._last_dir or Path.home()
        name, chosen = QFileDialog.getSaveFileName(
            self, "Save plot image", str(start / self.default_image_name(plot)),
            ";;".join(label for label, _ in IMAGE_FILTERS))
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            path = path.with_name(f"{path.name}.{dict(IMAGE_FILTERS).get(chosen, 'png')}")
        try:
            written = self.save_image(path, plot=plot)
        except TractError as exc:
            QMessageBox.warning(self, "TRACT", str(exc))
            return
        self._last_dir = written.parent

    def build_plot_menu(self, plot) -> QMenu:
        """Menu construction only -- never exec(), so tests can drive it."""
        menu = QMenu(self)
        has = plot.has_content()
        whole = self.overview if plot in self.overview.panels else plot
        menu.addAction("Save image…", lambda: self._save_image(whole)).setEnabled(has)
        menu.addAction("Copy image", lambda: self._copy_image(whole)).setEnabled(has)
        if whole is not plot:
            menu.addAction("Save this panel only…",
                           lambda: self._save_image(plot)).setEnabled(has)
            menu.addAction("Copy this panel only",
                           lambda: self._copy_image(plot)).setEnabled(has)
        menu.addSeparator()
        point = plot.context_point
        v = menu.addAction("Add vertical marker here",
                           lambda: plot.add_marker("vertical"))
        h = menu.addAction("Add horizontal marker here",
                           lambda: plot.add_marker("horizontal"))
        v.setEnabled(point is not None)
        h.setEnabled(point is not None)
        rm = menu.addAction("Remove nearest marker", plot.remove_nearest_marker)
        rm.setEnabled(bool(plot.markers) and point is not None)
        cl = menu.addAction("Clear all markers", plot.clear_markers)
        cl.setEnabled(bool(plot.markers))
        return menu

    def _on_plot_menu(self, plot, pos) -> None:                   # pragma: no cover
        plot.context_point = plot.data_point_at(pos)
        self.build_plot_menu(plot).exec(plot.mapToGlobal(pos))

    def set_marker_style(self, style: dict) -> None:
        for plot in self._plots:
            plot.set_marker_style(style)

    # --------------------------------------------------------------- export
    def csv(self) -> str:
        if self.result is None:
            raise TractError("nothing analysed yet")
        return csv_text(self.data, self.result)

    def _export_csv(self) -> None:                                # pragma: no cover
        if self.result is None:
            return
        default = str(self.data.folder / "tract_results.csv")
        name, _ = QFileDialog.getSaveFileName(self, "Export CSV", default, "CSV (*.csv)")
        if not name:
            return
        try:
            Path(name).write_text(self.csv(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "TRACT", f"could not write {name}: {exc}")

    def _choose(self) -> None:                                    # pragma: no cover
        start = str(self._last_dir or Path.home())
        d = QFileDialog.getExistingDirectory(self, "TRACT experiment (expno) folder",
                                             start)
        if d:
            self.load(Path(d))

    def _choose_vd(self) -> None:                                 # pragma: no cover
        start = str(self._path or self._last_dir or Path.home())
        f, _ = QFileDialog.getOpenFileName(self, "vd list", start)
        if f:
            self.set_vd_file(Path(f))

    def set_vd_file(self, path) -> None:
        self._vd_override = Path(path)
        self.reload()

    # --------------------------------------------------------- drag & drop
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
        """Load the first dropped experiment."""
        if not mime.hasFormat(MIME_DATASET):
            return False
        try:
            payload = json.loads(bytes(mime.data(MIME_DATASET)).decode("utf-8"))
            paths = [Path(item["path"]) for item in payload]
        except (ValueError, UnicodeDecodeError, TypeError, KeyError):
            return False
        if not paths:
            return False
        self.load(paths[0])
        return True

    # ------------------------------------------------------------- closing
    def closeEvent(self, event):
        """Closing only hides the window: pending requests are dropped, a job
        already running finishes and its result is shown on the next open."""
        self._debounce.stop()
        self._want = None
        super().closeEvent(event)

    def shutdown(self) -> None:
        """For the main window's close: no result may arrive after this.

        The pool is not cleared: it never holds a queued job (one at a time),
        and clearing a job that was just handed to it would leave _job set
        with no result ever coming -- the panel would stay busy for good.
        """
        self._closing = True
        self._debounce.stop()
        self._want = None
