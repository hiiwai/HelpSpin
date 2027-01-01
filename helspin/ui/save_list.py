"""Asked before a peak list is saved: is it a point of a titration or a
temperature series, and which one?"""

from __future__ import annotations

import math

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from ..domain.peak_list import Point


def to_number(text: str) -> float | None:
    """A typed value; "12,5" is 12.5, empty is None. ValueError otherwise."""
    text = text.strip().replace(",", ".")
    if not text:
        return None
    value = float(text)
    if not (math.isfinite(value) and value >= 0):
        raise ValueError(text)
    return value


class SaveListDialog(QDialog):
    def __init__(self, stem: str, suggested: Point, in_series: bool, parent=None,
                 bruker: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Save peak list")
        self._stem = stem
        self.series = QGroupBox("Point of a titration or temperature series")
        self.series.setCheckable(True)
        self.series.setChecked(in_series)
        self.number = QSpinBox()
        self.number.setRange(1, 999)
        self.number.setValue(suggested.number)
        self.ligand, self.protein, self.kelvin = QLineEdit(), QLineEdit(), QLineEdit()
        form = QFormLayout(self.series)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.addRow("Number", self.number)
        for name, box, value in (("Ligand (\u00b5M)", self.ligand, suggested.ligand),
                                 ("Protein (\u00b5M)", self.protein, suggested.protein),
                                 ("Temperature (K)", self.kelvin, suggested.kelvin)):
            box.setPlaceholderText("not known")
            box.setText("" if value is None else f"{value:g}")
            box.textChanged.connect(self._sync)
            form.addRow(name, box)
        self.says = QLabel()
        self.says.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText("Save as\u2026")
        self.for_bruker = False
        self.bruker = self.buttons.addButton("For Dynamics Center",
                                             QDialogButtonBox.ActionRole)
        self.bruker.setToolTip(
            "Writes peaklist.xml into the spectrum's own pdata folder, where Bruker\n"
            "Dynamics Center and TopSpin look for it. A list of another program that\n"
            "is there already is kept under another name.")
        self.bruker.setVisible(bruker)
        self.bruker.clicked.connect(self._to_bruker)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.series)
        layout.addWidget(self.says)
        layout.addWidget(self.buttons)
        self.number.valueChanged.connect(self._sync)
        self.series.toggled.connect(self._sync)
        self._sync()

    def _to_bruker(self) -> None:
        self.for_bruker = True
        self.accept()

    def point(self) -> Point | None:
        """None for a list on its own. ValueError for a value that is none."""
        if not self.series.isChecked():
            return None
        return Point(self.number.value(), *(to_number(box.text()) for box in
                                            (self.ligand, self.protein, self.kelvin)))

    def name(self) -> str:
        number = f"{self.number.value():02d}_" if self.series.isChecked() else ""
        return f"{number}{self._stem}.peaks"

    def _sync(self, *_args) -> None:
        try:
            self.point()
            text, good = f"File name: {self.name()}", True
        except ValueError:
            text, good = "Concentrations and temperature have to be numbers.", False
        self.says.setText(text)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(good)
        self.bruker.setEnabled(good)
