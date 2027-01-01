"""Application entry point.

Shell layout, modelled on the reference screening-app screenshot the user
provided: a button toolbar across the top, an explorer down the left, the
main working area in the centre, and an adjustable control strip along the
bottom.

    +-----------------------------------------------------------+
    |  [Add Data Root]  [New Figure]  [Preferences]   [About]   |  <- toolbar
    +---------------+---------------------------------------------+
    |               |                                             |
    |   dataset     |            canvas placeholder               |
    |   browser     |     (milestone 3 replaces this content)     |
    |  (left panel) |                                             |
    |               |                                             |
    +---------------+---------------------------------------------+
    |  ppm  [Full][Left][Right]  [ left ] to [ right ]  recent v |  <- adjustment bar
    +-----------------------------------------------------------+

Everything left of "Preferences" and below the canvas is real and tested,
including "New Figure" now: it opens a real dialog, builds a real (tested)
Project via domain.layout, and swaps the placeholder for a working BoxCanvas
that accepts drags from the browser. Actually plotting a dropped spectrum is
still not implemented (see nmrglue_reader.py) -- a filled slot shows its
colour and the dataset's label, not a trace. "Preferences" remains a stub,
named honestly as not-yet-implemented rather than left silently absent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import CONTACT_EMAIL, VERSION_TEXT, __version__
from .core.settings import (
    load_data_roots,
    load_display_prefs,
    load_follow_main_zoom,
    load_slot_styles,
    save_data_roots,
    save_display_prefs,
    save_follow_main_zoom,
    save_slot_styles,
)
from .domain.ports import DataRoot
from .ui.adjustment_bar import AdjustmentBar
from .ui.browser import DatasetBrowser
from .ui.preferences_dialog import PreferencesDialog
from .ui.spectrum_canvas import SpectrumCanvas
from .ui.spectrum_list_panel import SpectrumListPanel
from .ui.toolbar_layout import CheckedLabelFix, ToolbarFitter, build_quit_toolbar

APP_TITLE = "HelSpin"


TRACT_TIP = (
    "Rotational correlation time of the selected TRACT (tractf3gpphwg)\n"
    "experiment, in its own window."
)


PEAKS_TIP = (
    "Automatic peak picking (MR-Ai) of the 2D selected in Loaded spectra, in\n"
    "its own window. With no 2D on the plot: of the 2D or 3D selected in the\n"
    "explorer."
)


def app_icon() -> QIcon:
    """The window / taskbar icon, or an empty QIcon if it is missing.

    Empty rather than raising: a missing resource should cost the icon, not
    the application. Qt scales the single 512px source to whatever the
    platform asks for.
    """
    path = Path(__file__).resolve().parent / "resources" / "icon.png"
    return QIcon(str(path)) if path.is_file() else QIcon()


class _ExplorerWindow(QWidget):
    """Top-level window that hosts the explorer while it is detached.

    QDockWidget was tried first and proved unreliable here: a floated dock kept
    a stale geometry, re-docking left the central area not re-laid-out, and
    closing the floating window could leave the tree drawn over the main
    window. Re-parenting the widget explicitly between the splitter and a
    plain window is predictable, and closing simply hands it back.
    """

    def __init__(self, owner):
        super().__init__(None)
        self._owner = owner
        self.setWindowTitle("Data explorer")
        self.setWindowIcon(app_icon())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self._layout = layout

    def closeEvent(self, event):
        # Hand the explorer back rather than letting it disappear with the
        # window -- otherwise there is no way to get it again.
        self._owner._attach_browser()
        event.accept()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} {VERSION_TEXT}")
        self.setWindowIcon(app_icon())
        self.resize(1000, 640)

        self._browser = DatasetBrowser(load_data_roots())
        # The canvas is a real, drop-ready spectrum view from the start --
        # no 'New Figure' step required. Drag datasets straight onto it.
        self._canvas = SpectrumCanvas()
        # Appearance saved from a previous run becomes the default.
        _saved_styles = load_slot_styles()
        if _saved_styles:
            self._canvas.apply_styles(_saved_styles)
        self._adjustment_bar = AdjustmentBar()

        # Left/centre split: browser vs. canvas. Centre gets the lion's
        # share of the space -- the browser only needs to be wide enough to
        # read sample names and PULPROG comfortably.
        self._spectrum_list = SpectrumListPanel()
        self._explorer_window = None
        self._horizontal_split = QSplitter(Qt.Horizontal)
        self._horizontal_split.addWidget(self._browser)
        self._horizontal_split.addWidget(self._canvas)
        self._horizontal_split.addWidget(self._spectrum_list)
        self._horizontal_split.setStretchFactor(0, 0)
        self._horizontal_split.setStretchFactor(1, 1)
        self._horizontal_split.setStretchFactor(2, 0)
        self._horizontal_split.setSizes([280, 720, 220])
        # Force the canvas to take every pixel the window can give it.
        # Without an explicit expanding policy the central area could keep a
        # stale size after the explorer dock was floated, leaving dead grey
        # space around the plot.
        self._canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._canvas.setMinimumSize(200, 150)
        self._spectrum_list.setSizePolicy(
            QSizePolicy.Preferred, QSizePolicy.Expanding
        )
        self._spectrum_list.setMaximumWidth(320)
        self._horizontal_split.setCollapsible(1, False)

        # That, plus the adjustment bar, stacked vertically.
        self._vertical_split = QSplitter(Qt.Vertical)
        self._vertical_split.addWidget(self._horizontal_split)
        self._vertical_split.addWidget(self._adjustment_bar)
        self._vertical_split.setStretchFactor(0, 1)
        self._vertical_split.setStretchFactor(1, 0)
        self.setCentralWidget(self._vertical_split)

        self._build_toolbar()
        self._build_menu()

        # The canvas is live immediately, so the ppm controls are usable from
        # the start rather than gated behind creating a figure first.
        self._adjustment_bar.set_enabled_for_figure(True)
        self._adjustment_bar.rangeChanged.connect(self._on_main_range)
        self._adjustment_bar.fullRequested.connect(self._on_full_range)
        # Left / Right: the canvas emits viewChanged, which puts the new range
        # in the boxes through _sync_ranges_from_canvas.
        self._adjustment_bar.halfRequested.connect(self._canvas.half_range)
        self._adjustment_bar.f1RangeChanged.connect(self._canvas.set_f1_range)
        self._adjustment_bar.zoomModeChanged.connect(self._canvas.set_zoom_mode)
        self._adjustment_bar.yZoomModeChanged.connect(
            self._canvas.set_y_zoom_mode
        )
        # A zoom performed ON THE PLOT has to be reflected in the range boxes,
        # or they show a range that is no longer displayed and the next Apply
        # jumps the view back.
        self._canvas.viewChanged.connect(self._sync_ranges_from_canvas)
        # Undo/redo emit viewChanged after restoring a snapshot, which may
        # change the arrangement or the contour signs as well as the ranges.
        self._canvas.viewChanged.connect(self._sync_view_buttons)
        saved_styles = load_slot_styles()
        if saved_styles:
            self._canvas.apply_styles(saved_styles)
        self._browser.dataRootRemoved.connect(self._on_data_root_removed)
        # Indexing progress goes to the status bar. A browser that is quietly
        # walking a share must say so: silence for two minutes is
        # indistinguishable from a hang, which is exactly how the old
        # all-at-once index build was experienced.
        self._browser.statusChanged.connect(self._on_browser_status)
        self._browser.sampleLimit.connect(self._on_sample_limit)
        self._sample_limit_warned: set = set()
        self._canvas.loadFailed.connect(self._on_load_failed)
        self._canvas.reloadFailed.connect(self._on_reload_failed)
        self._canvas.reloadFinished.connect(self._on_reload_finished)
        self._canvas.modeChanged.connect(self._on_mode_changed)
        self._canvas.dimensionalityRefused.connect(
            self._on_dimensionality_refused
        )
        self._canvas.imageSaved.connect(
            lambda p: self.statusBar().showMessage(f"Saved {p}", 6000)
        )
        self._canvas.imageCopied.connect(
            lambda: self.statusBar().showMessage(
                "Image copied \u2014 paste it into another application", 6000
            )
        )
        self._canvas.exportFailed.connect(
            lambda message: self.statusBar().showMessage(message, 15000)
        )
        self._canvas.spectrumAdded.connect(self._on_spectrum_added)
        self._canvas.tracesChanged.connect(self._sync_spectrum_list)
        self._spectrum_list.selectionChanged.connect(self._on_list_selection)
        self._spectrum_list.yScaleChanged.connect(self._canvas.set_y_scale)
        self._spectrum_list.yOffsetChanged.connect(self._canvas.set_y_offset)
        self._spectrum_list.xOffsetChanged.connect(self._canvas.set_x_offset)
        self._spectrum_list.visibilityToggled.connect(
            self._canvas.set_trace_visible
        )
        self._spectrum_list.colorChangeRequested.connect(
            self._canvas.set_trace_color
        )
        self._spectrum_list.negativeColorChangeRequested.connect(
            self._canvas.set_negative_color
        )
        self._spectrum_list.negativeVisibilityChanged.connect(
            self._canvas.set_negative_visible
        )
        self._spectrum_list.removeRequested.connect(self._on_remove_requested)
        self._spectrum_list.subtractRequested.connect(self._on_subtract)
        self._spectrum_list.addRequested.connect(self._on_add)
        self._spectrum_list.contourLevelsChanged.connect(
            self._canvas.set_contour_levels
        )
        self._spectrum_list.contourFactorChanged.connect(
            self._canvas.set_contour_factor
        )
        self._spectrum_list.contourBaseChanged.connect(
            self._canvas.set_contour_base_sigma
        )
        self._spectrum_list.combineRefused.connect(
            lambda msg: self.statusBar().showMessage(msg, 8000)
        )
        self._spectrum_list.labelOffsetChanged.connect(
            self._canvas.set_label_offset
        )
        self._spectrum_list.moveToBottomRequested.connect(
            self._canvas.move_to_bottom
        )
        # The cursor readout gets its OWN widget on the right of the status
        # bar. It used to call showMessage(), which is the same slot every
        # warning uses -- so "Canvas is in 1D mode, clear it first", "cannot
        # load ...", and every other explanation was wiped by the next mouse
        # movement over the plot, usually within a few milliseconds. That is
        # why failures read as "nothing happens" with a clean terminal.
        self._cursor_label = QLabel("")
        self.statusBar().addPermanentWidget(self._cursor_label)
        self._canvas.cursorMoved.connect(self._on_cursor_moved)
        self._palette_name = ""
        self._restore_display_prefs()
        self._sync_spectrum_list()
        # TRACT… on the toolbar follows the plot's selection (added, removed,
        # picked in the list, undo, session restore).
        self._program_cache: dict = {}
        self._canvas.tracesChanged.connect(self._sync_tract_button)
        self._canvas.viewChanged.connect(self._sync_tract_button)
        self._canvas.historyChanged.connect(self._sync_tract_button)
        self._spectrum_list.selectionChanged.connect(self._sync_tract_button)
        # Which of the two was clicked last decides what TRACT… opens (0.9.44).
        self._tract_from_explorer = False
        self._browser.tree.pressed.connect(self._on_explorer_pressed)
        self._spectrum_list.rowPressed.connect(self._on_plot_picked)
        self._spectrum_list.selectionChanged.connect(self._on_plot_picked)
        self._sync_tract_button()
        self._peaks_followed = None
        self._peaks_panel = None
        self._peak_lists = None
        for signal in (self._canvas.tracesChanged, self._canvas.historyChanged,
                       self._spectrum_list.selectionChanged):
            signal.connect(self._sync_peaks_panel)
            signal.connect(self._sync_peak_lists)

        if not self._browser.data_roots():
            self.statusBar().showMessage(
                "Use \u201cAdd Data Root\u2026\u201d to point HelSpin at your "
                "Bruker data.",
                0,
            )

    # -- toolbar (the reference app's button row) ----------------------------

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("MainToolBar")
        toolbar.setMovable(False)
        toolbar.addAction("Add Data Root\u2026", self._add_data_root)
        refresh_action = toolbar.addAction("Refresh All", self._refresh_all)
        self._detach_action = toolbar.addAction(
            "Detach Explorer", self._toggle_browser_window
        )
        self._detach_action.setCheckable(True)
        self._detach_action.setToolTip(
            "Open the data explorer as its own resizable window"
        )
        refresh_action.setShortcut("F5")   # the conventional refresh key
        # Two checkable buttons, the ACTIVE one checked (and so highlighted
        # by the platform style). A single button labelled with the current
        # mode was reported as reading backwards -- it was ambiguous whether
        # the label named the current state or the action. Two buttons where
        # exactly one is lit removes the ambiguity entirely.
        self._overlay_action = toolbar.addAction("Overlay", self._use_overlay)
        self._overlay_action.setCheckable(True)
        self._overlay_action.setChecked(True)
        self._overlay_action.setToolTip("Show all spectra on the same axis")
        self._stacked_action = toolbar.addAction("Stacked", self._use_stacked)
        self._stacked_action.setCheckable(True)
        self._stacked_action.setToolTip("Offset each spectrum vertically")
        # "Auto Y" scales each spectrum individually so they are all legible;
        # "Fit Y" only re-fits the frame. With intensities differing by orders
        # of magnitude, the frame alone cannot make a weak spectrum visible.
        toolbar.addAction("Auto Y", self._auto_scale)
        toolbar.addAction("Same noise", self._normalise_noise)
        toolbar.addAction("Fit Y", self._canvas.reset_y_limits)
        toolbar.addAction("Bottom All", self._canvas.move_all_to_bottom)
        self._grid_action = toolbar.addAction("Grid", self._toggle_grid)
        self._grid_action.setCheckable(True)
        self._grid_action.setToolTip("Faint reference grid")
        self._labels_action = toolbar.addAction("Labels", self._toggle_labels)
        self._labels_action.setCheckable(True)
        self._labels_action.setChecked(True)
        self._labels_action.setToolTip(
            "Show each spectrum's name and pulse programme on the plot.\n"
            "Turn off for a figure whose caption names them, or when the "
            "names sit over a crowded 2D map."
        )
        # Which contour signs a 2D map shows: three buttons, exactly one lit,
        # the same device as Overlay / Stacked. Shown only in 2D mode, where
        # they mean something; a 1D canvas keeps the toolbar it always had.
        self._sign_separator = toolbar.addSeparator()
        self._sign_actions = {}
        for sign, text, tip in (
            (SpectrumCanvas.CONTOUR_POSITIVE, "Pos",
             "2D: positive contours only"),
            (SpectrumCanvas.CONTOUR_NEGATIVE, "Neg",
             "2D: negative contours only"),
            (SpectrumCanvas.CONTOUR_BOTH, "Both",
             "2D: positive and negative contours, each spectrum in a\n"
             "colour pair -- negative in the complement of its colour\n"
             "(set it with Neg colour in the spectrum list)"),
        ):
            action = toolbar.addAction(
                text, lambda checked=False, s=sign: self._use_contour_sign(s)
            )
            action.setCheckable(True)
            action.setToolTip(tip)
            self._sign_actions[sign] = action
        # Closing separator belongs to the group too, so 1D has neither.
        self._sign_separator_end = toolbar.addSeparator()
        self._sync_contour_sign_buttons()
        self._show_sign_buttons(False)
        clear_action = toolbar.addAction("Clear", self._clear_canvas)
        # Clear throws away every loaded spectrum, so it is marked out from
        # the adjustments beside it rather than looking like one of them.
        clear_font = clear_action.font()
        clear_font.setBold(True)
        clear_action.setFont(clear_font)
        clear_action.setToolTip("Remove all spectra and reset the canvas")
        toolbar.addSeparator()
        self._cest_action = toolbar.addAction("CEST\u2026", self._show_cest)
        self._cest_action.setToolTip(
            "Nutation B1 calibration and 19F CEST Z-spectra.\n"
            "Opens its own window: both reduce a pseudo-2D series to one\n"
            "number per row, which the ppm canvas cannot express."
        )
        # TRACT beside CEST (0.9.37; 0.9.36 had only File -> TRACT…, which
        # was not found). Shown ONLY while the spectrum selected on the plot
        # is a TRACT experiment -- requested: "tract button only for tract
        # data". _sync_tract_button decides, from data already in memory.
        self._tract_toolbar_action = toolbar.addAction("TRACT\u2026", self._show_tract)
        self._tract_toolbar_action.setToolTip(TRACT_TIP)
        self._tract_toolbar_action.setVisible(False)
        self._peaks_action = toolbar.addAction("PP\u2026", self._show_peaks)
        self._peaks_action.setToolTip(PEAKS_TIP)
        toolbar.addSeparator()
        toolbar.addAction("Preferences\u2026", self._preferences)
        toolbar.addSeparator()
        toolbar.addAction("About", self._about)

        self.addToolBar(toolbar)
        self._toolbar = toolbar

        # Quit is a red button pinned to the right end of the same row. It
        # lives in a one-action toolbar of its own: when the row was too
        # narrow, the main toolbar hid its LAST actions behind the "»"
        # extension, so Quit (last) was the first to vanish into a second
        # line. A single-action toolbar has no extension and cannot overflow;
        # the main toolbar shrinks its text first and overflows only as a
        # last resort. See helspin/ui/toolbar_layout.py and HANDOFF.md.
        quit_bar, quit_action, quit_button = build_quit_toolbar(self, self.close)
        self.addToolBar(quit_bar)
        self._quit_toolbar = quit_bar
        self._quit_action = quit_action
        self._toolbar_fitter = ToolbarFitter(self, toolbar, quit_bar, quit_button)
        self._toolbar_fitter.restyle_quit()
        self._toolbar_fitter.refit()
        # macOS light mode draws an ON button's label white on pale grey
        # (Dock Explorer, Stacked, Labels); this keeps it readable. No-op on
        # other styles. Parented to the window after the toolbar exists, so
        # its style outlives every button using it.
        self._checked_label_fix = CheckedLabelFix(toolbar, parent=self)

    def _build_menu(self) -> None:
        """A conventional menu bar as well as the toolbar -- both are cheap
        and different users reach for different ones; the toolbar mirrors
        the reference app, the menu is what most desktop users expect."""
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction("&Add Data Root…", self._add_data_root)
        file_menu.addSeparator()
        file_menu.addAction("&Save Session…", self._save_session).setShortcut("Ctrl+S")
        file_menu.addAction("&Open Session…", self._open_session).setShortcut("Ctrl+O")
        file_menu.addAction("&Refresh All", self._refresh_all).setShortcut("F5")
        file_menu.addAction("&Clear Canvas", self._clear_canvas)
        file_menu.addSeparator()
        file_menu.addAction("&CEST…", self._show_cest)
        # Enabled only for TRACT data, like the toolbar button, but also for a
        # single TRACT experiment selected in the explorer -- unprocessed
        # TRACT data has no pdata to plot. Checked when the menu opens: one
        # acqus read at most, nothing while browsing.
        self._tract_action = file_menu.addAction("&TRACT…", self._show_tract)
        self._tract_action.setToolTip(TRACT_TIP)
        file_menu.aboutToShow.connect(self._sync_tract_action)
        self._sync_tract_action()
        file_menu.addAction("&PP (peak picking)…", self._show_peaks).setToolTip(PEAKS_TIP)
        file_menu.addAction("&Preferences…", self._preferences)
        file_menu.addSeparator()
        file_menu.addAction("&Quit", self.close)

        # Edit comes AFTER File: File-then-Edit is the order every desktop
        # application uses, and menus are found by position as much as by
        # name. Menus appear in creation order, so this block must stay
        # below the File one.
        # Shortcuts are the standard ones every application already uses.
        # Deliberately Ctrl+Z / Ctrl+Shift+Z rather than a bespoke scheme:
        # muscle memory for undo is universal, and a program that answers it
        # with nothing feels broken however good its own scheme is.
        edit_menu = self.menuBar().addMenu("&Edit")
        self._undo_action = edit_menu.addAction("&Undo", self._undo)
        self._undo_action.setShortcut(QKeySequence.Undo)
        self._redo_action = edit_menu.addAction("&Redo", self._redo)
        self._redo_action.setShortcuts(
            [QKeySequence.Redo, QKeySequence("Ctrl+Y")]
        )
        self._canvas.historyChanged.connect(self._sync_history_actions)
        self._sync_history_actions()
        edit_menu.addSeparator()
        # Not plain Ctrl+C: that belongs to whatever text field has focus
        # (the ppm boxes, the explorer filter), and taking it over would make
        # copying a number copy the plot instead. Ctrl is Cmd on macOS.
        self._copy_image_action = edit_menu.addAction(
            "&Copy Image", self._copy_image
        )
        self._copy_image_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self._copy_image_action.setToolTip(
            "Copy the plot to the clipboard, to paste into another application"
        )

        help_menu = self.menuBar().addMenu("&Help")
        help_menu.addAction("&Licence…", self._show_licence)
        help_menu.addAction("&About", self._about)

    # -- actions -------------------------------------------------------------

    def _show_cest(self) -> None:
        """Open the CEST panel, reusing the existing one if it is already up.

        Held on the window rather than created per click: a second panel
        would be a second copy of the same experiment with its own
        independent fit, and closing the first would leave the second
        orphaned. Reusing also preserves whatever the user had loaded.

        If exactly one expno is selected in the browser it is loaded
        straight away, which is the common case. Several selected expnos are
        compared: the first is loaded and the rest overlaid on its
        Z-spectrum. With none, the panel opens empty with its own chooser.
        """
        from .ui.cest_panel import CestPanel

        panel = getattr(self, "_cest_panel", None)
        if panel is None:
            # Parented to the main window, with the Window flag so it still
            # gets its own title bar and task-bar entry. A PARENTLESS
            # top-level would keep the process alive after Quit -- Qt exits
            # when the last window closes, and the panel would be a second
            # one with no main window left to quit from. That is the same
            # trap the detached explorer fell into; see closeEvent.
            panel = CestPanel(self)
            panel.setWindowFlag(Qt.Window, True)
            self._cest_panel = panel
        # Markers look the same on every canvas (Preferences -> markers).
        panel.set_marker_style(self._canvas.marker_style())
        selected = self._selected_expnos()
        if len(selected) == 1:
            panel.load(selected[0])
        elif len(selected) > 1:
            # Several expnos: the first is loaded and the rest are overlaid
            # on its Z-spectrum, for comparing a series in one step.
            panel.compare(selected)
        panel.show()
        panel.raise_()
        panel.activateWindow()

    # -- TRACT -------------------------------------------------------------

    @staticmethod
    def _pulse_program_of(path) -> str:
        """PULPROG of the experiment holding `path` ('' when unreadable)."""
        from .domain.metadata import strip_jcamp
        from .domain.paths import split_procno
        from .infrastructure.nmrglue_reader import read_acqus_fast

        expno, _ = split_procno(path)
        try:
            acqus = read_acqus_fast(Path(expno) / "acqus")
            return strip_jcamp(acqus.get("PULPROG")) or ""
        except Exception:
            return ""

    def _tract_target(self):
        """The experiment TRACT… analyses, or None.

        The spectrum selected on the plot, or the single experiment selected
        in the explorer (so raw, never processed data can be analysed too).
        When both are TRACT, the one clicked last: before 0.9.44 the plot
        always won, so clicking another experiment in the explorer and
        pressing TRACT… opened the first one again without a word.
        """
        from .domain.tract import is_tract_program

        on_plot = self._selected_tract_trace()
        if on_plot is not None and not self._tract_from_explorer:
            return on_plot
        single = self._single_selected_dataset()
        if single is not None and is_tract_program(self._pulse_program_of(single)):
            return single
        return on_plot

    def _on_explorer_pressed(self, *_args) -> None:
        self._tract_from_explorer = True

    def _on_plot_picked(self, *_args) -> None:
        self._tract_from_explorer = False

    def _single_selected_dataset(self):
        """The one dataset selected in the explorer, or None.

        Not _selected_expnos(): that stats an acqus per selected row, and this
        runs every time the File menu opens -- with hundreds of rows selected
        on a network share that would be seconds. Counting rows is free; only
        a single selection costs one acqus read (in _pulse_program_of).
        """
        from .ui.dataset_model import payload_path

        try:
            paths = []
            for index in self._browser.selected_source_indexes():
                node = index.internalPointer()
                if getattr(node, "path", None) is not None:
                    paths.append(payload_path(node))
                    if len(set(paths)) > 1:
                        return None
        except Exception:
            return None
        return Path(paths[0]) if paths else None

    def _selected_tract_trace(self):
        """Path of the spectrum selected on the plot if it is TRACT, else None.

        Runs on every selection change and view change, so it reads nothing
        from disk for a trace that knows its pulse program (every drop does);
        only an old session's trace without one costs one acqus read, once.
        """
        from .domain.tract import is_tract_program

        try:
            index = self._canvas.selected_index()
            traces = self._canvas.traces
            if index is None or not 0 <= index < len(traces):
                return None
            trace = traces[index]
            if trace.is_difference or trace.path is None:
                return None
            program = trace.pulse_program
            if not program:
                key = str(trace.path)
                cache = getattr(self, "_program_cache", {})
                if key not in cache:
                    cache[key] = self._pulse_program_of(trace.path)
                program = cache[key]
            return Path(trace.path) if is_tract_program(program) else None
        except Exception:
            return None

    def _sync_tract_button(self, *_args) -> None:
        self._tract_toolbar_action.setVisible(self._selected_tract_trace() is not None)

    def _sync_tract_action(self) -> None:
        self._tract_action.setEnabled(self._tract_target() is not None)

    def _show_tract(self) -> None:
        """Open the TRACT window (reused, like CEST) and load the selection.

        Imported here, not at start-up: the TRACT code and scipy.optimize
        cost HelSpin nothing until the window is first opened. Reading and
        fitting run on the window's own worker thread.
        """
        from .ui.tract_panel import TractPanel

        panel = getattr(self, "_tract_panel", None)
        if panel is None:
            # Parented, with the Window flag: see _show_cest for why a
            # parentless top level would keep the process alive after Quit.
            panel = TractPanel(self)
            panel.setWindowFlag(Qt.Window, True)
            self._tract_panel = panel
        panel.set_marker_style(self._canvas.marker_style())
        target = self._tract_target()
        # The same experiment is NOT read again (0.9.39): pressing TRACT… to
        # bring the window forward re-read it and reset the field and group
        # delay to acqus, undoing edits made in the window. Reload does that.
        if target is not None and not panel.shows(target):
            panel.load(target)
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _peaks_target(self):
        """The spectrum PP… opens: always the one on the plot, as selected in
        Loaded spectra. The explorer counts only when no 2D is plotted: in
        0.9.45 a row clicked there last won, and PP showed another spectrum
        than HelSpin (reported)."""
        plotted = self._plotted_2d()
        if plotted:
            return self._selected_2d() or next(iter(plotted))
        return self._single_selected_dataset()

    def _plotted_2d(self) -> dict:
        return {Path(t.path): t.label for t in self._canvas.traces
                if t.is_2d and not t.is_difference and t.path is not None}

    def _selected_2d(self):
        index, traces = self._canvas.selected_index(), self._canvas.traces
        if index is None or not 0 <= index < len(traces) or traces[index].path is None:
            return None
        path = Path(traces[index].path)
        return path if path in self._plotted_2d() else None

    def _sync_peaks_panel(self, *_args) -> None:
        """An open PP window follows the selection in Loaded spectra."""
        panel = getattr(self, "_peaks_panel", None)
        if panel is None or not panel.isVisible():
            return
        panel.set_plotted(self._plotted_2d())
        selected = self._selected_2d()
        # only when the selection moves: redraws must not pull the window away
        # from a 3D that was opened in it
        if selected != self._peaks_followed:
            self._peaks_followed = selected
            if selected is not None and not panel.shows(selected):
                panel.load(selected)

    def _on_peak_moving(self, ident: int) -> None:
        self.statusBar().showMessage(
            f"Click where peak {ident} belongs. Esc: leave it where it is."
            if ident else "")

    def _on_peaks_map_shown(self, path) -> None:
        """A plotted spectrum is drawn in PP from the plot's own copy of it."""
        index = self._plot_index(path)
        if index is None:
            self._peaks_link.join(None)
            return
        self._peaks_panel.plot.show_only(replace(self._canvas.traces[index]))
        if self._peaks_panel.follow.isChecked():
            self._peaks_link.join(path)
        else:
            self._peaks_link.copy(path)               # the same to begin with

    def _plot_index(self, path):
        for index, trace in enumerate(self._canvas.traces):
            if (trace.is_2d and not trace.is_difference and trace.path is not None
                    and Path(trace.path) == path):
                return index
        return None

    # Peaks are corrected in PP only; the plot here shows lists (Peak lists).
    # True brings back clicks, hp, mp, np, dp on this plot for the list in PP.
    EDIT_PEAKS_ON_PLOT = False

    def _make_peak_lists(self) -> None:
        """Peak lists, below Loaded spectra; made with the first 2D so that
        start-up does not pay for it."""
        if self._peak_lists is not None:
            return
        from .ui.peak_lists import PeakListsPanel

        self._peak_lists = PeakListsPanel()
        self._peak_lists.target = self._peak_list_target
        self._peak_lists.shape_of = self._shape_of_2d
        self._peak_lists.changed.connect(self._draw_peak_lists)
        self._spectrum_list.add_below_list(self._peak_lists)
        self._sync_peak_lists()
        self._take_peak_list()                      # picked before it was plotted

    def _peak_list_target(self):
        """(path, axes) of the 2D that an added list belongs to."""
        from .domain.peak_list import PeakListError
        from .infrastructure.peak_spectrum import axes_of_2d

        path = self._selected_2d()
        if path is None:
            plotted = list(self._plotted_2d())
            if len(plotted) != 1:
                raise PeakListError("Select the spectrum it belongs to in Loaded "
                                    "spectra first.")
            path = plotted[0]
        return path, axes_of_2d(path, self._shape_of_2d(path))

    def _shape_of_2d(self, path):
        index = self._plot_index(path)
        return None if index is None else self._canvas.traces[index].matrix.shape

    def _on_peak_list_saved(self, file) -> None:
        if self._peak_lists is not None:
            self._peak_lists.on_saved(self._peaks_panel.path, file)

    def _sync_peak_lists(self, *_args) -> None:
        if self._peak_lists is not None:
            self._peak_lists.set_plotted(self._plotted_2d())

    def _draw_peak_lists(self) -> None:
        lists = self._peak_lists
        edited = lists.editing if self.EDIT_PEAKS_ON_PLOT else None
        self._canvas.set_peak_layers(lists.layers(without=edited))

    def _take_peak_list(self) -> None:
        """What PP shows now, as a row in Peak lists; the lists of its other
        methods stay there as they were."""
        from .services.peak_picking import NAMES

        panel, lists = self._peaks_panel, self._peak_lists
        if panel is None or panel.path is None:
            return
        if self.EDIT_PEAKS_ON_PLOT:
            self._canvas.set_peak_marks(panel.path, panel.marks())
            if panel.path != self._peaks_path:
                self._peaks_path = panel.path
                self._canvas.set_peak_target(panel.path)
        if lists is None:
            return
        session = panel.session
        if session is None or session.spectrum.ndim != 2:
            lists.set_editing(None)
            return
        now = panel.model.peaks
        if lists.editing is not None and lists.editing.peaks is now:
            return                                  # only the selection changed
        name = NAMES[session.method]
        lists.set_editing(lists.put(panel.path, name, name, now, session.spectrum.axes,
                                    tuple(map(float, session.scale))))

    def _on_follow_main(self, on: bool) -> None:
        """PP's switch: zoom and contours as in this window, or its own."""
        save_follow_main_zoom(on)
        if not on:
            self._peaks_link.join(None)
            return
        panel = self._peaks_panel
        panel.range_bar.set_zoom_toggle(self._canvas.zoom_mode())
        panel.range_bar.set_y_zoom_toggle(self._canvas.y_zoom_mode())
        if panel.path in self._plotted_2d():
            self._peaks_link.join(panel.path)

    def _on_peaks_spectrum_chosen(self, path) -> None:
        """Chosen in the PP window: select it in Loaded spectra too."""
        index = self._plot_index(path)
        if index is not None:
            self._peaks_followed = path
            self._canvas.select_trace(index)
            self._sync_spectrum_list()

    def _show_peaks(self) -> None:
        """Open the Peaks window (reused, like TRACT) and pick the selection.

        Imported here so that start-up does not pay for it. The spectrum
        already open is not read again: its corrections would be lost.
        """
        from .ui.map_link import MapLink
        from .ui.peaks_panel import PeaksPanel

        panel = getattr(self, "_peaks_panel", None)
        if panel is None:
            # Parented, with the Window flag: see _show_cest.
            panel = PeaksPanel(self)
            panel.setWindowFlag(Qt.Window, True)
            self._peaks_panel = panel
            self._peaks_path = None
            canvas = self._canvas
            panel.spectrumChosen.connect(self._on_peaks_spectrum_chosen)
            panel.marksChanged.connect(self._take_peak_list)
            panel.hidden.connect(lambda: canvas.set_peak_target(None))
            self._peaks_link = MapLink(canvas, panel.plot, self)
            panel.mapShown.connect(self._on_peaks_map_shown)
            panel.follow.setChecked(load_follow_main_zoom())
            panel.follow.toggled.connect(self._on_follow_main)
            panel.saved.connect(self._on_peak_list_saved)

            def along(act):
                return lambda on: act(on) if panel.follow.isChecked() else None
            for a, b in ((self._adjustment_bar, panel.range_bar),
                         (panel.range_bar, self._adjustment_bar)):
                a.zoomModeChanged.connect(along(b.set_zoom_toggle))
                a.yZoomModeChanged.connect(along(b.set_y_zoom_toggle))
            panel.range_bar.set_zoom_toggle(canvas.zoom_mode())
            panel.range_bar.set_y_zoom_toggle(canvas.y_zoom_mode())
            canvas.peakClicked.connect(lambda _path, n, more: panel.toggle(n, more))
            canvas.peakWanted.connect(lambda _path, f1, f2: panel.add_at_point(f1, f2))
            canvas.peakUnwanted.connect(lambda _path, n: panel.remove(n))
            canvas.peakUndoWanted.connect(panel.undo)
            canvas.peakMoveWanted.connect(lambda _p, n, *at: panel.move_to_point(n, *at))
            canvas.peakTopWanted.connect(lambda _path, n: panel.to_top(n))
            canvas.peakMoving.connect(self._on_peak_moving)
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.set_plotted(self._plotted_2d())
        self._peaks_followed = self._selected_2d()
        if self.EDIT_PEAKS_ON_PLOT:
            self._canvas.set_peak_target(panel.path)
        if panel.follow.isChecked() and panel.path in self._plotted_2d():
            # changed while PP was closed
            self._peaks_link.join(panel.path)
        target = self._peaks_target()
        if target is not None and not panel.shows(target):
            panel.load(target)

    def _selected_expnos(self) -> list:
        """Expno paths currently selected in the browser, if any.

        Defensive: the browser's selection API is not part of this feature's
        contract, so a change there must not break opening the panel.
        """
        from .domain.paths import split_procno
        from .ui.dataset_model import payload_path

        found = []
        try:
            for index in self._browser.selected_source_indexes():
                node = index.internalPointer()
                if getattr(node, "path", None) is None:
                    continue
                # A procno row (0.9.33) is passed as ".../41/pdata/2"; the
                # CEST panel reads that procno's 2rr. acqus is in the
                # experiment, not inside pdata.
                candidate = payload_path(node)
                expno, _ = split_procno(candidate)
                if (expno / "acqus").is_file():
                    found.append(candidate)
        except Exception:
            return []
        return list(dict.fromkeys(found))

    def _add_data_root(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Choose a Bruker data root"
        )
        if not directory:
            return
        # The same folder twice shares one index but gets two copies of all
        # the background work, and two identical-looking trees. Compared as
        # normalised strings: resolving would touch the share on the GUI
        # thread just to answer this.
        wanted = os.path.normcase(os.path.normpath(directory))
        for existing in self._browser.data_roots():
            if os.path.normcase(os.path.normpath(str(existing.path))) == wanted:
                self.statusBar().showMessage(
                    f"That folder is already a data root ('{existing.name}').",
                    8000,
                )
                return
        name, ok = QInputDialog.getText(
            self, "Name this data root", "Display name (e.g. '600 MHz'):"
        )
        if not ok or not name.strip():
            return

        root = DataRoot(name=name.strip(), path=Path(directory))
        self._browser.add_data_root(root)
        save_data_roots(self._browser.data_roots())
        self.statusBar().clearMessage()

    def _on_sample_limit(self, path: str, found: int, reached: bool) -> None:
        """Say ONCE per root and session that a root is at or near the limit.

        A dialog rather than the status bar: the status bar is overwritten
        within seconds, and when this happens the newest data is (or soon
        will be) missing from the explorer -- worth an interruption.
        """
        from .core.dataset_index import SAMPLE_LIMIT

        key = (path, reached)
        if key in self._sample_limit_warned:
            return
        self._sample_limit_warned.add(key)
        if reached:
            text = (
                f"{path} holds more than {SAMPLE_LIMIT:,} samples, so the "
                f"explorer shows only the first {found:,} by name. Samples "
                "after those -- with date-named folders, the NEWEST data -- "
                "are not shown.\n\nAdd a more specific folder (a year, a "
                "user, an instrument) as its own data root."
            )
        else:
            text = (
                f"{path} holds {found:,} samples, close to the "
                f"{SAMPLE_LIMIT:,} the explorer searches. Beyond that the "
                "newest data would stop appearing.\n\nConsider adding more "
                "specific folders (a year, a user, an instrument) as "
                "separate data roots."
            )
        QMessageBox.warning(self, "Data root is very large", text)

    def _use_overlay(self) -> None:
        self._canvas.set_arrangement(SpectrumCanvas.ARRANGEMENT_OVERLAY)
        self._sync_arrangement_buttons()

    def _use_stacked(self) -> None:
        self._canvas.set_arrangement(SpectrumCanvas.ARRANGEMENT_STACKED)
        self._sync_arrangement_buttons()

    def _sync_arrangement_buttons(self) -> None:
        """Exactly one button checked, always matching the canvas."""
        overlay = (
            self._canvas.arrangement() == SpectrumCanvas.ARRANGEMENT_OVERLAY
        )
        self._overlay_action.setChecked(overlay)
        self._stacked_action.setChecked(not overlay)

    def _use_contour_sign(self, sign: str) -> None:
        self._canvas.set_contour_sign(sign)
        self._sync_contour_sign_buttons()

    def _sync_contour_sign_buttons(self) -> None:
        """Exactly one of Pos / Neg / Both checked, matching the canvas."""
        current = self._canvas.contour_sign()
        for sign, action in self._sign_actions.items():
            action.setChecked(sign == current)

    def _show_sign_buttons(self, visible: bool) -> None:
        self._sign_separator.setVisible(visible)
        self._sign_separator_end.setVisible(visible)
        for action in self._sign_actions.values():
            action.setVisible(visible)

    def _sync_view_buttons(self) -> None:
        """Every on/off toolbar button that mirrors canvas state, re-read
        from the canvas.

        Needed wherever the canvas changes without the button being clicked:
        Undo/Redo (which restore arrangement and contour signs) and opening a
        session (which also restores the grid). Before 0.9.29 neither synced,
        so after undoing a switch to Stacked the Stacked button stayed lit
        over an overlay.
        """
        self._sync_arrangement_buttons()
        self._sync_contour_sign_buttons()
        self._grid_action.setChecked(self._canvas.grid_visible())

    def _toggle_grid(self) -> None:
        self._canvas.set_grid_visible(self._grid_action.isChecked())

    def _toggle_labels(self) -> None:
        self._canvas.set_labels_visible(self._labels_action.isChecked())

    def _on_cursor_moved(self, x: float, y: float) -> None:
        """Position readout. Writes to its own permanent widget, never to the
        message area, so it cannot overwrite a warning the user needs.

        In 2D BOTH numbers are chemical shifts, and the second was being
        printed bare, formatted as if it were an intensity -- so the F1
        position was on screen the whole time without saying what it was or
        carrying a unit. Named per dimension, and both marked ppm.
        """
        digits = self._canvas.cursor_decimals()
        if self._canvas.mode() == "2D":
            # No unit: "F2" and "F1" already say these are chemical shifts,
            # and the pair was the longest thing in the status bar.
            self._cursor_label.setText(f"F2 {x:.{digits}f}   F1 {y:.{digits}f}")
        else:
            # "ppm" stays in 1D: the second number is an INTENSITY, and
            # without a unit on the first the pair would be ambiguous.
            self._cursor_label.setText(f"{x:.{digits}f} ppm   {y:.4g}")

    def _save_session(self) -> None:
        """Write the current view to a .helspin file."""
        path, _ = QFileDialog.getSaveFileName(
            self, "Save session", "", "HelSpin session (*.helspin)"
        )
        if not path:
            return
        if not path.lower().endswith(".helspin"):
            path += ".helspin"
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self._canvas.session_state(), handle, indent=2)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return
        self.statusBar().showMessage(f"Session saved to {path}", 6000)

    def _open_session(self) -> None:
        """Restore a saved view, re-reading the spectra from disk."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open session", "", "HelSpin session (*.helspin)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                state = json.load(handle)
            failed = self._canvas.restore_session(state)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not open session", str(exc))
            return
        self._tract_from_explorer = False       # an older click there is history
        self._sync_spectrum_list()
        self._adjustment_bar.set_mode(self._canvas.mode())
        self._sync_view_buttons()
        # The session's OWN range, not the full data bounds: the boxes must
        # show what the plot shows, or the next Apply jumps the view.
        self._sync_ranges_from_canvas()
        if failed:
            # Say which spectra are missing rather than quietly restoring a
            # partial view that looks complete.
            QMessageBox.warning(
                self, "Some spectra could not be reloaded",
                "\n".join(failed[:10]),
            )
        self.statusBar().showMessage(
            f"Session restored ({len(self._canvas.traces)} spectra)", 6000
        )

    def _copy_image(self) -> None:
        """Edit > Copy Image. Says so when there is nothing to copy, rather
        than putting an empty frame on the clipboard."""
        if not self._canvas.traces:
            self.statusBar().showMessage("Nothing to copy: the plot is empty.", 4000)
            return
        self._canvas.copy_image()

    def _undo(self) -> None:
        if not self._canvas.undo():
            self.statusBar().showMessage("Nothing to undo.", 4000)

    def _redo(self) -> None:
        if not self._canvas.redo():
            self.statusBar().showMessage("Nothing to redo.", 4000)

    def _sync_history_actions(self) -> None:
        """Grey the menu entries out when there is nothing to go back to, so
        the menu says what is possible rather than offering a no-op."""
        self._undo_action.setEnabled(self._canvas.can_undo())
        self._redo_action.setEnabled(self._canvas.can_redo())
        # The range boxes are NOT synced from here any more. historyChanged
        # fires from push_undo, which runs BEFORE the change it records, so
        # syncing here wrote the PREVIOUS range into the boxes on every Apply
        # that opened a new undo step: the plot showed the new range, the
        # boxes the old one, and the next click on the plot (which applied
        # the boxes on focus loss) jumped back to it -- the reported
        # "nonsense x range". Undo and redo emit viewChanged after restoring,
        # which is what keeps the boxes right for them.

    def _sync_ranges_from_canvas(self) -> None:
        """Push the canvas's current ranges into the range boxes."""
        if self._canvas.mode() == "2D":
            f2 = self._canvas.f2_range() or self._canvas.f2_bounds()
            f1 = self._canvas.f1_range() or self._canvas.f1_bounds()
            if f2:
                self._adjustment_bar.set_range(*f2)
            if f1:
                self._adjustment_bar.set_f1_range(*f1)
            return
        current = self._canvas.ppm_range() or self._canvas.ppm_bounds()
        if current:
            self._adjustment_bar.set_range(*current)

    def _on_browser_status(self, message: str) -> None:
        if message:
            self.statusBar().showMessage(message)
        else:
            self.statusBar().clearMessage()

    def closeEvent(self, event):
        """Stop background indexing, save the index, and close every window.

        Without the shutdown, the worker threads keep reading the share while
        Python tears the object graph down around them, and what the session
        learned about the root is discarded instead of making the next launch
        instant.

        Without closing the detached explorer, Quit left it on screen and the
        application alive behind it: Qt exits when the LAST window closes, so
        a second top-level window kept the process running with no main window
        to quit from. The explorer is re-attached first rather than merely
        hidden, so its close handler runs the same path it always does and
        cannot leave the widget parented to a window that is going away.
        """
        peaks = getattr(self, "_peaks_panel", None)
        if peaks is not None and not peaks.confirm_close():
            event.ignore()
            return
        try:
            if self._explorer_window is not None:
                self._attach_browser()
            panel = getattr(self, "_cest_panel", None)
            if panel is not None:
                # Belt and braces: parenting alone destroys it, but closing
                # first means its own close handling runs while the object
                # graph is still intact rather than during teardown.
                panel.close()
                self._cest_panel = None
            tract = getattr(self, "_tract_panel", None)
            if tract is not None:
                tract.shutdown()
                tract.close()
                self._tract_panel = None
            if peaks is not None:
                peaks.shutdown()
                peaks.close()
                self._peaks_panel = None
            if self._peak_lists is not None:
                self._peak_lists.shutdown()
            self._browser.shutdown()
        finally:
            super().closeEvent(event)

    def _on_data_root_removed(self) -> None:
        """Persist the removal, so it does not come back on the next run."""
        save_data_roots(self._browser.data_roots())
        self.statusBar().showMessage("Data root removed", 4000)

    def _clear_canvas(self) -> None:
        """Full reset: traces, selection, ppm range, and the range boxes."""
        self._canvas.clear()
        self._adjustment_bar.set_range(0.0, 0.0)
        self._sync_spectrum_list()
        self.statusBar().showMessage("Canvas cleared", 3000)

    def _on_spectrum_added(self, label: str) -> None:
        """Seed the ppm boxes from real data the first time something loads.

        They start at 0.000/0.000, which is not a usable range -- typing into
        them before anything is loaded produced the degenerate near-zero-width
        view seen in testing. Filling them from the loaded spectra makes the
        controls meaningful the moment there is something to adjust.
        """
        self.statusBar().showMessage(f"Loaded {label}", 4000)
        bounds = self._canvas.ppm_bounds()
        if bounds is not None:
            self._adjustment_bar.set_range(*bounds)
        # With more than one spectrum loaded, intensities can differ by
        # orders of magnitude; auto-scale so a weak one is not invisible
        # the moment it arrives. Still adjustable afterwards.
        if len(self._canvas.traces) > 1:
            self._canvas.autoscale_traces()

    def _on_main_range(self, high: float, low: float) -> None:
        """The main pair means F2 in 2D and the ppm axis in 1D."""
        if self._canvas.mode() == "2D":
            self._canvas.set_f2_range(high, low)
        else:
            self._canvas.set_ppm_range(high, low)

    def _on_full_range(self) -> None:
        """Fit to all data AND put those numbers in the boxes, so the controls
        always show the range actually on screen rather than a stale pair."""
        self._canvas.full_range()
        bounds = self._canvas.ppm_bounds()
        if bounds is not None:
            self._adjustment_bar.set_range(*bounds)
        # With more than one spectrum loaded, intensities can differ by
        # orders of magnitude; auto-scale so a weak one is not invisible
        # the moment it arrives. Still adjustable afterwards.
        if len(self._canvas.traces) > 1:
            self._canvas.autoscale_traces()

    def _toggle_browser_window(self) -> None:
        """Detach the explorer into its own window, or bring it back."""
        if self._explorer_window is None:
            self._detach_browser()
        else:
            self._attach_browser()

    def _detach_browser(self) -> None:
        window = _ExplorerWindow(self)
        # Re-parent: takeWidget-style move out of the splitter.
        self._browser.setParent(window)
        window._layout.addWidget(self._browser)
        self._browser.show()
        window.resize(640, 720)
        window.show()
        window.raise_()
        self._explorer_window = window
        self._sync_dock_button()

    def _attach_browser(self) -> None:
        """Put the explorer back as the left panel and restore proportions."""
        window = self._explorer_window
        self._explorer_window = None
        self._browser.setParent(None)
        self._horizontal_split.insertWidget(0, self._browser)
        self._browser.show()
        self._horizontal_split.setSizes([280, 720, 220])
        if window is not None:
            window.hide()
            window.deleteLater()
        self._sync_dock_button()

    def _sync_dock_button(self) -> None:
        """Label always reflects what a click will DO, from the real state."""
        detached = self._explorer_window is not None
        self._detach_action.setChecked(detached)
        self._detach_action.setText(
            "Dock Explorer" if detached else "Detach Explorer"
        )

    def _on_mode_changed(self, mode: str) -> None:
        """Switch the whole UI between 1D and 2D.

        In 2D the bottom bar gains an independent F1 range and the main pair
        becomes F2, because the two dimensions need separate ranges.
        """
        self.setWindowTitle(f"{APP_TITLE} {VERSION_TEXT}  \u2014  {mode} mode")
        self._adjustment_bar.set_mode(mode)
        self._spectrum_list.set_mode(mode)
        self._show_sign_buttons(mode == "2D")
        if mode == "2D":
            self._make_peak_lists()
        if self._peak_lists is not None:
            self._peak_lists.setVisible(mode == "2D")
        if mode == "2D":
            f2 = self._canvas.f2_bounds()
            f1 = self._canvas.f1_bounds()
            if f2:
                self._adjustment_bar.set_range(*f2)
            if f1:
                self._adjustment_bar.set_f1_range(*f1)
        self.statusBar().showMessage(f"Canvas is now in {mode} mode", 4000)

    def _on_dimensionality_refused(self, message: str) -> None:
        """Refusing a drop is a decision the user must see explained."""
        self.statusBar().showMessage(message, 15000)

    def _on_add(self, index_a: int, index_b: int) -> None:
        self._on_combine(index_a, index_b, "+")

    def _on_subtract(self, index_a: int, index_b: int) -> None:
        self._on_combine(index_a, index_b, "-")

    def _on_combine(self, index_a: int, index_b: int, op: str) -> None:
        """Subtract or Add, 1D or 2D, with the reason when it cannot be done.

        Before 0.9.32 a refusal always said "pick two different 1D spectra",
        which was also the only answer to two 2D maps -- easy to miss, and
        wrong as soon as 2D could be combined.
        """
        canvas = self._canvas
        made = (canvas.add_spectra if op == "+" else canvas.subtract)(
            index_a, index_b
        )
        verb = "add" if op == "+" else "subtract"
        if not made:
            self.statusBar().showMessage(
                f"Could not {verb}: {canvas.combine_refusal}", 8000
            )
            return
        message = (
            "Added sum spectrum" if op == "+" else "Added difference spectrum"
        )
        if op == "-" and canvas.mode() == "2D" and canvas.combine_showed_negatives:
            message += " \u2014 negative contours switched on (Pos + Neg)"
        self._sync_contour_sign_buttons()
        self.statusBar().showMessage(message, 6000)

    def _normalise_noise(self) -> None:
        """Equalise noise levels so peak heights are directly comparable."""
        if self._canvas.normalise_to_noise():
            self.statusBar().showMessage(
                "Scaled to equal noise - peak heights are now comparable", 5000
            )
        else:
            self.statusBar().showMessage(
                "Could not estimate noise (need at least one real spectrum)",
                5000,
            )

    def _auto_scale(self) -> None:
        self._canvas.autoscale_traces()
        self.statusBar().showMessage("Auto-scaled each spectrum", 3000)

    def _on_list_selection(self, row: int) -> None:
        self._canvas.select_trace(row if row >= 0 else None)

    def _on_remove_requested(self, row: int) -> None:
        traces = self._canvas.traces
        if 0 <= row < len(traces):
            self._canvas.remove_trace(traces[row].path)

    def _sync_spectrum_list(self) -> None:
        self._spectrum_list.set_traces(
            self._canvas.traces, self._canvas.selected_index()
        )

    def _refresh_all(self) -> None:
        """Refresh All: the explorer AND the plot.

        The explorer re-checks its data roots and open samples; every plotted
        spectrum whose processed files changed on disk (reprocessed in
        TopSpin, or copied in again) is re-read and replaced in place. Only
        what is plotted is checked -- a few stats each -- so this stays quick
        however much data the explorer holds.
        """
        self._browser.refresh_all()
        if self._peak_lists is not None:
            self._peak_lists.search_again()
        if self._canvas.reload_plotted():
            self.statusBar().showMessage(
                "Refreshing: checking plotted spectra for new processed data\u2026",
                5000)

    def _on_reload_finished(self, reloaded: int, unchanged: int, failed: int) -> None:
        parts = []
        if reloaded:
            parts.append(f"{reloaded} plotted spectr{'um' if reloaded == 1 else 'a'} "
                         "updated with new processed data")
        if unchanged and not reloaded:
            parts.append("plotted spectra are up to date")
        if failed:
            parts.append(f"{failed} could not be re-read (old data kept)")
        if parts:
            text = "; ".join(parts)
            self.statusBar().showMessage(text[0].upper() + text[1:] + ".", 10000)

    def _on_reload_failed(self, path: str, message: str) -> None:
        from .domain.paths import dataset_name

        self.statusBar().showMessage(
            f"Could not re-read {dataset_name(path)} (still showing the "
            f"earlier data): {message}", 15000)

    def _on_load_failed(self, path: str, message: str) -> None:
        """A drop that could not be loaded must leave a visible trace.

        Two of them: a status message that now survives (the cursor readout
        moved out of the way), and the browser row itself, which goes grey and
        carries the reason in its tooltip. Before this the only signal was a
        message wiped within milliseconds, so a failed drop was
        indistinguishable from a drag that never registered.
        """
        from .domain.paths import dataset_name

        self.statusBar().showMessage(
            f"Could not load {dataset_name(path)}: {message}", 15000
        )
        self._browser.mark_dataset_failed(path, message)

    def _replace_canvas(self, new_canvas) -> None:
        """Swaps the centre panel.

        QSplitter recomputes each child's share from size hints whenever a
        widget is inserted/removed -- confirmed by measurement, not assumed:
        without reasserting sizes explicitly, a bare BoxCanvas (no layout of
        its own; children are positioned by hand in _reposition) reports a
        small size hint next to the browser's tree view, and the split
        flips from roughly 26/74 to 70/30, handing most of the window to the
        browser right when the canvas is what the user just asked to see.
        """
        old = self._canvas
        index = self._horizontal_split.indexOf(old)
        sizes_before = self._horizontal_split.sizes()

        self._horizontal_split.insertWidget(index, new_canvas)
        old.setParent(None)
        old.deleteLater()
        self._canvas = new_canvas

        self._horizontal_split.setSizes(sizes_before)
        self._adjustment_bar.set_enabled_for_figure(True)

    def _restore_display_prefs(self) -> None:
        """Apply saved display preferences at start-up.

        Each is applied only if it was saved, so an absent value keeps the
        canvas default rather than being reset to zero by a missing key.
        """
        saved = load_display_prefs()
        self._palette_name = saved.get("palette", "")
        setters = {
            "grid_spacing_ppm": self._canvas.set_grid_spacing_ppm,
            "grid_spacing_y": self._canvas.set_grid_spacing_y,
            "x_decimals": self._canvas.set_x_decimals,
            "label_scale": self._canvas.set_label_scale,
            "opacity": self._canvas.set_trace_opacity,
            "cursor_decimals": self._canvas.set_cursor_decimals,
            "marker_style": lambda value: self._canvas.set_marker_style(**value),
            "trace_style": lambda value: self._canvas.set_cursor_trace_style(**value),
        }
        for key, setter in setters.items():
            if key in saved:
                setter(saved[key])

    def _preferences(self) -> None:
        """Colour, line style and line width for each of eight spectrum slots.

        Cancel changes nothing: the dialog has no side effects, values are
        only read back and applied here on accept.
        """
        dialog = PreferencesDialog(
            styles=self._canvas.slot_styles(),
            grid_spacing=self._canvas.grid_spacing_ppm(),
            x_decimals=self._canvas.x_decimals(),
            label_scale=self._canvas.label_scale(),
            opacity=self._canvas.trace_opacity(),
            cursor_decimals=self._canvas.cursor_decimals(),
            marker_style=self._canvas.marker_style(),
            trace_style=self._canvas.cursor_trace_style(),
            grid_spacing_y=self._canvas.grid_spacing_y(),
            palette=self._palette_name,
            parent=self,
        )
        if dialog.exec() != PreferencesDialog.Accepted:
            return
        styles = dialog.styles()
        self._canvas.apply_styles(styles)
        # These three were read from the dialog but never applied -- the
        # settings existed and did nothing. Applied here, with the canvas
        # redrawing for each.
        self._canvas.set_grid_spacing_ppm(dialog.grid_spacing())
        self._canvas.set_x_decimals(dialog.x_decimals())
        self._canvas.set_label_scale(dialog.label_scale())
        self._canvas.set_trace_opacity(dialog.opacity())
        self._canvas.set_cursor_decimals(dialog.cursor_decimals())
        self._canvas.set_marker_style(**dialog.marker_style())
        self._canvas.set_cursor_trace_style(**dialog.trace_style())
        cest = getattr(self, "_cest_panel", None)
        if cest is not None:
            cest.set_marker_style(self._canvas.marker_style())
        tract = getattr(self, "_tract_panel", None)
        if tract is not None:
            tract.set_marker_style(self._canvas.marker_style())
        self._canvas.set_grid_spacing_y(dialog.grid_spacing_y())
        self._palette_name = dialog.palette()
        save_slot_styles(styles)   # default for next run
        # Everything else used to be applied and then forgotten: the dialog
        # appeared to work and silently reverted on the next launch.
        save_display_prefs({
            "grid_spacing_ppm": self._canvas.grid_spacing_ppm(),
            "grid_spacing_y": self._canvas.grid_spacing_y(),
            "x_decimals": self._canvas.x_decimals(),
            "label_scale": self._canvas.label_scale(),
            "opacity": self._canvas.trace_opacity(),
            "cursor_decimals": self._canvas.cursor_decimals(),
            "marker_style": self._canvas.marker_style(),
            "trace_style": self._canvas.cursor_trace_style(),
            "palette": self._palette_name,
        })
        self._sync_spectrum_list()

    def _show_licence(self) -> None:
        """The licence, reachable from inside the application.

        HelSpin is free for research and teaching and not free commercially;
        a user cannot honour a condition they have never seen. It also carries
        the third-party notices, which is how a packaged build satisfies Qt's
        LGPL attribution requirement when there is no visible LICENSE file.
        """
        from .ui.licence_dialog import LicenceDialog

        dialog = LicenceDialog(self)
        dialog.exec()

    def _about(self) -> None:
        # QMessageBox.about() renders rich text when it detects markup, which
        # is what makes the address a clickable mailto link. Plain text would
        # leave the user to retype it by hand from a dialog they cannot copy
        # out of easily.
        QMessageBox.about(
            self,
            f"About {APP_TITLE}",
            f"<p><b>{APP_TITLE} {VERSION_TEXT}</b></p>"
            "<p>Written and developed by H. Iw-ai<br>"
            "Copyright \u00a9 2026 H. Iw-ai. All rights reserved.</p>"
            "<p>Compare Bruker NMR spectra and build publication figures.</p>"
            "<p>Free for academic research, teaching and personal use; "
            "commercial use requires a licence. See Help \u2192 Licence.</p>"
            f'<p>Contact: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a></p>',
        )


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="helspin")
    parser.add_argument(
        "--version",
        action="store_true",
        help="print the installed version and exit, without opening a window",
    )
    parser.add_argument(
        "--check",
        metavar="PATH",
        help="report what processed data a sample or experiment holds, and "
             "exit. Answers 'why is this row dimmed?' from the shell, "
             "without a window and without guessing.",
    )
    parser.add_argument(
        "--why",
        metavar="PATH",
        help="explain why the explorer does or does not show the data at "
             "PATH (a sample, an experiment, or any folder below it), and "
             "exit. Uses the data roots set in HelSpin, or --root.",
    )
    parser.add_argument(
        "--root",
        metavar="ROOT",
        help="with --why: the data root to search from",
    )
    parser.add_argument(
        "--scan",
        metavar="ROOT",
        help="search ROOT now exactly as the explorer does, and report how "
             "many samples it finds, in which top-level folders, which "
             "folders could not be read, and (with --find) whether a given "
             "sample is found. Can take minutes on a large share.",
    )
    parser.add_argument(
        "--find",
        metavar="PATH",
        help="with --scan: a sample (or any folder below one) to look for",
    )
    return parser.parse_args(argv)


def scan_command(root, find=None) -> int:
    """--scan: the explorer's search of ROOT, run now, with a report."""
    from .core.dataset_index import scan_report

    root_path = Path(root).expanduser()
    if not root_path.is_dir():
        print(f"{root_path}: not a folder, or not reachable (unmounted share?)")
        return 2
    print(f"Searching {root_path} as the explorer does (Ctrl+C to stop)...")

    import time as _time

    started = _time.monotonic()

    def progress(count, last):
        took = max(_time.monotonic() - started, 1e-6)
        sys.stderr.write(f"\r  {count:,} samples, {took:.0f} s, "
                         f"{count / took:.0f}/s ... {last[-50:]:<50}")
        sys.stderr.flush()

    try:
        scan_report(root_path, find=find, progress=progress)
    except KeyboardInterrupt:
        sys.stderr.write("\n")
        print("Stopped.")
        return 130
    sys.stderr.write("\n")
    return 0


def explain_dataset(target, root=None) -> int:
    """--why: retrace the explorer's search from the data root to ``target``."""
    from .core.dataset_index import explain_cache, explain_path

    target = Path(target).expanduser()
    if root is None:
        roots = [Path(r.path) for r in load_data_roots()]
        inside = [r for r in roots
                  if target == r or str(target).startswith(str(r).rstrip("/\\")
                                                           + os.sep)]
        if not inside:
            print(f"{target} is not inside any data root set in HelSpin.")
            for r in roots:
                print(f"  data root: {r}")
            print("Add a data root above it, or pass --root.")
            return 2
        root = max(inside, key=lambda r: len(str(r)))
    root = Path(root).expanduser()
    for line in explain_path(root, target):
        print(line)
    print(explain_cache(root, target))
    return 0


def check_datasets(target) -> int:
    """Print, per experiment, whether a plottable spectrum is there.

    The browser dims a row it believes has no processed data, but a dimmed row
    still only says what HelSpin concluded. This says what is actually on
    disk, experiment by experiment, so a wrong conclusion can be seen for what
    it is rather than argued about.
    """
    from .core.dataset_index import inspect_processed, list_procnos, scan_expnos

    target = Path(target).expanduser()
    if not target.is_dir():
        print(f"{target}: not a directory")
        return 2

    expnos = scan_expnos(str(target))
    if not expnos:
        # Perhaps this IS an experiment rather than a sample.
        if (target / "acqus").is_file():
            state, note = inspect_processed(target)
            mark = {True: "OK  ", False: "NO  ", None: "??  "}[state]
            print(f"{mark}{target.name}: {note or 'has processed data'}")
            # Each processed data set, as the browser lists them when this
            # experiment is opened (0.9.33).
            procnos, error = list_procnos(target)
            if error:
                print(f"      procnos: {error}")
            for procno in procnos:
                pmark = ("OK  " if procno.loadable
                         else "??  " if procno.has_processed is None else "NO  ")
                shape = f"{procno.dim}D" if procno.dim else "--"
                why = procno.processed_note if not procno.loadable else procno.title
                print(f"  {pmark}pdata/{procno.name:<4} {shape:<3} {why}".rstrip())
            return 0
        print(f"{target}: no experiments found here")
        return 2

    print(f"{target}\n")
    for entry in expnos:
        state, note = inspect_processed(target / entry.name)
        mark = {True: "OK  ", False: "NO  ", None: "??  "}[state]
        raw = []
        if entry.has_fid:
            raw.append("fid")
        if entry.has_ser:
            raw.append("ser")
        detail = note or "has processed data"
        print(f"{mark}{entry.name:>5}  [{'+'.join(raw) or 'no raw'}]  {detail}")
    print("\nOK = can be plotted   NO = nothing to plot   ?? = could not tell")
    return 0


def _claim_windows_taskbar_identity() -> None:
    """Tell Windows this process is HelSpin, not the Python that launched it.

    Without an explicit AppUserModelID, Windows attributes the taskbar button
    to the host interpreter: the window's own title-bar icon is correct, while
    the taskbar and Alt-Tab show a generic Python icon and group HelSpin with
    any other Python window. Setting an ID -- stable across versions, so
    pinned shortcuts survive an upgrade -- makes the taskbar use the window
    icon instead.

    No-op everywhere else, and failure is ignored: a wrong icon is not worth
    refusing to start over.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "HelSpin.NMR.Viewer"
        )
    except Exception:      # noqa: BLE001 - cosmetic only, never fatal
        pass


def _claim_linux_desktop_identity(app) -> None:
    """Tell a Linux desktop which .desktop file describes this process.

    The Linux counterpart of the Windows AppUserModelID above, and needed for
    the same reason. Under Wayland a compositor does NOT take the dock or
    Alt-Tab icon from setWindowIcon() at all -- it looks up the application ID
    in the installed .desktop files and takes the icon from there. Without
    this the window title bar is correct while the dock shows a generic
    placeholder, which reads as "the icon is broken" rather than "the desktop
    entry is missing".

    Guarded to Linux rather than set everywhere. Qt ignores it on macOS and
    Windows, so calling it there would very probably be harmless -- but
    "probably harmless" is not a reason to alter application identity on the
    platform this is developed and mainly used on. On X11 it sets WM_CLASS,
    which is what icon themes and window rules match against; on Wayland it is
    the only route to a correct dock icon. Neither concept exists on macOS.

    The .desktop file need not be installed for this to be safe: an
    uninstalled run simply falls back to the window icon, as before.
    """
    if not sys.platform.startswith("linux"):
        return
    app.setDesktopFileName("helspin")


def main() -> int:
    args = _parse_args(sys.argv[1:])
    if getattr(args, "check", None):
        return check_datasets(args.check)
    if args.why:
        return explain_dataset(args.why, args.root)
    if args.scan:
        return scan_command(args.scan, args.find)
    if args.version:
        # Deliberately no QApplication here: this must work even on a
        # machine with no display at all, e.g. over SSH, purely to answer
        # "which version is installed" for troubleshooting.
        print(f"{APP_TITLE} {__version__}")
        return 0

    _claim_windows_taskbar_identity()
    app = QApplication.instance() or QApplication(sys.argv)
    _claim_linux_desktop_identity(app)
    # Set on the APPLICATION as well as the window: Windows uses this for the
    # taskbar entry and Alt-Tab, and a window-only icon leaves those blank.
    app.setWindowIcon(app_icon())
    window = MainWindow()
    window.show()
    # On macOS, a window opened by a plain Python script (as opposed to a
    # signed .app bundle) frequently appears BEHIND other windows or in an
    # inactive state, with no visible signal that anything happened at all --
    # this is what "the app hangs with no window" usually turns out to be.
    # raise_()/activateWindow() force it to the front and grab focus.
    window.raise_()
    window.activateWindow()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
