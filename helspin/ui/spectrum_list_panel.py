"""The loaded-spectra panel.

Lists what is currently on the canvas so a specific spectrum can be selected
and adjusted -- the wheel and the y-scale box act on the SELECTED trace, so
there has to be a visible, obvious way to choose one. Also carries per-trace
visibility, colour, and removal, which otherwise have nowhere to live.
"""

from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QActionGroup, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..domain.contour_colours import contour_pair


class SpectrumListPanel(QWidget):
    """Selection + per-trace vertical scale for the loaded spectra."""

    selectionChanged = Signal(int)            # index, -1 for none
    rowPressed = Signal()                     # any click, also on the selected row
    yScaleChanged = Signal(int, float)        # index, scale
    yOffsetChanged = Signal(int, float)       # index, vertical offset
    xOffsetChanged = Signal(int, float)       # index, ppm shift
    visibilityToggled = Signal(int, bool)     # index, visible
    removeRequested = Signal(int)             # index
    moveToBottomRequested = Signal(int)       # index
    subtractRequested = Signal(int, int)      # index A, index B  (A - B)
    labelOffsetChanged = Signal(int, float, float)   # index, dx, dy
    addRequested = Signal(int, int)          # index A, index B  (A + B)
    combineRefused = Signal(str)             # why a combine could not run
    contourLevelsChanged = Signal(int, int)      # index, level count
    contourFactorChanged = Signal(int, float)    # index, ratio between levels
    contourBaseChanged = Signal(int, float)      # index, lowest level in sigma
    colorChangeRequested = Signal(int, str)   # index, "#rrggbb"
    # Negative-contour colour of a 2D spectrum: "#rrggbb", or "" to return to
    # automatic (the complement of its colour).
    negativeColorChangeRequested = Signal(int, str)
    # Whether a 2D spectrum's negative contours are drawn: Show / Hide.
    negativeVisibilityChanged = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._updating = False   # guards against feedback loops while syncing
        # The selected trace's own colours, so the colour pickers open on
        # them rather than on white: (colour, explicit negative colour or None).
        self._current_colours: tuple[str, str | None] = ("#000000", None)
        # The traces of the last rebuild, so picking a row can fill the
        # per-spectrum boxes without a rebuild. See _sync_controls.
        self._traces: list = []

        self._list = QListWidget()
        # Extended so two spectra can be picked for a difference.
        self._list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._list.currentRowChanged.connect(self._on_row_changed)
        self._list.itemPressed.connect(lambda _item: self.rowPressed.emit())
        self._list.itemChanged.connect(self._on_item_changed)

        self._scale_spin = QDoubleSpinBox()
        self._scale_spin.setDecimals(3)
        # Matches the canvas's own clamps. A narrower range here would not
        # limit anything -- it would just DISPLAY a different number from the
        # one in force, which is worse than no number at all.
        self._scale_spin.setRange(1e-6, 1e9)
        self._scale_spin.setValue(1.0)
        self._scale_spin.setSingleStep(0.1)
        self._scale_spin.setToolTip(
            "Vertical scale of the selected spectrum.\n"
            "The scroll wheel over the plot does the same thing."
        )
        self._scale_spin.valueChanged.connect(self._on_scale_changed)

        self._offset_spin = QDoubleSpinBox()
        self._offset_spin.setDecimals(1)
        # Intensities are large, so the offset range must be too -- a range of
        # +/-100 would be useless against a 1e9 spectrum.
        # NMR intensities are routinely 1e11-1e12 straight off the
        # spectrometer, so an offset that shifts one spectrum clear of another
        # is easily larger than that. A limit of +/-1e12 did not just refuse
        # bigger offsets: it silently DISPLAYED the clamped value, so a trace
        # positioned at 3.4e12 showed "1000000000000.0" -- and one touch of
        # the control would then have applied that wrong number and thrown the
        # spectrum across the canvas. Widened here and resized to the data in
        # set_traces.
        self._offset_spin.setRange(-1e18, 1e18)
        self._offset_spin.setSingleStep(1.0)
        self._offset_spin.setToolTip(
            "Vertical position of the selected spectrum.\n"
            "Dragging the spectrum on the plot changes this too."
        )
        self._offset_spin.valueChanged.connect(self._on_offset_changed)

        self._x_offset_spin = QDoubleSpinBox()
        # Chemical shifts are small numbers with meaningful decimals: a
        # referencing correction is routinely 0.01-0.05 ppm, so 1 decimal (as
        # the Y offset uses) would round most real corrections to zero.
        self._x_offset_spin.setDecimals(4)
        self._x_offset_spin.setSingleStep(0.01)
        # Resized to the spectrum in set_traces; this is only a sane default
        # before any trace is loaded.
        self._x_offset_spin.setRange(-100.0, 100.0)
        self._x_offset_spin.setSuffix(" ppm")
        self._x_offset_spin.setToolTip(
            "Shift the selected spectrum along the ppm axis.\n"
            "For aligning spectra referenced slightly differently.\n"
            "The axis still shows true chemical shift, so a shifted\n"
            "spectrum is marked in this list and in the legend."
        )
        self._x_offset_spin.valueChanged.connect(self._on_x_offset_changed)

        self._color_button = QPushButton("Colour")
        self._color_button.clicked.connect(self._on_color_clicked)

        # 2D only: the colour of the negative contours. A menu rather than a
        # plain picker, because "go back to automatic" (the complement of the
        # spectrum's colour, which then follows that colour) is a choice a
        # colour dialog cannot express.
        self._neg_color_button = QPushButton("Neg colour")
        self._neg_color_button.setToolTip(
            "Colour of the selected spectrum's NEGATIVE contours.\n"
            "Automatic: the complement of its colour, darkened if needed\n"
            "so it stays visible on white."
        )
        neg_menu = QMenu(self._neg_color_button)
        # Show / Hide first: whether this spectrum's negative contours
        # are drawn at all. Exactly one is ticked.
        neg_menu.addSection("Negative contours")
        visibility = QActionGroup(neg_menu)
        visibility.setExclusive(True)
        self._neg_shown_action = neg_menu.addAction("Show")
        self._neg_hidden_action = neg_menu.addAction("Hide")
        for action, shown in ((self._neg_shown_action, True),
                              (self._neg_hidden_action, False)):
            action.setCheckable(True)
            visibility.addAction(action)
            action.triggered.connect(
                lambda _checked=False, v=shown: self._on_neg_visibility(v)
            )
        self._neg_shown_action.setChecked(True)
        neg_menu.addSection("Colour")
        self._neg_choose_action = neg_menu.addAction(
            "Choose\u2026", self._on_neg_color_clicked
        )
        self._neg_auto_action = neg_menu.addAction(
            "Automatic (complement of colour)", self._on_neg_color_automatic
        )
        self._neg_color_button.setMenu(neg_menu)

        self._bottom_button = QPushButton("To bottom")
        self._bottom_button.setToolTip(
            "Sit this spectrum's baseline on the bottom of the plot"
        )
        self._bottom_button.clicked.connect(self._on_bottom_clicked)

        # Explicit legend offset: dragging the name works too, but a typed
        # value is reproducible and reaches names that sit under a trace.
        self._label_dx = QDoubleSpinBox()
        self._label_dy = QDoubleSpinBox()
        for spin, tip in (
            (self._label_dx, "Move this spectrum's name left/right"),
            (self._label_dy, "Move this spectrum's name up/down"),
        ):
            spin.setDecimals(2)
            spin.setRange(-1.0, 1.0)
            spin.setSingleStep(0.02)
            spin.setToolTip(tip + " (fraction of the plot)")
            spin.valueChanged.connect(self._on_label_offset_changed)

        # --- 2D contour controls, hidden in 1D where they mean nothing.
        self._levels_spin = QSpinBox()
        self._levels_spin.setRange(2, 60)
        self._levels_spin.setValue(12)
        self._levels_spin.setToolTip("Number of contour lines")
        self._levels_spin.valueChanged.connect(
            lambda v: self._emit_contour(self.contourLevelsChanged, int(v))
        )

        self._factor_spin = QDoubleSpinBox()
        self._factor_spin.setRange(1.01, 5.0)
        self._factor_spin.setDecimals(2)
        self._factor_spin.setSingleStep(0.05)
        self._factor_spin.setValue(1.30)
        self._factor_spin.setToolTip(
            "Multiplication factor between successive contour levels"
        )
        self._factor_spin.valueChanged.connect(
            lambda v: self._emit_contour(self.contourFactorChanged, float(v))
        )

        self._base_spin = QDoubleSpinBox()
        self._base_spin.setRange(0.5, 50.0)
        self._base_spin.setDecimals(1)
        self._base_spin.setSingleStep(0.5)
        self._base_spin.setValue(4.0)
        self._base_spin.setToolTip(
            "Lowest contour, as a multiple of the noise level"
        )
        self._base_spin.valueChanged.connect(
            lambda v: self._emit_contour(self.contourBaseChanged, float(v))
        )

        self._contour_labels = [
            QLabel("Contours"), QLabel("Factor"), QLabel("Base \u03c3"),
        ]

        self._add_button = QPushButton("Add")
        self._add_button.setToolTip(
            "Select exactly two spectra, then add them and place the sum as a "
            "new spectrum"
        )
        self._add_button.clicked.connect(self._on_add_clicked)

        self._subtract_button = QPushButton("Subtract")
        self._subtract_button.setToolTip(
            "Select exactly two spectra, then subtract the second from the "
            "first and add the result as a new spectrum"
        )
        self._subtract_button.clicked.connect(self._on_subtract_clicked)

        self._remove_button = QPushButton("Remove")
        self._remove_button.clicked.connect(self._on_remove_clicked)

        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel("Y scale"))
        scale_row.addWidget(self._scale_spin, 1)

        offset_row = QHBoxLayout()
        offset_row.addWidget(QLabel("Y offset"))
        offset_row.addWidget(self._offset_spin, 1)

        x_offset_row = QHBoxLayout()
        x_offset_row.addWidget(QLabel("X offset"))
        x_offset_row.addWidget(self._x_offset_spin, 1)

        label_row = QHBoxLayout()
        label_row.addWidget(QLabel("Name  x"))
        label_row.addWidget(self._label_dx, 1)
        label_row.addWidget(QLabel("y"))
        label_row.addWidget(self._label_dy, 1)

        # Five buttons never fit one row in a side panel -- the labels were
        # being elided to "iubtrac" / "temove". A 2-column grid gives each its
        # full text at any sensible panel width.
        button_grid = QGridLayout()
        button_grid.setHorizontalSpacing(4)
        button_grid.setVerticalSpacing(4)
        # Neg colour goes LAST so the 1D layout is unchanged; in 2D it lands
        # directly under Colour, so the two colours of a pair sit together.
        for i, button in enumerate((
            self._subtract_button, self._add_button,
            self._bottom_button, self._color_button,
            self._remove_button, self._neg_color_button,
        )):
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button_grid.addWidget(button, i // 2, i % 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(QLabel("Loaded spectra"))
        layout.addWidget(self._list, 1)
        layout.addLayout(scale_row)
        layout.addLayout(offset_row)
        layout.addLayout(x_offset_row)
        layout.addLayout(label_row)
        contour_grid = QGridLayout()
        contour_grid.setHorizontalSpacing(4)
        for row, (label, widget) in enumerate((
            (self._contour_labels[0], self._levels_spin),
            (self._contour_labels[1], self._factor_spin),
            (self._contour_labels[2], self._base_spin),
        )):
            contour_grid.addWidget(label, row, 0)
            contour_grid.addWidget(widget, row, 1)
        layout.addLayout(contour_grid)

        layout.addLayout(button_grid)

        self._set_controls_enabled(False)
        # Start in 1D. set_mode() is only reached through the canvas's
        # modeChanged signal, which -- correctly -- fires on a CHANGE, so at
        # start-up nothing had ever called it: the contour count, level
        # multiplier and base sigma sat there in 1D, where they mean nothing.
        self.set_mode("1D")

    def add_below_list(self, widget: QWidget) -> None:
        """Room for the peak lists, between the spectra and their settings."""
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self._list) + 1, widget, 2)

    # -- syncing from the canvas ---------------------------------------------

    def set_traces(self, traces, selected_index: int | None) -> None:
        """Rebuild the list from the canvas's traces.

        Rebuilding wholesale (rather than diffing) keeps this simple and the
        lists are short; _updating suppresses the signals that rebuilding
        would otherwise emit back at the canvas.
        """
        self._updating = True
        try:
            # Preserve the whole selection, not just the current row. Rebuilding
            # wholesale used to drop it, so picking a second spectrum silently
            # deselected the first and Subtract never saw two.
            previous = {i.row() for i in self._list.selectedIndexes()}
            self._traces = list(traces)
            self._list.clear()
            for trace in traces:
                # A shifted spectrum says so, in the list. An x offset moves
                # a trace along the CHEMICAL SHIFT axis, so its peaks no
                # longer read at their true values -- that has to be visible
                # while working, or a shift applied to align two spectra gets
                # forgotten and ends up in a published figure.
                shift = float(getattr(trace, "x_offset", 0.0) or 0.0)
                text = trace.label
                if shift:
                    text = f"{trace.label}  [{shift:+.3f} ppm]"
                item = QListWidgetItem(text)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if trace.visible else Qt.Unchecked)
                item.setForeground(_qcolor(trace.color))
                # NS and RG on the tooltip: when two spectra differ wildly in
                # height the reason is almost always here, and having to guess
                # at it is what makes the difference look like a bug.
                ns = getattr(trace, "ns", 0)
                rg = getattr(trace, "rg", 0.0)
                if ns or rg:
                    item.setToolTip(
                        f"{trace.label}\nNS {ns or '?'}   RG {rg or '?'}\n"
                        "Signal scales with both -- use Match NS-RG to compare."
                    )
                self._list.addItem(item)
            for row in previous:
                if 0 <= row < self._list.count():
                    self._list.item(row).setSelected(True)
            if selected_index is not None and 0 <= selected_index < len(traces):
                self._list.setCurrentRow(
                    selected_index, QItemSelectionModel.SelectCurrent
                    if not previous else QItemSelectionModel.Select
                )
                self._sync_controls(traces[selected_index])
            else:
                self._show_colours(None)
                self._set_controls_enabled(False)
        finally:
            self._updating = False

    def _sync_controls(self, trace) -> None:
        """Fill every per-spectrum box from ONE spectrum: the selected one.

        Called on every rebuild AND when the user picks another row. Until
        0.9.29 only the rebuild did it, and picking a row does not rebuild
        (that would wipe a multi-selection), so after clicking a second
        spectrum the boxes still showed the FIRST one's scale, offsets and
        contour settings -- and one arrow click then applied the first
        spectrum's value, plus a step, to the second. Caller holds
        _updating, so filling the boxes emits nothing back.
        """
        self._scale_spin.setValue(trace.y_scale)
        # Step sized from the trace's own amplitude: a fixed step of
        # 1.0 is meaningless against intensities of ~1e9, making the
        # spin arrows useless.
        data = getattr(trace, "intensity", None)
        if data is not None and getattr(data, "size", 0):
            import numpy as _np
            span = float(_np.nanmax(data)) - float(_np.nanmin(data))
            if _np.isfinite(span) and span > 0:
                # One arrow click nudges by 2% of the spectrum's own
                # height -- a visible but small move. The previous step
                # of 5% of the RAW span came to ~1e9 for a 2e10
                # spectrum, so a single click threw the trace billions
                # of units and clean off the canvas (the reported
                # "peak disappeared").
                self._offset_spin.setSingleStep(span * 0.02)
                # The offset cannot exceed a few spectrum-heights.
                # Beyond that it is never what the user wants -- it just
                # ejects the trace -- and an unbounded range is what let
                # a fat-fingered value like -3.4e10 be entered at all.
                limit = span * 5.0
                self._offset_spin.setRange(-limit, limit)
        self._offset_spin.setValue(getattr(trace, "y_offset", 0.0))
        # Step and bound the ppm shift from the spectrum's own width.
        # A fixed range would be wrong in both directions: 100 ppm is
        # absurd for a 1H spectrum spanning 12, and far too small for
        # 13C spanning 200.
        ppm = getattr(trace, "ppm", None)
        if ppm is not None and getattr(ppm, "size", 0):
            import numpy as _np
            width = abs(float(_np.nanmax(ppm)) - float(_np.nanmin(ppm)))
            if _np.isfinite(width) and width > 0:
                self._x_offset_spin.setSingleStep(width * 0.002)
                # Half a spectrum width. Beyond that the trace is
                # mostly off the plot and the number is no longer a
                # correction, it is a mistake.
                self._x_offset_spin.setRange(-width * 0.5, width * 0.5)
        self._x_offset_spin.setValue(getattr(trace, "x_offset", 0.0))
        # The contour boxes show THIS spectrum's settings. They used
        # to keep whatever was last typed, so selecting a second map
        # showed the first one's values, and the next arrow click
        # applied them to the wrong spectrum.
        if getattr(trace, "is_2d", False):
            self._levels_spin.setValue(int(trace.contour_levels))
            self._factor_spin.setValue(float(trace.contour_factor))
            self._base_spin.setValue(float(trace.contour_base_sigma))
        self._show_colours(trace)
        self._set_controls_enabled(True)
        # A 1D spectrum in a 2D canvas has no negative contours to colour.
        self._neg_color_button.setEnabled(bool(getattr(trace, "is_2d", False)))

    def _show_colours(self, trace) -> None:
        """Swatches of the selected 2D spectrum's colour pair on its two
        buttons -- the colours as DRAWN, so what the button shows is what the
        plot shows. Nothing for a 1D spectrum or no selection."""
        if trace is None:
            self._current_colours = ("#000000", None)
            self._color_button.setIcon(QIcon())
            self._neg_color_button.setIcon(QIcon())
            self._neg_color_button.setText("Neg colour")
            return
        colour = _qcolor(trace.color).name()
        explicit = getattr(trace, "color_negative", None)
        self._current_colours = (colour, explicit)
        if not getattr(trace, "is_2d", False):
            self._color_button.setIcon(QIcon())
            self._neg_color_button.setIcon(QIcon())
            self._neg_color_button.setText("Neg colour")
            return
        drawn_pos, drawn_neg = contour_pair(
            colour, _qcolor(explicit).name() if explicit else None
        )
        self._color_button.setIcon(_swatch(drawn_pos))
        self._neg_color_button.setIcon(_swatch(drawn_neg))
        shown = bool(getattr(trace, "show_negative", True))
        self._neg_shown_action.setChecked(shown)
        self._neg_hidden_action.setChecked(not shown)
        # The button says so when this spectrum's negatives are off, so the
        # state is visible without opening the menu.
        self._neg_color_button.setText("Neg colour" if shown else "Neg hidden")

    def _set_controls_enabled(self, enabled: bool) -> None:
        self._scale_spin.setEnabled(enabled)
        self._offset_spin.setEnabled(enabled)
        self._x_offset_spin.setEnabled(enabled)
        self._label_dx.setEnabled(enabled)
        self._label_dy.setEnabled(enabled)
        self._color_button.setEnabled(enabled)
        self._neg_color_button.setEnabled(enabled)
        self._remove_button.setEnabled(enabled)
        self._bottom_button.setEnabled(enabled)

    # -- user actions ---------------------------------------------------------

    def _on_row_changed(self, row: int) -> None:
        if self._updating:
            return
        if 0 <= row < len(self._traces):
            self._updating = True
            try:
                self._sync_controls(self._traces[row])
            finally:
                self._updating = False
        self.selectionChanged.emit(row)

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        row = self._list.row(item)
        self.visibilityToggled.emit(row, item.checkState() == Qt.Checked)

    def _on_scale_changed(self, value: float) -> None:
        if self._updating:
            return
        row = self._list.currentRow()
        if row >= 0:
            self.yScaleChanged.emit(row, float(value))

    def _on_offset_changed(self, value: float) -> None:
        if self._updating:
            return
        row = self._list.currentRow()
        if row >= 0:
            self.yOffsetChanged.emit(row, float(value))

    def _on_x_offset_changed(self, value: float) -> None:
        if self._updating:
            return
        row = self._list.currentRow()
        if row >= 0:
            self.xOffsetChanged.emit(row, float(value))

    def _on_color_clicked(self) -> None:
        row = self._list.currentRow()
        if row < 0:
            return
        # Opens on the spectrum's own colour, not on white.
        color = QColorDialog.getColor(_qcolor(self._current_colours[0]), self)
        if color.isValid():
            self.colorChangeRequested.emit(row, color.name())

    def _on_neg_color_clicked(self) -> None:
        row = self._list.currentRow()
        if row < 0:
            return
        colour, explicit = self._current_colours
        start = explicit or contour_pair(colour)[1]
        chosen = QColorDialog.getColor(_qcolor(start), self)
        if chosen.isValid():
            self.negativeColorChangeRequested.emit(row, chosen.name())

    def _on_neg_visibility(self, shown: bool) -> None:
        row = self._list.currentRow()
        if row >= 0:
            self.negativeVisibilityChanged.emit(row, bool(shown))

    def _on_neg_color_automatic(self) -> None:
        row = self._list.currentRow()
        if row >= 0:
            self.negativeColorChangeRequested.emit(row, "")

    def _emit_contour(self, signal, value) -> None:
        if self._updating:
            return
        row = self._list.currentRow()
        if row >= 0:
            signal.emit(row, value)

    def set_mode(self, mode: str) -> None:
        """Contour controls only make sense for 2D spectra."""
        two_d = mode == "2D"
        for widget in (
            self._levels_spin, self._factor_spin, self._base_spin,
            *self._contour_labels, self._neg_color_button,
        ):
            widget.setVisible(two_d)
        # In 2D a spectrum has two colours, so the plain one says which.
        self._color_button.setText("Pos colour" if two_d else "Colour")
        self._color_button.setToolTip(
            "Colour of the selected spectrum's POSITIVE contours.\n"
            "Its negative contours follow it (complement) unless set\n"
            "with Neg colour."
            if two_d else "Colour of the selected spectrum"
        )

    def _on_label_offset_changed(self, _value: float) -> None:
        if self._updating:
            return
        row = self._list.currentRow()
        if row >= 0:
            self.labelOffsetChanged.emit(
                row, float(self._label_dx.value()), float(self._label_dy.value())
            )

    def _selected_rows(self) -> list:
        return sorted({i.row() for i in self._list.selectedIndexes()})

    def _on_subtract_clicked(self) -> None:
        rows = self._selected_rows()
        if len(rows) != 2:
            # Saying nothing looks like a broken button. Say what is needed.
            self.combineRefused.emit(
                f"Select exactly two spectra to subtract "
                f"(currently {len(rows)} selected). "
                f"Ctrl-click, or Cmd-click on macOS, to add to a selection."
            )
            return
        self.subtractRequested.emit(rows[0], rows[1])

    def _on_add_clicked(self) -> None:
        rows = self._selected_rows()
        if len(rows) != 2:
            self.combineRefused.emit(
                f"Select exactly two spectra to add "
                f"(currently {len(rows)} selected). "
                f"Ctrl-click, or Cmd-click on macOS, to add to a selection."
            )
            return
        self.addRequested.emit(rows[0], rows[1])

    def _on_bottom_clicked(self) -> None:
        row = self._list.currentRow()
        if row >= 0:
            self.moveToBottomRequested.emit(row)

    def _on_remove_clicked(self) -> None:
        row = self._list.currentRow()
        if row >= 0:
            self.removeRequested.emit(row)


def _swatch(colour: str) -> QIcon:
    """A small filled square of one colour, for a button icon."""
    pixmap = QPixmap(12, 12)
    pixmap.fill(_qcolor(colour))
    return QIcon(pixmap)


def _qcolor(name: str):
    from PySide6.QtGui import QColor

    color = QColor(name)
    return color if color.isValid() else QColor("#000000")
