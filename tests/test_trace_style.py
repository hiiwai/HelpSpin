"""0.9.35: how the 2D cursor traces look -- and an explicit Trace off.

Requested after 0.9.34: "trace off, and preferences for the line width,
colour, opacity, dotted". Decided: ONE colour for every map's trace (not each
map's own); set in Preferences next to the markers and remembered like them.
"Trace off" is its own item in the right-click menu, ticked while no trace is
shown. Default since 0.9.38: blue, solid, width 1.0, 95 % opacity (0.9.35-0.9.37:
black, dotted, 0.5, 75 %; a saved copy of that old default is dropped).
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings

import helspin.core.settings as settings_module
from helspin.ui.preferences_dialog import PreferencesDialog
from helspin.ui.spectrum_canvas import SpectrumCanvas

from .test_cursor_traces import (
    PEAK_F1,
    PEAK_F2,
    Move,
    canvas_with,
    cursor_lines,
    peak_map,
)

pytestmark = pytest.mark.usefixtures("qapp")

DEFAULT = {"color": "#0072b2", "width": 1.0, "dash": "-", "alpha": 0.95}
OLD_DEFAULT = {"color": "#000000", "width": 0.5, "dash": ":", "alpha": 0.75}


def _line_style(line):
    return {"color": line.get_color(), "width": line.get_linewidth(),
            "dash": line.get_linestyle(), "alpha": line.get_alpha()}


def test_defaults_are_blue_solid_1_and_95_percent(qtbot):
    canvas = SpectrumCanvas()
    qtbot.addWidget(canvas)
    assert canvas.cursor_trace_style() == DEFAULT


def test_every_trace_uses_the_style(qtbot):
    canvas = canvas_with(qtbot, a=peak_map(100.0), b=peak_map(40.0))
    canvas.set_trace_mode(canvas.TRACE_BOTH)
    canvas._on_mouse_move(Move(canvas._axes, PEAK_F2, PEAK_F1))
    lines = cursor_lines(canvas)
    assert len(lines) == 4                         # row + column for each map
    assert all(_line_style(line) == DEFAULT for line in lines)

    canvas.set_cursor_trace_style(color="#cc0000", width=1.5, dash=":", alpha=0.4)
    assert not cursor_lines(canvas)                # old traces are cleared
    canvas._on_mouse_move(Move(canvas._axes, PEAK_F2, PEAK_F1))
    styles = [_line_style(line) for line in cursor_lines(canvas)]
    assert styles and all(s == {"color": "#cc0000", "width": 1.5, "dash": ":",
                                "alpha": 0.4} for s in styles)


@pytest.mark.parametrize("bad", [
    {"color": "not-a-colour"}, {"color": ""}, {"width": 0}, {"width": -1},
    {"width": float("nan")}, {"width": "wide"}, {"dash": "~~"},
    {"alpha": float("nan")}, {"unknown": 1}, {"color": None},
])
def test_invalid_values_are_ignored(qtbot, bad):
    canvas = SpectrumCanvas()
    qtbot.addWidget(canvas)
    canvas.set_cursor_trace_style(**bad)
    assert canvas.cursor_trace_style() == DEFAULT


def test_opacity_is_clamped(qtbot):
    canvas = SpectrumCanvas()
    qtbot.addWidget(canvas)
    canvas.set_cursor_trace_style(alpha=5.0)
    assert canvas.cursor_trace_style()["alpha"] == 1.0
    canvas.set_cursor_trace_style(alpha=0.0)
    assert canvas.cursor_trace_style()["alpha"] == 0.05


def test_the_style_returned_is_a_copy(qtbot):
    canvas = SpectrumCanvas()
    qtbot.addWidget(canvas)
    canvas.cursor_trace_style()["color"] = "#ffffff"
    assert canvas.cursor_trace_style() == DEFAULT


# --- Preferences --------------------------------------------------------------


def test_preferences_row_defaults_and_round_trip(qtbot):
    dialog = PreferencesDialog()
    qtbot.addWidget(dialog)
    assert dialog.trace_style() == DEFAULT
    given = {"color": "#336699", "width": 1.2, "dash": "-.", "alpha": 0.5}
    dialog = PreferencesDialog(trace_style=given)
    qtbot.addWidget(dialog)
    out = dialog.trace_style()
    assert out["color"] == "#336699" and out["dash"] == "-."
    assert out["width"] == pytest.approx(1.2) and out["alpha"] == pytest.approx(0.5)


def test_trace_style_round_trips_through_settings(tmp_path, monkeypatch):
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(settings_module, "_settings", lambda: store)
    style = {"color": "#336699", "width": 1.2, "dash": "-.", "alpha": 0.5}
    settings_module.save_display_prefs({"cursor_decimals": 2, "trace_style": style})
    assert settings_module.load_display_prefs()["trace_style"] == style
    store.setValue(settings_module._DISPLAY_KEY, '{"trace_style": [1, 2]}')
    assert "trace_style" not in settings_module.load_display_prefs()


def test_main_window_applies_saves_and_restores_it(qtbot, tmp_path, monkeypatch):
    from helspin.__main__ import MainWindow

    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(settings_module, "_settings",
                        lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr("helspin.__main__.load_data_roots", lambda: [])
    chosen = {"color": "#228833", "width": 2.0, "dash": "--", "alpha": 0.6}
    seen = {}

    class Accepting(PreferencesDialog):
        def __init__(self, **kwargs):
            seen.update(kwargs)
            super().__init__(**kwargs)

        def exec(self):
            return PreferencesDialog.Accepted

        def trace_style(self):
            return dict(chosen)

    monkeypatch.setattr("helspin.__main__.PreferencesDialog", Accepting)
    window = MainWindow()
    qtbot.addWidget(window)
    window._preferences()
    assert seen["trace_style"] == DEFAULT              # dialog opened with current
    assert window._canvas.cursor_trace_style() == chosen
    assert settings_module.load_display_prefs()["trace_style"] == chosen

    again = MainWindow()                               # next launch
    qtbot.addWidget(again)
    assert again._canvas.cursor_trace_style() == chosen


def test_a_saved_copy_of_the_old_default_is_dropped(tmp_path, monkeypatch):
    """0.9.35-0.9.37 saved the style shown whenever Preferences was OK'd, so
    the old default sits in many settings files without ever being chosen."""
    import json

    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(settings_module, "_settings", lambda: store)
    # as 0.9.35-0.9.38 wrote it: no trace_style_v
    store.setValue(settings_module._DISPLAY_KEY,
                   json.dumps({"trace_style": dict(OLD_DEFAULT)}))
    assert "trace_style" not in settings_module.load_display_prefs()
    store.setValue(settings_module._DISPLAY_KEY,
                   json.dumps({"trace_style": dict(OLD_DEFAULT, alpha=0.8)}))
    assert settings_module.load_display_prefs()["trace_style"]["alpha"] == 0.8


def test_the_old_look_chosen_again_is_kept(tmp_path, monkeypatch):
    """0.9.39: a save from Preferences is a choice, even black/dotted/0.5/75 %."""
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(settings_module, "_settings", lambda: store)
    settings_module.save_display_prefs({"trace_style": dict(OLD_DEFAULT)})
    assert settings_module.load_display_prefs()["trace_style"] == OLD_DEFAULT


def test_old_default_in_settings_starts_with_the_new_default(qtbot, tmp_path,
                                                             monkeypatch):
    from helspin.__main__ import MainWindow

    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(settings_module, "_settings",
                        lambda: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr("helspin.__main__.load_data_roots", lambda: [])
    import json

    QSettings(ini, QSettings.IniFormat).setValue(
        settings_module._DISPLAY_KEY, json.dumps({"trace_style": dict(OLD_DEFAULT)}))
    window = MainWindow()
    qtbot.addWidget(window)
    assert window._canvas.cursor_trace_style() == DEFAULT
