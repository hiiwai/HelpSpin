"""PP window: automatic peak picking of a 2D or 3D, corrected by hand.

Opening a spectrum reads and picks it at once on a worker thread: the map
appears as soon as it is read, the peaks a few seconds later. The cut-off, the
sign, the left-out range and every correction after that are instant, because
only the choice among the candidates changes (services/peak_picking.py).

A 3D is picked by the same code and shown as a table only.

Nothing is written next to the data unless the user saves a list there.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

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
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..core.dataset_index import data_dir
from ..domain.paths import dataset_name, split_procno
from ..domain.peak_list import (
    HAND,
    WRITERS,
    PeakList,
    PeakListError,
    Point,
    belongs,
    file_stem,
    match,
    to_dynamics,
)
from ..domain.peak_ranker import HIGHEST_CUT, LOWEST_CUT, USUAL_CUT
from ..domain.peaks import PeakError, noise_level
from ..infrastructure import artina_model, deep_picker
from ..infrastructure.peak_files import (
    READABLE,
    check_inside,
    foreign_list,
    lists_in,
    procno_folder,
    read_peak_list,
    save_for_bruker,
    series_in,
)
from ..infrastructure.peak_spectrum import PeakSpectrum, read_peak_spectrum
from ..services.checked_spectra import count_checked, save_checked
from ..services.peak_adapt import FURTHER, GONE, SHARED
from ..services.peak_picking import (
    ARTINA,
    DEEP,
    FROM_LIST,
    JUDGED,
    MR_AI,
    SIMPLE,
    Session,
    Settings,
    start,
    start_from,
)
from .adjustment_bar import AdjustmentBar
from .dataset_model import MIME_DATASET
from .save_list import SaveListDialog
from .spectrum_canvas import PeakMarks, SpectrumCanvas, Trace
from .tract_panel import _dspin

NO_DATA_HINT = (
    "No spectrum loaded. Select a processed 2D on the plot, or a 2D or 3D in the "
    "explorer, and press PP\u2026 on the toolbar, or use Open\u2026 here, or drag an "
    "experiment in from the explorer."
)
MOST_OFFERED = 30                # lists of the sample's folder in a menu
MAX_NUMBERS = 400                # more peak numbers in view than this is a smear

# Jobs are owned by Python, not by Qt; see tract_panel.py.
_LIVE_JOBS: set = set()


CUT_STEPS = 200
KEY = "Cmd" if sys.platform == "darwin" else "Ctrl"
HINT = ("Double-click: add a peak.  Click: select.  Delete: remove.  "
        f"{KEY} + drag a peak, or mp in the right-click menu: move it.  Wheel: "
        "contour height; with X zoom or Y zoom on, zoom (drag a box).  Full: everything.")
KEPT_SPECTRA, KEPT_BYTES = 8, 1_000_000_000


@dataclass
class _Opened:
    """A spectrum opened before, with its corrections, ready to come back."""

    spectrum: PeakSpectrum
    noise: float
    session: Session
    trace: Trace | None                # as drawn here, with its contour settings
    compared: PeakList | None
    controls: tuple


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


def _log_odds(p: float) -> float:
    return math.log(p / (1 - p))


_LOW, _HIGH = _log_odds(LOWEST_CUT), _log_odds(HIGHEST_CUT)


def from_slider(step: int) -> float:
    """Slider position -> score, even in log-odds: 0.01 to 0.02 is as large a
    step as 0.98 to 0.99, and weak spectra live at the low end."""
    return 1 / (1 + math.exp(-(_LOW + (_HIGH - _LOW) * step / CUT_STEPS)))


def to_slider(score: float) -> int:
    return round((_log_odds(score) - _LOW) / (_HIGH - _LOW) * CUT_STEPS)


class _PeakTable(QAbstractTableModel):
    """The peaks as rows; only the label can be typed."""

    labelled = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peaks = PeakList(())
        self.rows: list = []
        self.check: dict[int, str] = {}            # peak: why to look at it
        self._sort = (-1, Qt.AscendingOrder)

    def _values(self, p) -> list:
        ratio = p.height / self.peaks.noise if self.peaks.noise > 0 else math.nan
        # the direct dimension first, as peaks are read out: 8.25, 120.4
        return [p.ident, p.ppm[-1], *p.ppm[:-1], ratio, p.score,
                self._origin(p), p.label]

    def _origin(self, p) -> str:
        why = self.check.get(p.ident)
        if why:
            return f"check: {why}"
        return "by hand" if p.origin == HAND else p.origin

    def set_peaks(self, peaks: PeakList, check: dict[int, str] | None = None) -> None:
        self.beginResetModel()
        self.check = check or {}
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
            return (f"{value:.3f}" if column <= n or (column == n + 2 and value < 0.1)
                    else f"{value:.1f}" if column == n + 1 else f"{value:.2f}")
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

    spectrumChosen = Signal(object)     # path picked in the list, for the main window
    saved = Signal(object)              # the file the list was written to
    marksChanged = Signal()             # peaks, selection or labels shown changed
    hidden = Signal()
    mapShown = Signal(object)           # path: a map was put on the plot here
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
        self._last_point: Point | None = None      # of the series being saved
        self.spectrum: PeakSpectrum | None = None
        self.session: Session | None = None
        self.compared: PeakList | None = None
        self._noise = math.nan
        self._kept: dict[Path, _Opened] = {}       # oldest first
        self._plotted: dict[Path, str] = {}
        self._views: dict[Path, tuple | None] = {}     # range and contours here
        self._nuclei: tuple = ()
        self._job: _Job | None = None              # reading or picking
        self._closing = False
        self.error = ""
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

        self.which = QComboBox()
        self.which.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.which.setMinimumContentsLength(18)
        self.which.setToolTip(
            "The spectrum shown here: the 2D spectra on the plot and those opened in\n"
            "this window. Corrections are kept when you switch.")
        self.which.activated.connect(self._which_chosen)
        self.follow = QCheckBox("Follow main zoom")
        self.follow.setToolTip(
            "On: zoom and contours are the same here and in the main window.\n"
            "Off: each keeps its own, for example here zoomed in on one peak.\n"
            "The spectrum is the one selected in Loaded spectra either way.")

        self.method = QComboBox()
        self.method.addItem("MR-Ai (recommended)", MR_AI)
        self.method.addItem("ARTINA", ARTINA)
        self.method.addItem("DEEP Picker (2D, overlapped peaks)", DEEP)
        self.method.addItem("Everything above the noise", SIMPLE)
        self.method.setToolTip(
            "MR-Ai judges the shape of every candidate with the trained P3 networks\n"
            "and gives it a score. ARTINA (Klukowski 2022) judges every maximum with\n"
            "its own network, from the picture around it. DEEP Picker (Li 2021) looks\n"
            "along every row and column and also finds shoulders. The last choice\n"
            "takes every maximum.")
        self.btn_pick = QPushButton("Pick peaks")
        self.btn_pick.setToolTip("Pick this spectrum again from the beginning")
        self.btn_pick.clicked.connect(self._pick_or_stop)
        self.btn_from = QPushButton("Start from list\u2026")
        self.btn_from.setToolTip(
            "Instead of picking: go on with an existing list, for example that of the\n"
            "titration point before. Numbers and labels stay the same. Then use Adapt.")
        self.from_menu = QMenu(self.btn_from)
        self.from_menu.aboutToShow.connect(self._fill_from_menu)
        self.btn_from.setMenu(self.from_menu)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)

        self.cut = QSlider(Qt.Horizontal)
        self.cut.setRange(0, CUT_STEPS)
        self.cut.setValue(to_slider(USUAL_CUT))
        self.cut.setToolTip("Left: more peaks, also doubtful ones.\n"
                            "Right: only the surest peaks.\n"
                            "Moving it switches Auto off.")
        self.auto_cut = QCheckBox("Auto")
        self.auto_cut.setChecked(True)
        self.auto_cut.setToolTip("Find the least score from this spectrum's own scores.\n"
                                 "Tick it again to go back to that value.")
        self.cut_text = QLabel()
        self.cut_text.setMinimumWidth(40)
        row = QHBoxLayout()
        row.addWidget(self.cut, 1)
        row.addWidget(self.cut_text)
        row.addWidget(self.auto_cut)
        self.min_snr = _dspin(2, 10000, 5, 1, 1)
        self.min_snr.setToolTip("Peaks lower than this many times the noise are left out")
        self.btn_contours = QPushButton("From contours")
        self.btn_contours.setToolTip(
            "Leave out peaks lower than the lowest contour on the map: turn the wheel\n"
            "until the noise is gone, then press this. Turning the wheel later does\n"
            "not change the peaks.")
        self.btn_contours.clicked.connect(self.take_contour_height)
        height = QHBoxLayout()
        height.addWidget(self.min_snr, 1)
        height.addWidget(self.btn_contours)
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
        # macOS keeps fields at their smallest size otherwise: a tiny slider
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.addRow("Method", self.method)
        form.addRow("Least score", row)
        form.addRow("Height / noise", height)
        form.addRow("Sign", self.signs)
        form.addRow(out)
        begin = QHBoxLayout()
        begin.addWidget(self.btn_pick, 1)
        begin.addWidget(self.btn_from, 1)
        form.addRow(begin)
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
        self.btn_top = QPushButton("To top (np)")
        self.btn_top.setToolTip(
            "Move the selected peaks to the nearest highest point (lowest for a\n"
            "negative peak). Ctrl+A in the table selects all.")
        self.btn_top.clicked.connect(lambda: self.to_top(0))
        for w in (self.btn_top, self.btn_remove, self.btn_undo):
            edit.addWidget(w)
        for w in (self.btn_checked, self.btn_save, self.btn_compare):
            files.addWidget(w)

        self.btn_region, self.btn_adapt_chosen, self.btn_adapt_all = (
            QPushButton(text) for text in ("Region\u2026", "Selected", "All"))
        what = ("\nto the peak tops near them, all together: no two on one top.\n"
                "A peak with no top in reach stays. Doubtful ones are marked.\n"
                "Tops lower than Height / noise do not count.")
        beyond = (f"\nOne with no top so near looks up to {FURTHER:g} times as far,\n"
                  "and is marked when it went there.")
        self.btn_region.setToolTip("Drag a box on the map: moves the peaks in it"
                                   + what + beyond)
        self.btn_adapt_chosen.setToolTip("Moves the selected peaks" + what + beyond)
        self.btn_adapt_all.setToolTip("Moves every peak" + what)
        self.btn_region.clicked.connect(lambda: self.plot.want_peak_box(True))
        self.btn_adapt_chosen.clicked.connect(lambda: self.adapt(self.selected(), True))
        self.btn_adapt_all.clicked.connect(
            lambda: self.adapt({p.ident for p in self.model.rows}))
        self.reach = _dspin(0.01, 1.0, 0.1, 0.01, 2)
        self.reach.setSuffix(" ppm")
        self.reach.setToolTip(
            "How far a peak may move, in ppm of 1H. 15N counts 0.14 times and 13C 0.25\n"
            "times as much: 0.10 allows 0.7 ppm in 15N, or 0.4 ppm in 13C.")
        adapting = QHBoxLayout()
        for w in (QLabel("Adapt"), self.btn_region, self.btn_adapt_chosen,
                  self.btn_adapt_all, QLabel("up to"), self.reach):
            adapting.addWidget(w)
        self.btn_next = QPushButton()
        self.btn_next.setToolTip("Show the next peak that Adapt was not sure of")
        self.btn_next.clicked.connect(self.show_next_check)
        self.btn_right = QPushButton("Right as it is")
        self.btn_right.setToolTip("The selected peaks need no more checking")
        self.btn_right.clicked.connect(lambda: self.is_right(0))
        checking = QHBoxLayout()
        checking.addWidget(self.btn_next, 1)
        checking.addWidget(self.btn_right, 1)

        left = QWidget()
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("Spectrum"))
        top.addWidget(self.which, 1)
        top.addWidget(self.btn_open)
        side.addLayout(top)
        side.addWidget(self.follow)
        side.addWidget(pick)
        side.addWidget(self.table, 1)
        side.addLayout(adapting)
        side.addLayout(checking)
        side.addLayout(edit)
        side.addLayout(files)

        # The very canvas HelSpin's main window uses, so the wheel, the zoom
        # buttons, the boxes and the contours work as they do there.
        self.plot = SpectrumCanvas()
        self.plot.setAcceptDrops(False)            # a drop opens the spectrum here
        self.plot.peakClicked.connect(lambda _p, n, more: self.toggle(n, more))
        self.plot.peakWanted.connect(lambda _p, f1, f2: self.add_at_point(f1, f2))
        self.plot.peakUnwanted.connect(lambda _p, n: self.remove(n))
        self.plot.peakUndoWanted.connect(self.undo)
        self.plot.peakMoveWanted.connect(lambda _p, n, *at: self.move_to_point(n, *at))
        self.plot.peakTopWanted.connect(lambda _p, n: self.to_top(n))
        self.plot.peakMoving.connect(self.show_moving)
        self.plot.peakBoxWaiting.connect(self.show_box_waiting)
        self.plot.peakBoxDrawn.connect(lambda _p, inside: self.adapt(inside, True))
        self.plot.peaksRight.connect(lambda _p, n: self.is_right(n))
        self.plot.mapsDrawn.connect(self._show_map_settings)

        self.scale = _dspin(1e-6, 1e9, 1.0, 0.1, 3)
        self.scale.setToolTip("Contour height, as with the mouse wheel")
        self.levels = QSpinBox()
        self.levels.setRange(2, 60)
        self.factor = _dspin(1.01, 5.0, 1.3, 0.05, 2)
        self.base = _dspin(0.5, 50.0, 4.0, 0.5, 1)
        self.base.setToolTip("Lowest contour, as a multiple of the noise level")
        for box, act in ((self.scale, self.plot.set_y_scale),
                         (self.levels, self.plot.set_contour_levels),
                         (self.factor, self.plot.set_contour_factor),
                         (self.base, self.plot.set_contour_base_sigma)):
            box.valueChanged.connect(lambda v, act=act: act(0, v))
        self.numbers = QCheckBox("Numbers")
        self.numbers.setToolTip("Write each peak's label, or its number, beside it")
        self.scores = QCheckBox("Scores")
        self.scores.setToolTip("Write each peak's score beside it")
        self.doubtful = QCheckBox("Doubtful")
        self.doubtful.setChecked(True)
        self.doubtful.setToolTip(
            "Grey crosses: places that just missed the least score. They are not in\n"
            "the list; double-click one to add it.")
        for box in (self.numbers, self.scores, self.doubtful):
            box.toggled.connect(self._draw_peaks)
        bar = QHBoxLayout()
        for w in (QLabel("Y scale"), self.scale, QLabel("Contours"), self.levels,
                  QLabel("Factor"), self.factor, QLabel("Base \u03c3"), self.base,
                  self.numbers, self.scores, self.doubtful):
            bar.addWidget(w)
        bar.addStretch(1)
        self.hint = QLabel(HINT)
        self.hint.setStyleSheet("color: gray")
        self.hint.setWordWrap(True)
        self._adapt_told = False                   # it says what Adapt did
        drawn = QWidget()
        box = QVBoxLayout(drawn)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(bar)
        box.addWidget(self.plot, 1)
        box.addWidget(self.hint)

        self.range_bar = AdjustmentBar()
        self.range_bar.set_mode("2D")
        self.range_bar.rangeChanged.connect(self.plot.set_f2_range)
        self.range_bar.f1RangeChanged.connect(self.plot.set_f1_range)
        self.range_bar.fullRequested.connect(self.plot.full_range)
        self.range_bar.halfRequested.connect(self.plot.half_range)
        self.range_bar.zoomModeChanged.connect(self.plot.set_zoom_mode)
        self.range_bar.yZoomModeChanged.connect(self.plot.set_y_zoom_mode)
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
        whole_layout.addWidget(self.range_bar)

        self.cut.valueChanged.connect(self._cut_moved)
        self.auto_cut.toggled.connect(self._settings_changed)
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
        return self._job is not None

    def shows(self, path) -> bool:
        return self._path is not None and Path(path) == self._path and not self.error

    def has_unsaved(self) -> bool:
        return bool(self._unsaved())

    def _unsaved(self) -> list[str]:
        """Names of the spectra whose corrections are not in a file."""
        sessions = {p: o.session for p, o in self._kept.items()}
        if self.session is not None and self._path is not None:
            sessions[self._path] = self.session
        return [s.spectrum.name for s in sessions.values() if s.unsaved]

    def settings(self) -> Settings:
        out = ()
        if (self.leave_out.isChecked() and self.spectrum is not None
                and self._direct_is_proton()):
            out = ((self.spectrum.ndim - 1, self.out_from.value(), self.out_to.value()),)
        return Settings(self.method.currentData(),
                        None if self.auto_cut.isChecked()
                        else from_slider(self.cut.value()),
                        self.min_snr.value(), self.signs.currentData(), out)

    def _may_discard(self, what: str) -> bool:                    # pragma: no cover
        answer = QMessageBox.question(
            self, "PP", f"Your corrections are not saved in a file.\n{what}",
            QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        return answer == QMessageBox.Discard

    def confirm_close(self) -> bool:
        """For the main window's close: may unsaved corrections be lost?"""
        return not self.has_unsaved() or self._may_discard(
            f"Quit without saving {', '.join(self._unsaved())}?")

    # --------------------------------------------------------- read and pick

    def load(self, path, again: bool = False) -> None:
        """Show a spectrum: as it was left if it was open before, else read and
        pick it. ``again`` reads it from the disk in any case."""
        path = Path(path)
        if self._path is not None:
            self._views[self._path] = self.plot.map_state(self._path)
        self._keep_current()
        self._stop_jobs()
        if again:
            self._kept.pop(path, None)
        elif path in self._kept:
            self._bring_back(path)
            return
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
        self._fill_which()

    def _controls(self) -> tuple:
        return (self.method.currentIndex(), self.auto_cut.isChecked(), self.cut.value(),
                self.min_snr.value(),
                self.signs.currentIndex(), self.leave_out.isChecked(),
                self.out_from.value(), self.out_to.value())

    def _set_controls(self, values: tuple) -> None:
        """Without acting on them: the caller does."""
        widgets = (self.method, self.auto_cut, self.cut, self.min_snr, self.signs,
                   self.leave_out,
                   self.out_from, self.out_to)
        for widget, value in zip(widgets, values, strict=True):
            widget.blockSignals(True)
            if isinstance(widget, QComboBox):
                widget.setCurrentIndex(value)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(value)
            else:
                widget.setValue(value)
            widget.blockSignals(False)

    def _keep_current(self) -> None:
        if self.session is None or self.spectrum is None or self._path is None:
            return
        self._kept.pop(self._path, None)
        self._kept[self._path] = _Opened(self.spectrum, self._noise, self.session,
                                         self.plot.traces[0] if self.plot.traces
                                         else None, self.compared, self._controls())
        # Corrections are never dropped; of the rest only the latest stay.
        for path in [p for p, o in self._kept.items() if not o.session.unsaved]:
            size = sum(o.spectrum.data.nbytes for o in self._kept.values())
            if path == self._path or (len(self._kept) <= KEPT_SPECTRA
                                      and size <= KEPT_BYTES):
                break
            del self._kept[path]

    def _bring_back(self, path: Path) -> None:
        was = self._kept[path]
        self._path, self._last_dir, self.error = path, path.parent, ""
        self.spectrum, self._noise = was.spectrum, was.noise
        self.session, self.compared = was.session, was.compared
        self._nuclei = tuple(a.nucleus for a in was.spectrum.axes)
        self._set_controls(was.controls)
        self._show_spectrum(was.trace)
        self._show_list()
        self._fill_which()

    def set_plotted(self, spectra: dict[Path, str]) -> None:
        """The 2D spectra on HelSpin's plot, offered in the list."""
        if spectra != self._plotted:
            self._plotted = dict(spectra)
            self._fill_which()
            self._sync()

    def _fill_which(self) -> None:
        names = dict(self._plotted)
        for path, was in self._kept.items():
            names.setdefault(path, was.spectrum.name)
        if self._path is not None:
            names.setdefault(self._path, self._path.name if self._path.suffix
                             else dataset_name(self._path))
        self.which.blockSignals(True)
        self.which.clear()
        for path, name in names.items():
            self.which.addItem(name, str(path))
        self.which.setCurrentIndex(
            self.which.findData(str(self._path)) if self._path is not None else -1)
        self.which.setEnabled(bool(names))
        self.which.blockSignals(False)

    def _which_chosen(self, index: int) -> None:
        path = Path(self.which.itemData(index))
        if path != self._path:
            self.load(path)
            self.spectrumChosen.emit(path)

    def _direct_is_proton(self) -> bool:
        """Water is in the way only there. An unnamed axis may be 1H."""
        return self.spectrum is None or self.spectrum.axes[-1].nucleus in ("1H", "")

    def pick(self) -> None:
        """Pick the loaded spectrum from the beginning."""
        if self.spectrum is None or self._closing:
            return
        if self._lacks_model():
            self._get_model()
            return
        if not self._may_restart():
            return
        spectrum, settings = self.spectrum, self.settings()
        self.error = ""

        def work(report):
            weights = (artina_model.load(self.model_folder())
                       if settings.method == ARTINA else None)
            found = (deep_picker.find(self.program_folder(), spectrum,
                                      settings.min_snr, report)
                     if settings.method == DEEP else None)
            return start(spectrum, settings, progress=report, artina=weights,
                         deep=found)
        self._start(work, self._on_picked)
        self.summary.setText(f"{spectrum.name}: picking\u2026")

    # ------------------------------------- what HelSpin may not bring along

    @staticmethod
    def model_folder() -> Path:
        return data_dir() / "models"

    @staticmethod
    def program_folder() -> Path:
        return data_dir() / "programs"

    def _ask_for_model(self, method: str) -> str:                 # pragma: no cover
        """"download", "file" or ""."""
        title, text, more, yes = {
            ARTINA: ("ARTINA", "ARTINA needs its trained model once.",
                     "HelSpin may not include it. It comes from its authors at "
                     "nmrtist.org, who allow non-commercial use; please cite Klukowski "
                     "et al., Nat. Commun. 13, 6151 (2022).\n\n"
                     "Download fetches about 20 MB. Choose file takes "
                     "ARTINA_peak_picking.zip or fold_1.h5 from it, if you already "
                     "have one.", "Download"),
            DEEP: ("DEEP Picker", "DEEP Picker has to be installed once.",
                   "It is a separate program under GPL 3.0. Install fetches its source "
                   "code from its authors (github.com/lidawei1975/deep) and the Eigen "
                   "library from gitlab.com, 16 MB in all, and compiles it on this "
                   "computer, which takes about a minute. On a Mac this needs Apple's "
                   "command line tools. Please cite Li et al., Nat. Commun. 12, 5229 "
                   "(2021).\n\n"
                   "Choose file takes a deep_picker program you already have.",
                   "Install"),
        }[method]
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setInformativeText(more)
        get = box.addButton(yes, QMessageBox.AcceptRole)
        choose = box.addButton("Choose file\u2026", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return {get: "download", choose: "file"}.get(box.clickedButton(), "")

    def _choose_model_file(self, method: str) -> str:             # pragma: no cover
        title, kind = {ARTINA: ("ARTINA's trained model", "ARTINA model (*.zip *.h5)"),
                       DEEP: ("The deep_picker program", "All files (*)")}[method]
        return QFileDialog.getOpenFileName(
            self, title, str(self._last_dir or Path.home()), kind)[0]

    def _lacks_model(self) -> bool:
        method = self.method.currentData()
        if method == ARTINA:
            return not artina_model.installed(self.model_folder())
        # on a 3D it only says that it cannot; nothing to install for that
        return (method == DEEP and not deep_picker.installed(self.program_folder())
                and (self.spectrum is None or self.spectrum.ndim == 2))

    def _get_model(self) -> None:
        """Ask for what the method needs and fetch it, then pick. Given up: the
        method goes back to what it was."""
        method = self.method.currentData()
        how = self._ask_for_model(method)
        source = self._choose_model_file(method) if how == "file" else ""
        if method == ARTINA:
            name, folder = "ARTINA's model", self.model_folder()
            fetch, take = artina_model.download, artina_model.install_file
        else:
            name, folder = "DEEP Picker", self.program_folder()
            fetch, take = deep_picker.install, deep_picker.install_file
        if how == "download":
            self._start(lambda report: fetch(folder, report), lambda _file: self.pick())
            self.summary.setText(f"Installing {name}\u2026")
            return
        if source:
            self._start(lambda _report: take(folder, source), lambda _file: self.pick())
            self.summary.setText(f"Reading {name}\u2026")
            return
        self._do_without_model()
        if self.session is None and self.spectrum is not None:
            self.pick()
        self._sync()

    def _do_without_model(self) -> None:
        self.method.blockSignals(True)
        self.method.setCurrentIndex(self.method.findData(
            self.session.method if self.session is not None
            and self.session.method != FROM_LIST else MR_AI))
        self.method.blockSignals(False)

    def _may_restart(self) -> bool:
        return (self.session is None or not self.session.unsaved
                or self._may_discard("Pick again from the beginning?"))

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
        if self._job is not None:
            self._job.cancelled = True
        self._job = None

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
        if self._lacks_model():                       # it was being fetched
            self._do_without_model()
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
        nuclei = tuple(a.nucleus for a in self.spectrum.axes)
        if self._nuclei and nuclei != self._nuclei:
            # What suited one kind of spectrum says nothing about another; the
            # same kind (a titration) keeps its settings.
            self._set_controls((self.method.currentIndex(), True, self.cut.value(), 5.0,
                                0, False, self.out_from.value(), self.out_to.value()))
        else:
            # the least score, though, is found anew for every spectrum
            self._set_controls((self._controls()[0], True, *self._controls()[2:]))
        self._nuclei = nuclei
        self._show_spectrum()
        self.pick()

    def _show_spectrum(self, trace: Trace | None = None) -> None:
        """Draw the spectrum: as on HelSpin's plot when it is there, else as it
        was drawn here before, else with the usual settings."""
        if self.spectrum.ndim == 2:
            indirect, direct = self.spectrum.axes
            path = self._path
            self.plot.show_only(trace or Trace(
                path=path, label=self.spectrum.name, ppm=np.empty(0),
                intensity=np.empty(0), color="#000000", is_2d=True,
                matrix=self.spectrum.data, ppm_f1=indirect.ppm(np.arange(indirect.size)),
                ppm_f2=direct.ppm(np.arange(direct.size))))
            self.mapShown.emit(path)
            before = self._views.get(path)
            if before is not None and not self.follow.isChecked():
                self.plot.take_map_state(path, before)       # as it was left here
            self.pages.setCurrentIndex(1)
        else:
            size = " \u00d7 ".join(map(str, self.spectrum.data.shape))
            self.message.setText(
                f"{self.spectrum.name} is a 3D ({size} points).\n\n"
                "It is picked without being drawn; the peaks are in the table.")
            self.pages.setCurrentIndex(0)

    def _on_picked(self, session: Session) -> None:
        self.session = session
        self._show_list()

    def _pick_or_stop(self) -> None:
        if self._job is not None and self.spectrum is not None:
            self._job.cancelled = True
        elif self._path is not None and self._job is None and self._may_restart():
            if self.session is not None:
                self.session.unsaved = False
            self.load(self._path, again=True)      # it may have been reprocessed

    # ------------------------------------------------- start from a peak list

    def _fill_from_menu(self) -> None:
        self.from_menu.clear()
        for path, was in self._kept.items():
            if path != self._path and was.spectrum.ndim == self.spectrum.ndim:
                count = len(was.session.peaks().peaks)
                self.from_menu.addAction(
                    f"{was.spectrum.name} as it is here ({count} peaks)",
                    lambda path=path: self.start_from(path))
        self.from_menu.addSeparator()
        folder = split_procno(self._path)[0].parent
        for file in lists_in(folder)[:MOST_OFFERED]:
            self.from_menu.addAction(file.name, lambda file=file: self.start_from(file))
        self.from_menu.addSeparator()
        self.from_menu.addAction("Another file\u2026", self._choose_list)

    def _choose_list(self) -> None:                               # pragma: no cover
        name, _ = QFileDialog.getOpenFileName(
            self, "Peak list to start from",
            str(self._last_dir or Path.home()), READABLE)
        if name:
            self.start_from(Path(name))

    def start_from(self, source: Path) -> None:
        """Go on with the peaks of a saved list, or of a spectrum open here."""
        if self.spectrum is None or self._closing or not self._may_restart():
            return
        spectrum, settings, path = self.spectrum, self.settings(), self._path
        other = self._kept.get(source) if source != path else None
        taken = other.session.peaks() if other is not None else None
        self.error = ""

        def work(_report):
            peaks = taken
            try:
                if peaks is None:
                    peaks = read_peak_list(source, spectrum.axes)
                    check_inside(peaks, spectrum.axes, source.name)
                session = start_from(spectrum, peaks, settings)
            except PeakListError as exc:
                raise PeakError(str(exc)) from exc
            own = taken is None and belongs(source.stem, peaks.spectrum, path)
            if own:
                session.point = peaks.point
            return session, None if own else peaks.point
        self._start(work, self._on_started_from)
        self.summary.setText(f"{spectrum.name}: reading the list\u2026")

    def _on_started_from(self, result) -> None:
        session, before = result
        if before is not None:
            self._last_point = before              # the next one is suggested at Save
        self._on_picked(session)

    # ------------------------------------------------------------ the choice

    def _settings_changed(self, *_args) -> None:
        if self.session is not None:
            now = self.settings()
            now.method = self.session.method
            self.session.settings = now
        self._show_list()

    def take_contour_height(self) -> None:
        """Height / noise becomes that of the lowest contour on the map."""
        if (self.spectrum is None or self.spectrum.ndim != 2 or not self.plot.traces
                or not self._noise > 0):
            return
        level = self.plot.lowest_contour(self.plot.traces[0])
        if level is not None:
            # by height, not by Base sigma: the plot estimates the noise in its
            # own way. Rounded up, so that no peak below the contour stays.
            self.min_snr.setValue(math.ceil(10 * level / self._noise - 1e-6) / 10)

    def _cut_moved(self, *_args) -> None:
        self.auto_cut.blockSignals(True)
        self.auto_cut.setChecked(False)
        self.auto_cut.blockSignals(False)
        self._settings_changed()

    def _method_changed(self, *_args) -> None:
        reading = self._job is not None and self.spectrum is None
        if not reading and self._lacks_model():       # picks once it has it
            self._get_model()
            return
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
        if self._adapt_told:                       # true no longer
            self.show_box_waiting(False)
        chosen = self.selected()
        peaks = self.session.peaks() if self.session is not None else PeakList(())
        self.table.selectionModel().blockSignals(True)
        self.model.set_peaks(peaks, self.session.check if self.session else None)
        self.select(chosen)
        self.table.selectionModel().blockSignals(False)
        self._draw_peaks()
        self._sync()
        self.changed.emit()

    def _draw_peaks(self, *_args) -> None:
        if self.spectrum is not None and self.spectrum.ndim == 2:
            self.plot.set_peak_marks(self._path, self.marks())
            self.plot.set_peak_target(self._path)
        self.marksChanged.emit()

    def _show_map_settings(self) -> None:
        """The boxes around the map show what the map shows."""
        if not self.plot.traces:
            return
        trace = self.plot.traces[0]
        for box, value in ((self.scale, trace.y_scale),
                           (self.levels, trace.contour_levels),
                           (self.factor, trace.contour_factor),
                           (self.base, trace.contour_base_sigma)):
            if not box.hasFocus() or box.value() != value:
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
        view = self.plot.map_view()
        if view is not None:
            self.range_bar.set_range(*view[0])
            self.range_bar.set_f1_range(*view[1])

    def marks(self) -> PeakMarks | None:
        """The peaks as HelSpin's own plot draws them."""
        if self.session is None or self.spectrum is None or self.spectrum.ndim != 2:
            return None
        found, chosen = self.model.peaks.peaks, self.selected()
        ppm = np.array([p.ppm for p in found], dtype=float).reshape(-1, 2)
        points = np.column_stack([a.point(ppm[:, d])
                                  for d, a in enumerate(self.spectrum.axes)])
        other = None
        if self.compared is not None:
            ppm = np.array([p.ppm for p in self.compared.peaks], dtype=float)
            other = np.column_stack([a.point(ppm[:, d])
                                     for d, a in enumerate(self.spectrum.axes)])
        few = len(found) <= MAX_NUMBERS
        named, scored = self.numbers.isChecked() and few, self.scores.isChecked() and few

        def beside(p) -> str:
            return " ".join([(p.label or str(p.ident))] * named
                            + [f"{p.score:.2f}"] * (scored and math.isfinite(p.score)))
        maybe = self.session.doubtful() if self.doubtful.isChecked() else []
        return PeakMarks(points, [p.ident for p in found],
                         np.array([p.origin == HAND for p in found], dtype=bool),
                         np.array([p.ident in chosen for p in found], dtype=bool),
                         [beside(p) for p in found], other, [p.ppm for p in found],
                         self.session.candidates.points[maybe] if len(maybe) else None,
                         [f"{self.session.scores[i]:.2f}" if scored else ""
                          for i in maybe],
                         np.array([p.ident in self.session.check for p in found],
                                  dtype=bool))

    def add_at_point(self, f1: float, f2: float) -> None:
        """Add a peak where HelSpin's plot was clicked."""
        if self.spectrum is not None and self.spectrum.ndim == 2:
            indirect, direct = self.spectrum.axes
            self.add_at(float(direct.ppm(f2)), float(indirect.ppm(f1)))

    def move_to_point(self, ident: int, f1: float, f2: float) -> None:
        if (self.session is not None and self._job is None
                and any(p.ident == ident for p in self.model.rows)):
            indirect, direct = self.spectrum.axes
            self.session.move(ident, (float(indirect.ppm(f1)), float(direct.ppm(f2))))
            self._show_list()
            self.select({ident})

    def to_top(self, ident: int) -> None:
        """np, for one peak or for the selected ones (0)."""
        chosen = {ident} if ident else self.selected()
        if self.session is None or self._job is not None or not chosen:
            return
        moved = self.session.to_top(chosen)
        before = self.selected() | chosen
        self._show_list()
        self.select(before)
        self.hint.setText(f"{len(moved)} of {len(chosen)} moved to the nearest top; the "
                          "others are on one or have none free nearby."
                          if len(moved) < len(chosen) else HINT)

    def adapt(self, idents, further: bool = False) -> None:
        """Put these peaks on the tops near them, as one step.

        ``further``: they were pointed at, not simply all of them.
        """
        if self.session is None or self._job is not None:
            return
        idents = set(idents)
        if not idents:
            self.hint.setText("No peak there to adapt.")
            return
        try:
            count = self.session.adapt(idents, self.reach.value(), further)
        except PeakError as exc:
            self.hint.setText(str(exc))
            return
        self._show_list()
        self.select(())
        text = (f"Adapted {len(idents)}: {count['moved']} moved, {count['check']} to "
                "check (violet diamonds). Undo takes it all back.")
        check = self.session.check
        stay = [i for i in sorted(idents & check.keys())
                if check[i].startswith((GONE, SHARED))]
        if stay:
            # said so that it is seen: nothing moving looks like a fault
            who = (f"Peak {stay[0]} stays: {check[stay[0]]}." if len(stay) == 1 else
                   f"{len(stay)} peaks stay: no free top in reach.")
            text = f"{who} Raise \u201cup to\u201d, or move by hand.  {text}"
        self._adapt_told = True
        self.hint.setText(text)
        self.hint.setStyleSheet("color: #B25000; font-weight: bold" if stay
                                else "color: gray")

    def is_right(self, ident: int) -> None:
        """One peak, or the selected ones for 0, needs no more checking."""
        if self.session is not None:
            self.session.looked_at({ident} if ident else self.selected())
            self._show_list()

    def show_next_check(self) -> None:
        """Select the next marked peak, and bring it into view."""
        if self.session is None or not self.session.check:
            return
        marked, now = sorted(self.session.check), max(self.selected(), default=0)
        ident = next((i for i in marked if i > now), marked[0])
        self.select({ident})
        self._go_to(next(p for p in self.model.rows if p.ident == ident))

    def show_box_waiting(self, on: bool) -> None:
        self._adapt_told = False
        self.hint.setText("Drag a box around the peaks to adapt.  Esc: not now."
                          if on else HINT)
        self.hint.setStyleSheet("color: #B25000; font-weight: bold" if on
                                else "color: gray")

    def show_moving(self, ident: int) -> None:
        self.hint.setText(f"Click where peak {ident} belongs.  Esc: leave it where it is."
                          if ident else HINT)
        self.hint.setStyleSheet("color: #B25000; font-weight: bold" if ident
                                else "color: gray")

    def toggle(self, ident: int, more: bool) -> None:
        """A click: ``ident`` 0 is beside every peak."""
        before = self.selected() if more else set()
        self.select(before ^ {ident} if ident else before)

    def remove(self, ident: int) -> None:
        """One peak, or the selected ones for 0."""
        if ident:
            self._remove_one(ident)
        else:
            self.remove_selected()

    def _selection_changed(self, *_args) -> None:
        self._draw_peaks()
        self._sync()

    def _sync(self) -> None:
        """Buttons and the lines of text, from the state."""
        s, working = self.session, self._job is not None
        picking = working and self.spectrum is not None
        value = from_slider(self.cut.value())
        if s is not None and s.method in JUDGED and s.settings.cut is None:
            value = s.cut
            self.cut.blockSignals(True)
            self.cut.setValue(to_slider(value))
            self.cut.blockSignals(False)
        self.cut_text.setText(f"{value:.2f}" if value >= 0.1 else f"{value:.3f}")
        for w in (self.cut, self.auto_cut):
            w.setEnabled(self.method.currentData() in JUDGED)
        self.btn_contours.setEnabled(self.spectrum is not None
                                     and self.spectrum.ndim == 2)
        self.btn_pick.setText("Stop" if picking else "Pick peaks")
        self.btn_pick.setEnabled(self.spectrum is not None
                                 or (self._path is not None and not working))
        self.range_bar.set_enabled_for_figure(
            self.spectrum is not None and self.spectrum.ndim == 2)
        proton = self._direct_is_proton()
        for w in (self.leave_out, self.out_from, self.out_to):
            w.setEnabled(proton)
        self.progress.setVisible(picking)
        self.btn_remove.setEnabled(s is not None and bool(self.selected()))
        self.btn_top.setEnabled(s is not None and bool(self.selected()))
        ready = s is not None and not working and bool(self.model.rows)
        self.btn_region.setEnabled(ready and s.spectrum.ndim == 2)
        self.btn_adapt_all.setEnabled(ready)
        self.btn_adapt_chosen.setEnabled(ready and bool(self.selected()))
        self.btn_from.setEnabled(self.spectrum is not None)
        marked = len(s.check) if s is not None else 0
        for w in (self.btn_next, self.btn_right):
            w.setVisible(bool(marked))
        self.btn_next.setText(f"Next to check ({marked})")
        self.btn_right.setEnabled(bool(marked and self.selected() & s.check.keys()))
        self.btn_undo.setEnabled(s is not None and s.can_undo)
        self.btn_save.setEnabled(s is not None and bool(self.model.rows))
        self.btn_compare.setEnabled(s is not None)
        # lists of a plotted spectrum are compared on the plot, in Peak lists
        self.btn_compare.setVisible(self.compared is not None
                                    or self._path not in self._plotted)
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
            if s.settings.min_snr < s.floor and s.method != FROM_LIST:
                notes.append(f"Peaks lower than {s.floor:g} times the noise were not "
                             "looked for. Press Pick peaks to search lower."
                             if s.method != MR_AI else
                             f"MR-Ai looks only at heights above {s.floor:g} times "
                             "the noise.")
            if s.method == FROM_LIST:
                notes.append("From a peak list, not picked here. Adapt moves its peaks "
                             "to the tops of this spectrum; Pick peaks starts over.")
            elif s.left_out:
                notes.append(f"ARTINA judged the {len(s.candidates.at)} strongest "
                             f"maxima; {s.left_out} weaker ones were left out.")
            if s.method == ARTINA and s.spectrum.ndim == 2:
                notes.append("On 2D test spectra MR-Ai was more accurate than ARTINA.")
            if s.method == DEEP:
                notes.append("DEEP Picker finds overlapped peaks well but also takes "
                             "noise: check the weak peaks.")
            if (s.method == MR_AI and s.spectrum.ndim == 2
                    and {a.nucleus for a in s.spectrum.axes} - {""} != {"15N", "1H"}):
                notes.append("MR-Ai scores were checked only on 1H-15N 2D spectra; "
                             "here, check the peaks by eye.")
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

    def _go_to_row(self, index: QModelIndex) -> None:
        """Double-click on a row: centre the map on the peak, zoomed in."""
        if (self.spectrum is None or self.spectrum.ndim != 2
                or index.column() == self.model.columnCount() - 1):
            return
        self._go_to(self.model.rows[index.row()])

    def _go_to(self, peak) -> None:
        if self.spectrum is None or self.spectrum.ndim != 2:
            return
        view, wide = self.plot.map_view(), (self.plot.f2_bounds(), self.plot.f1_bounds())
        new = []
        for centre, (a, b), (high, low) in zip(reversed(peak.ppm), view, wide,
                                               strict=True):
            half = min(abs(a - b), (high - low) / 5) / 2
            new.append((centre + half, centre - half))
        self.plot.set_map_view(*new)

    # ---------------------------------------------------------------- saving

    def _stem(self) -> str:
        name = self.spectrum.name if self.spectrum is not None else "peaks"
        return file_stem(name) or "peaks"

    def save_list(self, path, kind: str | None = None) -> Path:
        """Write the shown peaks; the format follows the suffix, or ``kind``."""
        if self.session is None:
            raise PeakListError("nothing is picked yet")
        path = Path(path)
        by_suffix = {suffix: write for suffix, write in WRITERS.values()}
        write = by_suffix.get(path.suffix.lower())
        if kind in WRITERS and WRITERS[kind][0] == path.suffix.lower():
            write = WRITERS[kind][1]               # two kinds end in .xml
        elif write is None:
            suffix, write = WRITERS[kind or next(iter(WRITERS))]
            path = path.with_name(path.name + suffix)
        try:
            path.write_text(write(self.session.peaks()), encoding="utf-8")
        except OSError as exc:
            raise PeakListError(f"could not write {path}: {exc}") from exc
        self.session.unsaved = False
        self._last_dir = path.parent
        self._last_point = self.session.point or self._last_point
        self.saved.emit(path)
        return path

    def save_dialog(self) -> SaveListDialog:
        """With this spectrum's point, or the next one of the series."""
        own, last = (series_in(self._last_dir, self._path) if self._last_dir
                     else (None, None))
        own = self.session.point or own
        if self._last_point and (not last or self._last_point.number > last.number):
            last = self._last_point             # saved in another sample's folder
        suggested = own or Point(last.number + 1 if last else 1, None,
                                 last.protein if last else None, self.spectrum.kelvin)
        return SaveListDialog(self._stem(), suggested, bool(own or last), self,
                              procno_folder(self._path) is not None)

    def _save_list(self) -> None:                                 # pragma: no cover
        ask = self.save_dialog()
        if not ask.exec():
            return
        if ask.for_bruker:
            there = foreign_list(self._path)
            if there and QMessageBox.question(
                    self, "Peaks", f"{there}\n\nalready holds a peak list that is not "
                    "HelSpin's. Put this one in its place? The old one stays there "
                    "under another name.") != QMessageBox.Yes:
                return
            self.session.point = ask.point()
            try:
                self.save_for_bruker()
            except PeakListError as exc:
                QMessageBox.warning(self, "Peaks", str(exc))
            return
        name, kind = QFileDialog.getSaveFileName(
            self, "Save peak list",
            str((self._last_dir or Path.home()) / ask.name()), ";;".join(WRITERS))
        if not name:
            return
        self.session.point = ask.point()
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
        self.note.setText(f"Saved {written}" + self._still_to_check() + (
            ". Sparky lists have no place for number, concentrations and temperature."
            if self.session.point and written.suffix == ".list" else ""))

    def _still_to_check(self) -> str:
        n = len(self.session.check)
        return (f". {n} peak{'s are' if n > 1 else ' is'} still marked to check; the "
                "file does not say which") if n else ""

    def save_for_bruker(self) -> Path:
        """peaklist.xml in the spectrum's folder, for Dynamics Center."""
        peaks = self.session.peaks()
        file, kept = save_for_bruker(self._path, to_dynamics(peaks))
        self.session.unsaved = False
        named = sum(bool(p.label) for p in peaks.peaks)
        text = f"Saved {file} for Dynamics Center and TopSpin" + self._still_to_check()
        if kept is not None:
            text += f". The list that was there is now {kept.name}"
        if named < len(peaks.peaks):
            text += (f". {len(peaks.peaks) - named} peaks have no label; Dynamics Center "
                     "needs one with the residue, such as G10")
        self.note.setVisible(True)
        self.note.setText(text + ".")
        return file

    def compare(self, path) -> None:
        """Show another list of this spectrum beside the picked peaks."""
        if self.spectrum is None:
            raise PeakListError("open the spectrum first")
        self.compared = read_peak_list(path, self.spectrum.axes)
        self.compared.spectrum = Path(path).name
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
            READABLE)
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

    # ------------------------------------------------------------------ the map

    def _remove_one(self, ident: int) -> None:
        self.session.remove({ident})
        self._show_list()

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
        self.load(path)
        return True

    def hideEvent(self, event) -> None:                         # noqa: N802 (Qt)
        super().hideEvent(event)
        if not event.spontaneous():                # closed, not minimised
            self.hidden.emit()

    def shutdown(self) -> None:
        """For the main window's close: no result may arrive after this."""
        self._closing = True
        self._stop_jobs()
