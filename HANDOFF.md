# HelSpin — engineering handoff

First written at 0.5.4 and extended since; the newest sections (PP window, 0.10.x)
are at the end. Read this before changing anything;
several decisions below were arrived at by getting them wrong first.

---

## 1. What this is

A cross-platform (macOS/Windows) PySide6 desktop app for comparing Bruker NMR
spectra and producing publication figures — a focused replacement for doing
that in TopSpin.

Current shape: **drag spectra from the browser straight onto the canvas.**
There is no "define a figure layout first" step; that design existed up to
0.0.2 and was removed as too indirect. Arrangement (overlay/stacked) is a
control you flip afterwards.

---

## 2. Running it

```bash
conda create -n helspin python=3.11 && conda activate helspin
pip install -e ".[dev]"
helspin              # launch
helspin --version    # prints version, needs no display
pytest               # 1518 tests
```

**Version discipline:** `pyproject.toml` is the single source of truth.
`helspin --version`, the delivered zip filename, and `CHANGELOG.md` must all
agree. **Every delivery bumps the version.**

---

## 3. Architecture

```
helspin/
  domain/          pure numpy/stdlib, no Qt. AST-enforced by test_architecture.py
    spectrum.py    AxisCalibration (ppm math), Spectrum1D/2D
    project.py     slots/blocks/boxes, DEFAULT_PALETTE (Okabe-Ito)
    paths.py       Bruker path detection, expnos_with_data(), has_processed_data(),
                   dataset_path()/split_procno()/processed_dir() (0.9.33)
    layout.py      NewFigureRequest -> Project  (LEGACY: not wired into the app)
    overlay.py     y-scaling modes, difference computation
    metadata.py    JCAMP stripping, barcode/title reading
  infrastructure/
    nmrglue_reader.py   probe() (cheap acqus), read_1d()/read_2d() (pdata)
  core/
    settings.py    QSettings persistence: data roots + slot styles
  ui/
    dataset_model.py     lazy tree model, async population, deferred probes
    dataset_filter.py    type-to-filter proxy
    browser.py           tree widget, drag source, refresh
    spectrum_canvas.py   THE MAIN CANVAS: matplotlib, drop target, all plotting
    spectrum_list_panel.py   loaded-spectra list: select/scale/offset/remove
    preferences_dialog.py    8 slots x (colour, line style, line width)
    adjustment_bar.py    ppm range with explicit Apply
  __main__.py      MainWindow: toolbar + browser | canvas | list panel
```

**Legacy, still present but NOT wired in:** `domain/layout.py`,
`ui/box_canvas.py`, `ui/new_figure_dialog.py`, `ui/canvas_placeholder.py`.
Kept for a possible future "precise layout" mode. Do not assume they run.

---

## 3a. Fast finding — keep in EVERY version

Finding data quickly in the explorer is a core feature, and it has been
lost more than once by changes that looked harmless. Every rule below fixed
a real report; each is pinned by tests that COUNT filesystem calls or bound
GUI-thread time (`tests/test_browser_speed.py`,
`test_background_index_all_roots.py`, `test_refresh_reflects_disk.py`,
`test_large_roots.py`). If one of those tests fails, fix the code, not the
test. Measure with a slow share in mind: 5-20 ms per file operation, where
a local disk hides everything.

**What a session costs, and must keep costing**

- *Second and later sessions:* the cached index shows every root at once
  (one local file read per root), opening any sample SHOWS its rows with
  **no** disk access, then checks them once in the background (one listing
  per experiment, 0.9.23), and the start-up pass is **one stat per sample**. Nothing may
  re-walk a share at start-up.
- *First session:* rows stream in batches as discovery finds them; the full
  experiment lists and metadata are read once, in the background, and
  cached.

**Rules**

1. **Cache first.** `_DiscoverTask` loads the on-disk index before touching
   the share; a complete index means no walk. Only Refresh re-walks.
2. **Tiered work.** Discovery = ONE listing per sample (0.9.22): a folder of
   experiment-like numbers and files is a sample on its own listing
   (`is_sample_listing`, shared with `--why`); only ambiguous folders are
   probed. No `is_dir()`/`is_symlink()` per entry -- folders are found by
   listing them, file-like names (FILE_EXTENSIONS) are never tried, and
   link checks run only before descending into a non-sample. On the
   reporter's share requests are serialised, so parallelism does not help
   and only the request count matters. Before 0.9.22: ONE listing per folder (`classify`: the same
   listing decides "sample?" and gives the folders below -- never list a
   folder twice), plus one listing of a numbered subfolder to confirm it is
   an EXPERIMENT, found by NAME (never `is_dir()` per experiment: on shares
   that do not report entry types that is a round trip per experiment;
   0.9.18-0.9.20 did it, 4.6x the round trips)
   (`domain.paths.holds_experiments`, 0.9.18); experiment lists only for
   opened samples or by the background indexer; metadata = one `acqus` read
   per row (`probe_row`), never `probe()` with its nine round trips.
   **A numbered folder alone never makes a sample**: a "2026" or "600"
   beside real folders hid whole subtrees until 0.9.18 ("no data at all
   under NMR600_2026"). `helspin --why PATH` retraces the search.
3. **Parallel discovery, serial order.** `discover_samples(workers=16)`
   checks a folder's children concurrently but reports them in sorted,
   depth-first order. Never one round trip at a time again. (16 since the
   experiment check doubled the round trips per sample: same wall time.)
   A cache written under an older sample rule (`DISCOVERY_RULE`) loads as
   incomplete, so the root is searched again once and corrected; only a
   complete, untruncated walk (or a refresh) removes rows.
4. **Every root is indexed.** One shared background queue for all roots
   (`_bg_queue` of (root, job)); never a single "current root" whose queue a
   newly started root replaces (0.9.15). Removing a root cancels only its
   own work.
5. **Refresh reaches inside samples.** A sample folder's date does not
   change when an experiment inside is processed. Refresh re-lists every
   sample that changed OR has an unfinished experiment
   (`SampleEntry.unsettled`); start-up does so for those changed in the
   last two weeks. Re-lists skip `settled_names()` (0.9.16).
6. **No GUI-thread cost per batch that grows with the root.** Discovery
   batches extend the root's path -> row map (`appendChildren`); they never
   rebuild it (quadratic: 19 s frozen at 100,000 samples). Any new per-batch
   or per-result code must be O(batch), not O(rows).
7. **Saves are paced.** `to_dict()` runs on the GUI thread; `_pace_saves`
   keeps it under ~5% of the time (4 s minimum, 120 s maximum). Each
   `_SaveTask` leaves `_inflight` when written and drops its payload.
8. **Big-root filtering waits for a pause in typing** (250 ms) above 5000
   sample rows; small roots filter at once.
8b. **Samples are listed flat under their root**, so the filter must match
   the folders between root and sample (`DatasetTreeModel.sample_folder`,
   cached per row) -- typing a group folder like "ETHZ" found nothing until
   0.9.19. The root's own path is never part of the match.
9. **Limit and warnings.** `SAMPLE_LIMIT` = 100,000 samples per root (it was
   5000 until 0.9.15, then 20,000), read at run time. Reaching it -- or 90%
   of it -- warns once per root and session in a dialog, and a truncated
   root says so on its row. Raising it costs smaller roots nothing: all
   costs scale with the samples present, never with the limit.
9b. **Nothing about one folder may hide or stop the search of the others**
   (0.9.20). Errors are handled per ENTRY in `_sub_directories` (one
   unreadable sibling used to empty a whole folder's listing) and per
   folder in `discover_samples` (one odd folder -- e.g. named "²", which
   isdigit() but int() refuses -- used to raise and end the search, losing
   everything later in name order). Failed listings are retried once.
   Everything skipped is recorded (`problems`, kept with the index, capped
   at `MAX_PROBLEMS`) and reported: status bar, `--why`, `--scan`. Folder
   numbers are ASCII digits only (`domain.paths.is_number_name`).
   `helspin --scan ROOT --find PATH` runs the explorer's own search and is
   the first thing to ask a user for when data "is not found".
9c. **An unfinished search resumes** (0.9.20). Each discovery batch stores
   `RootIndex.resume_after` (and marks the index dirty, so closing HelSpin
   saves it); the next start passes it to `discover_samples`, which skips
   everything up to it in the same depth-first name order. A resumed walk
   must not drop rows. Without this, a volume needing more than one session
   to search restarted from the top every time and never reached its last
   folders.
9g. **Refresh All refreshes the PLOT too** (0.9.28): `MainWindow._refresh_all`
   = explorer refresh + `SpectrumCanvas.reload_plotted()`. Each trace keeps
   `source_stamp` (size/mtime of 1r/2rr/procs/proc2s at load); only a trace
   whose stamp changed is re-read, replaced IN PLACE (`_replace_data`, style
   kept). A failed re-read keeps the old data and emits `reloadFailed`, never
   `loadFailed` (which would grey the explorer row). Dropping a plotted
   experiment again = reload of that one. tests/test_refresh_reloads_plot.py.
9f. **No failure mark outlives a success** (0.9.25/0.9.26). Every place that
   sets `.failed = True` (now 3: `_on_failed`, `mark_expno_failed`, the
   synchronous fetchMore) has a success path that clears it
   (`clear_failure`, `clear_resolved_failures`, applyChildren/refresh), and
   a disk check re-reads rows whose details failed. tests/test_failure_marks.py
   tests each one AND counts the sites: adding a new failure mark fails the
   suite until it gets its own "shown, then cleared" test.
9e. **2D with XDIM = 0 is row-by-row data**: nmrglue returns it flat with
   a warning; `_untiled_2d` reshapes it by SI(F1) x SI(F2) when the size
   matches (0.9.24). Never treat nmrglue's "unable to reorder" as fatal.
9d. **What is ON SCREEN is checked against the disk** (0.9.23). The index
   answers instantly, but processing inside an experiment folder and
   `rsync -a` (old dates) defeat every date-based staleness check, so
   opening a sample runs `_VerifyTask` (re-list + `inspect_processed` per
   experiment) and corrects the rows (`repaint_rows`). At most every 30 s
   per sample. Never trust a cached has_processed for what the user sees.
10. **Index rows are compact.** `ExpnoEntry`/`SampleEntry` use slots (a
    100,000-sample root holds about a million entries: ~190 MB with slots)
    and `from_row` decodes flags from a table.
11. **Procnos are listed only when an experiment is OPENED** (0.9.33).
    `list_procnos` (one listing of pdata + one per procno, plus a title
    read) runs in `_ProcnoTask` on expand, and again on Refresh only for
    experiments already opened. Never during discovery, indexing, verify or
    a sample refresh of unopened rows, and never cached in the index (the
    cache format is unchanged). An unopened experiment reports
    `hasChildren` from `has_pdata` alone -- no I/O.
    `test_procnos.py::test_browsing_lists_no_procnos_until_an_experiment_is_opened`.

**Measured at 100,000 samples x 10 experiments** (0.9.17, this machine):
streaming all rows in 1.4 s of GUI time; cache 63 MB, loaded in ~4 s on a
worker thread; one filter pass 0.65 s; one save serialisation 1.6 s (so one
save per 32 s). Re-measure (see test_large_roots.py for the method) before raising the
limit again; anything that grows faster than linearly must be fixed first.

## 4. Hard-won decisions — do not undo without reading why

### Qt threading and model behaviour
- **`canFetchMore` MUST return True for unfetched nodes.**
  `QSortFilterProxyModel` derives `hasChildren()` from `rowCount()` when
  `canFetchMore()` is False. Returning False removed every expander arrow and
  made the tree unopenable (shipped broken in 0.0.2). The GUI-blocking concern
  is handled in `fetchMore`, which delegates to the async populator via
  `set_fetch_scheduler`.
- **Never mutate the model or emit `dataChanged` from a worker thread.** Qt
  item models are not thread-safe. Probing is split: `read_probe_result()` is
  pure I/O (worker-safe), `apply_probe_result()` mutates and signals (GUI
  thread only).
- **Hold a Python reference to in-flight `QRunnable`s.** `QThreadPool` does
  not, and a task carrying a result signal can be garbage-collected mid-flight,
  silently losing the result.
- **The browser reads from `core/dataset_index.py`, not the filesystem.**
  Cached to `~/.cache/helspin` (`%LOCALAPPDATA%\HelSpin\cache` on Windows;
  override with `HELSPIN_CACHE_DIR`). Tests MUST set `HELSPIN_CACHE_DIR`
  (conftest does this automatically) or they will read and write the
  developer's real cache.
- **The index has THREE TIERS and they must stay separate.** Discovery (which
  directories are samples) → detail (one sample's experiments) → metadata
  (PULPROG etc). 0.3.0 did all three in one bulk walk, which cost a round trip
  per EXPERIMENT before the first row could be drawn: ~9600 of them on a real
  root, i.e. minutes of blank tree. Anything that walks into experiment
  directories during discovery re-creates that bug.
- **Discovery streams.** `on_batch` puts rows on screen while the walk runs.
  Collecting the whole list first is the same multi-minute blank tree with
  extra steps.
- **A row is draggable before its metadata is read.** Structural flags from
  the listing give the dimensionality. Requiring the probe first is what "I
  cannot drag" was. Unknown (processed-only) reports 0 and `read_auto`
  settles it at load time.
- **`probe_row`, not `probe`, for browser rows.** One read versus nine round
  trips. `test_browser_speed.py` asserts the count; if it starts failing,
  something has added a stat back.
- **Three queues, never one.** Interactive (expansions, visible rows),
  background (the indexer), and the global pool (canvas loads). Sharing one
  put a drop behind hundreds of directory listings.
- **Every QRunnable sets `setAutoDelete(False)`.** Qt deletes a runnable when
  `run()` returns; we hold Python references to in-flight tasks, so leaving
  the default is a double free — a segfault with no traceback, whenever a
  close races real work. This bit both the browser and the canvas.
- **Populators are held strongly until shut down** (`_LIVE_POPULATORS`) and
  `shutdown()` drains the pools. Without it the collector frees Node objects
  while a worker is still reading their paths. Tests get this from an autouse
  conftest fixture; the app gets it from the browser's and main window's
  `closeEvent`.
- **Do NOT connect to the model's `destroyed` signal** to detect teardown. It
  segfaults on PySide6 6.11, and it is unnecessary: the populator holds a
  strong reference to the model, so the model cannot die first.
- **A filtered sample must still open.** Qt's recursive filtering propagates
  matches upwards only; the children of a matched row are still judged on
  their own, so filtering by sample name hid every experiment under it. See
  `ui/dataset_filter.py` — an experiment whose sample matched BY NAME is
  always shown.
- **Sample listing uses `scan_for_samples`, NOT `scan_for_datasets`.** A
  directory with any integer-named child is a sample; the walk stops there.
  Enumerating expnos to find their parents cost two stats per experiment and,
  with an expno-level cap, hid most samples (400-sample root showed 25). Use
  `os.scandir` -- its DirEntry carries the type flag with no extra stat.
- **Expansion is instant by design:** `_scan_sample` lists directory structure
  only (zero `acqus` reads); metadata fills in via per-row background probes.
  Measured ~2400x faster to first paint on a simulated 50 ms/read share.
- **Refresh MERGES in place** — adds new, removes vanished, keeps existing node
  objects. Clearing and rebuilding collapsed every expanded folder.
- **Refresh is explicit, never automatic.** `inotify`/`FSEvents` are unreliable
  over the SMB/NFS shares Bruker data lives on.
- **`_index_for` must return a real index for data-root nodes.** They have no
  parent Node but are NOT the invisible root; returning `QModelIndex()` made
  refreshing a data root silently do nothing.

### Vertical scale comes from the VISIBLE window
- **Every vertical calculation goes through `_window_values()`.** Frames
  (overlay and stacked), stack lane height, bottoming floor, and
  `fit_to_drawn` all measure only the data inside the current ppm range. A 19F
  spectrum spans -29 to -180 ppm and is read over a 10 ppm slice: a peak
  outside the view once set the scale for everything and compressed the region
  of interest to 0.9% of the canvas.
- **Changing the ppm range clears `_y_limits`.** The vertical frame is derived
  from the data in view, so a new horizontal window needs a new vertical one.

### Crosshair
- **Both lines carry their value**, x above the frame and y at the right edge.
- **Crosshair and cursor traces are ONE overlay** (0.9.34):
  `_show_cursor_overlay` puts both in `self._crosshair`, so every path that
  clears the crosshair (redraw, leave, export, mode change) clears the
  traces. Do not give the traces their own artist list -- each clearing
  path would need a twin, and the first one missed bakes a trace into an
  exported figure.
- **`_map_axes`** ([(axes, [maps])], reset at the top of `_redraw`, filled by
  the two 2D redraws) is where a map is drawn. The crosshair follows the
  hovered map panel (before 0.9.34 only the first panel had one).
- **Cursor traces** (right-click, 2D): slice = nearest row/column, baseline
  at THAT row's ppm; positive up (row) / left (column) in SCREEN terms via
  (top - bottom) and (left - right), so axis direction never flips them.
  One scale for all maps: |intensity| x |Y scale|, max inside the view ->
  TRACE_HEIGHT; cached on axes id, limits, matrix id and Y scale
  (`_trace_reference`). Plotted with scalex/scaley=False so they never move
  the view. Not in sessions or undo. `tests/test_cursor_traces.py`.
- **Trace style is ONE style for all maps** (0.9.35, decided by the user):
  `SpectrumCanvas.TRACE_STYLE_DEFAULT` (0.9.38: blue #0072b2, 1.0, "-", 0.95;
  0.9.35-0.9.37: black, 0.5, ":", 0.75 -- a saved copy of THAT is dropped on
  load, `settings._is_old_trace_default`, since OK in Preferences saved it
  without it ever being chosen; saves since 0.9.39 carry trace_style_v = 2
  and are always kept), set with
  `set_cursor_trace_style` from Preferences -> 2D traces, persisted as
  `trace_style` in the display prefs (sanitised like `marker_style`). Invalid
  values are ignored -- a bad stored colour must never reach ax.plot, which
  would raise on every mouse move. "Trace off" is its own menu item.
- **RIGHT_MARGIN is reserved in tight_layout** for the y label. It is drawn
  outside the axes and tight_layout runs before it exists, so without the
  reservation matplotlib clips it off the figure. Assert with
  `get_window_extent`, not by eye.

### Undo/redo
- **Bursts must coalesce.** A spin box fires valueChanged per keystroke;
  without a coalescing key, typing one value makes five undo steps and undo
  looks broken. Pass a key to push_undo for anything a control can emit
  repeatedly.
- **Opening a session clears the history.** Otherwise Ctrl+Z swaps the
  restored document for whatever preceded it.
- **Snapshots hold trace objects by REFERENCE and copy only display fields.**
  Never reuse session_state()/restore_session() for undo: it re-reads every
  file, so undoing a scale change would cost a round trip per spectrum.
- **Snapshot before the mutation, and only after the guards** -- a rejected
  call must not leave an empty step on the stack.
- remove_trace snapshots before removing so the discarded Trace stays alive in
  the stack; that is what makes undo instant and data-exact.

### Zoom and axis orientation
- **F1's low ppm is at the TOP** (`set_ylim(high, low)`). The "top" box holds
  the low value; `f1_range()` returns `(high, low)` for the canvas. Renaming
  the labels without moving the values inverted the meaning once already.
- **Any zoom done on the plot must emit `viewChanged`**, or the range boxes
  keep showing a range that is no longer displayed and the next Apply jumps
  the view back.
- **Zoom is a toggle, not a modifier.** Wheel-to-scale and wheel-to-zoom are
  both wanted often; a held key while scrolling is awkward.

### 2D arrangement
- **Overlay superimposes, Stacked puts maps side by side.** Both drew panels
  until 0.4.9, which made superimposing impossible -- and superimposing is how
  chemical-shift perturbation is read. Do not "simplify" this back.
- Superimposed maps carry corner labels; panels carry titles. Both are in the
  colour drawn, followed by a +/- key in the pair's colours when both signs
  are shown (see "2D contour signs and colour pairs (0.9.29)"). A 1D trace
  always gets its own panel (intensity cannot share a ppm vertical axis).

### Y offset (stacked)
- **Offset is a pure translation. It must NEVER clear _y_limits.** Re-fitting
  the frame on an offset change rescales the whole view, so moving one trace
  resizes all of them. The lane frame already reserves offset headroom; trust
  it. This has now been the wrong-then-right fix twice -- do not "re-fit to
  keep the trace visible" a third time.

### Stacked mode
- **The lane step is REMEMBERED (`_stack_step`), not recomputed per redraw.**
  Deriving it from the tallest scaled span each time meant scaling one
  spectrum re-laid the whole stack: the middle of three at x20 squashed its
  neighbours from 29% of the canvas to 2%. Scaling must leave neighbours
  untouched and let the scaled trace clip.
- **`_stack_step` is cleared wherever `_y_limits` is**, plus in fit_to_drawn
  (which re-lays then fits, in that order). They describe one layout.
- **Frame stacked mode from the DRAWN positions**, never from raw data. The
  lane spacing is itself a scaled quantity, so mixing it with a raw envelope
  puts the frame and the traces on different scales and a spectrum vanishes.
  Overlay keeps the raw-data frame (so scaling stays visible); stacked cannot.
- **"To bottom" needs no stacked special case.** The drawing adds
  `offset_step * i`, so `y_offset = anchor - floor` already lands each trace on
  its own lane floor. Adding a case would double-count the step.
- **Scaling in stacked mode changes the LAYOUT** (lane height is the tallest
  scaled span), so `_y_limits` must be cleared on scale change there.
- **Changing arrangement must `fit_to_drawn()`.** Offsets that suit a stack do
  not suit an overlay, and vice versa.

### Intensity is not comparable by default
- **NS and RG must travel with the data.** They only exist once the spectrum
  has been read -- the drag payload cannot know them -- so the load signal
  carries them. They were parsed and stored for three versions and dropped at
  the worker boundary, which is why `acquisition_scale()` was never callable.
- **Raw intensity comparison compares the ACQUISITION.** NS 16/RG 101 vs
  NS 512/RG 2050 is ~640x. NS and RG are shown in the list tooltip so the
  reason for a height difference is visible.
- **A "Match NS-RG" button existed in 0.4.5 and was removed.** It overwrote
  y_scale, so it destroyed manual scaling, and for spectra from one series
  (identical NS/RG) it did nothing at all. If reinstated, multiply the
  existing scale rather than replacing it, and only when the values differ.
- NC_proc IS handled (nmrglue `scale_data=True`, verified: ratio 1.000 across
  NC_proc 0 vs 8). If `procs` is unparseable nmrglue silently returns unscaled
  data -- a 2^NC_proc error -- and that warning is not yet surfaced.

### Vertical positioning
- **Spin-box ranges must cover real NMR magnitudes.** Intensities of 1e12 are
  ordinary. A spin box does not reject an out-of-range value, it DISPLAYS the
  clamped one -- so a too-narrow range shows a number that is not the one in
  force, and the next click applies the lie. The offset range is sized from
  the data; the scale range matches MIN/MAX_Y_SCALE.
- **Anchor "to bottom" to the RAW-data frame, never the current axis.**
  Anchoring to the axis makes each press move the trace to wherever the last
  press left the frame: the spectrum creeps downwards, and a loop over traces
  gives each one a different offset.
- **Bottom-all computes ONE anchor and applies it to every trace**, then
  redraws once. Looping over the single-trace version refits between traces.
- **Baselines come from the visible ppm window, with y_scale applied.** The
  global minimum can be an artefact hundreds of ppm outside what is displayed.
- **Finish with `fit_to_drawn()`.** The frame is derived from raw data, so a
  scaled-up trace lands correctly and is still off-screen without it.

### Licensing
- **Nothing enforces the licence.** `core/licence.py` reports; it does not
  restrict. A test asserts an expired trial still builds a canvas, so
  enforcement cannot creep in unnoticed.
- **Do not switch enforcement on without signature verification.** The file is
  plain JSON; `verify()` returns False by design. Enforcing an unsigned
  licence is decoration -- a user edits the date in ten seconds.
- **A missing expiry falls back to the trial**, never to "unlimited".

### Sessions
- **A session stores paths and RECIPES, never arrays.** A difference has no
  file behind it, so it stores its two source paths, the operator, and the
  y-scales the sources had AT THE TIME. Re-deriving with the sources' current
  scales gives a different spectrum from the one that was saved.
- **`combine_arrays()` is the single implementation** of the interpolate-then-
  combine maths, shared by Subtract/Add and by restore. Two copies would drift
  and the symptom would be a session that reopens subtly wrong.
- **Restore fills a slot per saved entry, then compacts.** Appending as it
  goes reorders the traces, because a difference need not sit below its
  sources once Bottom All has been used.

### Reporting failures to the user
- **The cursor readout must never use `showMessage()`.** It fires on every
  mouse move over the plot, so it shares the status bar's message slot with
  every warning and wipes them within milliseconds. Failures then read as "the
  app does nothing", with a clean terminal. It has its own permanent widget;
  keep it that way.
- **Check EVERY procno, never just pdata/1.** An STD difference writes its
  on/off/difference results into separate procnos, so an empty pdata/1 says
  nothing about whether the experiment has data. Stopping there marked those
  datasets unusable.
- **"Could not read" is not "nothing there".** `inspect_processed` is
  tri-state (True/False/**None**) precisely because a cached False from one
  share hiccup greys a good dataset out permanently.
- **Never carry `has_processed` across a refresh.** Processing writes inside
  `<expno>/pdata`, which does not change the sample directory mtime, so the
  refresh is the ONLY thing that can revisit the verdict.
- **Dimming warns; it must not block.** The check has been wrong three
  different ways already. A dimmed row stays draggable and the load attempt is
  the final word.
- **`helspin --check <path>`** reports what is actually on disk, per
  experiment. Reach for it before arguing with a user about their data -- it
  found the non-default-procno bug on its first run.
- **`pdata` existing is NOT a spectrum.** An acquired-but-unprocessed
  experiment has `pdata/1` with no `1r`. `ExpnoEntry.has_processed` records
  the real answer, checked in the BACKGROUND pass only. Rows that fail it are
  dimmed and undraggable, not hidden -- an experiment vanishing is more
  confusing than one that explains itself.
- **A failed drop marks its browser row.** `mark_expno_failed`. A message
  alone is not feedback if the user has already looked away.

### One path per processed data set (0.9.33)
- **Procno 1 IS the experiment's path** (`.../41`); any other procno is its
  directory (`.../41/pdata/2`). `domain.paths.dataset_path` /
  `split_procno` are the only places this is decided. Every consumer --
  trace identity, sessions, `processed_stamp`, `mark_expno_failed`, the CEST
  panel -- takes that one path. Do not give procno 1 its own
  `.../pdata/1` path: the experiment row and its `pdata/1` row would become
  two traces of one spectrum, and sessions from before 0.9.33 would stop
  matching.
- **The experiment path reads pdata/1, or the first procno with a spectrum
  when pdata/1 has none** (`processed_dir`). STD writes its spectra to
  pdata/2..4; before 0.9.33 the row was offered (inspect_processed checks
  every procno) and the drop failed on pdata/1. An EXPLICIT procno is never
  redirected.
- **Shape comes from the procno's files, not the raw data**
  (`_processed_dimensionality`): a 1D projection or row of a 2D is 1r in a
  2D experiment, a plane of a 3D is 2rr.
- **nmrglue calibrates from acqus, not procs.** For a column / F1 projection
  in a procno that is the wrong nucleus: when the procno's procs SF is >0.1%
  from the acquisition BF1 it is calibrated from SW_p/SF/OFFSET instead
  (`_axis_is_not_acquisition`). For 2D only in 3D experiments (planes), so
  every 2D and pseudo-2D is calibrated exactly as before.
- **A failed procno marks ITS row, never the experiment's**, and a listing
  error is reported in the status bar, not recorded as a failure (the
  `.failed = True` site count stays 3).

### Start-up cost is imports, not I/O
- **Never import nmrglue at module level.** ~0.8 s, and it pulls scipy in
  behind it. Nothing on the start-up or browsing path needs it --
  `read_acqus_fast` is stdlib. `test_reported_issues_040.py` asserts neither
  nmrglue nor scipy is in `sys.modules` after importing the main window.

### Qt event handling
- **Never assign `widget.wheelEvent = fn` on an instance.** Qt dispatches
  virtuals through the class, so it is ignored — AND it shadows the backend's
  own handler, which killed matplotlib's `scroll_event` too. Wheel scaling was
  dead from 0.0.4 to 0.0.6 because of this. Use `mpl_connect("scroll_event")`.
- `_PlotCanvas` subclasses `FigureCanvasQTAgg` purely to guarantee
  `setMouseTracking(True)` so motion events arrive without a button held.
- **Never call a real modal `exec()` in a test.** `QDialog.exec`,
  `QMenu.exec`, `QDrag.exec` all block forever and hang the suite (happened
  twice). Split construction from showing: test `_build_context_menu`,
  `_build_drag`, `dialog.request()` directly.

### Plotting
- **The vertical frame comes from RAW intensities** (`_frame_y_limits`),
  deliberately ignoring each trace's `y_scale`/`y_offset`. Those are
  adjustments made *within* the frame; folding them into the frame would
  cancel out the very effect they exist to produce.
- **Y limits are re-fitted whenever the SET of traces changes** (add, remove,
  arrangement switch) but held fixed during scale/offset edits. Pinning them
  at first load (0.0.5-0.0.6) made a later, weaker spectrum render as a flat
  line at zero.
- **Y-scale limits span 1e-9..1e9.** A 1000x ceiling silently clamped
  autoscale: a 5 mM reference beside a 50 uM sample is ~1000x on its own, so
  a tighter range makes strong/weak pairs impossible to compare.
- **`autoscale_traces()` scales each spectrum individually** to a common
  fraction of the frame. Re-fitting the frame alone cannot rescue a weak
  spectrum, because the frame must still fit the strong one.
- **Toggling visibility must NOT re-fit the frame.** Hiding is a viewing
  action; refitting made everything jump scale on untick and did not restore
  on re-tick.
- **The grid is X-only.** A horizontal grid cuts across every stacked spectrum
  and reads as part of the data.
- **A setting read from a dialog is not a setting applied.** Three
  preferences shipped doing nothing because the handler never called the
  setters. Always drive a preference end to end (open, accept, assert the
  plot changed), not just the dialog's getter.
- **ppm order: the BOXES follow the axis (left = higher ppm); the recent LIST
  is range notation (low -> high).** Boxes, recent list and plot must
  all agree. Mixed orders across components is what repeatedly read as
  "reversed". Either typing order is accepted, then normalised.
- **Never emit `tracesChanged` from `select_trace`.** It rebuilds the spectra
  list, which wipes a multi-selection and silently breaks Subtract/Add.
- **2D traces carry EMPTY ppm/intensity arrays.** Their data is in
  matrix/ppm_f1/ppm_f2. Any 1D-only routine MUST filter them out via
  `_visible_1d()` -- `np.nanmax` on an empty array raises "zero-size array to
  reduction operation", which crashed the app on every 2D drop in 0.1.0-0.1.2.
- **Trace labels are in axes-FRACTION coordinates.** Anchoring them to each
  trace's data maximum made them move when a spectrum was scaled.
- **ppm axes descend** (high ppm on the left) everywhere.
- **`Full` range is the UNION** of all traces, not the intersection.
- **The ppm range applies only on `Apply`.** Applying on each box's
  `editingFinished` combined the newly typed value with the stale value in the
  other box, so a two-value range could never be entered cleanly.
- `loc="best"` and `bbox_inches="tight"` are **banned** — they silently change
  output. Enforced by `test_architecture.py`.

### Data
- **Only expnos with real processed data are listed** (`1r` for 1D, `2rr` for
  2D). Listing raw-only expnos produced "cannot find" errors on drop.
- **`read_1d`/`read_2d` read `pdata`, not the FID** — that is what TopSpin
  displays and what a figure should show.
- **Coerce every acqus value to `str`.** nmrglue parses `##$HOLDER= 5` as a
  Python `int`.
- **`numpy<2.5` is pinned.** numpy 2.5 hard-crashes nmrglue's (unused)
  `tecmag.py` on import. Only surfaces on a genuinely fresh install.

---

### 4.q  Trace order comes from the DROP, never from load completion

Loads run on a thread pool. Appending in `_on_loaded` ordered traces by
whichever finished first, which is scheduler- and filesystem-dependent: the
bug survived every Linux run and failed on the first macOS one.

`add_dataset` records `position = len(self._traces) + len(self._inflight)` at
QUEUE time; `_insert_trace` puts the trace there on arrival. Do not replace
this with an append.

`_slot_for(position)` keys colour on the same number. Do not go back to
`len(self._traces)` -- two spectra overtaking each other then share a colour,
and the same drop yields different colours on different runs. On a network
share this reproduces on any platform.

Selection uses the returned insert index, not `len(self._traces) - 1`: the
newest trace is not necessarily last once an earlier drop lands in front.

### 4.r  Stacked mode magnifies; it does NOT zoom the window

In stacked mode the layout IS a set of lanes at fixed baselines. Narrowing the
vertical window there does not magnify the stack, it crops it: lanes leave the
frame and whole spectra disappear. That was the reported fault.

`_zoom_1d` therefore branches on the arrangement. Stacked scales
`_stack_gain`; overlay zooms `_y_range`. Three invariants hold this together
and each is covered by tests:

- **The stacked path must not touch `_y_range`, `_y_limits` or
  `_stack_step`.** Any of them moves the lanes, which is the bug.
- **`_stacked_frame` must NOT include the gain.** It used to. Because that
  frame is recomputed on load, remove and window change, including the gain
  meant the frame grew to swallow the magnification the moment any of those
  happened -- the zoom silently undid itself. The frame is a property of the
  lanes alone. Magnified peaks overflowing the canvas is intended.
- **`_stack_step` must not read the gain either**, or lanes spread apart as
  the user zooms: the same fault by another route.

`_displayed_floor` DOES include the gain, and must: "to bottom" positions by
where a trace is actually drawn.

There is deliberately **no ceiling and no floor** on the gain -- a weak signal
beside a strong one can need orders of magnitude. The only rejection is a
non-finite or non-positive value, which would draw a blank plot with no way
back. Do not reintroduce clamps.

### 4.s  Y zoom: an explicit window outranks every automatic re-frame

`_y_range` is the user's stated vertical window; `_y_limits` is a cache. Any
code path that clears the cache (load, remove, arrangement change, x zoom,
redraw) must leave `_y_range` alone. Getting this wrong means dropping in one
more spectrum silently throws the user's zoom away -- the exact complaint
`_ppm_range` already exists to avoid.

Only three things may clear it: Fit Y (`reset_y_limits`), `reset_y_zoom`, and
`clear()`.

Two traps already sprung here, both now guarded by tests:

- **`reset_y_limits` must push undo, but only when `_y_range` is set.**
  Unconditional pushing fills the history with steps that restore nothing.
  Not pushing at all means one click on Fit Y destroys a zoom permanently.
- **Its undo key must NOT be `"y_zoom"`.** Sharing the key lets a Fit Y within
  the coalescing window merge into the preceding wheel burst, so one undo
  jumps past both and the zoom is unreachable.

A drag with Y zoom alone selects a band of heights (0.10.5): `_y_range` in
overlay, F1 in 2D, `_stack_gain` in a stack (4.r). Until then it fell through to
dragging the selected trace, which was reported as "y zoom is something wrong".
The box is drawn by Qt over the finished picture (`drawRectangle`), never by a
matplotlib redraw: a map with peak lists takes too long to render per mouse step.

The X and Y zoom BUTTONS are shared by the main window and PP even when each has
its own range; separate buttons (0.10.3, 0.10.4) read as "X zoom is broken".

The wheel handler checks the zoom toggles BEFORE the selection check. Reverse
that order and Y zoom is dead until a trace happens to be selected.

Step handling is direction-only on purpose. matplotlib gives `angleDelta/120`
(±1) on X11 but raw `pixelDelta` elsewhere, so a Windows touchpad sends 40 or
120. Never raise the zoom factor to the step: 1.1**120 is a blank plot.

### 4.t  X offset obeys the same no-re-fit rule as Y offset

`set_x_offset` must not clear `_ppm_range` or recompute the x limits. The
reasoning is identical to the y offset section above: re-fitting so a shifted
trace stays framed widens the view whenever one spectrum is nudged, so every
OTHER spectrum slides and compresses while the user adjusts one. Do not "fix"
a trace running off the edge by re-fitting -- that is the worse bug, and it
has already been made once on the y axis.

The shift is applied in `drawn_ppm()` alone and never written into
`trace.ppm`. Keep it that way: the raw array is the true chemical shift, and
readout, exports and differences all depend on it staying true.

The on-plot label states a non-zero shift on purpose. Removing that annotation
means a figure can claim a peak sits at a shift it does not, with nothing on
the figure to say otherwise. If it becomes a preference, default it to ON.

### 4.x  Directory walking follows symlinks, and must keep loop protection

All three walkers used `is_dir(follow_symlinks=False)` until 0.5.9. That made
a data root of links to the real instrument mounts — the normal Linux and
macOS arrangement — report as empty, silently. No error, no dimmed row.

They now follow symlinks and track visited directories by `(st_dev, st_ino)`.

Three things not to undo:

- **Identity, not path text.** Two paths can name one directory, and on a
  network mount `resolve()` can return different text between runs. Comparing
  resolved strings is not equivalent to comparing inodes.
- **All three sites must agree.** `discover_samples`, `scan_for_samples`,
  `_has_integer_child_dir` and `scan_expnos` all changed together. If
  discovery counts a linked expno as evidence a directory is a sample but
  `scan_expnos` excludes the same link, the sample appears in the tree and
  opens onto nothing — worse than either consistent answer.
- **The depth limit is not sufficient on its own.** It bounds a loop but does
  not prevent it: without the `seen` set, `root/loop -> root` reports the same
  sample once per level.

If following symlinks ever causes a problem on a real share, the revert is
narrow — restore `follow_symlinks=False` at the four sites and delete the
`seen` sets — but the symptom it fixes will come back with it.

### 4.v  Discovery must make ZERO stat calls on a symlink-free share

There is a test asserting exactly this. It is not a style preference.

`os.scandir` gives each entry a type flag from the directory read, so
`is_dir()` and `is_symlink()` are free. `DirEntry.stat()` is not -- it is a
round trip, and on a network share that is milliseconds. Calling it per
directory cost 448 round trips on a 400-sample share, about a second, for no
benefit on the shares that have no symlinks at all.

The second trap is subtler and was worse: de-duplicating RESULTS by resolved
path costs one resolve per sample, so one link anywhere made a whole share
slow. Test the link, not the results -- a link resolving to somewhere inside
the root is not followed, since everything under it is reachable by its real
path. Cost then scales with links, which are rare, instead of with samples,
which are the point.

Before changing anything in `discover_samples` or `scan_for_samples`, run the
two budget tests in `test_linux_compatibility.py`.

### 4.w  Never de-duplicate directories on inode alone

Loop protection for the symlink walk must use `_walk_identity`, which returns
None when the filesystem gives no usable inode. Do not "simplify" it back to
`(st_dev, st_ino)` for every entry.

Some SMB/CIFS and FUSE mounts report `st_ino == 0` for every entry. Keying
de-duplication on that makes every directory on the share identical, so the
walk keeps the first and silently discards the rest — a four-hundred-sample
share showing one, with no error. macOS reaches spectrometer shares over SMB,
so this hits the primary platform hardest.

Only symlinks can create a cycle, so a real directory that cannot be
identified is simply not tracked. The helper is duplicated in
`domain/paths.py` because the domain layer may not import core; keep both in
step.

### 4.y  Platform identity is set twice, for two different reasons

`_claim_windows_taskbar_identity()` sets an AppUserModelID; without it Windows
attributes the taskbar button to the host interpreter.
`_claim_linux_desktop_identity()` sets the desktop file name; without it a
Wayland compositor cannot find the icon at all, because it looks the app up in
installed `.desktop` files rather than reading `setWindowIcon()`.

These are not duplicates and neither is cosmetic-only in the same way. The
Linux one also needs `packaging/helspin.desktop` installed with a matching
`StartupWMClass`, or a running window gets a second, iconless dock entry.

### 4.z  `Path(path).suffix`, never `rsplit(".", 1)`

Fixed once in `request_save_image` and then found again, unfixed, in
`save_image`. A dot anywhere in a path — `OneDrive - Company Corp`, `v1.2`, a
dotted user name — makes `rsplit` return a fragment of a *directory* name as
the file format. If a third one appears, this is the pattern.

## 5. Known bugs / limitations (as of 0.0.7)

| Issue | Status |
|---|---|
| 2D spectra | **Done** (0.1.0): contour panels, side by side with shared axes. Overlaying contour maps is deliberately not offered -- it is unreadable. |
| Export | **Done** (0.0.9): right-click the spectrum. Vector formats keep editable text. |
| Undo/redo | Not implemented. |
| Sessions | **Done** (0.2.0); differences re-derived from a stored recipe since 0.4.2. `.helspin` files store paths + view state, not arrays. |
| TopSpin `xcpy` bridge | Not implemented. |
| Difference spectra | **Done** (0.1.1): select two, press Subtract. Interpolates onto a common ppm axis. 2D maps from 0.9.32 (`combine_maps`). |
| PULPROG filter | **Done** (0.4.0): the background index reaches samples that were never expanded. |
| Preferences persistence | Slot styles persist; window geometry and ppm range do not. |
| Pseudo-2D | Not handled. |

### Repeated failure modes in this project — read before "fixing" anything
1. **Verify in the real GUI, not only in tests.** Several bugs (probes never
   scheduled, wheel never firing) passed the test suite because the tests
   drove code paths the GUI does not use. When testing a UI behaviour, drive
   it the way a user does (`tree.expand()`, real `QWheelEvent`), not via
   internal helpers.
2. **Check `pixmap.save()` return values** and never truncate diagnostic
   output — both produced false conclusions here.
3. **Test-harness mistakes have masqueraded as app bugs.** A `QSettings` mock
   that generated a fresh temp file per call made saves and loads hit
   different files, and looked exactly like a broken app.
4. **Run the suite under a hard `timeout` with output redirected to a file.**
   Modal-dialog hangs are a proven risk.

---

## 6. Delivery checklist

```bash
# 1. bump version in pyproject.toml, add a CHANGELOG entry,
#    update MANUAL.md if behaviour changed, then:
#      python packaging/build_manual.py     # regenerates MANUAL.pdf
# 2. clean, sync, verify
find . -name "__pycache__" -type d -exec rm -rf {} +
rm -rf .pytest_cache .coverage build helspin.egg-info dist .venv *.png
timeout 200 python3 -m pytest tests/          # must be green
# 3. zip, excluding caches
zip -r -q "helspin-<version>.zip" helspin \
  -x "*.pytest_cache*" -x "*__pycache__*" -x "*.png" -x "*.pyc" -x "*.venv*"
# 4. VERIFY FROM THE ZIP, not the working copy
unzip -q helspin-<version>.zip && cd helspin
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/helspin --version                    # must match the filename
QT_QPA_PLATFORM=offscreen .venv/bin/pytest     # must be green
```

**Troubleshooting the user hits repeatedly:**
- `QT_QPA_PLATFORM=offscreen` left set in a shell → window silently never
  appears. `unset` it.
- Nested conda+venv (`(helspin) ((.venv))`) → `which python` and
  `which helspin` must point into the same environment.
- On macOS a Python-launched window can open *behind* everything; `main()`
  calls `raise_()`/`activateWindow()` for this.
- The terminal not returning after `helspin` is normal — `app.exec()` blocks.

---

## 7. Suggested next steps, in order

1. **2D contour rendering** — `read_2d` already returns a `Spectrum2D`. Needs a
   contour draw path in `spectrum_canvas.py` and a sensible default level set.
   This unlocks `0.1.0`.
2. **Export** — SVG/EPS/PS/TIFF/JPEG via matplotlib, honouring the banned-args
   rule above.
3. **Persist window geometry and the last ppm range** alongside slot styles.
4. ~~Background index~~ — done in 0.4.0.
5. **Sort by column** in the browser (date especially); the index now holds
   the values, so it is a proxy-level change.
6. **Cancel an in-flight drop.** A 2D load of a large matrix is still
   uninterruptible once started.

## CEST mode (0.6.0)

Four things here will bite anyone who touches this code.

**Never fit a nutation with curve_fit alone.** A sine with a free frequency
is multimodal. On the 19F test series, initial T2 guesses of 0.01/0.03 s
gave 100.0 and 105.3 Hz at 30-35% residuals while 0.02/0.05/0.10/0.30 s all
gave 112.9 Hz at 4.3%. `domain.cest.search_nutation` finds the global
optimum by separable least squares -- B1 and T2 are scanned, C/Ac/As solved
exactly by lstsq -- and `services.cest_fit.polish_nutation` only refines it,
returning the seed untouched if the polish worsens the residual. Do not
"simplify" this back to a seeded curve_fit.

**Never trust the row count in pdata.** `xf2` stores SI(F1) rows. A real
42-offset CEST series processed at SI(F1)=32 lost ten offsets including both
high-frequency I0 references, and the resulting 2rr is a perfectly valid file
that says nothing about it. The FQ1LIST is the authority. SI > TD is fine
(blank padding, trimmed); SI < TD means data is gone, so read `ser`.

**Never take a magnitude.** The sign inversion across nutation rows IS the
measurement. Magnitude mode, per-row autophasing, or a per-row window all
rectify the curve and fit at twice the true field.

**The phase convention for ser was measured, not derived.** rev before ps,
p1 negated, p0 + 180. Correlation +0.9957 against TopSpin's own 2rr. The
variant without the 180 gives -0.9957 -- the correct curve inverted, which
would silently flip a Z-spectrum. If that check ever needs redoing, compare
against a pdata whose row count matches TD.

Also: report the calibration correction `(nominal/fitted)^2` separately from
any target-field change. Only the former transfers between experiments.

## CEST panel window ownership (0.6.3)

The panel MUST stay parented to the main window. Created parentless it is a
second top-level window, and Qt exits only when the last window closes -- so
Quit leaves the process running with no main window to quit from. Same trap
as the detached explorer. Parent it and set the Window flag; do not
"simplify" to `CestPanel()`.

## Reading a pseudo-2D ser (0.6.3)

nmrglue <= 0.11 returns it flat; 0.12 shapes it. `np.atleast_2d` on a flat
array silently yields ONE row and an empty plot rather than an error. The
reader reshapes using TD(F1) and refuses anything that does not divide
evenly. Do not remove that branch even though the floor is now 0.12 -- users
run whatever their environment has, and this failed on a second machine
after working on the first.

## Concurrency in canvas tests (0.6.3, again in 0.9.1)

Loads run in a thread pool. Any fixture keyed on call ORDER rather than on
the path will pass on one machine and fail on another. Two tests did exactly
that for two releases. When a test needs out-of-order completion, force it
with a per-path delay rather than hoping the scheduler obliges.

A counter is worse than merely order-dependent: `self.n += 1` is not atomic
across the loading threads, so both reads can see the same value and return
IDENTICAL spectra. That is how normalise_to_noise came out as 1.0. Key test
readers on the path, always.

## SpectrumCanvas is not a FigureCanvas (0.9.2)

It is a QWidget wrapping one: `self._canvas` is the FigureCanvas and
`self._figure` the Figure. `self.figure` does not exist. Mouse positions
from Qt need mapping into the child canvas, flipping in y, and scaling by
the device pixel ratio before `transData.inverted()`. Do not wrap that in a
broad `except` -- it hid the marker menu being dead for a whole release.

## CEST widgets must be ADDED to a layout, not just built (0.9.3)

The peak list and the overlay list with its Keep/Remove/Clear buttons were
constructed in `_build_z_tab` from 0.8.0 on but never placed in a layout, so
the comparison feature was unreachable while every test passed -- the tests
call the methods directly. `test_overlay_and_peak_widgets_are_in_the_window`
now walks the parent chain. Any new control needs the same check.

Overlays are redrawn with `_redraw_z`, never by calling `_build_z`: keeping
or removing a curve must not refit the loaded experiment or rewrite its
result text, and must still work when no Z-spectrum is built.

## CEST plots share the main canvas's save and marker behaviour (0.9.4)

Both canvases write images through `ui/figure_export.py`; do not grow a
second copy of the format list or the savefig options in either canvas.
CEST markers live on `_Plot` (not the axes) and are redrawn by
`draw_markers()` at the end of every draw, because every CEST redraw clears
the axes. Vertical Z markers are in the CURRENT x unit and are converted in
`_on_z_units_changed`.

## Quit is pinned in its own toolbar (0.9.8)

Do NOT move Quit back into the main toolbar, and do not give its toolbar a
second action. QToolBar overflows from the END, so a Quit that is the last
action of a crowded toolbar vanishes behind "»" first (reported). A toolbar
with exactly one item has no extension button (QToolBarLayout adds one only
for more than one item), so its minimum width equals its preferred width and
the main window's toolbar layout always reserves it. It is added AFTER the
main toolbar on the same line; the last toolbar on a line is stretched to the
line's end, and its right-to-left layout direction puts the button at the
right edge. Its toggle action is hidden so it cannot be switched off.

`ToolbarFitter` (helspin/ui/toolbar_layout.py) shrinks the MAIN toolbar
before it overflows: it measures the toolbar's natural width at each compact
level once (re-measured when an action's text changes, on show, font or
style change) and picks the least compact level that fits beside Quit. The
choice is a function of the available width only, never of the current
level -- that is what keeps a resize from oscillating. Level 0 clears the
font override (`setFont(QFont())`) rather than setting an equal size, so the
toolbar keeps following the system font. The compact font sets ONLY the
size, so buttons keep their own family and weight (Clear stays bold).

Quit's red comes from a style sheet that declares a border and padding: with
a box, the style-sheet engine draws the button itself and honours the colour
on every platform; with colour alone it hands drawing to the native style.

## Frozen builds: entry script and version (0.9.8)

Never point a PyInstaller spec at `helspin/__main__.py`: an entry script runs
as a top-level module outside its package and the first relative import
fails, so the bundle died on launch. Use `packaging/helspin_entry.py`.

A bundle has no package metadata; `helspin/__init__.py` falls back to a
`VERSION` file beside it, which the specs generate from pyproject
(`packaging/spec_support.py`) together with the Windows version resource.
Both live under `build/`, never in the repository.

## Range boxes, clicks and the plot (0.9.12)

- **Never refresh the range boxes on `historyChanged`.** `push_undo` runs
  BEFORE the change it records, so the boxes got the previous range on every
  Apply that opened an undo step. Refresh on `viewChanged` (zooms, undo,
  redo) and from the code that changed the range.
- **The boxes apply on Enter (`returnPressed`) and Apply only.** Qt emits
  `editingFinished` on focus loss too; applying there applied stale or
  half-typed numbers whenever the plot was clicked. On focus loss the bar
  reverts to `_shown` only when focus went elsewhere in the SAME window and
  outside the bar: Apply takes focus before its click on Windows, and a
  revert there would make Apply apply the old range.
- **Click vs drag is measured in screen pixels** (`CLICK_SLOP_PIXELS`,
  scaled by the device pixel ratio), never in data units, for both the zoom
  box and dragging a spectrum.
- **The box zoom must respect 4.r and 4.s**: no `_y_range` in stacked mode,
  and never clear an explicit `_y_range` on an X zoom.

## Refresh reaches inside samples; discovery is parallel (0.9.16)

- A sample folder's mtime does NOT change when an experiment inside it is
  processed. `SampleEntry.unsettled` (no pdata / not processed / no acqus)
  is what marks a sample as worth re-listing: always on an explicit Refresh
  (`_check_staleness(deep=True)`), and at start-up when changed within
  `RECENT_SECONDS`.
- A re-list skips `settled_names()`; `merge_expnos` carries has_processed
  only when it was True.
- `discover_samples(workers=N)` checks one directory's children in parallel
  but emits in the serial order; keep it deterministic -- tests compare the
  two. `SAMPLE_LIMIT` was 20000 here; 100,000 since 0.9.17 (see 3a).

## Background indexing covers every root (0.9.15)

- The background indexer is one FIFO of (root node, job) shared by all
  roots, with `_bg_scheduled` (root path, sample path) for de-duplication and
  `_bg_pending` per root. **Never go back to a single "current root"**: all
  roots start together at launch, and a replaced queue silently starves every
  root but the last, every session -- the 0.9.15 report.
- `cancel_background(node)` drops ONE root's queued work; removing a root
  must not stop the others.
- Anything put in `_inflight` must have a signal that takes it out again.
  `_SaveTask` had none, so every save's full index payload lived for the
  whole session.

## macOS signing and notarisation (0.9.13)

- Signing identity comes from `HELSPIN_CODESIGN_IDENTITY` and is given to
  PyInstaller in the spec, which signs inside-out with hardened runtime and
  a timestamp. **Never `codesign --deep` a Developer ID build afterwards**;
  that replaces the per-binary signatures and notarisation can fail.
- Judge notarisation by `notarytool --output-format json` status
  ("Accepted"), not by the exit code of `submit --wait`.
- macOS 15+ removed right-click → Open as a Gatekeeper bypass; the user
  route is Privacy & Security → Open Anyway (or `xattr`). Keep INSTALL.md
  in step if Apple changes it again.

## ON toolbar buttons on macOS (0.9.12)

QMacStyle draws a down/ON text-only toolbar label with
`QApplication.palette("QMenu")` HighlightedText -- white -- whatever the
widget palette says, so no palette or font fix reaches it. `CheckedLabelFix`
gives each main-toolbar button a `CheckedLabelStyle` proxy that draws the
label with State_On/State_Sunken cleared; the bezel still shows the state.
Rules: macOS style only; build the proxy from the style NAME (passing
`QApplication.style()` transfers ownership and re-routes every widget's
style); parent it to the window after the toolbar so it outlives the buttons.

## 2D contour signs and colour pairs (0.9.29)

- **Negative levels mirror the positive ladder** (`contour_levels_for`):
  same MAD floor, factor and count. Only levels strictly inside the data
  range are passed to `ax.contour`; an empty list means no call. Older
  matplotlib answered an all-unreachable list with a warning plus a stray
  contour at zmin -- do not drop the filter.
- **Sign is canvas-wide** (`CONTOUR_BOTH/POSITIVE/NEGATIVE`), undoable like
  the arrangement, in the snapshot and the session. A session WITHOUT
  `contour_sign` is pre-0.9.29 and restores as POSITIVE (what it showed);
  the default for a fresh canvas is BOTH. Keep those two separate.
- **Colour rules live in `domain/contour_colours.py`** (stdlib only):
  negative = complement (hue + 180 deg) unless `Trace.color_negative` is set;
  achromatic positives pair with red; every DRAWN contour colour is darkened
  to >= 3:1 contrast on white, keeping hue. Never lightened, and a colour
  already visible is drawn unchanged. Applies to 2D contours only.
- `color_negative` None = automatic, so the pair follows a colour change.
  `set_palette` / `apply_styles` reset it to None with the new slot colour.
- `matplotlib`'s "dash negative levels of a one-colour contour" rule is
  bypassed on purpose by passing `linestyles` explicitly: sign is carried by
  colour, line style stays the user's.
- The +/- key is two annotations anchored to the name artist
  (`xycoords=<Text>`), so it follows the name and lays out in tight-bbox
  exports. The name itself stays a separate Text with exactly the label.
- **Toolbar**: Pos/Neg/Both and their two separators are visible in 2D mode
  only (`_show_sign_buttons` from `_on_mode_changed`); ToolbarFitter re-fits
  on the visibility change. `_sync_view_buttons` re-reads arrangement, sign
  and grid from the canvas on `viewChanged` (undo/redo) and after Open
  Session -- any new canvas-mirroring button belongs in it.
- **Spectrum list**: `_sync_controls(trace)` fills every per-spectrum box and
  runs on rebuild AND on row change (a row change does not rebuild, to keep
  multi-selection). Any new per-spectrum box must be filled there.
- **Slot styles carry `neg_color`** (0.9.30): None/absent = automatic.
  `apply_styles` and new 2D traces take it via `_slot_negative`; settings
  and sessions from before 0.9.30 have no key and read as automatic. In
  Preferences `_NegativeSwatch` shows the DRAWN colour (complement, made
  visible) and follows the positive swatch's `colorChanged` while Auto.
- **`Trace.show_negative`** (0.9.30): per-spectrum Show / Hide (wording 0.9.31; was Shown / Not shown) from
  the Neg colour menu, ANDed with the canvas-wide sign in
  `_draws_negative(trace)`. Name colour and the +/- key use the per-trace
  answers, so a spectrum with hidden negatives gets no "-" key.
- **2D contours are cropped to the view and cached** (0.9.31). `_draw_contours`
  takes the view (f2, f1); `_contour_lines` contours only
  `crop_slice(...)` of the matrix (view + CONTOUR_CROP_MARGIN points) with
  contourpy's serial generator -- the one `ax.contour` uses -- and draws a
  `ContourSet(ax, levels, segs, kinds)`. INVARIANT: every change of the 2D
  axis limits must go through `_redraw` (all current paths do: ranges, wheel
  and box zoom, halves, undo, sessions). Setting xlim/ylim on the 2D axes
  without a redraw would show the edge of the cropped contours.
- `_ContourCache` per trace (keyed by id, checked by IDENTITY of trace,
  matrix, ppm_f1, ppm_f2): `_MapStats` (noise, peak, range) once per matrix;
  lines per level for one window. A reload assigns new arrays -- never modify
  a trace's matrix in place, or the cache serves stale contours. Lines not
  asked for by the latest redraw are dropped; traces no longer on the canvas
  are pruned at the top of every `_redraw`.
- Threaded contourpy was measured and NOT used: chunking splits lines at
  chunk edges (exports would differ) and the serial generator holds the GIL
  (2 threads: -20 % only).
- **Left / Right** (0.9.31): `SpectrumCanvas.half_range(side)` halves
  `ppm_bounds()` (1D) or `f2_bounds()` (2D, F1 to full), one undo step, emits
  `viewChanged` so the main window syncs the boxes.
- **The bottom bar sets the window's minimum width** (2D ~1205 px in 0.9.31).
  Its push buttons go through `fit_button_to_text` (text + the style's own
  padding, measured on a long probe, + half a character), never wider than
  Qt's natural 80 px. A new widget there widens every user's minimum
  window: measure `minimumSizeHint()` in 2D before and after
  (`test_left_and_right_do_not_widen_the_window`).
- **2D Subtract / Add** (0.9.32): `combine_maps` is the 2D `combine_arrays` --
  Y scales first, common grid over the F1 x F2 overlap with the larger map's
  point counts, exact point-by-point when both grids are identical
  (`np.array_equal` on both axes), bilinear otherwise (`_resample_along`, two
  passes). Module-level so `_combine_2d`, `_rederive` and
  `_rebuild_derived_from` compute the same thing.
- A 2D difference switches the canvas from Pos-only to Both inside the same
  undo step (`combine_showed_negatives` tells the window to say so).
- **Derived traces are never re-read by Refresh.** Their path
  ("a::-::b") is not a file; before 0.9.32 reload_plotted tried, and the
  real reader reported every 1D difference as unreadable. `_replace_data`
  calls `_rebuild_derived_from(path)` instead: recomputed from the sources'
  new data with the recipe's `source_scales`, like a session restore.
  Differences of differences are not rebuilt (one level only).
- `combine_refusal` holds the reason for the last refused Subtract/Add; the
  window's status message is built from it (the old fixed text said "1D").

## TRACT window (0.9.36)

The standalone tract_core.py / tract_gui.py, built in. File -> TRACT….

- **Layers**: `domain/tract.py` (numpy only: processing, integration, tau_c),
  `infrastructure/tract_reader.py` (acqus + ser + vd list -> `TractData`),
  `services/tract_analysis.py` (scipy curve_fit / find_peaks, the staged
  `TractAnalysis`, report and CSV text), `ui/tract_panel.py` (the window).
- **Oracle**: `tests/tract_reference_core.py` is the standalone tract_core.py,
  unchanged. `test_tract.py` compares every stage with it (spectra 1e-15,
  rates and tau_c 1e-8, report and CSV text identical). Do not edit the
  oracle; a difference is either listed in test_tract.py's docstring as a
  deliberate change or it is a regression.
- **Staged cache** (`Settings.processing_key` / `integration_key`): physics
  settings (field, CSA set, S^2, MC samples) must NOT appear in either key --
  that is what makes a preset change cost ~1 ms instead of a full re-run.
  The range IS in the processing key when p0 is automatic (the p0 search
  runs over the integration range); baseline nodes only in region mode.
  A new setting goes in the key of the first stage that uses it.
- **tau_c for many eta at once** (`_solve_x`): 4x + 3x/(1+x^2) is strictly
  increasing (slope >= 4 - 3/8), so the root is unique and bracketed by
  [b/7, b/4]; safeguarded Newton. Matches np.roots to 1e-12. Do not go back
  to one np.roots per Monte-Carlo sample (6000 calls, ~75% of the old run).
- **Threading**: one `_Job` at a time on the panel's own one-thread pool;
  requests coalesce (`_want`), settings are read when a job STARTS, so a
  load's acqus group delay and BF1 are in the boxes before the next run.
  Jobs are Python-owned (`setAutoDelete(False)`) and held in `_LIVE_JOBS`
  until the GUI slot drops them. Never `pool.clear()`: a job just handed to
  the pool would vanish with `_job` still set and the panel busy for good.
- **Drawing**: only plots on the visible tab; others are marked stale and
  drawn on tab change, on show, or before Save/Copy image (`_ensure_drawn`).
  A physics-only result marks just the decay and sliding plots stale.
  `_TractPlot` fixes the base DPI at 100 (a high rc figure.dpi made the text
  huge; Qt does the HiDPI scaling).
- **The Overview is ONE figure with two panels** (0.9.41; "gives space between
  two graphs and I cannot make the identical figure any more"). Do not split
  it into two canvases again. `_OverviewCanvas` owns the figure;
  `decay_plot` / `stack_plot` are `_OverviewPanel`s on it with the same tools
  as a `_Plot` (`_PlotTools` in cest_panel.py: crosshair, markers, wheel, pan).
  Saved and copied through `export()`: fixed 12 x 4.6 in, margins laid out
  once at 100 dpi from matplotlib's defaults, exactly as tract_core did.
- **The Overview is drawn by tract_core's own `plot_result`** (0.9.42,
  `ui/tract_figure.py`, copied line for line; requested: "I want to have the
  exact code back"). Do not restyle or rewrite it. What it leaves out goes in
  as a separate step after it: `add_labels` (0.9.43; temperature, MHz, NS,
  fast / slow, first delay, what was integrated -- requested repeatedly as
  "the critical parameter for all comparison"; do not drop any of them).
  `_OverviewCanvas.fit_text` shrinks titles and legend in small windows; it
  runs only for a new figure or size, never per crosshair move.
  `tests/test_tract_overview.py` compares the source and the pixels with
  `tests/tract_reference_core.py`. It makes new axes at every call, so
  `_OverviewCanvas.attach()` re-binds the panels (markers move over), turns the
  tight layout back on (Figure.tight_layout() switches it off) and ties the
  delay labels to the frame's edge.
  This is the one exception to "saved exactly as displayed".
- Nothing in one panel may be drawn outside its frame at a DATA position: it
  lands on the neighbour when zoomed. Delay labels use an axes x and
  clip_on; marker labels are annotations with annotation_clip.
- **Analyse = full recalculation** (0.9.40, requested): a fresh
  TractAnalysis (no cached spectra or fits), then `_draw_all` (hidden tabs
  too), table and report. Auto-apply on edits stays cached. Request kinds
  coalesce by priority load > full > analyse (`_PRIORITY`).
- **Analyse button is required** (0.9.38; "the analysis button disappeared, I
  can not recalculate"). Number boxes use keyboardTracking(False), and on
  macOS clicking a push button or a plot does not take focus, so a typed value
  is never confirmed. `analyse_now` calls interpretText() on every spin box,
  then runs. Do not remove it in favour of auto-apply again.
- **Parity with the standalone GUI is tested as a user would act**
  (0.9.39, tests/test_tract_gui_parity.py): every setting typed into its box
  (keys to the box, no Enter), Analyse clicked, macOS focus policies and a
  Finnish locale, compared with the oracle using the standalone GUI's
  mapping (group delay and field from their boxes). It found: a typed '.'
  dropped in a decimal-comma locale ("1.02" -> 1,000; fixed by
  `_DecimalSpinBox`, which translates the key on the box AND on its line
  edit) and "0,85" read as 0 and 85 in the S2 list (`_floats`).
- A load analyses with GRPDLY and BF1 rounded to the boxes' 3 decimals, so
  Analyse with nothing changed reproduces the first result exactly.
- `_on_finished` is try/finally: a display error must never skip
  `_start_next` (queued edits were silently dropped).
- `_show_tract` does not re-read the experiment already open
  (`panel.shows`): it reset field and group delay, undoing window edits.
- **Data labels are explicit short lines, no word wrap** (0.9.38): wrapped
  QLabels in the form layout inside the scroll area were cut off on macOS.
  Full paths go in tooltips.
- **Toolbar TRACT… is shown only while the plot's selected spectrum is TRACT**
  (0.9.37, "tract button only for tract data"; 0.9.36 had the File menu item
  only and it was not found). `_sync_tract_button` runs on tracesChanged,
  viewChanged, historyChanged and the list's selectionChanged -- so it must
  stay free of disk access: pulse_program comes from the drop payload; an old
  session's trace without one costs one acqus read, cached in
  `_program_cache`. Pinned by `test_tract_button_check_reads_nothing_from_disk`.
- **TRACT… must open the experiment the user chose last** (0.9.44): with
  one selected, adding a second or clicking it in the explorer opened the first
  again. `_select_added` (canvas) selects a newly
  added TRACT trace by `drop_order`, never by load order; other spectra still
  leave the first one selected. `_tract_from_explorer` remembers the last click;
  `rowPressed` also fires on the row that is already selected, otherwise there
  is no way back to it.
- **Always say which experiment it is**: sample/expno in the figure title and in
  the first summary line. tract_core's own title is the sample only; do not go
  back to it.
- **Menu check is cheap**: `_sync_tract_action` runs on every File menu open.
  Canvas selection first, unless the explorer was clicked last (pulse_program from the drop payload; acqus only if
  it is empty), then a SINGLE explorer selection -- counted without touching
  disk (`_single_selected_dataset`, not `_selected_expnos`, which stats an
  acqus per row). Pinned by `test_menu_check_never_touches_disk_for_a_multi_selection`.
- **Nothing TRACT-related is imported at start-up** (pinned by
  `test_start_up_does_not_import_the_tract_code`): `_show_tract` imports the
  panel; scipy is imported inside the fit functions, on the worker.

## PP window, peak picking (0.10.3)

Automatic picking with the MR-Ai P3 networks. 0.10.0 is one version for the
whole PP work; 0.9.45 to 0.9.49 were numbers of test builds, never published.
The test build 0.9.45 had wrong 1H ppm for spectra stored in part (STSI).

**Not built, moved to 0.11.0** (the plan once called 0.10.0): mode pull-down with
"2D with pp" on the main plot, target spectrum, pp at the exact point, ft
(Gaussian fit), peak numbers shared across a titration, copy peaks,
concentrations, I/I0, peaks in sessions. It reuses everything below the window.
Training (below) is later too, without a version.

- **Layers**: `domain/p3_net.py` (the networks in numpy), `domain/peaks.py`
  (candidates and 13 measurements each), `domain/peak_ranker.py` (one score from
  those), `domain/peak_list.py` (formats), `infrastructure/peak_spectrum.py`
  (Bruker, NMRPipe, XEASY), `infrastructure/peak_files.py` (reads saved lists),
  `services/peak_picking.py` (`Session`: what is shown,
  corrections, undo), `services/checked_spectra.py`, `ui/peaks_panel.py`,
  `ui/peak_lists.py` (the lists on the main plot).
- **No TensorFlow**: P3's own README reports it aborting on Apple M-series
  Macs. `tests/p3_reference.npz` holds outputs of the original models; the numpy
  version must stay within 1e-5 of them (`tests/test_p3_net.py`).
- **Why not P3 alone**: its probability is high on solvent ridges and
  truncation ripples and misses what it was not trained on. The ranker combines
  it with height, width, the dip to a stronger neighbour and the background.
  Fitted to 13 spectra of 1SE9, 1T0Y and 2G0Q (BMRB 6128, 6176, 7007). Leaving
  each protein out, mean average precision: HSQC 0.98 (height alone 0.92), 3D
  0.80 (height alone 0.61). Worst 3D: 0.63. The shipped one is fitted to all
  three, so those spectra no longer test it.
- **P3 was trained on spectra zero-filled once**: `strides_for` thins a
  spectrum until its lines are 2 and 4 points wide. Skipping this makes every
  heavily zero-filled spectrum fail.
- **Learning from a user's corrections**: refitting the 13 numbers to one or two
  more spectra made the next one slightly WORSE (3D F1 0.750 -> 0.723 and
  0.727), so nothing learns yet; "Keep as checked" collects material.
- **ppm**: one step is SW / SI, TopSpin's rule. `AxisCalibration`, used by the
  plots, spreads SW over SI - 1 steps: up to one point apart at the right edge.
- **PP shows what the plot shows**: `_peaks_target` prefers Loaded
  spectra; "the last click wins", right for TRACT, was reported as a mismatch.
- **One plot class**: the map in PP is a second `SpectrumCanvas`, so
  nothing about zoom or contours is written twice. `ui/map_link.py` copies the
  state of one 2D (`map_state` / `take_map_state`) from the canvas acted on to
  the other after a 60 ms pause. A new per-trace or canvas setting that changes
  how a map looks belongs in `_ALIKE_TRACE` or `_ALIKE_CANVAS`.
- **Peaks on a canvas**: `set_peak_marks` (points, not ppm, so the crosses sit
  on the contours) and the signals `peakClicked`, `peakWanted`,
  `peakMoveWanted`, `peakUnwanted`. The canvas edits nothing itself; `Session`
  does. 0.11.0 can use the same ones without the window.
- **Automatic least score** (`automatic_cut`): Otsu's split of the log-odds of
  all candidates above 5 x noise, never above 0.5. Held-out proteins, mean F1,
  fixed 0.35 -> automatic: 2D 0.900 -> 0.907, 3D 0.753 -> 0.761; three HSQCs
  with noise x5, x15, x40: 0.39 -> 0.63. Choosing the cut of largest expected
  F1 and re-estimating the share of peaks (EM) were both worse.
- **Moved peaks**: the candidate stays shown, at the new place. When it went
  farther than 3/8 of a width, `truth()` leaves the candidate out.
- **Numbers**: candidates are numbered surest first, so the cut-off slider
  never renumbers a peak.
- Nothing of this is imported at start-up (pinned by `tests/test_peaks_panel.py`).

### Two windows, two jobs

Hideo, 2027-01-01: "PP canvas and main canvas is identical. is this good idea?
Main would be good to show several peak list", then "not happy" while they were.

- **PP edits one list, the main plot shows several** (`PeakListsPanel`, rows are
  `ShownList`). A row per spectrum and method: `_take_peak_list` in
  `__main__.py` updates the row of the list open in PP; a row of another method
  keeps its last state. Rows of spectra not plotted wait, so undo brings them back.
- **The main plot draws `PeakLayer`s and has no edit target.** Hideo has not
  confirmed "editing only in PP": `MainWindow.EDIT_PEAKS_ON_PLOT = True` brings
  clicks, hp, mp, np and dp back there. The tests of that run with it on.
- **Follow main zoom** (off from the start, kept in QSettings): range and contours
  the same in both, through `MapLink`. Off: main's are copied once when PP opens
  a spectrum (`MapLink.copy`), then each keeps its own; `PeaksPanel._views` holds
  PP's per spectrum. **The spectrum follows the selection in both cases**: with
  PP on another spectrum Hideo thought the lists were missing.
- **Saved lists** (`infrastructure/peak_files.py`, searched on a thread by
  `PeakListsPanel`): `belongs()` goes by "# Picked from sample/expno", else by the
  file name (sample_expno, or the number alone). One "# Point …" line holds
  number, ligand, protein (uM) and temperature (K), see `domain.peak_list.Point`;
  also in JSON, CSV and the TopSpin details, not in Sparky. `ListMemory` keeps
  ticks, colours, removed and added lists in `data_dir()/peak-lists.json`.
  CYANA reading these comment lines has not been tried.
- **Doubtful** (`Session.doubtful`): odds at most 6 times below the cut. My pick.
- Agreement of two lists uses PP's typical peak width where known, else 0.03 ppm
  1H and 0.3 ppm in 15N and 13C.
- Not done: lists in session files, opening a saved list in PP for editing, a colour
  per spectrum for titrations.

### Next after 0.10.0: titration, CSP and Kd (not built)

Hideo wants the numbered lists for "ligand titration for Kd determination with
conc, or temp parameters". The steps are a proposal, **not confirmed by Hideo**:

1. A table of the series from the points already in the lists: number, spectrum,
   ligand, protein, temperature; missing values typed in.
2. Follow each peak from point to point, same number throughout: **built in
   0.10.4** as Start from list + Adapt, see below.
3. CSP per peak, sqrt(dH² + (a·dN)²), a = 0.14 for 15N to be agreed; bar plot.
4. Kd with its error from the quadratic (ligand depletion) equation, per peak and
   shared, with the protein concentration of each point; a warning when the
   curve does not reach far enough to fix Kd.
5. Temperature series: shift change per degree, ppb/K, per peak.

Needed first: one real titration of Hideo's, best with a known Kd. Beware: the plot
axis and the lists differ by up to a point (SW over SI - 1 against SI), so take
CSP from the lists only.

### Start from list and Adapt (0.10.4)

- `start_from()` makes a `Session` with method `FROM_LIST`: no candidates, the
  list's peaks in `added` with their own numbers. `heights` keeps the heights
  they came with (sign and size), `check` why a peak is marked; both `adapted` and
  `check` are in the undo history.
- `services/peak_adapt.py` is the calculation: least total cost over all peaks
  (scipy `linear_sum_assignment`), cost = (CSP distance / reach)² + a part for an
  unlike height; staying put costs `NEARER` * the nearest top + `PUSHED`. The
  constants are my picks from simulations: positions of the 1T0Y HSQC list, five
  steps, 35 % of the peaks moving (mean 0.05 or 0.12 ppm), 5 % broadening away. At
  0.05: 32 of 404 wrong, 19 of them without a top of their own, 27 marked, and 42
  marked though right. At 0.12: 57 wrong, 49 marked. **Not tried on a real titration.**
- **0.10.6, reported on a GB1 HSQC: peaks moved off by hand did not come back.** The
  price of staying (`NEARER` * cost + `PUSHED`) was below the cost itself from 84 % of
  the reach on, so a peak with no rival stayed. It has to be above it for every cost
  allowed: asserted beside the constants. `NEARER` went from 0.5 to 0.75 for that.
  Region and Selected (`further=True`) have a second round, `FURTHER` times as far, for
  peaks with no top in reach and tops of like height (`LIKE`); All has not. Peaks that
  lost their top to another one are left out of it, unless put there by hand: with
  them, working box after box made three times as many errors. The height ratio comes
  from the whole list. Simulated, 8 series of 100 peaks, 5 steps, 35 % moving, wrong
  of 3973, before -> All -> Region: mean 0.05 ppm 18 -> 18 -> 18, 0.12 98 -> 85 -> 84,
  0.25 400 -> 301 -> 251. Still not tried on a real titration.
- The box is `SpectrumCanvas.want_peak_box()`; it uses the zoom band but never zooms.
- **Dynamics Center** (`to_dynamics`, `save_for_bruker`): its manual, version 007,
  pages 101, 102, 168, 169: same xml as TopSpin, `peaklist.xml` beside the 2rr, or
  any file under "use any other peak list"; annotation 8LeuN/8LeuH, F1 first. The
  attributes of the header follow a TopSpin list found in public. Its older XEASY
  format is not what we write (F1 first, label on the next line): don't offer it.

### Version numbers

Hideo, 2027-01-01: no build numbers, plain versions. 0.10.3 was first "0.10.0 build
3". **Every delivery raises the last number** (0.10.4, 0.10.5 ...), in
`pyproject.toml`, CHANGELOG and MANUAL; pip then replaces the installed one.

### Roles of the methods (settled by Hideo, 2027-01-01)

**MR-Ai is the main method**, and the one that training is planned for. ARTINA
and DEEP Picker are there **only for comparison**: used with the models their
authors released, never retrained. Keep as checked stays off for them.

### From contours

`PeaksPanel.take_contour_height` takes the height of the lowest contour
(`SpectrumCanvas.lowest_contour`: Base sigma and the wheel's y_scale included)
and divides it by PP's own noise. Base sigma cannot be copied: the plot and
`domain.peaks.noise_level` estimate the noise differently. A button and not a
link, so that looking around never changes the list.

### ARTINA

- **Files**: `domain/artina_net.py` (pp-ResNet in numpy),
  `infrastructure/artina_model.py` (download or file -> `data_dir()/models/
  artina_peak_picking.npz`), `_with_artina` in `services/peak_picking.py`,
  `_get_model` in `ui/peaks_panel.py`.
- **Never add the trained weights to the repository, a test or an installer.**
  nmrtist.org: non-commercial use, no redistribution. The code repository is
  Apache 2.0, the weights are not in it. Tests use made-up weights, and Keras'
  answers for those are written in `tests/test_artina.py`. With the real weights
  the numpy version agreed with Keras within 2e-6 in probability.
- **The download reads only `fold_1.h5`** out of the 1.9 GB archive, through HTTP
  ranges. If the server stops sending ranges, the error says to use a browser.
- **Which model**: five exist, each trained without a fifth of the 100
  proteins. HelSpin takes fold_1, as the authors' example does.
- **Scale of the picture**: 0.05 ppm per point in 13C and 15N, 0.007 in 1H. Not
  stated by the authors. 15N HSQCs, mean average precision by 15N step: 0.02:
  0.909, 0.035: 0.923, 0.05: 0.925, 0.07: 0.922, 0.1: 0.907, 0.2: 0.851. 1H and
  13C were not scanned again here. At the edges the picture goes on at the
  other side; with zeros there the network rejects everything.
- **3D**: both planes through a maximum are judged, and the log-odds averaged.
  Mean average precision 0.783, against 0.766 and 0.760 for the 13C and the 15N
  plane alone.
- **Accuracy**, each protein with a fold that never saw it (1SE9 fold_1, 2G0Q
  fold_3, 1T0Y fold_4): HSQC 0.925 (height 0.924, MR-Ai 0.976), 3D 0.783 (height
  0.608, MR-Ai 0.80). In 3D the 4000 strongest maxima were scored, as in HelSpin.
  Shipped is fold_1 alone, whose numbers on 2G0Q and 1T0Y would flatter it.
- **Least score**: 0.9 fixed. Mean F1 at 0.5 / 0.9: HSQC 0.848 / 0.882, 3D
  0.746 / 0.765; `automatic_cut` gives 0.848 and 0.728. Chosen on these spectra;
  anything from 0.7 to 0.95 is as good in 3D.
- "Keep as checked" stays off with ARTINA: it has none of the 13 measurements
  that training MR-Ai's score needs.

### DEEP Picker

- **GPL 3.0: nothing of it may enter HelSpin**, neither source nor weights nor
  program. `infrastructure/deep_picker.py` fetches the source at a fixed commit,
  compiles 18 of its files with `-O3` (its own CMake file wants the whole suite
  and an Intel processor), and runs the program on an NMRPipe file. Kept in
  `data_dir()/programs`. The tests use a stand-in script.
- **Compiled and run only on Linux** so far, with g++ and with clang (also with
  Apple's kind of C++ library, libc++). Not yet on a Mac.
- **Model 2** (lines 4 to 12 points wide) was better than model 1 on all three
  HSQCs. It gets HelSpin's noise level; `-scale` is Height / noise.
- **Score**: its confidence alone ranks badly (mean average precision 0.68),
  because it is nearly as sure of noise. Times h / (h + 15), h = height /
  noise: 0.957. Half-point 10, 15, 20: the same ranking, mean F1 at the
  automatic cut 0.83, 0.88, 0.90; 20 lost many peaks when noise was added.
- **Overlap** (99 expert peaks with another within 0.05 ppm 1H and 0.5 ppm 15N):
  93 found, MR-Ai 87, both at Auto. MR-Ai's number is flattered, its score was
  fitted on these spectra. Its candidates contain 98 of them, so a lower Least
  score finds them as well.
- **ARTINA's deconvolution network** (same archive site and terms as ARTINA) was
  run on the peaks MR-Ai picked in the three HSQCs: 24, 12 and 27 peaks added,
  1, 4 and 3 of them real, F1 worse each time. Not built in.

### Planned: training on the user's own spectra

Discussed with Hideo on 2027-01-01 and asked to be written down, not built yet.

| Step | State |
|---|---|
| Keep as checked: spectrum, peaks, measurements and verdict per candidate | built (0.10.0) |
| Lists and checked spectra carry PULPROG, nuclei and field | built (0.10.0) |
| Load an existing list as the spectrum's peaks | later |
| Train button in the PP window | later |
| Models by spectrum type and sample kind | later |

1. **Load a list as the peaks** (XEASY first; Sparky, TopSpin, CSV if
   practical), so that lists made elsewhere can be checked and kept. Compare…
   only shows one. Each listed peak takes the nearest candidate (`Session.add`),
   after a check for a shift between list and spectrum; what finds no candidate
   is reported. Unlisted candidates count as "not a peak", so the list must be
   complete for that spectrum.
2. **Train** refits the 13-number score (`domain/peak_ranker.py`), not the P3
   networks: seconds on a laptop, no TensorFlow. Start from the shipped score
   and let the user's spectra move it.
   - Test on spectra left out, each in turn, and show the score before and after.
   - Spectra of one sample (a titration) must be left out together, or the
     test flatters itself.
   - Switch only when the left-out spectra get better. The shipped score stays
     in the package: "Back to the original" is always there.
   - Refitting on one or two spectra made the next one worse, so ask for more
     before training; how many is still to be measured.
3. **By type**: one shared score for everything, and beside it one per type
   where enough spectra exist: 15N HSQC, HMQC, HMQC-J, 13C HSQC, each for
   proteins and for small molecules. Used only where it beats the shared one on
   left-out spectra; otherwise the shared one.
   - Type from PULPROG, checked against the nuclei, because laboratories rename
     programs; shown to the user, who can correct it.
   - **Protein or small molecule is not in the Bruker parameters**: the user
     has to say it once per sample. Not stored yet.
   - HMQC-J has in-phase or antiphase splittings in F1: decide first whether a
     doublet is one peak or two.
   - The shipped score has only seen 15N HSQC and 3D spectra of proteins.
