"""The TRACT Overview is ONE figure with two panels, as tract_core drew it.

Reported on 0.9.39: "gives space between two graphs and I cannot make the
identical figure any more". Two canvases in a splitter were saved one at a
time, with a gap and frames of different heights. Now both panels share one
canvas and are saved together, 12 x 4.6 in; the oracle is the standalone
tool's own plot_result.
"""

from __future__ import annotations

import io

import numpy as np
import pytest
from matplotlib.figure import Figure
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from helspin.ui import tract_panel as tp
from helspin.ui.tract_panel import TractPanel

from . import tract_reference_core as ref
from .tract_fixtures import make_tract

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture(scope="module")
def gb1(tmp_path_factory):
    folder = tmp_path_factory.mktemp("overview") / "GB1" / "3"
    return make_tract(folder, noise=4e4)["folder"]


@pytest.fixture
def panel(qtbot, gb1):
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.resize(1360, 820)
    widget.show()
    widget.load(gb1)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    widget.overview.draw()
    yield widget
    widget.shutdown()
    qtbot.waitUntil(lambda: widget._job is None, timeout=20000)


def pixels(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def spot(plot, fx=0.5, fy=0.5):
    """Widget position at a fraction (from bottom left) of a panel's frame."""
    box, canvas = plot.axes.get_position(), plot.canvas
    return QPointF((box.x0 + fx * box.width) * canvas.width(),
                   (1 - box.y0 - fy * box.height) * canvas.height())


def mouse(canvas, kind, pos, button=Qt.NoButton, buttons=Qt.NoButton):
    QApplication.sendEvent(canvas, QMouseEvent(
        kind, pos, QPointF(canvas.mapToGlobal(pos.toPoint())), button, buttons,
        Qt.NoModifier))


def wheel(canvas, pos, delta=120, modifiers=Qt.NoModifier):
    QApplication.sendEvent(canvas, QWheelEvent(
        pos, QPointF(canvas.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, delta),
        Qt.NoButton, modifiers, Qt.NoScrollPhase, False))


def state(panel):
    fig = panel.overview.figure
    fig.canvas.draw()
    return (tuple(fig.get_size_inches()), fig.dpi, fig.get_layout_engine(),
            [ax.get_visible() for ax in fig.axes],
            [ax.get_subplotspec() for ax in fig.axes],
            [tuple(np.round(ax.get_position().bounds, 6)) for ax in fig.axes],
            [(ax.get_xlim(), ax.get_ylim()) for ax in fig.axes])


# ------------------------------------------------------------- the figure


def test_both_panels_are_one_figure_with_level_frames(panel):
    assert panel.tabs.widget(0) is panel.overview
    assert panel.decay_plot.figure is panel.stack_plot.figure is panel.overview.figure
    assert panel.overview.figure.axes == [panel.decay_plot.axes, panel.stack_plot.axes]
    left, right = (ax.get_position() for ax in panel.overview.figure.axes)
    assert left.y0 == pytest.approx(right.y0) and left.y1 == pytest.approx(right.y1)
    assert left.width == pytest.approx(right.width, rel=1e-6)
    assert 0 < right.x0 - left.x1 < 0.03                    # no gap to speak of


@pytest.mark.parametrize("dpi", [100, 130, 300])
def test_saved_overview_is_the_figure_of_the_standalone_tool(panel, gb1, tmp_path, dpi):
    data = ref.load_bruker(gb1)
    fig = Figure(figsize=(12, 4.6))
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig)
    ref.plot_result(ref.analyse(data, ref.Settings()), fig=fig, title="GB1/3")
    fig.savefig(tmp_path / "original.png", dpi=dpi)
    panel.save_image(tmp_path / "helspin.png", dpi=dpi)
    a, b = pixels(tmp_path / "original.png"), pixels(tmp_path / "helspin.png")
    assert a.shape == b.shape == (round(4.6 * dpi), 12 * dpi, 3)
    differing = np.abs(a - b).max(axis=2) > 40
    assert differing.mean() < 1e-4


def test_saved_overview_does_not_depend_on_the_window(panel, tmp_path):
    first = pixels(panel.save_image(tmp_path / "a.png", dpi=80))
    panel.resize(1000, 560)
    QApplication.processEvents()
    second = pixels(panel.save_image(tmp_path / "b.png", dpi=80))
    panel.overview.figure.set_dpi(200)                          # a Retina screen
    third = pixels(panel.save_image(tmp_path / "c.png", dpi=80))
    assert np.array_equal(first, second) and np.array_equal(first, third)


@pytest.mark.parametrize("suffix", ["png", "jpg", "tif", "svg", "pdf", "eps", "ps",
                                    "pptx"])
def test_every_format_leaves_the_window_alone(panel, tmp_path, suffix):
    before = state(panel)
    out = panel.save_image(tmp_path / f"o.{suffix}", dpi=60)
    assert out.stat().st_size > 1000
    if suffix == "svg":
        text = out.read_text(encoding="utf-8")
        assert "relaxation delay (ms)" in text and "¹H (ppm)" in text
        assert 'width="864pt" height="331.2pt"' in text                  # 12 x 4.6 in
    if suffix == "pptx":
        from pptx import Presentation
        from pptx.util import Inches
        deck = Presentation(str(out))
        assert (deck.slide_width, deck.slide_height) == (Inches(12), Inches(4.6))
    assert state(panel) == before


def test_one_panel_alone(panel, tmp_path):
    before = state(panel)
    left = pixels(panel.save_image(tmp_path / "l.png", dpi=100, plot=panel.decay_plot))
    right = pixels(panel.save_image(tmp_path / "r.png", dpi=100, plot=panel.stack_plot))
    assert left.shape == right.shape == (460, 600, 3)
    assert not np.array_equal(left, right)
    for image in (left, right):                     # the frame spans the image
        dark = np.where((image.max(axis=2) < 40).sum(axis=0) > 300)[0]
        assert dark.min() < 90 and dark.max() > 570
    assert state(panel) == before


def test_a_failed_save_puts_the_window_back(panel, tmp_path, monkeypatch):
    before = state(panel)
    for plot in (None, panel.decay_plot):
        with pytest.raises(tp.TractError):
            panel.save_image(tmp_path / "missing" / "x.png", plot=plot)
        assert state(panel) == before

    def broken(*_args, **_kwargs):
        raise RuntimeError("no clipboard")
    monkeypatch.setattr(tp, "copy_figure_to_clipboard", broken)
    with pytest.raises(tp.TractError):
        panel.copy_image()
    assert state(panel) == before


def test_copy_image_copies_both_panels(panel):
    class Clip:
        image = None

        def setImage(self, image):
            Clip.image = image

    panel.copy_image(dpi=50, clipboard=Clip())
    assert (Clip.image.width(), Clip.image.height()) == (600, 230)
    panel.copy_image(panel.stack_plot, dpi=50, clipboard=Clip())
    assert (Clip.image.width(), Clip.image.height()) == (300, 230)


def test_saving_draws_a_window_never_shown(qtbot, gb1, tmp_path):
    widget = TractPanel()
    qtbot.addWidget(widget)
    with pytest.raises(tp.TractError):
        widget.save_image(tmp_path / "none.png")
    widget.load(gb1)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    assert not widget.overview.has_content()
    out = widget.save_image(tmp_path / "x.png", dpi=50)
    assert widget.overview.has_content() and pixels(out).shape == (230, 600, 3)
    assert widget.default_image_name() == "GB1_3_tract_overview.png"
    widget.shutdown()


def test_menu_saves_the_whole_figure_or_one_panel(panel, monkeypatch):
    asked = []
    monkeypatch.setattr(panel, "_save_image", lambda plot=None: asked.append(plot))
    monkeypatch.setattr(panel, "_copy_image", lambda plot=None: asked.append(plot))
    for plot in panel.overview.panels:
        asked.clear()
        actions = {a.text(): a for a in panel.build_plot_menu(plot).actions()}
        for text in ("Save image…", "Copy image", "Save this panel only…",
                     "Copy this panel only"):
            actions[text].trigger()
        assert asked == [panel.overview, panel.overview, plot, plot]
    texts = [a.text() for a in panel.build_plot_menu(panel.short_plot).actions()]
    assert "Save this panel only…" not in texts


# ------------------------------------------------------------ interaction


def test_panel_at_picks_the_panel_under_the_pointer(panel):
    canvas = panel.overview
    for plot in canvas.panels:
        for fx in (0.01, 0.5, 0.99):
            assert canvas.panel_at(spot(plot, fx)) is plot
    assert canvas.panel_at(QPoint(0, 5)) is panel.decay_plot          # axis labels
    assert canvas.panel_at(QPoint(canvas.width(), 5)) is panel.stack_plot


def test_wheel_zooms_only_the_spectra(panel):
    canvas, left, right = panel.overview, panel.decay_plot.axes, panel.stack_plot.axes
    view = left.get_xlim(), left.get_ylim()
    wheel(canvas, spot(panel.decay_plot))
    assert (left.get_xlim(), left.get_ylim()) == view
    high, low = right.get_xlim()
    under = panel.stack_plot.data_point_at(spot(panel.stack_plot, 0.3))
    wheel(canvas, spot(panel.stack_plot, 0.3))
    new_high, new_low = right.get_xlim()
    assert new_high - new_low == pytest.approx(0.85 * (high - low))
    assert new_high > new_low                                  # still ppm, right to left
    assert panel.stack_plot.data_point_at(spot(panel.stack_plot, 0.3))[0] == (
        pytest.approx(under[0], abs=1e-6))
    ylim = right.get_ylim()
    wheel(canvas, spot(panel.stack_plot), modifiers=Qt.ShiftModifier)
    assert np.ptp(right.get_ylim()) == pytest.approx(0.85 * np.ptp(ylim))
    assert (left.get_xlim(), left.get_ylim()) == view


def test_crosshair_is_in_one_panel_at_a_time(panel):
    canvas = panel.overview
    mouse(canvas, QEvent.MouseMove, spot(panel.decay_plot))
    assert panel.decay_plot._crosshair and not panel.stack_plot._crosshair
    mouse(canvas, QEvent.MouseMove, spot(panel.stack_plot))
    assert panel.stack_plot._crosshair and not panel.decay_plot._crosshair
    before = [ax.get_position().bounds for ax in canvas.figure.axes]
    canvas.draw()                              # the readouts do not move the frames
    assert [ax.get_position().bounds for ax in canvas.figure.axes] == before
    canvas.clear_crosshair()
    assert not panel.stack_plot._crosshair


def test_drag_pans_the_spectra_and_not_the_decays(panel):
    canvas, right = panel.overview, panel.stack_plot.axes
    left_view = panel.decay_plot.axes.get_xlim()
    high, low = right.get_xlim()
    mouse(canvas, QEvent.MouseButtonPress, spot(panel.stack_plot, 0.5),
          Qt.LeftButton, Qt.LeftButton)
    mouse(canvas, QEvent.MouseMove, spot(panel.stack_plot, 0.7), buttons=Qt.LeftButton)
    assert right.get_xlim()[0] == pytest.approx(high + 0.2 * (high - low), abs=0.02)
    # the drag crosses into the other panel: no crosshair there meanwhile
    mouse(canvas, QEvent.MouseMove, spot(panel.decay_plot), buttons=Qt.LeftButton)
    assert not panel.decay_plot._crosshair
    mouse(canvas, QEvent.MouseButtonRelease, spot(panel.decay_plot), Qt.LeftButton)
    assert panel.stack_plot._pan is None
    mouse(canvas, QEvent.MouseMove, spot(panel.decay_plot, 0.4))
    assert panel.decay_plot._crosshair
    assert panel.decay_plot.axes.get_xlim() == left_view
    mouse(canvas, QEvent.MouseButtonPress, spot(panel.decay_plot), Qt.LeftButton,
          Qt.LeftButton)
    assert panel.decay_plot._pan is None and panel.stack_plot._pan is None


def test_markers_belong_to_their_panel_and_are_saved(panel, tmp_path):
    clean = pixels(panel.save_image(tmp_path / "clean.png", dpi=60))
    panel.stack_plot.context_point = panel.stack_plot.data_point_at(
        spot(panel.stack_plot, 0.5))
    assert panel.stack_plot.context_point[0] == pytest.approx(
        np.mean(panel.stack_plot.axes.get_xlim()), abs=0.02)
    assert panel.stack_plot.data_point_at(spot(panel.decay_plot)) is None
    panel.stack_plot.add_marker("vertical")
    assert len(panel.stack_plot.markers) == 1 and not panel.decay_plot.markers
    marked = pixels(panel.save_image(tmp_path / "marked.png", dpi=60))
    changed = np.where(np.abs(clean - marked).max(axis=2) > 20)[1]
    assert changed.size


def test_labels_never_reach_the_other_panel_when_zoomed(panel):
    """The delay labels sat at a fixed ppm, and a marker's value label above
    its line: zoomed in, both were drawn over the decay panel."""
    canvas, plot = panel.overview, panel.stack_plot
    plot.add_marker("vertical", 9.0)
    label = plot._marker_artists[1]
    canvas.draw()
    renderer = canvas.get_renderer()
    assert label.get_window_extent(renderer).width > 0
    assert label._check_xy(renderer)
    frames = [ax.get_position().bounds for ax in canvas.figure.axes]
    plot.axes.set_xlim(8.0, 7.0)
    canvas.draw()
    assert not label._check_xy(renderer)                     # hidden with its line
    texts = [t for t in plot.axes.texts if t is not label]
    assert len(texts) == 5
    for text in texts:
        assert text.get_window_extent(renderer).x0 >= plot.axes.bbox.x0
    assert np.allclose([ax.get_position().bounds[0::2] for ax in canvas.figure.axes],
                       [f[0::2] for f in frames], atol=0.02)    # tick labels only


def test_a_physics_change_keeps_the_zoom_of_the_spectra(qtbot, panel):
    panel.stack_plot.axes.set_xlim(9.0, 8.0)
    panel.cb_preset.setCurrentIndex(panel.preset_keys.index("lee2006"))
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert "CSA 160 ppm" in panel.decay_plot.axes.get_title()
    assert panel.stack_plot.axes.get_xlim() == (9.0, 8.0)


def test_smallest_window_and_long_name_still_lay_out(qtbot, tmp_path, recwarn):
    name = "261228GB-50%H2O-D20_H2O+D2O_salt_" * 3
    folder = make_tract(tmp_path / name / "20")["folder"]
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.show()
    widget.resize(widget.minimumSizeHint())
    widget.load(folder)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    widget.overview.resize(480, 260)
    widget.overview.draw()
    out = widget.save_image(tmp_path / "long.png", dpi=60)
    assert pixels(out).shape == (276, 720, 3)
    with widget.overview.export() as figure:
        renderer = widget.overview.get_renderer()
        left, right = (ax.title.get_window_extent(renderer) for ax in figure.axes)
        assert left.x1 < right.x0
    assert not [w for w in recwarn if "layout" in str(w.message).lower()]
    widget.shutdown()


def test_saving_twice_gives_the_same_picture(panel, tmp_path):
    """Nothing accumulates in the figure, also after saving one panel."""
    a = panel.save_image(tmp_path / "1.png", dpi=60).read_bytes()
    panel.save_image(tmp_path / "p.png", dpi=60, plot=panel.stack_plot)
    b = panel.save_image(tmp_path / "2.png", dpi=60).read_bytes()
    assert np.array_equal(pixels(io.BytesIO(a)), pixels(io.BytesIO(b)))
