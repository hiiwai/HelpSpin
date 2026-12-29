"""The TRACT Overview is ONE figure with two panels, as tract_core drew it.

Reported on 0.9.39: "gives space between two graphs and I cannot make the
identical figure any more". Two canvases in a splitter were saved one at a
time, with a gap and frames of different heights. Now both panels share one
canvas and are saved together, 12 x 4.6 in; the oracle is the standalone
tool's own plot_result.
"""

from __future__ import annotations

import inspect
import io

import numpy as np
import pytest
from matplotlib import rcParams
from matplotlib.figure import Figure
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from helspin.ui import tract_figure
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


def test_the_drawing_code_is_the_standalone_tools_line_for_line():
    """Requested: "I want to have the exact code back ... do not make new codes"."""
    def drawing(function):                   # add_labels is separate, on purpose
        lines = inspect.getsource(function).splitlines()
        return lines[lines.index("    fig.clear()"):]

    assert drawing(tract_figure.plot_result) == drawing(ref.plot_result)
    assert len(drawing(ref.plot_result)) > 35
    assert inspect.getsource(tract_figure._mono) == inspect.getsource(ref._mono)


@pytest.mark.parametrize("dpi", [100, 130, 300])
@pytest.mark.parametrize("mode", ["peaks", "region"])
def test_saved_overview_is_the_figure_of_the_standalone_tool(qtbot, panel, gb1, tmp_path,
                                                             mode, dpi):
    data = ref.load_bruker(gb1)
    fig = Figure(figsize=(12, 4.6))
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig)
    nodes = tuple(tp._floats(panel.ed_nodes.text())[0])
    ref.plot_result(ref.analyse(data, ref.Settings(mode=mode, baseline_ppm=nodes)),
                    fig=fig, title=f"{gb1.parent.name}/{gb1.name}")
    if mode == "region":
        panel.cb_mode.setCurrentIndex(1)
        qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    ours, theirs = panel.overview.figure.axes, fig.axes
    # Only words were added (0.9.43); with the same words, the same picture.
    name, tau = theirs[0].get_title().split("\n")
    assert ours[0].get_title() == f"{name}\n298 K, 600 MHz, NS 32 — {tau}"
    assert ours[1].get_title().startswith(theirs[1].get_title() + "; grey = ")
    for a, b in zip(theirs, ours, strict=True):
        a.set_title(b.get_title(), fontsize=10)
        a.set_ylabel(b.get_ylabel())
    for a, b in zip(theirs[0].get_legend().get_texts(),
                    ours[0].get_legend().get_texts(), strict=True):
        assert b.get_text().replace(" (fast)", "").replace(" (slow)", "") == a.get_text()
        a.set_text(b.get_text())
    fig.subplots_adjust(**{k: rcParams[f"figure.subplot.{k}"] for k in (
        "left", "right", "bottom", "top", "wspace", "hspace")})
    fig.tight_layout()
    assert [a.get_xlim() for a in ours] == [a.get_xlim() for a in theirs]
    assert np.allclose([a.get_ylim() for a in ours], [a.get_ylim() for a in theirs])
    fig.savefig(tmp_path / "original.png", dpi=dpi)
    panel.save_image(tmp_path / "helspin.png", dpi=dpi)
    a, b = pixels(tmp_path / "original.png"), pixels(tmp_path / "helspin.png")
    assert a.shape == b.shape == (round(4.6 * dpi), 12 * dpi, 3)
    assert np.abs(a - b).max() <= 40                      # sub-pixel rounding at most
    assert (np.abs(a - b).max(axis=2) > 8).mean() < 1e-4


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
    assert np.allclose([ax.get_position().bounds for ax in canvas.figure.axes], before)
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


# ------------------------------------------- new axes at every analysis


def test_everything_still_works_on_the_axes_of_the_next_analysis(qtbot, panel):
    """plot_result makes new axes each time; the window must follow them."""
    canvas = panel.overview
    mouse(canvas, QEvent.MouseMove, spot(panel.stack_plot))
    panel.stack_plot.add_marker("vertical", 9.0)
    panel.decay_plot.add_marker("horizontal", 0.5)
    old = [p.axes for p in canvas.panels]
    for _ in range(2):
        panel.btn_run.click()
        qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    canvas.draw()
    new = [p.axes for p in canvas.panels]
    assert new == canvas.figure.axes and not set(new) & set(old)
    assert panel.stack_plot.markers == [("vertical", 9.0)]
    for plot in canvas.panels:                       # one line and one label each
        assert len(plot._marker_artists) == 2
        assert all(a.axes is plot.axes for a in plot._marker_artists)
        mouse(canvas, QEvent.MouseMove, spot(plot))
        assert plot._crosshair and plot._crosshair[0].axes is plot.axes
    high, low = panel.stack_plot.axes.get_xlim()
    wheel(canvas, spot(panel.stack_plot))
    assert np.ptp(panel.stack_plot.axes.get_xlim()) == pytest.approx(0.85 * (high - low))


def test_an_analysis_that_arrives_during_a_drag(qtbot, panel):
    canvas = panel.overview
    mouse(canvas, QEvent.MouseButtonPress, spot(panel.stack_plot), Qt.LeftButton,
          Qt.LeftButton)
    assert panel.stack_plot._pan is not None
    panel.btn_run.click()
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert panel.stack_plot._pan is None
    view = panel.stack_plot.axes.get_xlim()
    canvas.draw()
    mouse(canvas, QEvent.MouseMove, spot(panel.stack_plot, 0.8), buttons=Qt.LeftButton)
    mouse(canvas, QEvent.MouseButtonRelease, spot(panel.stack_plot, 0.8), Qt.LeftButton)
    assert panel.stack_plot.axes.get_xlim() == view


def test_margins_follow_the_window_after_drawing(panel):
    """tight_layout() inside plot_result switches the automatic layout off."""
    canvas = panel.overview
    for width, height in ((1400, 900), (700, 320)):
        canvas.resize(width, height)
        canvas.draw()
        inside = canvas.figure.bbox
        for ax in canvas.figure.axes:
            box = ax.get_tightbbox(canvas.get_renderer(), for_layout_only=True)
            assert box.x0 >= 0 and box.y0 >= 0
            assert box.x1 <= inside.width and box.y1 <= inside.height
        left, right = (ax.get_position() for ax in canvas.figure.axes)
        assert (left.y0, left.y1) == pytest.approx((right.y0, right.y1))
        assert 0 < (right.x0 - left.x1) * width < 45


def test_a_failed_drawing_leaves_empty_frames_and_the_next_one_works(qtbot, panel,
                                                                     monkeypatch):
    def broken(_res, fig, title=""):
        fig.clear()
        raise ValueError("no such region")
    with monkeypatch.context() as m:
        m.setattr(tp, "plot_result", broken)
        panel.btn_run.click()
        qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert "no such region" in panel.notes.text()
    assert not panel.overview.has_content()
    assert [p.axes for p in panel.overview.panels] == panel.overview.figure.axes
    panel.btn_run.click()
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert panel.overview.has_content() and panel.error == ""


def test_an_unreadable_experiment_clears_the_overview(qtbot, panel, tmp_path):
    folder = make_tract(tmp_path / "bad" / "1")["folder"]
    (folder / "ser").unlink()
    panel.load(folder)
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert not panel.overview.has_content()
    assert not panel.decay_plot.axes.get_title()
    panel.overview.draw()
    mouse(panel.overview, QEvent.MouseMove, spot(panel.stack_plot))
    assert not panel.stack_plot._crosshair


@pytest.mark.parametrize("pulprog", ["tractf2gpphwg.iw", "tractf3gpphwg"])
def test_a_400_mhz_experiment_with_few_delays(qtbot, tmp_path, pulprog):
    vd = "\n".join(["10u", "20m", "60m", "120m"]) + "\n"
    folder = make_tract(tmp_path / "GB1_salt" / "20", field=400.23, td=1024,
                        pulprog=pulprog, vd_text=vd)["folder"]
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.show()
    widget.load(folder)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    assert widget.error == "" and widget.overview.has_content()
    assert "400.23 MHz" in widget.summary.text()
    title = widget.decay_plot.axes.get_title()
    assert title.startswith(
        f"GB1_salt/{widget.data.folder.name}\n298 K, 400 MHz, NS 32 — τc = ")
    svg = widget.save_image(tmp_path / "f.svg").read_text(encoding="utf-8")
    assert "298 K, 400 MHz, NS 32" in svg
    assert "1st of pair (fast)" in svg and "2nd of pair (slow)" in svg
    widget.sp_field.setValue(500.0)                  # the field tau_c was made with
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    assert "298 K, 500 MHz, NS 32" in widget.decay_plot.axes.get_title()
    assert [t.get_text() for t in widget.stack_plot.axes.texts] == [
        "0.01 ms", "20 ms", "60 ms", "120 ms"]
    widget.shutdown()


# ------------------------------------------------------------------ labels


def labels(widget):
    left, right = widget.overview.figure.axes
    return (left.get_ylabel(), right.get_title(),
            [t.get_text().split(":")[0] for t in left.get_legend().get_texts()])


def test_the_figure_says_fast_slow_and_what_was_integrated(qtbot, panel):
    """Reported on 0.9.42: "still does not show MHz the field and ns ...
    important for comparison", "missing fast and slow too in the plot"."""
    n = len(panel.result.peaks)
    assert "298 K, 600 MHz, NS 32 — τc = " in panel.decay_plot.axes.get_title()
    assert labels(panel) == (
        f"I / I(10 µs), sum of {n} peak windows",
        "1st (red) / 2nd (blue) of pair; grey = integrated windows",
        ["1st of pair (fast)", "2nd of pair (slow)"])
    for _ in range(2):                              # words are not added twice
        panel.btn_run.click()
        qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert panel.decay_plot.axes.get_title().count("MHz") == 1
    assert labels(panel)[1].count("grey") == 1
    panel.sp_npk.setValue(1)
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert labels(panel)[0] == "I / I(10 µs), 1 peak window"
    panel.cb_mode.setCurrentIndex(1)
    qtbot.waitUntil(lambda: not panel.busy, timeout=20000)
    assert labels(panel)[:2] == (
        "I / I(10 µs), region 7.8–10.5 ppm",
        "1st (red) / 2nd (blue) of pair; grey = integrated region")
    panel.tabs.setCurrentIndex(1)
    for plot in (panel.short_plot, panel.long_plot):
        assert [t.get_text() for t in plot.axes.get_legend().get_texts()] == [
            "1st of pair (fast)", "2nd of pair (slow)"]


def test_a_swapped_pair_is_labelled_by_its_rates(qtbot, tmp_path):
    vd = "\n".join(["5m", "20m", "40m", "80m", "150m", "300m"]) + "\n"
    folder = make_tract(tmp_path / "sw" / "1", swap=True, vd_text=vd)["folder"]
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.show()
    widget.load(folder)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    assert widget.result.fit_b.rate > widget.result.fit_a.rate
    ylabel, _, legend = labels(widget)
    assert legend == ["1st of pair (slow)", "2nd of pair (fast)"]
    assert ylabel.startswith("I / I(5 ms), ")
    widget.shutdown()


@pytest.mark.parametrize("acqus, temperature, field, expected", [
    ({"NS": 4}, 298.0, 600.13, "298 K, 600 MHz, NS 4"),
    ({"NS": 128}, 298.1498, 400.23, "298 K, 400 MHz, NS 128"),
    ({}, 283.0, 799.7, "283 K, 800 MHz"),
    ({"NS": 0}, float("nan"), 400.23, "400 MHz"),
    ({"NS": "?"}, 0.0, float("nan"), ""),
])
def test_conditions_leave_out_what_is_missing(acqus, temperature, field, expected):
    from types import SimpleNamespace
    data = SimpleNamespace(acqus=acqus, temperature=temperature)
    assert tract_figure.conditions(data, field) == expected


def test_an_experiment_without_ns_or_temperature_still_plots(qtbot, tmp_path):
    folder = make_tract(tmp_path / "old" / "1")["folder"]
    acqus = folder / "acqus"
    acqus.write_text("\n".join(line for line in acqus.read_text().splitlines()
                               if not line.startswith(("##$NS", "##$TE"))) + "\n")
    widget = TractPanel()
    qtbot.addWidget(widget)
    widget.show()
    widget.load(folder)
    qtbot.waitUntil(lambda: not widget.busy, timeout=20000)
    assert widget.error == "" and widget.notes.text() == ""
    assert widget.decay_plot.axes.get_title().startswith(
        f"old/{widget.data.folder.name}\n600 MHz — τc = ")
    widget.shutdown()


@pytest.mark.parametrize("width", [480, 700, 980, 1400])
def test_titles_never_overlap_on_screen(panel, width):
    canvas = panel.overview
    canvas.setMinimumSize(10, 10)
    canvas.resize(width, 400)
    canvas.draw()
    renderer = canvas.get_renderer()
    left, right = (ax.title.get_window_extent(renderer) for ax in canvas.figure.axes)
    assert left.x1 < right.x0
    size = panel.decay_plot.axes.title.get_fontsize()
    assert size == 10 if width == 1400 else 4 <= size <= 10
    legend = panel.decay_plot.axes.get_legend().get_window_extent(renderer)
    frame = panel.decay_plot.axes.get_window_extent(renderer)
    assert legend.width <= frame.width


def test_text_is_full_size_again_after_a_small_window_and_after_saving(panel, tmp_path):
    canvas = panel.overview
    canvas.setMinimumSize(10, 10)
    entry = panel.decay_plot.axes.get_legend().get_texts()[0]
    for width, full in ((480, False), (1400, True)):
        canvas.resize(width, 500)
        canvas.draw()
        size = panel.decay_plot.axes.title.get_fontsize(), entry.get_fontsize()
        assert (size == (10, 9)) is full
        panel.save_image(tmp_path / f"{width}.png", dpi=60)
        canvas.draw()
        again = panel.decay_plot.axes.title.get_fontsize(), entry.get_fontsize()
        assert again == pytest.approx(size, abs=0.1)
    assert np.array_equal(pixels(tmp_path / "480.png"), pixels(tmp_path / "1400.png"))


def test_the_saved_title_is_full_size_for_ordinary_names(panel):
    with panel.overview.export() as figure:
        assert [ax.title.get_fontsize() for ax in figure.axes] == [10, 10]
