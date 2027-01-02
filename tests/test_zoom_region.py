"""0.10.5: X zoom and Y zoom select a region with the mouse on the main plot.

Reported on 0.10.3: "main canvas x zoom does not work as before like pp which I
can select region by mouse. main canvas y zoom is something wrong". Driven with
real mouse events on the main window.
"""

# ruff: noqa: F811 - the fixtures below are imported by name
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from .test_click_is_not_a_zoom import canvas as spectra  # noqa: F401 - two 1D spectra
from .test_peaks_panel import (  # noqa: F401 - fixtures
    _at,
    _settle,
    both,
    expno,
    second,
    window,
)

pytestmark = pytest.mark.usefixtures("qapp")


def drag(canvas, a: QPoint, b: QPoint, release=True) -> None:
    widget = canvas._canvas
    QTest.mouseMove(widget, a)
    QTest.mousePress(widget, Qt.LeftButton, pos=a)
    for step in range(1, 5):
        QTest.mouseMove(widget, a + (b - a) * step / 4)
        QTest.qWait(1)
    if release:
        QTest.mouseRelease(widget, Qt.LeftButton, pos=b)


@pytest.mark.parametrize("follow", [False, True])
@pytest.mark.parametrize("bar", ["main", "pp"])
def test_x_zoom_pressed_in_either_window_selects_on_the_main_plot(
        both, qtbot, bar, follow):
    pp, plot = both._peaks_panel, both._canvas
    pp.follow.setChecked(follow)
    _settle(qtbot, both)
    button = (both._adjustment_bar if bar == "main" else pp.range_bar)._zoom_toggle
    QTest.mouseClick(button, Qt.LeftButton)
    assert both._adjustment_bar._zoom_toggle.isChecked() and plot.zoom_mode()
    assert pp.range_bar._zoom_toggle.isChecked() and pp.plot.zoom_mode()
    theirs = pp.plot.map_view()
    drag(plot, _at(plot, 112.0, 9.8), _at(plot, 120.0, 8.5))
    _settle(qtbot, both)
    assert np.allclose(plot.map_view(), ((9.8, 8.5), (120.0, 112.0)), atol=0.2)
    if follow:
        assert np.allclose(pp.plot.map_view(), plot.map_view())
    else:
        assert pp.plot.map_view() == theirs


@pytest.mark.parametrize("which", ["main", "pp"])
def test_y_zoom_drag_selects_heights_of_a_2d(both, qtbot, which):
    """It selected nothing, and moved the selected spectrum instead."""
    plot = both._canvas if which == "main" else both._peaks_panel.plot
    both._canvas.select_trace(0)
    both._adjustment_bar._y_zoom_toggle.click()
    wide = plot.map_view()[0]
    drag(plot, _at(plot, 112.0, 9.8), _at(plot, 120.0, 8.5))
    _settle(qtbot, both)
    f2, f1 = plot.map_view()
    assert f2 == wide and np.allclose(f1, (120.0, 112.0), atol=0.3)
    assert plot.traces[0].y_offset == 0
    plot.undo()
    assert not np.allclose(plot.map_view()[1], f1)


def _spot(canvas, x, y) -> QPoint:
    widget = canvas._canvas
    widget.draw()
    at = canvas._axes.transAxes.transform((x, y)) / widget.device_pixel_ratio
    return QPoint(round(at[0]), round(widget.height() - at[1]))


def test_y_zoom_drag_in_1d_overlay_zooms_and_moves_nothing(spectra):
    spectra.select_trace(0)
    spectra.set_y_zoom_mode(True)
    a, b = _spot(spectra, 0.3, 0.25), _spot(spectra, 0.4, 0.75)
    low, high = spectra._axes.get_ylim()
    wide = spectra._axes.get_xlim()
    drag(spectra, a, b)
    assert spectra._axes.get_xlim() == wide
    assert np.allclose(spectra._axes.get_ylim(),
                       (low + (high - low) * 0.25, low + (high - low) * 0.75),
                       atol=(high - low) * 0.01)
    assert all(t.y_offset == 0 for t in spectra.traces)


def test_y_zoom_drag_in_a_stack_magnifies_and_keeps_the_lanes(spectra):
    spectra.set_arrangement(spectra.ARRANGEMENT_STACKED)
    spectra.select_trace(0)
    spectra.set_y_zoom_mode(True)
    a, b = _spot(spectra, 0.3, 0.25), _spot(spectra, 0.4, 0.75)
    frame = spectra._axes.get_ylim()
    drag(spectra, a, b)
    assert spectra.stack_gain() == pytest.approx(2.0, rel=0.03)
    assert spectra._axes.get_ylim() == frame
    assert all(t.y_offset == 0 for t in spectra.traces)


@pytest.mark.parametrize("mode", ["set_zoom_mode", "set_y_zoom_mode"])
def test_the_box_is_drawn_without_rendering_the_plot_again(spectra, qtbot, mode):
    """Large maps with peak lists take long to render; the box has to keep up."""
    getattr(spectra, mode)(True)
    assert spectra._canvas.cursor().shape() == Qt.CrossCursor
    a, b = _spot(spectra, 0.3, 0.2), _spot(spectra, 0.7, 0.8)
    qtbot.wait(20)
    QTest.mouseMove(spectra._canvas, a)
    QTest.mousePress(spectra._canvas, Qt.LeftButton, pos=a)
    qtbot.wait(20)
    drawn = []
    spectra._canvas.mpl_connect("draw_event", lambda _e: drawn.append(1))
    before = spectra._canvas.grab().toImage()
    drawn.clear()
    for step in range(1, 5):
        QTest.mouseMove(spectra._canvas, a + (b - a) * step / 4)
        qtbot.wait(5)
    assert not drawn
    assert spectra._canvas.grab().toImage() != before
    QTest.mouseRelease(spectra._canvas, Qt.LeftButton, pos=b)
    assert spectra._zoom_band is None
    getattr(spectra, mode)(False)
    assert spectra._canvas.cursor().shape() == Qt.ArrowCursor
