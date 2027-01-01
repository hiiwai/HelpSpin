"""PP window: automatic peak picking of a 2D or 3D, corrected by hand.

Opening a spectrum reads and picks it at once on a worker thread: the map
appears as soon as it is read, the peaks a few seconds later. The cut-off, the
sign, the left-out range and every correction after that are instant, because
only the choice among the candidates changes (services/peak_picking.py).

A 3D is picked by the same code and shown as a table only.

Nothing is written next to the data unless the user saves a list there.
"""

from __future__ import annotations

import contextlib
import json
import math
import re
from collections.abc import Callable
from pathlib import Path

import contourpy
import numpy as np
from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core.dataset_index import data_dir
from ..domain.paths import dataset_name
from ..domain.peak_list import (
    HAND,
    WRITERS,
    PeakList,
    PeakListError,
    from_json,
    from_xeasy,
    match,
)
from ..domain.peaks import PeakError, noise_level
from ..infrastructure.peak_spectrum import PeakSpectrum, read_peak_spectrum
from ..services.checked_spectra import count_checked, save_checked
from ..services.peak_picking import DEFAULT_CUT, MR_AI, SIMPLE, Session, Settings, start
from .cest_panel import IMAGE_DPI, IMAGE_FILTERS, IMAGE_SUFFIXES, _Plot
from .dataset_model import MIME_DATASET
from .figure_export import copy_figure_to_clipboard, save_figure
from .tract_panel import _dspin, _fix_base_dpi

NO_DATA_HINT = (
    "No spectrum loaded. Select a processed 2D on the plot, or a 2D or 3D in the "
    "explorer, and press PP\u2026 on the toolbar, or use Open\u2026 here, or drag an "
    "experiment in from the explorer."
)
POSITIVE, NEGATIVE = "#3B6EA5", "#8E6BB0"            # contours, kept quiet
FOUND, BY_HAND, CHOSEN, OTHER = "#D62728", "#111111", "#FF9900", "#1B9E77"
LEVELS, LEVEL_STEP = 10, 1.45
MAX_NUMBERS = 400                # more peak numbers in view than this is a smear
CLICK_PIXELS = 4                 # a press that moved less than this is a click
PICK_PIXELS = 14                 # how near a click must be to choose a peak

# Jobs are owned by Python, not by Qt; see tract_panel.py.
_LIVE_JOBS: set = set()


class _Cancelled(Exception):
    pass


class _JobSignals(QObject):
    finished = Signal(object, object)            # job, result
    failed = Signal(object, str)                 # job, message
    progress = Signal(object, float)             # job, 0..1


class _Job(QRunnable):
    """Runs ``work(report)`` off the GUI thread; cancelled at the next report."""

    def __init__(self, work: Callable):
        super().__init__()
        self.setAutoDelete(False)
        self.work = work
        self.cancelled = False
        self.signals = _JobSignals()

    def _report(self, part: float) -> None:
        if self.cancelled:
            raise _Cancelled
        self.signals.progress.emit(self, part)

    def run(self) -> None:
        try:
            result = self.work(self._report)
        except _Cancelled:
            self.signals.failed.emit(self, "")
        except PeakError as exc:
            self.signals.failed.emit(self, str(exc))
        except MemoryError:
            self.signals.failed.emit(self, "not enough memory for this spectrum")
        except Exception as exc:                          # noqa: BLE001
            self.signals.failed.emit(self, f"{type(exc).__name__}: {exc}")
        else:
            self.signals.finished.emit(self, result)


def contour_lines(spectrum: PeakSpectrum, lowest: float) -> tuple[np.ndarray, np.ndarray]:
    """(positive, negative) contours of a 2D as ppm points, NaN between lines."""
    indirect, direct = spectrum.axes
    data = spectrum.data
    generator = contourpy.contour_generator(
        direct.ppm(np.arange(direct.size)), indirect.ppm(np.arange(indirect.size)), data,
        name="serial", line_type=contourpy.LineType.ChunkCombinedNan)
    top = float(np.abs(data).max())
    out = []
    for sign in (1, -1):
        parts = []
        for k in range(LEVELS):
            level = lowest * LEVEL_STEP ** k
            if level >= top:
                break
            points = generator.lines(sign * level)[0][0]
            if points is not None:
                parts += [points, np.full((1, 2), np.nan)]
        out.append(np.concatenate(parts) if parts else np.empty((0, 2)))
    return out[0], out[1]


def isotope(nucleus: str) -> str:
    """15N as an axis label; an empty nucleus stays empty."""
    hit = re.fullmatch(r"(\d+)([A-Za-z]+)", nucleus)
    return f"$^{{{hit[1]}}}${hit[2]}" if hit else nucleus


class _MapPlot(_Plot):
    """The contour map with its peaks.

    The crosshair is drawn over a stored picture of the map instead of
    redrawing it: a map has far more lines than the curves ``_Plot`` was made
    for, and the pointer would lag behind.
    """

    clicked = Signal(float, float, bool)                 # ppm x, y, add to selection
    double_clicked = Signal(float, float)

    def __init__(self):
        super().__init__(wheel_zoom=True)
        _fix_base_dpi(self)
        self.x_format, self.y_format = "{:.3f}", "{:.2f}"
        self._picture = None
        self._press = None
        self._marks: list = []
        self.mpl_connect("draw_event", self._remember_picture)
        self.mpl_connect("button_press_event", self._pressed)
        self.mpl_connect("button_release_event", self._released)

    def _remember_picture(self, _event=None) -> None:
        self._picture = self.copy_from_bbox(self.figure.bbox)

    def clear_crosshair(self, redraw: bool = True) -> None:
        had = bool(self._crosshair)
        super().clear_crosshair(redraw=False)
        if had and redraw and self._picture is not None:
            self.restore_region(self._picture)
            self.blit(self.figure.bbox)

    def _crosshair_move(self, event) -> None:
        quiet, self.draw_idle = self.draw_idle, lambda: None
        try:
            super()._crosshair_move(event)
        finally:
            self.draw_idle = quiet
        for artist in self._crosshair:
            artist.set_animated(True)
        if self._crosshair and self._picture is not None:
            self.restore_region(self._picture)
            for artist in self._crosshair:
                self.axes.draw_artist(artist)
            self.blit(self.figure.bbox)

    def _pressed(self, event) -> None:
        self._press = None
        if event.button != 1 or event.inaxes is not self.axes:
            return
        if event.dblclick:
            self.double_clicked.emit(float(event.xdata), float(event.ydata))
        else:
            self._press = (event.x, event.y)

    def _released(self, event) -> None:
        press, self._press = self._press, None
        if press is None or event.xdata is None or event.inaxes is not self.axes:
            return
        if math.dist(press, (event.x, event.y)) < CLICK_PIXELS:
            held = event.guiEvent.modifiers() if event.guiEvent is not None else None
            more = held is not None and bool(
                held & (Qt.ControlModifier | Qt.ShiftModifier))
            self.clicked.emit(float(event.xdata), float(event.ydata), more)

    def show_map(self, spectrum: PeakSpectrum) -> None:
        """Empty axes over the whole spectrum; the contours follow."""
        self.clear()
        self._marks = []
        self._contours = []
        indirect, direct = spectrum.axes
        self.axes.set_xlim(*direct.limits)
        self.axes.set_ylim(*indirect.limits)
        self.axes.set_autoscale_on(False)
        self.axes.set_xlabel(f"{isotope(direct.nucleus)} (ppm)".strip())
        self.axes.set_ylabel(f"{isotope(indirect.nucleus)} (ppm)".strip())
        self.axes.set_title(spectrum.name, fontsize=10)
        self.full_view = (direct.limits, indirect.limits)

    def show_contours(self, lines) -> None:
        for artist in self._contours:
            artist.remove()
        self._contours = [
            self.axes.plot(points[:, 0], points[:, 1], color=colour, linewidth=0.6,
                           zorder=1)[0]
            for points, colour in zip(lines, (POSITIVE, NEGATIVE), strict=True)
            if len(points)]
        self.draw_idle()

    def whole(self) -> None:
        self.axes.set_xlim(*self.full_view[0])
        self.axes.set_ylim(*self.full_view[1])
        self.draw_idle()
        self.zoomed.emit()

    def show_peaks(self, peaks: PeakList, chosen: set[int], numbers: bool,
                   other: PeakList | None) -> None:
        for artist in self._marks:
            with contextlib.suppress(ValueError, NotImplementedError):
                artist.remove()
        self._marks = []

        def mark(found, **style):
            if found:
                self._marks.append(self.axes.plot(
                    [p.ppm[1] for p in found], [p.ppm[0] for p in found],
                    linestyle="none", **style)[0])

        mark([p for p in peaks.peaks if p.origin != HAND],
             marker="+", markersize=7, color=FOUND, zorder=3)
        mark([p for p in peaks.peaks if p.origin == HAND],
             marker="x", markersize=6, color=BY_HAND, zorder=3)
        mark([p for p in peaks.peaks if p.ident in chosen],
             marker="o", markersize=12, markerfacecolor="none", markeredgewidth=1.8,
             color=CHOSEN, zorder=4)
        if other is not None:
            mark(other.peaks, marker="s", markersize=8, markerfacecolor="none",
                 color=OTHER, zorder=2)
        if numbers:
            (left, right), (bottom, top) = self.axes.get_xlim(), self.axes.get_ylim()
            near = [p for p in peaks.peaks
                    if min(left, right) <= p.ppm[1] <= max(left, right)
                    and min(bottom, top) <= p.ppm[0] <= max(bottom, top)]
            if len(near) <= MAX_NUMBERS:
                for p in near:
                    text = self.axes.annotate(
                        p.label or str(p.ident), (p.ppm[1], p.ppm[0]), xytext=(4, 4),
                        textcoords="offset points", fontsize=7, color="#333333",
                        clip_on=True, annotation_clip=True, zorder=3)
                    text.set_in_layout(False)
                    self._marks.append(text)
        self.draw_idle()


class _PeakTable(QAbstractTableModel):
    """The peaks as rows; only the label can be typed."""

    labelled = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peaks = PeakList(())
        self.rows: list = []
        self._sort = (-1, Qt.AscendingOrder)

    def _values(self, p) -> list:
        ratio = p.height / self.peaks.noise if self.peaks.noise > 0 else math.nan
        # the direct dimension first, as peaks are read out: 8.25, 120.4
        return [p.ident, p.ppm[-1], *p.ppm[:-1], ratio, p.score, p.origin, p.label]

    def set_peaks(self, peaks: PeakList) -> None:
        self.beginResetModel()
        self.peaks = peaks
        self.rows = list(peaks.peaks)
        self._order()
        self.endResetModel()

    def _order(self) -> None:
        column, way = self._sort
        if 0 <= column < self.columnCount():
            def key(p):
                value = self._values(p)[column]
                return (-math.inf if isinstance(value, float) and math.isnan(value)
                        else value)
            self.rows.sort(key=key, reverse=way == Qt.DescendingOrder)

    def sort(self, column, order=Qt.AscendingOrder) -> None:
        self.layoutAboutToBeChanged.emit()
        kept = [(i, self.rows[i.row()].ident) for i in self.persistentIndexList()]
        self._sort = (column, order)
        self._order()
        at = {p.ident: r for r, p in enumerate(self.rows)}
        for old, ident in kept:
            self.changePersistentIndex(old, self.index(at[ident], old.column()))
        self.layoutChanged.emit()

    def rowCount(self, parent=None) -> int:                     # noqa: N802 (Qt)
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent=None) -> int:                  # noqa: N802 (Qt)
        return self.peaks.ndim + 5

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            n = self.peaks.nuclei
            order = [*n[-1:], *n[:-1]]
            return ["No.", *[f"{x or '?'} ppm" for x in order], "Height / noise",
                    "Score", "From", "Label"][section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        column = index.column()
        if role == Qt.TextAlignmentRole and column < self.columnCount() - 2:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role not in (Qt.DisplayRole, Qt.EditRole):
            return None
        value = self._values(self.rows[index.row()])[column]
        if isinstance(value, float):
            if math.isnan(value):
                return ""
            n = self.peaks.ndim
            return (f"{value:.3f}" if column <= n else
                    f"{value:.1f}" if column == n + 1 else f"{value:.2f}")
        if value == HAND:
            return "by hand"
        return "" if value is None else value

    def flags(self, index):
        flags = super().flags(index)
        if index.column() == self.columnCount() - 1:
            flags |= Qt.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.EditRole) -> bool:  # noqa: N802 (Qt)
        if role != Qt.EditRole or index.column() != self.columnCount() - 1:
            return False
        self.labelled.emit(self.rows[index.row()].ident, str(value).strip())
        return True


class PeaksPanel(QWidget):
    """One spectrum: read, pick, correct, save the list."""

    changed = Signal()                  # the peaks shown are up to date (tests too)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PP: peak picking")
        self.resize(1180, 720)
        self.setAcceptDrops(True)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._path: Path | None = None
        self._last_dir: Path | None = None
        self.spectrum: PeakSpectrum | None = None
        self.session: Session | None = None
        self.compared: PeakList | None = None
        self._noise = math.nan
        self._job: _Job | None = None              # reading or picking
        self._lines_job: _Job | None = None
        self._closing = False
        self.error = ""
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(150)
        self._later.timeout.connect(self._draw_lines)
        self._build_ui()
        self._sync()

    # ---------------------------------------------------------------- layout

    def _build_ui(self) -> None:
        self.btn_open = QPushButton("Open\u2026")
        self.btn_open.setToolTip("A Bruker experiment or procno folder with a processed\n"
                                 "2D or 3D, or an NMRPipe or XEASY file.")
        menu = QMenu(self.btn_open)
        menu.addAction("Bruker experiment folder\u2026", self._choose_folder)
        menu.addAction("NMRPipe or XEASY file\u2026", self._choose_file)
        self.btn_open.setMenu(menu)

        self.method = QComboBox()
        self.method.addItem("MR-Ai (recommended)", MR_AI)
        self.method.addItem("Everything above the noise", SIMPLE)
        self.method.setToolTip(
            "MR-Ai judges the shape of every candidate with the trained P3 networks\n"
            "and gives it a score. The second choice takes every maximum.")
        self.btn_pick = QPushButton("Pick peaks")
        self.btn_pick.setToolTip("Pick this spectrum again from the beginning")
        self.btn_pick.clicked.connect(self._pick_or_stop)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)

        self.cut = QSlider(Qt.Horizontal)
        self.cut.setRange(1, 99)
        self.cut.setValue(round(100 * DEFAULT_CUT))
        self.cut.setToolTip("Left: more peaks, also doubtful ones.\n"
                            "Right: only the surest peaks.")
        self.cut_text = QLabel()
        self.cut_text.setMinimumWidth(34)
        row = QHBoxLayout()
        row.addWidget(self.cut, 1)
        row.addWidget(self.cut_text)
        self.min_snr = _dspin(2, 10000, 5, 1, 1)
        self.min_snr.setToolTip("Peaks lower than this many times the noise are left out")
        self.signs = QComboBox()
        for text, key in (("Positive", "positive"), ("Negative", "negative"),
                          ("Positive and negative", "both")):
            self.signs.addItem(text, key)
        self.leave_out = QCheckBox("Leave out")
        self.leave_out.setToolTip("No peaks in this range of the direct dimension,\n"
                                  "for example around water")
        self.out_from, self.out_to = _dspin(-500, 500, 4.9), _dspin(-500, 500, 4.6)
        out = QHBoxLayout()
        for w in (self.leave_out, self.out_from, QLabel("to"), self.out_to,
                  QLabel("ppm")):
            out.addWidget(w)
        out.addStretch(1)

        pick = QGroupBox("Automatic picking")
        form = QFormLayout(pick)
        form.addRow("Method", self.method)
        form.addRow("Least score", row)
        form.addRow("Height / noise", self.min_snr)
        form.addRow("Sign", self.signs)
        form.addRow(out)
        form.addRow(self.btn_pick)
        form.addRow(self.progress)

        self.model = _PeakTable(self)
        self.model.labelled.connect(self._label)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(self._go_to_row)

        self.btn_remove = QPushButton("Remove")
        self.btn_remove.setToolTip("Remove the selected peaks (Delete)")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_save = QPushButton("Save list\u2026")
        self.btn_save.setToolTip("CYANA / XEASY, Sparky, CSV, TopSpin or HelSpin format")
        self.btn_save.clicked.connect(self._save_list)
        self.btn_compare = QPushButton("Compare\u2026")
        self.btn_compare.setToolTip("Show another list of this spectrum (.peaks or\n"
                                    ".json) as green squares and count what agrees")
        self.btn_compare.clicked.connect(self._compare_or_stop)
        self.btn_checked = QPushButton("Keep as checked")
        self.btn_checked.clicked.connect(self._keep_checked)
        edit, files = QHBoxLayout(), QHBoxLayout()
        for w in (self.btn_remove, self.btn_undo, self.btn_checked):
            edit.addWidget(w)
        for w in (self.btn_save, self.btn_compare):
            files.addWidget(w)

        left = QWidget()
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 0, 0)
        side.addWidget(self.btn_open)
        side.addWidget(pick)
        side.addWidget(self.table, 1)
        side.addLayout(edit)
        side.addLayout(files)

        self.plot = _MapPlot()
        self.plot.setContextMenuPolicy(Qt.CustomContextMenu)
        self.plot.customContextMenuRequested.connect(self._on_plot_menu)
        self.plot.clicked.connect(self._clicked)
        self.plot.double_clicked.connect(self.add_at)
        self.plot.zoomed.connect(self._view_changed)
        self.lowest = _dspin(1, 100000, 6, 1, 1)
        self.lowest.setToolTip("Lowest contour, in multiples of the noise")
        self.lowest.valueChanged.connect(lambda _v: self._later.start())
        self.numbers = QCheckBox("Numbers")
        self.numbers.setToolTip("Write each peak's label, or its number, beside it")
        self.numbers.toggled.connect(self._draw_peaks)
        whole = QPushButton("Whole spectrum")
        whole.clicked.connect(lambda: self.spectrum is not None and self.plot.whole())
        bar = QHBoxLayout()
        for w in (QLabel("Lowest contour / noise"), self.lowest, self.numbers, whole):
            bar.addWidget(w)
        bar.addStretch(1)
        self.hint = QLabel("Double-click: add a peak.  Click: select.  Delete: remove.  "
                           "Wheel: zoom (Shift: vertical).  Drag: move.")
        self.hint.setStyleSheet("color: gray")
        self.hint.setWordWrap(True)
        drawn = QWidget()
        box = QVBoxLayout(drawn)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(bar)
        box.addWidget(self.plot, 1)
        box.addWidget(self.hint)
        self.message = QLabel(NO_DATA_HINT)
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setWordWrap(True)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.message)
        self.pages.addWidget(drawn)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(left)
        split.addWidget(self.pages)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([430, 750])
        self.summary = QLabel()
        font = self.summary.font()
        font.setBold(True)
        self.summary.setFont(font)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.summary.setWordWrap(True)
        whole_layout = QVBoxLayout(self)
        whole_layout.addWidget(self.summary)
        whole_layout.addWidget(self.note)
        whole_layout.addWidget(split, 1)

        self.cut.valueChanged.connect(self._settings_changed)
        self.min_snr.valueChanged.connect(self._settings_changed)
        self.signs.currentIndexChanged.connect(self._settings_changed)
        self.leave_out.toggled.connect(self._settings_changed)
        self.out_from.valueChanged.connect(self._settings_changed)
        self.out_to.valueChanged.connect(self._settings_changed)
        self.method.currentIndexChanged.connect(self._method_changed)
        for keys, slot in ((QKeySequence.Delete, self.remove_selected),
                           (QKeySequence(Qt.Key_Backspace), self.remove_selected),
                           (QKeySequence.Undo, self.undo)):
            action = QAction(self)
            action.setShortcut(keys)
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(slot)
            self.addAction(action)

    # ----------------------------------------------------------------- state

    @property
    def path(self) -> Path | None:
        return self._path

    def busy(self) -> bool:
        return (self._job is not None or self._lines_job is not None
                or self._later.isActive())

    def shows(self, path) -> bool:
        return self._path is not None and Path(path) == self._path and not self.error

    def has_unsaved(self) -> bool:
        return self.session is not None and self.session.unsaved

    def settings(self) -> Settings:
        out = ()
        if self.leave_out.isChecked() and self.spectrum is not None:
            out = ((self.spectrum.ndim - 1, self.out_from.value(), self.out_to.value()),)
        return Settings(self.method.currentData(), self.cut.value() / 100,
                        self.min_snr.value(), self.signs.currentData(), out)

    def _may_discard(self, what: str) -> bool:                    # pragma: no cover
        answer = QMessageBox.question(
            self, "Peaks", f"Your corrections to this peak list are not saved.\n{what}",
            QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        return answer == QMessageBox.Discard

    def confirm_close(self) -> bool:
        """For the main window's close: may unsaved corrections be lost?"""
        return not self.has_unsaved() or self._may_discard("Quit without saving it?")

    # --------------------------------------------------------- read and pick

    def load(self, path) -> bool:
        """Open a spectrum and pick it. False when the user keeps the old one."""
        path = Path(path)
        if self.has_unsaved() and not self._may_discard("Open the other spectrum?"):
            return False
        self._stop_jobs()
        self._path = path
        self._last_dir = path.parent
        self.spectrum = self.session = self.compared = None
        self.error = ""
        self._show_list()
        name = path.name if path.suffix else dataset_name(path)
        self.message.setText(f"Reading {name}\u2026")
        self.pages.setCurrentIndex(0)

        def read(_report):
            spectrum = read_peak_spectrum(path)
            return spectrum, noise_level(spectrum.data)
        self._start(read, self._on_read)
        self.summary.setText(f"{name}: reading\u2026")
        return True

    def pick(self) -> None:
        """Pick the loaded spectrum from the beginning."""
        if self.spectrum is None or self._closing:
            return
        if self.has_unsaved() and not self._may_discard("Pick again from the beginning?"):
            return
        spectrum, settings = self.spectrum, self.settings()
        self.error = ""
        self._start(lambda report: start(spectrum, settings, progress=report),
                    self._on_picked)
        self.summary.setText(f"{spectrum.name}: picking\u2026")

    def _start(self, work, then) -> None:
        if self._job is not None:
            self._job.cancelled = True
        job = _Job(work)
        job.then = then
        job.signals.finished.connect(self._on_finished)
        job.signals.failed.connect(self._on_failed)
        job.signals.progress.connect(self._on_progress)
        self._job = job
        _LIVE_JOBS.add(job)
        self.progress.setValue(0)
        self._pool.start(job)
        self._sync()

    def _stop_jobs(self) -> None:
        self._later.stop()
        for job in (self._job, self._lines_job):
            if job is not None:
                job.cancelled = True
        self._job = self._lines_job = None

    def _on_progress(self, job, part: float) -> None:
        if job is self._job:
            self.progress.setValue(round(100 * part))

    def _on_finished(self, job, result) -> None:
        _LIVE_JOBS.discard(job)
        if self._closing or job is not self._job:
            return
        self._job = None
        job.then(result)
        self._sync()

    def _on_failed(self, job, message: str) -> None:
        _LIVE_JOBS.discard(job)
        if self._closing or job is not self._job:
            return
        self._job = None
        if message:
            self.error = message
            if self.spectrum is None:
                self.message.setText(f"Cannot read this spectrum:\n{message}")
        self._sync()
        if not message:
            self.note.setText("Stopped.")
        self.changed.emit()

    def _on_read(self, result) -> None:
        self.spectrum, self._noise = result
        if self.spectrum.ndim == 2:
            self.plot.show_map(self.spectrum)
            self.pages.setCurrentIndex(1)
            self._draw_lines()
        else:
            size = " \u00d7 ".join(map(str, self.spectrum.data.shape))
            self.message.setText(
                f"{self.spectrum.name} is a 3D ({size} points).\n\n"
                "It is picked without being drawn; the peaks are in the table.")
            self.pages.setCurrentIndex(0)
        self.pick()

    def _on_picked(self, session: Session) -> None:
        self.session = session
        self._show_list()

    def _pick_or_stop(self) -> None:
        if self._job is not None and self.spectrum is not None:
            self._job.cancelled = True
        elif self.spectrum is not None:
            self.pick()
        elif self._path is not None and self._job is None:
            self.load(self._path)

    def _draw_lines(self) -> None:
        """Contours, on a worker; the latest request wins."""
        if self.spectrum is None or self.spectrum.ndim != 2 or self._closing:
            return
        spectrum, lowest = self.spectrum, self.lowest.value() * self._noise
        job = _Job(lambda _report: contour_lines(spectrum, lowest))
        job.signals.finished.connect(self._on_lines)
        job.signals.failed.connect(self._on_lines_failed)
        self._lines_job = job
        _LIVE_JOBS.add(job)
        self._pool.start(job)

    def _on_lines(self, job, lines) -> None:
        _LIVE_JOBS.discard(job)
        if job is self._lines_job and not self._closing:
            self._lines_job = None
            self.plot.show_contours(lines)

    def _on_lines_failed(self, job, message: str) -> None:
        _LIVE_JOBS.discard(job)
        if job is self._lines_job and not self._closing:
            self._lines_job = None
            self.note.setText(f"The contours could not be drawn: {message}")

    # ------------------------------------------------------------ the choice

    def _settings_changed(self, *_args) -> None:
        if self.session is not None:
            now = self.settings()
            now.method = self.session.method
            self.session.settings = now
        self._show_list()

    def _method_changed(self, *_args) -> None:
        self._sync()
        if (self.session is not None and self._job is None
                and self.method.currentData() != self.session.method):
            self.pick()

    def selected(self) -> set[int]:
        return {self.model.rows[i.row()].ident
                for i in self.table.selectionModel().selectedRows()}

    def select(self, idents) -> None:
        idents = set(idents)
        rows = [r for r, p in enumerate(self.model.rows) if p.ident in idents]
        chosen = QItemSelection()
        last = self.model.columnCount() - 1
        for r in rows:
            chosen.select(self.model.index(r, 0), self.model.index(r, last))
        self.table.selectionModel().select(chosen, QItemSelectionModel.ClearAndSelect)
        if rows:
            self.table.scrollTo(self.model.index(rows[0], 0))

    def _show_list(self) -> None:
        """Everything that depends on which candidates are peaks."""
        chosen = self.selected()
        peaks = self.session.peaks() if self.session is not None else PeakList(())
        self.table.selectionModel().blockSignals(True)
        self.model.set_peaks(peaks)
        self.select(chosen)
        self.table.selectionModel().blockSignals(False)
        self._draw_peaks()
        self._sync()
        self.changed.emit()

    def _draw_peaks(self, *_args) -> None:
        if self.spectrum is not None and self.spectrum.ndim == 2:
            self.plot.show_peaks(self.model.peaks, self.selected(),
                                 self.numbers.isChecked(), self.compared)

    def _view_changed(self) -> None:
        if self.numbers.isChecked():              # which numbers fit has changed
            self._draw_peaks()

    def _selection_changed(self, *_args) -> None:
        self._draw_peaks()
        self._sync()

    def _sync(self) -> None:
        """Buttons and the lines of text, from the state."""
        s, working = self.session, self._job is not None
        picking = working and self.spectrum is not None
        self.cut_text.setText(f"{self.cut.value() / 100:.2f}")
        self.cut.setEnabled(self.method.currentData() == MR_AI)
        self.btn_pick.setText("Stop" if picking else "Pick peaks")
        self.btn_pick.setEnabled(self.spectrum is not None
                                 or (self._path is not None and not working))
        self.progress.setVisible(picking)
        self.btn_remove.setEnabled(s is not None and bool(self.selected()))
        self.btn_undo.setEnabled(s is not None and s.can_undo)
        self.btn_save.setEnabled(s is not None and bool(self.model.rows))
        self.btn_compare.setEnabled(s is not None)
        self.btn_compare.setText("Compare\u2026" if self.compared is None
                                 else "Stop comparing")
        self.btn_checked.setEnabled(s is not None and s.ranker is not None
                                    and bool(self.model.rows))
        self.btn_checked.setToolTip(
            "Use this once every peak in the spectrum is right. HelSpin keeps a copy\n"
            "of the spectrum and its peaks in its own folder, to train the picker on\n"
            "later. "
            f"Kept so far: {count_checked(self.checked_folder())}. "
            "The picker does not learn from them yet.")
        notes = []
        if self.error:
            notes.append(self.error)
        if s is not None:
            count = len(self.model.rows)
            text = f"{s.spectrum.name}: {count} peak{'' if count == 1 else 's'}"
            if s.corrections:
                text += f", {s.corrections} corrected by hand"
            self.summary.setText(text)
            if s.settings.min_snr < s.floor:
                notes.append(f"Peaks lower than {s.floor:g} times the noise were not "
                             "looked for. Press Pick peaks to search lower."
                             if s.method == SIMPLE else
                             f"MR-Ai looks only at heights above {s.floor:g} times "
                             "the noise.")
        elif self._path is None:
            self.summary.setText("")
        elif not working:
            self.summary.setText(f"{self._path.name}: no peaks"
                                 if self.spectrum is not None else
                                 f"Cannot open {self._path.name}")
        if self.compared is not None and s is not None:
            both, mine, theirs = match(self.model.peaks, self.compared, s.scale)
            notes.append(f"Compared with {self.compared.spectrum}: {len(both)} in both, "
                         f"{len(mine)} only here, {len(theirs)} only there.")
        self.note.setText("  ".join(notes))
        self.note.setVisible(bool(notes) or working)

    # ----------------------------------------------------------- corrections

    def add_at(self, x: float, y: float) -> None:
        if self.session is None or self._job is not None:
            return
        ident = self.session.add((y, x))
        self._show_list()
        self.select({ident})

    def remove_selected(self) -> None:
        chosen = self.selected()
        if self.session is not None and chosen:
            self.session.remove(chosen)
            self._show_list()

    def undo(self) -> None:
        if self.session is not None and self.session.undo():
            self._show_list()

    def _label(self, ident: int, text: str) -> None:
        if self.session is not None:
            self.session.set_label(ident, text)
            # after the editor has closed: a reset under it would crash Qt
            QTimer.singleShot(0, self._show_list)

    def _near(self, x: float, y: float):
        """The peak under the pointer, judged on the screen, or None."""
        if not self.model.rows:
            return None
        to_screen = self.plot.axes.transData.transform
        here = to_screen((x, y))
        at = to_screen([(p.ppm[1], p.ppm[0]) for p in self.model.rows])
        far = np.hypot(*(at - here).T)
        i = int(np.argmin(far))
        reach = PICK_PIXELS * float(self.plot.devicePixelRatioF() or 1.0)
        return self.model.rows[i].ident if far[i] <= reach else None

    def _clicked(self, x: float, y: float, more: bool) -> None:
        ident = self._near(x, y)
        before = self.selected() if more else set()
        self.select(before ^ {ident} if ident is not None else before)

    def _go_to_row(self, index: QModelIndex) -> None:
        """Double-click on a row: centre the map on the peak, zoomed in."""
        if (self.spectrum is None or self.spectrum.ndim != 2
                or index.column() == self.model.columnCount() - 1):
            return
        y, x = self.model.rows[index.row()].ppm
        for centre, get, put, full in (
                (x, self.plot.axes.get_xlim, self.plot.axes.set_xlim,
                 self.plot.full_view[0]),
                (y, self.plot.axes.get_ylim, self.plot.axes.set_ylim,
                 self.plot.full_view[1])):
            a, b = get()
            half = math.copysign(min(abs(b - a), abs(full[1] - full[0]) / 5) / 2, b - a)
            put(centre - half, centre + half)
        self._draw_peaks()

    # ---------------------------------------------------------------- saving

    def _stem(self) -> str:
        name = self.spectrum.name if self.spectrum is not None else "peaks"
        return re.sub(r'[<>:"/\\|?*\s]+', "_", name).strip("._") or "peaks"

    def save_list(self, path, kind: str | None = None) -> Path:
        """Write the shown peaks; the format follows the suffix, or ``kind``."""
        if self.session is None:
            raise PeakListError("nothing is picked yet")
        path = Path(path)
        by_suffix = {suffix: write for suffix, write in WRITERS.values()}
        write = by_suffix.get(path.suffix.lower())
        if write is None:
            suffix, write = WRITERS[kind or next(iter(WRITERS))]
            path = path.with_name(path.name + suffix)
        try:
            path.write_text(write(self.session.peaks()), encoding="utf-8")
        except OSError as exc:
            raise PeakListError(f"could not write {path}: {exc}") from exc
        self.session.unsaved = False
        self._last_dir = path.parent
        return path

    def _save_list(self) -> None:                                 # pragma: no cover
        name, kind = QFileDialog.getSaveFileName(
            self, "Save peak list",
            str((self._last_dir or Path.home()) / (self._stem() + ".peaks")),
            ";;".join(WRITERS))
        if not name:
            return
        path = Path(name)
        wanted = WRITERS[kind][0] if kind in WRITERS else ".peaks"
        if path.suffix.lower() != wanted and path.suffix.lower() == ".peaks":
            # the suggested ending was left in place when another format was chosen;
            # the new name was never offered, so ask before replacing a file
            path = path.with_suffix(wanted)
            if path.exists() and QMessageBox.question(
                    self, "Peaks", f"{path.name} exists. Replace it?"
            ) != QMessageBox.Yes:
                return
        try:
            written = self.save_list(path, kind)
        except PeakListError as exc:
            QMessageBox.warning(self, "Peaks", str(exc))
            return
        self.note.setVisible(True)
        self.note.setText(f"Saved {written}")

    def compare(self, path) -> None:
        """Show another list of this spectrum beside the picked peaks."""
        if self.spectrum is None:
            raise PeakListError("open the spectrum first")
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise PeakListError(f"could not read {path}: {exc}") from exc
        if path.suffix.lower() == ".json":
            other = from_json(text)
            if other.ndim != self.spectrum.ndim:
                raise PeakListError(f"a {other.ndim}D peak list cannot be used on a "
                                    f"{self.spectrum.ndim}D")
        else:
            other = from_xeasy(text, [a.nucleus for a in self.spectrum.axes],
                               [a.limits for a in self.spectrum.axes])
        other.spectrum = path.name
        self.compared = other
        self._draw_peaks()
        self._sync()

    def _compare_or_stop(self) -> None:                           # pragma: no cover
        if self.compared is not None:
            self.compared = None
            self._draw_peaks()
            self._sync()
            return
        name, _ = QFileDialog.getOpenFileName(
            self, "Peak list to compare with", str(self._last_dir or Path.home()),
            "Peak lists (*.peaks *.json);;All files (*)")
        if name:
            try:
                self.compare(name)
            except PeakListError as exc:
                QMessageBox.warning(self, "Peaks", str(exc))

    @staticmethod
    def checked_folder() -> Path:
        return data_dir() / "checked-spectra"

    def keep_checked(self) -> Path:
        if self.session is None:
            raise PeakError("nothing is picked yet")
        return save_checked(self.checked_folder(), self.session)

    def _keep_checked(self) -> None:
        try:
            self.keep_checked()
        except (PeakError, OSError) as exc:
            QMessageBox.warning(self, "Peaks", f"Could not keep the spectrum: {exc}")
            return
        self._sync()
        self.note.setVisible(True)
        self.note.setText("Kept as a checked spectrum. Kept so far: "
                          f"{count_checked(self.checked_folder())}.")

    # ---------------------------------------------------------- the plot menu

    def default_image_name(self) -> str:
        return f"{self._stem()}_peaks.png"

    def save_image(self, path, dpi: int = IMAGE_DPI) -> Path:
        path = Path(path)
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            path = path.with_name(path.name + ".png")
        self.plot.clear_crosshair(redraw=False)
        save_figure(self.plot.figure, path, dpi=dpi)
        return path

    def copy_image(self, dpi: int = IMAGE_DPI, clipboard=None) -> None:
        self.plot.clear_crosshair(redraw=False)
        copy_figure_to_clipboard(self.plot.figure, dpi=dpi, clipboard=clipboard)

    def _image(self, save: bool) -> None:                         # pragma: no cover
        try:
            if not save:
                self.copy_image()
                return
            name, chosen = QFileDialog.getSaveFileName(
                self, "Save plot image",
                str((self._last_dir or Path.home()) / self.default_image_name()),
                ";;".join(label for label, _ in IMAGE_FILTERS))
            if name:
                path = Path(name)
                if path.suffix.lower() not in IMAGE_SUFFIXES:
                    path = path.with_name(
                        f"{path.name}.{dict(IMAGE_FILTERS).get(chosen, 'png')}")
                self._last_dir = self.save_image(path).parent
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            QMessageBox.warning(self, "Peaks", f"The image could not be made: {exc}")

    def build_plot_menu(self) -> QMenu:
        """Menu construction only, so tests can drive it."""
        menu = QMenu(self)
        point = self.plot.context_point
        ready = self.session is not None and self._job is None and point is not None
        near = self._near(*point) if point is not None else None
        menu.addAction("Add peak here", lambda: self.add_at(*point)).setEnabled(ready)
        menu.addAction("Remove this peak", lambda: self._remove_one(near)).setEnabled(
            ready and near is not None)
        menu.addSeparator()
        menu.addAction("Whole spectrum", self.plot.whole)
        menu.addSeparator()
        menu.addAction("Save image\u2026", lambda: self._image(True))
        menu.addAction("Copy image", lambda: self._image(False))
        return menu

    def _remove_one(self, ident: int) -> None:
        self.session.remove({ident})
        self._show_list()

    def _on_plot_menu(self, pos) -> None:                         # pragma: no cover
        self.plot.context_point = self.plot.data_point_at(pos)
        self.build_plot_menu().exec(self.plot.mapToGlobal(pos))

    # ------------------------------------------------- opening, drag and drop

    def _choose_folder(self) -> None:                             # pragma: no cover
        name = QFileDialog.getExistingDirectory(
            self, "Experiment (expno) or procno folder",
            str(self._last_dir or Path.home()))
        if name:
            self.load(name)

    def _choose_file(self) -> None:                               # pragma: no cover
        name, _ = QFileDialog.getOpenFileName(
            self, "Processed 2D or 3D spectrum", str(self._last_dir or Path.home()),
            "Spectra (*.ft2 *.ft3 *.ft *.16);;All files (*)")
        if name:
            self.load(name)

    def dragEnterEvent(self, event) -> None:                      # noqa: N802 (Qt)
        if event.mimeData().hasFormat(MIME_DATASET):
            event.acceptProposedAction()

    dragMoveEvent = dragEnterEvent                                # noqa: N815 (Qt)

    def dropEvent(self, event) -> None:                           # noqa: N802 (Qt)
        if self.handle_mime_data(event.mimeData()):
            event.acceptProposedAction()

    def handle_mime_data(self, mime) -> bool:
        """Load the first dropped experiment."""
        if not mime.hasFormat(MIME_DATASET):
            return False
        try:
            payload = json.loads(bytes(mime.data(MIME_DATASET)).decode("utf-8"))
            path = Path(payload[0]["path"])
        except (ValueError, TypeError, KeyError, IndexError):
            return False
        return self.load(path)

    def shutdown(self) -> None:
        """For the main window's close: no result may arrive after this."""
        self._closing = True
        self._stop_jobs()
