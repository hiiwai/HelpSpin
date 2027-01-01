"""Keeps one 2D spectrum looking the same on two SpectrumCanvas widgets.

The canvas the user acts on leads; the other takes its range, contour settings
and colours once the action pauses, so a turn of the wheel is not drawn twice
at every notch.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from .spectrum_canvas import SpectrumCanvas


class MapLink(QObject):
    PAUSE_MS = 60

    def __init__(self, main: SpectrumCanvas, other: SpectrumCanvas, parent=None):
        super().__init__(parent)
        self._main, self._other = main, other
        self._path: Path | None = None
        self._leader: SpectrumCanvas | None = None       # waiting to be followed
        self._taking = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.PAUSE_MS)
        self._timer.timeout.connect(self._follow)
        main.mapsDrawn.connect(lambda: self._drawn(main))
        other.mapsDrawn.connect(lambda: self._drawn(other))

    def join(self, path: Path | None) -> None:
        """Link this spectrum from now on, the main plot leading at first."""
        self._path = path
        self._leader = self._main
        self._follow()

    def copy(self, path: Path) -> None:
        """Make the other canvas show it as the main one does now, once."""
        self.join(path)
        self._path = None

    def busy(self) -> bool:
        return self._timer.isActive()

    def _drawn(self, canvas: SpectrumCanvas) -> None:
        # While one side waits to be followed, a redraw of the other (peaks,
        # selection) still shows the old state and must not win.
        if self._taking or self._path is None or self._leader not in (None, canvas):
            return
        if not self._other.isVisible():
            return
        self._leader = canvas
        self._timer.start()

    def _follow(self) -> None:
        self._timer.stop()
        leader, self._leader = self._leader, None
        if leader is None or self._path is None:
            return
        state = leader.map_state(self._path)
        if state is None:
            return
        self._taking = True
        try:
            follower = self._other if leader is self._main else self._main
            follower.take_map_state(self._path, state)
        finally:
            self._taking = False
