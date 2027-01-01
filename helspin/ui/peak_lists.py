"""Peak lists on HelSpin's own plot: several at once, each in its own colour.

The PP window is where one list is made and corrected; here lists are looked
at and compared. Each method picked in PP has a row per spectrum, which follows
PP while that list is open in it. Saved lists of a plotted spectrum are found
by themselves, others are added; what was chosen for them is remembered.

Imported with the first 2D, not at start-up.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.dataset_index import data_dir
from ..domain.peak_list import PeakList, PeakListError, file_stem, match
from ..domain.peaks import PeakError
from ..infrastructure.peak_files import (
    READABLE,
    SUFFIXES,
    ListMemory,
    check_inside,
    read_peak_list,
    saved_lists,
)
from ..infrastructure.peak_spectrum import PpmAxis
from .spectrum_canvas import PeakLayer

# Colour and mark both differ, so that lists that agree can be seen on one peak.
STYLES = (("#D62728", "+"), ("#1F77B4", "o"), ("#2CA02C", "s"), ("#9467BD", "D"),
          ("#E67E00", "^"), ("#0097A7", "x"), ("#8C564B", "v"))
WIDTHS = {"1H": 0.03, "15N": 0.3, "13C": 0.3}   # ppm, where PP has not measured them
MAX_NAMES = 400
HINT = "PP\u2026 picks one; Add\u2026 reads a saved one."


@dataclass
class ShownList:
    spectrum: Path
    source: str                            # a PP method's name, or the file
    name: str
    peaks: PeakList
    points: np.ndarray                     # (n, 2), fractional points
    colour: str
    marker: str
    widths: tuple[float, ...] | None = None        # a peak's, in ppm
    visible: bool = True
    file: Path | None = None


class _Search(QRunnable):
    def __init__(self, panel: PeakListsPanel, path: Path, shape, known):
        super().__init__()
        self._panel, self._args = panel, (path, shape, known)

    def run(self) -> None:
        try:
            found = saved_lists(*self._args)
        except (PeakError, OSError):
            return                         # no axes, no lists: Add\u2026 says why
        with contextlib.suppress(RuntimeError):        # the window is gone
            self._panel.searched.emit(self._args[0], found)


def _points(peaks: PeakList, axes) -> np.ndarray:
    ppm = np.array([p.ppm for p in peaks.peaks], dtype=float).reshape(-1, len(axes))
    return np.column_stack([a.point(ppm[:, d]) for d, a in enumerate(axes)])


def _icon(colour: str, marker: str) -> QIcon:
    """The mark as the plot draws it."""
    picture = QPixmap(28, 28)
    picture.setDevicePixelRatio(2)
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor(colour), 1.6))
    shapes = {"s": ((3, 3), (11, 3), (11, 11), (3, 11)),
              "D": ((7, 2), (12, 7), (7, 12), (2, 7)),
              "^": ((7, 2), (12, 11), (2, 11)), "v": ((7, 12), (12, 3), (2, 3))}
    lines = {"+": ((7, 2, 7, 12), (2, 7, 12, 7)), "x": ((3, 3, 11, 11), (3, 11, 11, 3))}
    if marker in shapes:
        painter.drawPolygon(QPolygonF([QPointF(*p) for p in shapes[marker]]))
    elif marker in lines:
        for a, b, c, d in lines[marker]:
            painter.drawLine(QPointF(a, b), QPointF(c, d))
    else:
        painter.drawEllipse(QPointF(7, 7), 4.5, 4.5)
    painter.end()
    return QIcon(picture)


class PeakListsPanel(QWidget):
    """Which peak lists the plot shows, and how two of them agree."""

    changed = Signal()                     # what the plot shows is different now
    searched = Signal(object, object)      # path, (axes, [(file, list), ...])

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lists: list[ShownList] = []
        self.editing: ShownList | None = None      # the one open in PP
        self._plotted: dict[Path, str] = {}
        self._rows: list[ShownList] = []           # as shown: of plotted spectra
        self._filling = False
        # (path, axes) of the spectrum a file belongs to; the main window knows
        self.target: Callable[[], tuple[Path, tuple[PpmAxis, ...]]] | None = None
        self.shape_of: Callable[[Path], tuple[int, ...] | None] = lambda _path: None
        self._last_dir: Path | None = None
        self.memory = ListMemory(data_dir() / "peak-lists.json")
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self.searched.connect(self._on_searched)

        self.view = QListWidget()
        self.view.setTextElideMode(Qt.ElideMiddle)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setMinimumHeight(60)
        self.view.itemChanged.connect(self._ticked)
        self.view.itemSelectionChanged.connect(self._sync)
        self.numbers = QCheckBox("Numbers")
        self.numbers.setToolTip("Write each peak's label, or its number, on the plot")
        self.numbers.toggled.connect(lambda _on: self.changed.emit())
        self.btn_add = QPushButton("Add\u2026")
        self.btn_add.setToolTip(
            "Show a saved list (.peaks or HelSpin .json) on the spectrum selected\n"
            "in Loaded spectra")
        self.btn_add.clicked.connect(self._choose_files)
        self.btn_colour = QPushButton("Colour")
        self.btn_colour.clicked.connect(self._choose_colour)
        self.btn_remove = QPushButton("Remove")
        self.btn_remove.setToolTip(
            "Take the selected lists off this panel. The files stay;\n"
            "Add\u2026 brings one back.")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.note = QLabel(HINT)
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray")
        self.note.setMinimumHeight(2 * self.note.fontMetrics().lineSpacing() + 2)

        top, buttons = QHBoxLayout(), QHBoxLayout()
        top.addWidget(QLabel("Peak lists"), 1)
        top.addWidget(self.numbers)
        buttons.setSpacing(4)
        for button in (self.btn_add, self.btn_colour, self.btn_remove):
            button.setMinimumWidth(0)
            buttons.addWidget(button, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.note)
        layout.addLayout(buttons)
        self._sync()

    # ----------------------------------------------------------------- lists

    def put(self, spectrum: Path, source: str, name: str, peaks: PeakList, axes,
            widths=None) -> ShownList:
        """Show a list, or bring the one with this source up to date."""
        found = self._put(spectrum, source, name, peaks, axes, widths)
        self._fill()
        return found

    def _put(self, spectrum, source, name, peaks, axes, widths=None) -> ShownList:
        for found in self.lists:
            if (found.spectrum, found.source) == (spectrum, source):
                found.peaks, found.points = peaks, _points(peaks, axes)
                found.widths = widths or found.widths
                break
        else:
            used = {(x.colour, x.marker) for x in self.lists}
            style = next((s for s in STYLES if s not in used),
                         STYLES[len(self.lists) % len(STYLES)])
            found = ShownList(spectrum, source, name, peaks, _points(peaks, axes),
                              *style, widths)
            self.lists.append(found)
        return found

    def _put_file(self, spectrum: Path, file: Path, peaks: PeakList, axes) -> ShownList:
        found = self._put(spectrum, str(file), file.stem, peaks, axes)
        found.file = file
        found.colour = self.memory.of(file).get("colour", found.colour)
        return found

    # ----------------------------------------------------------- saved lists

    def search(self, path: Path) -> None:
        """Look for the saved lists of a plotted spectrum, off the GUI thread."""
        shape = self.shape_of(path)
        if shape is not None:
            self._pool.start(_Search(self, path, shape, self.memory.files_of(path)))

    def search_again(self) -> None:
        for path in self._plotted:
            self.search(path)

    def searching(self) -> bool:
        return self._pool.activeThreadCount() > 0

    def _on_searched(self, path: Path, result) -> None:
        if path not in self._plotted:
            return
        axes, files = result
        for file, peaks in files:                                # newest first
            known = self.memory.of(file)
            if known.get("removed"):
                continue
            new = not any(x.file == file and x.spectrum == path for x in self.lists)
            # the newest is shown at once where nothing else is
            alone = not any(x.visible and x.spectrum == path for x in self.lists)
            found = self._put_file(path, file, peaks, axes)
            if new:
                found.visible = bool(known.get("visible", alone))
        if files:
            self._fill()

    def on_saved(self, spectrum: Path | None, file: Path) -> None:
        """PP wrote a list: offer it here, now and next time."""
        if spectrum is not None and file.suffix.lower() in SUFFIXES:
            self.memory.note(file, spectrum=str(spectrum), removed=None)
            if spectrum in self._plotted:
                self.search(spectrum)

    def shutdown(self) -> None:
        self._pool.clear()
        self._pool.waitForDone(3000)

    def add_file(self, file) -> ShownList:
        """A saved list, on the spectrum selected in Loaded spectra."""
        if self.target is None:
            raise PeakListError("plot a 2D spectrum first")
        spectrum, axes = self.target()
        peaks = read_peak_list(file, axes)
        file = Path(file)
        self._last_dir = file.parent
        check_inside(peaks, axes, file.name)
        self.memory.note(file, spectrum=str(spectrum), visible=True, removed=None)
        found = self._put_file(spectrum, file, peaks, axes)
        found.visible = True
        self._fill()
        return found

    def set_editing(self, found: ShownList | None) -> None:
        if found is not self.editing:
            self.editing = found
            self._fill()

    def set_plotted(self, spectra: dict[Path, str]) -> None:
        """Lists of other spectra wait until theirs is plotted again."""
        if spectra != self._plotted:
            new = [p for p in spectra if p not in self._plotted]
            self._plotted = dict(spectra)
            self._fill()
            for path in new:
                self.search(path)

    def remove_selected(self) -> None:
        gone = [x for x in self.selected() if x is not self.editing]
        for x in gone:
            if x.file is not None:
                self.memory.note(x.file, removed=True, visible=None)
        self.lists = [x for x in self.lists if not any(x is g for g in gone)]
        self._fill()

    def selected(self) -> list[ShownList]:
        return [self._rows[i] for i in sorted(
            {i.row() for i in self.view.selectedIndexes()})]

    def layers(self, without: ShownList | None = None) -> dict[Path, list[PeakLayer]]:
        """What the plot draws."""
        found: dict[Path, list[PeakLayer]] = {}
        for x in self._rows:
            if not x.visible or x is without:
                continue
            named = self.numbers.isChecked() and len(x.peaks.peaks) <= MAX_NAMES
            found.setdefault(x.spectrum, []).append(PeakLayer(
                self._title(x), x.points, x.colour, x.marker,
                [(p.label or str(p.ident)) if named else "" for p in x.peaks.peaks]))
        return found

    def _title(self, x: ShownList) -> str:
        name = self._plotted.get(x.spectrum, "")
        if x.file is not None and x.peaks.point is not None:
            return x.peaks.point.title()
        if x.file is not None and name and x.name.startswith(file_stem(name)):
            return x.name                          # it says so itself
        return f"{name}: {x.name}" if len(self._plotted) > 1 and name else x.name

    @staticmethod
    def _short(x: ShownList) -> str:
        point = x.peaks.point if x.file is not None else None
        return x.name if point is None else f"{point.number:02d}"

    # ------------------------------------------------------------------ rows

    def _fill(self) -> None:
        chosen = {id(x) for x in self.selected()}
        # a series in its order, after the other lists
        self._rows = sorted(
            (x for x in self.lists if x.spectrum in self._plotted),
            key=lambda x: x.peaks.point.number if x.file and x.peaks.point else 0)
        self._filling = True
        self.view.clear()
        for x in self._rows:
            n = len(x.peaks.peaks)
            here = (", open in PP" if x is self.editing
                    else ", saved" if x.file is not None else "")
            item = QListWidgetItem(_icon(x.colour, x.marker),
                                   f"{self._title(x)} ({n}{here})")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if x.visible else Qt.Unchecked)
            tip = f"{self._plotted[x.spectrum]}\n{x.source}: {n} peaks"
            if x.peaks.point is not None:
                tip += f"\n{x.peaks.point.header()}"
            item.setToolTip(tip)
            self.view.addItem(item)
            item.setSelected(id(x) in chosen)
        self._filling = False
        self._sync()
        self.changed.emit()

    def _ticked(self, item) -> None:
        if not self._filling:
            x = self._rows[self.view.row(item)]
            x.visible = item.checkState() == Qt.Checked
            if x.file is not None:
                self.memory.note(x.file, visible=x.visible)
            self._sync()
            self.changed.emit()

    def compared(self) -> tuple[ShownList, ShownList] | None:
        """The two lists selected, else the only two ticked, of one spectrum."""
        for two in (self.selected(), [x for x in self._rows if x.visible]):
            if len(two) == 2 and two[0].spectrum == two[1].spectrum:
                return two[0], two[1]
        return None

    def _sync(self) -> None:
        if self._filling:
            return
        chosen = self.selected()
        self.btn_add.setEnabled(bool(self._plotted))
        self.btn_colour.setEnabled(len(chosen) == 1)
        self.btn_remove.setEnabled(any(x is not self.editing for x in chosen))
        two = self.compared()
        if two is None:
            self.note.setText("" if self._rows else HINT)
        else:
            a, b = two
            widths = a.widths or b.widths or [WIDTHS.get(n, 0.3)
                                              for n in a.peaks.nuclei]
            both, mine, theirs = match(a.peaks, b.peaks, widths)
            self.note.setText(f"{len(both)} in both, {len(mine)} only in "
                              f"{self._short(a)}, {len(theirs)} only in "
                              f"{self._short(b)}")
        self.note.setVisible(bool(self.note.text()))

    # --------------------------------------------------------------- dialogs

    def set_colour(self, x: ShownList, colour: str) -> None:
        x.colour = colour
        if x.file is not None:
            self.memory.note(x.file, colour=colour)
        self._fill()

    def _choose_colour(self) -> None:                             # pragma: no cover
        (x,) = self.selected()
        colour = QColorDialog.getColor(QColor(x.colour), self, f"Colour of {x.name}")
        if colour.isValid():
            self.set_colour(x, colour.name())

    def _choose_files(self) -> None:                              # pragma: no cover
        names, _ = QFileDialog.getOpenFileNames(
            self, "Peak lists to show", str(self._last_dir or Path.home()), READABLE)
        for name in names:
            try:
                self.add_file(name)
            except (PeakListError, PeakError, OSError) as exc:
                QMessageBox.warning(self, "Peak lists", str(exc))
