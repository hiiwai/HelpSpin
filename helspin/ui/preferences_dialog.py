"""Preferences: per-spectrum plot appearance.

All appearance settings live here, not on the canvas panel: colour, line
style, and line width, each configurable independently for up to eight
spectra. Slot N applies to the Nth spectrum loaded, so the settings are
predictable before anything is dropped rather than only editable afterwards.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..domain.contour_colours import complementary
from ..domain.project import palette_colours, palette_names, palette_styles

# Okabe-Ito: colour-blind safe, and the same cycle the domain uses.
# Ten slots now, not eight. The two extra colours continue the colour-blind
# safe set (a grey and a teal) so the default palette still works when ten
# spectra are overlaid.
DEFAULT_COLORS = [
    "#000000",   # black
    "#0072B2",   # blue        (was orange -- poor contrast against black on
                 #              screen and muddy in print)
    "#D55E00",   # vermillion
    "#009E73",   # bluish green
    "#CC79A7",   # reddish purple
    "#56B4E9",   # sky blue
    "#E69F00",   # orange
    "#8C564B",   # brown
    "#666666",   # grey
    "#117733",   # deep teal-green
]

LINE_STYLES = {
    "Solid": "-",
    "Dashed": "--",
    "Dotted": ":",
    "Dash-dot": "-.",
}

SLOT_COUNT = 10
MIN_LINE_WIDTH = 0.1
MAX_LINE_WIDTH = 10.0
DEFAULT_LINE_WIDTH = 0.8


def _clamp_width(value) -> float:
    """A zero or negative width would make a line invisible; clamp rather than
    letting a bad value reach matplotlib."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return DEFAULT_LINE_WIDTH
    if value != value:   # NaN
        return DEFAULT_LINE_WIDTH
    return max(MIN_LINE_WIDTH, min(value, MAX_LINE_WIDTH))


def default_styles() -> list[dict]:
    """The out-of-the-box appearance for all ten slots.

    ``neg_color`` is the colour of a 2D spectrum's NEGATIVE contours; None
    means automatic -- the complement of ``color``, which then follows it.
    """
    return [
        {"color": DEFAULT_COLORS[i], "style": "-", "width": DEFAULT_LINE_WIDTH,
         "neg_color": None}
        for i in range(SLOT_COUNT)
    ]


class _ColorSwatch(QPushButton):
    """One slot's colour; clicking opens a picker."""

    colorChanged = Signal(str)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = color
        self.setFixedSize(30, 22)
        self.clicked.connect(self._pick)
        self._apply()

    def _apply(self) -> None:
        self.setStyleSheet(
            f"background-color: {self._color}; border: 1px solid #888888;"
        )
        self.setToolTip(self._color)

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self)
        if chosen.isValid():
            self.set_color(chosen.name())

    def set_color(self, color: str) -> None:
        self._color = color
        self._apply()
        self.colorChanged.emit(color)

    def color(self) -> str:
        return self._color


class _NegativeSwatch(QWidget):
    """A slot's 2D NEGATIVE contour colour: a swatch plus an Auto button.

    Auto (the default) shows, and uses, the complement of the slot's positive
    colour -- darkened if needed so it is visible on white, exactly as the
    canvas draws it -- and follows that colour as it changes. Clicking the
    swatch picks a colour of one's own, which turns Auto off; clicking Auto
    goes back. Unticking Auto keeps the colour currently shown, as a fixed
    choice that no longer follows.
    """

    def __init__(self, positive: _ColorSwatch, explicit: str | None,
                 parent=None):
        super().__init__(parent)
        self._positive = positive
        self._swatch = QPushButton()
        self._swatch.setFixedSize(30, 22)
        self._swatch.clicked.connect(self._pick)
        self._auto = QToolButton()
        self._auto.setText("Auto")
        self._auto.setCheckable(True)
        self._auto.setToolTip(
            "Automatic: the complement of the positive colour,\n"
            "darkened if needed so it stays visible on white."
        )
        self._auto.toggled.connect(self._on_auto_toggled)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self._swatch)
        row.addWidget(self._auto)
        # Fixed width, so the spare room still goes to Line and Width as
        # it did before this column existed.
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._explicit: str | None = None
        positive.colorChanged.connect(lambda _c: self._show())
        self.set_explicit(explicit)

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.color()), self)
        if chosen.isValid():
            self.set_explicit(chosen.name())

    def _on_auto_toggled(self, automatic: bool) -> None:
        # Unticked by hand: freeze what is shown as an explicit choice.
        self._explicit = None if automatic else self.color()
        self._show()

    def set_explicit(self, color: str | None) -> None:
        """An explicit colour, or None for automatic."""
        self._explicit = color if isinstance(color, str) and color else None
        self._auto.blockSignals(True)
        self._auto.setChecked(self._explicit is None)
        self._auto.blockSignals(False)
        self._show()

    def _show(self) -> None:
        colour = self.color()
        self._swatch.setStyleSheet(
            f"background-color: {colour}; border: 1px solid #888888;"
        )
        self._swatch.setToolTip(
            f"{colour} (automatic: complement of the positive colour)"
            if self._explicit is None else colour
        )

    def is_automatic(self) -> bool:
        return self._explicit is None

    def explicit(self) -> str | None:
        """The stored value: a colour, or None for automatic."""
        return self._explicit

    def color(self) -> str:
        """The colour shown and drawn."""
        if self._explicit is not None:
            return self._explicit
        return complementary(QColor(self._positive.color()).name())


class PreferencesDialog(QDialog):
    """Colours (1D / 2D positive, 2D negative), line style and line width
    for each of ten spectrum slots.

    Free of side effects: values are read back by the caller via styles() on
    accept, so Cancel genuinely changes nothing.
    """

    def __init__(self, styles=None, grid_spacing=None, x_decimals=None,
                 label_scale=1.0, opacity=1.0, cursor_decimals=2,
                 grid_spacing_y=None, palette=None, marker_style=None,
                 trace_style=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")

        incoming = list(styles or [])
        defaults = default_styles()
        while len(incoming) < SLOT_COUNT:
            incoming.append(defaults[len(incoming)])

        grid = QGridLayout()
        # Palette chooser. Setting eight colours one at a time is tedious and
        # tends to produce a set that is not actually distinguishable; these
        # are published schemes designed for exactly that. Applying is an
        # explicit button press, so opening the dropdown to read the names
        # does not overwrite colours already chosen by hand.
        self._palette_box = QComboBox()
        self._palette_box.addItems(palette_names())
        if palette in palette_names():
            self._palette_box.setCurrentText(palette)
        self._palette_apply = QPushButton("Apply palette")
        self._palette_apply.clicked.connect(self._apply_palette)

        # Two colours per spectrum: a 2D map draws positive and negative
        # contours, and the colour column alone is the 1D colour AND the 2D
        # positive one, so the headers say so.
        grid.addWidget(QLabel("<b>Spectrum</b>"), 0, 0)
        positive_head = QLabel("<b>Colour</b><br>1D, 2D positive")
        negative_head = QLabel("<b>2D negative</b><br>Auto = complement")
        for head in (positive_head, negative_head):
            head.setToolTip(
                "A 2D spectrum draws positive contours in its colour and\n"
                "negative contours in the 2D negative colour."
            )
        grid.addWidget(positive_head, 0, 1)
        grid.addWidget(negative_head, 0, 2)
        grid.addWidget(QLabel("<b>Line</b>"), 0, 3)
        grid.addWidget(QLabel("<b>Width</b>"), 0, 4)

        self._swatches: list[_ColorSwatch] = []
        self._negatives: list[_NegativeSwatch] = []
        self._style_combos: list[QComboBox] = []
        self._width_spins: list[QDoubleSpinBox] = []

        for i in range(SLOT_COUNT):
            entry = incoming[i]

            swatch = _ColorSwatch(entry.get("color", DEFAULT_COLORS[i]))
            negative = _NegativeSwatch(swatch, entry.get("neg_color"))

            combo = QComboBox()
            for name, style in LINE_STYLES.items():
                combo.addItem(name, style)
            idx = combo.findData(entry.get("style", "-"))
            if idx >= 0:
                combo.setCurrentIndex(idx)

            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(MIN_LINE_WIDTH, MAX_LINE_WIDTH)
            spin.setSingleStep(0.1)
            spin.setValue(_clamp_width(entry.get("width", DEFAULT_LINE_WIDTH)))

            grid.addWidget(QLabel(f"{i + 1}"), i + 1, 0)
            grid.addWidget(swatch, i + 1, 1)
            grid.addWidget(negative, i + 1, 2)
            grid.addWidget(combo, i + 1, 3)
            grid.addWidget(spin, i + 1, 4)

            self._swatches.append(swatch)
            self._negatives.append(negative)
            self._style_combos.append(combo)
            self._width_spins.append(spin)

        # A single width applied to every slot: setting eight boxes by hand
        # to the same value is the common case (a whole figure usually wants
        # one line weight), so it gets a dedicated one-click control.
        # A single width that applies to every slot at once -- setting the
        # same value eight times is exactly the tedium a global control exists
        # to remove. It writes into the per-slot boxes, so the per-slot values
        # stay authoritative and individually overridable afterwards.
        self._global_width = QDoubleSpinBox()
        self._global_width.setDecimals(2)
        self._global_width.setRange(MIN_LINE_WIDTH, MAX_LINE_WIDTH)
        self._global_width.setSingleStep(0.1)
        self._global_width.setValue(
            _clamp_width(incoming[0].get("width", DEFAULT_LINE_WIDTH))
        )
        apply_all = QPushButton("Apply width to all")
        apply_all.clicked.connect(self._apply_width_to_all)

        global_holder = QWidget()
        global_row = QHBoxLayout(global_holder)
        global_row.setContentsMargins(0, 0, 0, 0)
        global_row.addWidget(QLabel("All line widths"))
        global_row.addWidget(self._global_width)
        global_row.addWidget(apply_all)
        global_row.addSpacing(16)
        global_row.addWidget(QLabel("Palette"))
        global_row.addWidget(self._palette_box)
        global_row.addWidget(self._palette_apply)
        global_row.addStretch(1)

        # Grid spacing in ppm. 0 means "let matplotlib choose", which is the
        # sane default -- a fixed spacing only helps when you want gridlines at
        # known chemical-shift intervals.
        self._grid_spacing = QDoubleSpinBox()
        self._grid_spacing.setDecimals(2)
        self._grid_spacing.setRange(0.0, 100.0)
        self._grid_spacing.setSingleStep(0.5)
        self._grid_spacing.setSpecialValueText("Automatic")
        self._grid_spacing.setSuffix(" ppm")
        self._grid_spacing.setValue(float(grid_spacing or 0.0))
        self._grid_spacing.setToolTip(
            "Spacing between vertical gridlines. 0 = automatic."
        )

        grid_holder = QWidget()
        grid_row = QHBoxLayout(grid_holder)
        grid_row.setContentsMargins(0, 0, 0, 0)
        grid_row.addWidget(QLabel("Grid spacing"))
        grid_row.addWidget(self._grid_spacing)
        grid_row.addStretch(1)

        # ppm axis label precision: "1", "1.0", "1.00" ...
        self._x_decimals = QComboBox()
        self._x_decimals.addItem("Automatic", None)
        for n in range(0, 4):
            example = f"1.{'0' * n}" if n else "1"
            self._x_decimals.addItem(f"{example} ppm", n)
        idx = self._x_decimals.findData(x_decimals)
        self._x_decimals.setCurrentIndex(idx if idx >= 0 else 0)

        # Spectrum-name size on the plot. Larger also spaces them further
        # apart, which is what stops a long list overlapping the traces.
        # Opacity. Matters most for superimposed 2D maps: opaque contours
        # hide each other exactly where they cross, which is the place the
        # comparison is being made.
        self._opacity = QDoubleSpinBox()
        self._opacity.setRange(0.05, 1.00)
        self._opacity.setSingleStep(0.05)
        self._opacity.setDecimals(2)
        self._opacity.setToolTip(
            "1.00 is fully opaque. Lower values let overlapping spectra "
            "and contour maps show through each other."
        )
        self._opacity.setValue(float(opacity or 1.0))

        # Separate from the x spacing: in 2D the axes cover quite different
        # ranges -- 10 ppm of proton against 150 of carbon -- so one number
        # cannot suit both. 0 means "let matplotlib choose".
        self._grid_spacing_y = QDoubleSpinBox()
        self._grid_spacing_y.setRange(0.0, 1000.0)
        self._grid_spacing_y.setDecimals(3)
        self._grid_spacing_y.setSpecialValueText("auto")
        self._grid_spacing_y.setToolTip(
            "Horizontal grid spacing: F1 ppm in 2D. 0 = automatic."
        )
        self._grid_spacing_y.setValue(float(grid_spacing_y or 0.0))

        self._cursor_decimals = QSpinBox()
        self._cursor_decimals.setRange(0, 6)
        self._cursor_decimals.setToolTip(
            "Digits after the decimal point in the cursor and crosshair "
            "readouts. Two places a peak precisely enough and keeps the "
            "numbers short."
        )
        self._cursor_decimals.setValue(int(cursor_decimals or 2))

        # Pinned-marker appearance. Defaults match the crosshair, because a
        # marker IS a pinned cursor position and should look like one until
        # the user decides otherwise.
        marker_style = dict(marker_style or {})
        self._marker_width = QDoubleSpinBox()
        self._marker_width.setDecimals(1)
        self._marker_width.setRange(0.1, 10.0)
        self._marker_width.setSingleStep(0.1)
        self._marker_width.setValue(float(marker_style.get("width", 0.6)))
        self._marker_width.setToolTip("Line width of pinned markers.")

        self._marker_alpha = QDoubleSpinBox()
        self._marker_alpha.setDecimals(2)
        self._marker_alpha.setRange(0.05, 1.0)
        self._marker_alpha.setSingleStep(0.05)
        self._marker_alpha.setValue(float(marker_style.get("alpha", 0.8)))
        self._marker_alpha.setToolTip("Opacity of pinned markers.")

        self._marker_dash = QComboBox()
        for label, value in (
            ("dashed", "--"), ("dotted", ":"), ("solid", "-"), ("dash-dot", "-."),
        ):
            self._marker_dash.addItem(label, value)
        index = self._marker_dash.findData(marker_style.get("dash", "--"))
        self._marker_dash.setCurrentIndex(max(index, 0))

        self._marker_colour = _ColorSwatch(marker_style.get("color", "#888888"))

        # 2D cursor traces (0.9.35): one colour for every map's trace, with
        # width, style and opacity -- the same four controls as the markers.
        # Defaults: black, 0.5, dotted, 75 %, so a trace never hides contours.
        trace_style = dict(trace_style or {})
        self._trace_width = QDoubleSpinBox()
        self._trace_width.setDecimals(1)
        self._trace_width.setRange(0.1, 10.0)
        self._trace_width.setSingleStep(0.1)
        self._trace_width.setValue(float(trace_style.get("width", 0.5)))
        self._trace_width.setToolTip("Line width of the 2D cursor traces.")
        self._trace_alpha = QDoubleSpinBox()
        self._trace_alpha.setDecimals(2)
        self._trace_alpha.setRange(0.05, 1.0)
        self._trace_alpha.setSingleStep(0.05)
        self._trace_alpha.setValue(float(trace_style.get("alpha", 0.75)))
        self._trace_alpha.setToolTip("Opacity of the 2D cursor traces.")
        self._trace_dash = QComboBox()
        for label, value in (
            ("dotted", ":"), ("dashed", "--"), ("solid", "-"), ("dash-dot", "-."),
        ):
            self._trace_dash.addItem(label, value)
        index = self._trace_dash.findData(trace_style.get("dash", ":"))
        self._trace_dash.setCurrentIndex(max(index, 0))
        self._trace_colour = _ColorSwatch(trace_style.get("color", "#000000"))

        self._label_scale = QDoubleSpinBox()
        self._label_scale.setDecimals(2)
        self._label_scale.setRange(0.3, 4.0)
        self._label_scale.setSingleStep(0.1)
        self._label_scale.setValue(float(label_scale or 1.0))

        axis_holder = QWidget()
        axis_row = QHBoxLayout(axis_holder)
        axis_row.setContentsMargins(0, 0, 0, 0)
        axis_row.addWidget(QLabel("ppm labels"))
        axis_row.addWidget(self._x_decimals)
        axis_row.addSpacing(12)
        axis_row.addWidget(QLabel("Name size"))
        axis_row.addWidget(self._label_scale)
        axis_row.addWidget(QLabel("Opacity"))
        axis_row.addWidget(self._opacity)
        axis_row.addWidget(QLabel("Cursor decimals"))
        axis_row.addWidget(self._cursor_decimals)
        axis_row.addWidget(QLabel("Grid Y"))
        axis_row.addWidget(self._grid_spacing_y)
        axis_row.addStretch(1)

        reset_button = QPushButton("Reset to defaults")
        reset_button.clicked.connect(self._reset)

        note = QLabel(
            "Settings apply to spectra in the order they are loaded: "
            "row 1 to the first spectrum, row 2 to the second, and so on."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: palette(mid); font-size: 11px;")

        buttons = QDialogButtonBox(
            QDialogButtonBox.Cancel | QDialogButtonBox.Ok
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(global_holder)
        layout.addLayout(grid)
        layout.addWidget(grid_holder)
        marker_holder = QWidget()
        marker_row = QHBoxLayout(marker_holder)
        marker_row.setContentsMargins(0, 0, 0, 0)
        marker_row.addWidget(QLabel("Markers:"))
        marker_row.addWidget(QLabel("colour"))
        marker_row.addWidget(self._marker_colour)
        marker_row.addWidget(QLabel("width"))
        marker_row.addWidget(self._marker_width)
        marker_row.addWidget(QLabel("style"))
        marker_row.addWidget(self._marker_dash)
        marker_row.addWidget(QLabel("opacity"))
        marker_row.addWidget(self._marker_alpha)
        marker_row.addStretch(1)
        marker_holder.setToolTip(
            "Appearance of markers pinned with right-click on the canvas.\n"
            "Defaults match the cursor crosshair."
        )

        trace_holder = QWidget()
        trace_row = QHBoxLayout(trace_holder)
        trace_row.setContentsMargins(0, 0, 0, 0)
        trace_row.addWidget(QLabel("2D traces:"))
        trace_row.addWidget(QLabel("colour"))
        trace_row.addWidget(self._trace_colour)
        trace_row.addWidget(QLabel("width"))
        trace_row.addWidget(self._trace_width)
        trace_row.addWidget(QLabel("style"))
        trace_row.addWidget(self._trace_dash)
        trace_row.addWidget(QLabel("opacity"))
        trace_row.addWidget(self._trace_alpha)
        trace_row.addStretch(1)
        trace_holder.setToolTip(
            "Appearance of the traces at the cursor on 2D maps (right-click ->\n"
            "Trace F2 / F1 / F1 + F2). One colour for every map's trace."
        )

        layout.addWidget(axis_holder)
        layout.addWidget(marker_holder)
        layout.addWidget(trace_holder)
        layout.addWidget(reset_button, 0, Qt.AlignLeft)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _apply_width_to_all(self) -> None:
        width = _clamp_width(self._global_width.value())
        for spin in self._width_spins:
            spin.setValue(width)

    def _reset(self) -> None:
        for i, entry in enumerate(default_styles()):
            self._swatches[i].set_color(entry["color"])
            self._negatives[i].set_explicit(None)
            idx = self._style_combos[i].findData(entry["style"])
            if idx >= 0:
                self._style_combos[i].setCurrentIndex(idx)
            self._width_spins[i].setValue(entry["width"])

    def grid_spacing(self):
        """Spacing in ppm, or None for automatic."""
        value = self._grid_spacing.value()
        return value if value > 0 else None

    def x_decimals(self):
        return self._x_decimals.currentData()

    def grid_spacing_y(self):
        value = float(self._grid_spacing_y.value())
        return value if value > 0 else None

    def _apply_palette(self) -> None:
        """Fill the colour swatches from the chosen scheme.

        Line styles are only touched when the palette needs them: the
        greyscale set is unusable without distinct dash patterns, since in a
        black-and-white figure the dash is the only thing telling two spectra
        apart. Every other palette leaves the styles as the user set them.
        """
        name = self._palette_box.currentText()
        colours = palette_colours(name)
        for index, swatch in enumerate(self._swatches):
            if index < len(colours):
                swatch.set_color(colours[index])
                # A palette is a set of positive colours; each negative goes
                # back to the complement of its new partner.
                self._negatives[index].set_explicit(None)
        styles = palette_styles(name)
        if styles:
            for index, combo in enumerate(self._style_combos):
                if index >= len(styles):
                    break
                position = combo.findData(styles[index])
                if position >= 0:
                    combo.setCurrentIndex(position)

    def palette(self) -> str:
        return self._palette_box.currentText()

    def cursor_decimals(self) -> int:
        return int(self._cursor_decimals.value())

    def marker_style(self) -> dict:
        """Appearance of pinned canvas markers."""
        return {
            "color": self._marker_colour.color(),
            "width": float(self._marker_width.value()),
            "dash": self._marker_dash.currentData(),
            "alpha": float(self._marker_alpha.value()),
        }

    def trace_style(self) -> dict:
        """Appearance of the 2D cursor traces."""
        return {
            "color": self._trace_colour.color(),
            "width": float(self._trace_width.value()),
            "dash": self._trace_dash.currentData(),
            "alpha": float(self._trace_alpha.value()),
        }

    def opacity(self) -> float:
        return float(self._opacity.value())

    def label_scale(self) -> float:
        return float(self._label_scale.value())

    def styles(self) -> list[dict]:
        """One dict per slot: color, neg_color (None = automatic), style,
        width."""
        return [
            {
                "color": self._swatches[i].color(),
                "neg_color": self._negatives[i].explicit(),
                "style": self._style_combos[i].currentData(),
                "width": _clamp_width(self._width_spins[i].value()),
            }
            for i in range(SLOT_COUNT)
        ]
