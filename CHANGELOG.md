# Changelog

## 0.10.6 - 2027-01-02 (not published until confirmed)

### Fixed: Adapt left peaks beside their tops

Reported on 0.10.5, with a picture: "adapt region selected peak should move to find
the near peak right? but do not move". Two peaks moved off their tops by hand stayed
there.

- A peak now goes to a free top anywhere within **up to**. It used to stay from 84 %
  of that distance on, or from 63 % when the top had another height, and was then
  wrongly marked "shares a top".
- **Region…** and **Selected** look up to five times further when there is no free top
  so near, for a top of like height. Peaks moved so far are always marked. **All**
  keeps to **up to**.
- A peak put beside another one by hand finds its way back too.
- The heights are compared over the whole list. With few peaks in the box, a weak peak
  was measured against the strongest tops of the spectrum.
- When a peak stays, the line below the map says so in orange, with its number and
  the distance to the nearest free top.

## 0.10.5 - 2027-01-02 (not published until confirmed)

### Fixed: selecting a region with the mouse on the main plot

Reported: "main canvas x zoom does not work as before like pp which I can select
region by mouse. main canvas y zoom is something wrong", with 0.10.3.

- **X zoom and Y zoom are again one setting for both windows.** Since 0.10.3 the
  buttons of the PP window and the main window were separate while **Follow main
  zoom** was off: with X zoom pressed in PP, a drag on the main plot selected
  nothing. The ranges themselves stay separate, as asked for.
- **Y zoom selects with the mouse too.** A drag now picks the heights (F1 in a 2D)
  to zoom into and keeps the horizontal range. It used to move the selected
  spectrum instead, or, in a 2D, to do nothing visible. In a stack it magnifies
  the spectra and leaves the lanes alone, as the wheel does.
- The dragged box keeps up with the pointer on large maps with peak lists: the plot
  is no longer rendered again at every step.
- The pointer is a cross over the plot while a zoom button is on.

## 0.10.4 - 2027-01-01 (not published until confirmed)

### Added: Adapt, for titrations

Asked for: "adapt peak and select region, which will adapt peak list to nearest
peak top ... useful for titration as some peaks move more and some are not move".

- **Start from list…** in the PP window goes on with the list of another spectrum,
  or with a saved one, with the same numbers and labels.
- **Adapt** moves the peaks in a dragged box, the selected ones or all of them to
  the peak tops near them. No two land on one top. How far they may go is set
  beside it, and one Undo takes back the whole step.
- Peaks without a top in reach stay. They and doubtful moves are marked with a
  violet diamond; **Next to check** goes through them.

### Added: save for Bruker Dynamics Center

- **For Dynamics Center** in the Save list dialog writes `peaklist.xml` into the
  spectrum's folder, with labels as Dynamics Center reads assignments
  (`G10` becomes `10GlyN/10GlyH`). A list of another program there is kept.
  Written after its manual (version 007); not yet tried in Dynamics Center itself.
- TopSpin lists carry experiment, sample, procno and date, as TopSpin's own do.

## 0.10.3 - 2027-01-01 (not published until confirmed)

Three earlier states of this were called 0.10.0, 0.10.0 build 2 and build 3. From
here every delivery has its own plain number: 0.10.3, 0.10.4 and so on.

One version for the whole peak picking work, in place of the builds
numbered 0.9.45 to 0.9.49. Asked for: "on Helspin need pp module to do", "high
quality peak picking system originally for 2D but extend to 3D without
displaying it", "helspin and update ... with PP function".

### Added: automatic peak picking (PP…)

- **PP…** on the toolbar, next to TRACT…, and in the File menu opens the peak
  picking window for a processed 2D or 3D; NMRPipe and XEASY spectra can be
  opened there too. A 3D is picked the same way and listed in the table, not
  drawn.
- **MR-Ai is the main method**: the MRAi_P3 networks (Jahangiri and Orekhov, MIT
  licence) run inside HelSpin, without TensorFlow. On other 2D spectra than
  1H-15N the window says that it was not checked on them.
- Every peak has a score from 0 to 1. The least score kept is found for each
  spectrum (**Auto**) or set with a slider.
- **Height / noise → From contours** takes the lowest contour on the map, as the
  wheel left it: peaks below it are left out. Turning the wheel later does not
  change the peaks.
- **Corrections by hand**, with Undo: add (double-click, or hp in the right-click
  menu), delete (Delete or dp), move (Ctrl or Cmd and drag, or mp), and np to
  move peaks to the nearest top (prototype).
- **Lists** for CYANA / XEASY, Sparky, TopSpin, as CSV or as HelSpin's own file.
  The Bruker pulse program, nuclei and field are saved with them, except in
  Sparky lists, which have no place for them.
- **Keep as checked** stores a corrected spectrum for training later. Nothing
  learns from these yet.

### Added: peak lists on the plot, in step with the PP window

- **The main window compares, the PP window edits.** Asked for: "Main would be
  good to show several peak list. but not on PP canvas".
- **Peak lists**, below Loaded spectra, shows several lists on the plot, each with
  its own colour, mark and tick: one for every method picked with in PP, and
  saved `.peaks` and `.json` lists. It counts what two lists have in common.
  The key and the peaks are in saved and copied images.
- **Doubtful** in the PP window marks places that just missed the least score;
  **Scores** writes the scores beside the peaks. A double-click on or near a grey
  one confirms it. Until build 3, one a few pixels beside it, on a zoomed-out map,
  added a new peak there and left the grey one.
- **Saved lists of a plotted spectrum appear by themselves**, found in the sample's
  folder and matched to the experiment. Added lists, ticks and colours are
  remembered. Asked for: "saved list can be shown there?".
- **Numbered lists for a titration**: Save list… can write a point number (01, 02,
  03 …) with ligand and protein concentration and temperature into the list.
  The panel shows number and concentration, in order. Asked for: "saved
  01,02,03 04 number for peak list with ligand concentration header". CSP and Kd
  are not calculated yet.
- **PP has its own zoom and contours**; it starts with those of the main window.
  **Follow main zoom** keeps them the same. The spectrum is the same in both.
- **The map in the PP window is HelSpin's own plot**: same wheel, X and Y zoom,
  range boxes, contour settings, colours and right-click menu.
- PP… shows the spectrum selected in Loaded spectra. A list in the window switches between spectra; corrections and
  settings of each are kept.

### Added: ARTINA and DEEP Picker, for comparison only

Both are used with the models their authors released and are not retrained.

- **Method → ARTINA** (Klukowski, Riek, Güntert, Nat. Commun. 13, 6151 (2022)),
  2D and 3D. Its model is not part of HelSpin, because nmrtist.org does not allow
  passing it on: the first time, HelSpin offers to download it from there (20 MB)
  or to take a file already downloaded.
- **Method → DEEP Picker** (Li et al., Nat. Commun. 12, 5229 (2021)), 2D. It also
  finds overlapped peaks that show only as a shoulder, but takes more noise. It
  is a separate program under GPL 3.0 and not part of HelSpin: the first time,
  HelSpin offers to fetch its source from its authors and compile it (about a
  minute, needs a C++ compiler), or to use one you already have.
- New dependency: h5py, to read the ARTINA model file.

Mean average precision on spectra of three proteins with expert-edited lists,
MR-Ai and ARTINA scored without having seen the protein:

| | MR-Ai | DEEP Picker | ARTINA | height alone |
|---|---|---|---|---|
| 15N HSQC (3) | 0.98 | 0.96 | 0.93 | 0.92 |
| 3D (10) | 0.80 | - | 0.78 | 0.61 |

### If you used 0.9.45

It gave wrong 1H ppm for spectra of which only part of the 1H width is stored
(STSI, as in most HSQCs cut at the water). **Save lists from such spectra
again.**

### Added: an installer for Linux

- `HelSpin-<version>-linux-x86_64.tar.gz`: unpack, run `./install.sh`. No Python
  or conda. For Ubuntu 20.04, Debian 11, RHEL / Rocky / AlmaLinux 8 and newer.
- Every release now has installers for Linux, macOS and Windows; one command
  builds them all (`packaging/BUILD.md`, "Making a release").

## 0.9.44 - 2026-12-29 (test build -- not published until confirmed)

### Fixed: which TRACT experiment is shown

Reported on 0.9.43: "your app does not say which data". Two experiments of one
sample had the same figure title, so they could only be told apart by
temperature, field and NS.

Found while checking that: with one TRACT experiment on the plot, adding a
second one left the first selected, and TRACT… analysed the first again.
Clicking the second in the explorer did not help either.

- **A TRACT experiment added to the plot is now the selected one**, in the
  Loaded spectra list too. Of several dropped together, the last. Other spectra
  behave as before: the first one stays selected.
- **TRACT… opens what was clicked last**: a spectrum in Loaded spectra or an
  experiment in the explorer. Before, the plot always won.
- **The experiment number is back in the figure title**
  ("GB1/12"). 0.9.42 lost it: the standalone tool writes only the
  sample name, so two experiments of one sample looked the same.
- **The first bold line of the window names the experiment** with its
  temperature, field and NS, wherever the settings are scrolled to.

No change to the calculation.

1923 tests (8 new).

## 0.9.43 - 2026-12-29 (test build -- not published until confirmed)

### Added: how it was measured, in the TRACT figure

Reported on 0.9.42: "still does not show MHz the field and ns ... which is
important for comparison in the title", "missing fast and slow too in the
plot". The standalone tool never drew them either.

- **Title**: temperature, 1H field and number of scans, e.g.
  "298 K, 400 MHz, NS 32", before tau_c. Read from the experiment; the field is
  the one tau_c was calculated with. What acqus does not state is left out.
- **Legend**: "1st of pair (fast)", "2nd of pair (slow)" -- from the fitted
  rates, so a swapped pair is labelled correctly. Also in the Spectra tab.
- **Y axis**: the first delay and what was integrated, e.g.
  "I / I(10 us), sum of 10 peak windows".
- **Right title**: "grey = integrated windows" (or region).
- Titles and legend shrink in a small window instead of overlapping.
- The drawing itself is still the original plot_result, unchanged.

1915 tests (14 new).

## 0.9.42 - 2026-12-29 (test build -- not published until confirmed)

### Changed: the TRACT Overview is drawn by the original code

Requested: "I want to have the exact code back for this presentation". HelSpin
drew the Overview with code of its own; it now uses the standalone tool's
`plot_result`, line for line.

- The figure is the one tract_gui made: no pixel differs from it on 400 and
  600 MHz test data, in Peak windows and Region mode.
- The title is the sample name, as in tract_gui, without the expno. The expno
  is still in the window title, the Data box and the suggested file name.
- In Region mode the baseline nodes are no longer drawn in the Overview, as in
  tract_gui; the Spectra tab shows them.
- Settings, analysis, the other tabs, zoom, markers and Save / Copy image are
  unchanged.

1901 tests (11 new).

## 0.9.41 - 2026-12-29 (test build -- not published until confirmed)

### Fixed: the TRACT Overview is one figure again

Reported on 0.9.39: "gives space between two graphs and I cannot make the
identical figure any more". The standalone tract_core drew the decays and the
spectra as one figure; HelSpin (since 0.9.36) drew two plots side by side,
with a gap, frames of different heights, and Save image wrote only the decays.

- Both panels are one figure on screen, with level frames.
- **Save image…** and **Copy image** on the Overview give both panels as one
  12 x 4.6 inch figure, whatever the window size -- the figure of the
  standalone tool (compared pixel by pixel in the tests). Zoom and markers
  are kept. All formats, PowerPoint included.
- Right-click also has **Save this panel only…** and **Copy this panel only**.
- The delay labels (0.01 ms ... 300 ms) stay at the left edge when zooming.
- A marker's value label is hidden while its marker is zoomed out of view
  (also in the CEST plots); it used to float outside the frame.

Includes 0.9.40 (Analyse recalculates everything).

1890 tests (27 new).

## 0.9.40 - 2026-12-13 (test build -- not published until confirmed)

### Changed: TRACT Analyse recalculates and redraws everything

Requested: "analyse should recalculate, and the report and fitting --
everything -- should be updated".

- **Analyse** now starts again from the FIDs with nothing reused: processing,
  peak picking, every decay fit, the per-peak and sliding-window fits and the
  Monte Carlo. Then every plot is redrawn -- the hidden tabs too -- with the
  per-peak table and the report. Before, Analyse reused the cached spectra
  and fits and redrew only what the change could affect.
- About 0.6 s here; the window stays responsive while it runs.
- Edits still apply on their own as before (quick, cached); Analyse is the
  complete run.

1863 tests (3 new).

## 0.9.39 - 2026-12-13 (test build -- not published until confirmed)

### Fixed: TRACT -- edits that did not change the result

Reported on 0.9.38: "analysis does not affect any values as original code".
Every setting is now tested the way it is used on a Mac -- typed into its box
without Enter, Analyse clicked, Finnish system language -- against the
standalone tool. That found:

- **A typed decimal point was dropped** with a decimal-comma system language:
  "1.02" in r(NH) became 1,000 and was used without any sign. Number boxes
  now take "." and "," alike.
- **"0,85" in the S2 list was read as 0 and 85**, both rejected, so S2 fell
  back to 1. Decimal commas now work there and in the baseline nodes
  (separate values with ";" or spaces).
- **Pressing TRACT… again re-read the experiment** and reset the field and
  group delay to acqus, undoing edits made in the window. It now only brings
  the window forward; Reload re-reads.
- A load now analyses with exactly the group delay and field the boxes show,
  so Analyse with nothing changed gives exactly the first result, as in the
  standalone tool.
- A display error could stop later recalculations; it is now shown in the
  notes and the next Analyse still runs.
- The result line states the model used (CSA, theta, r(NH), field) and the
  run number and time, so every Analyse is visible.

All other settings already matched the standalone tool (22 settings, alone
and in sequence).

### Fixed: 2D trace style

Choosing black, dotted, 0.5, 75 % in Preferences is now kept (0.9.38 took it
for the old default and dropped it).

1860 tests (38 new).

## 0.9.38 - 2026-12-13 (test build -- not published until confirmed)

### Fixed: TRACT window -- Analyse button back

Reported on 0.9.37: "the analysis button at the bottom disappeared, I can not
recalculate depending on the model and parameters".

- **Analyse** is back at the bottom of the settings (Ctrl+R / Cmd+R). It
  takes the text of every number box -- also a value typed without Enter --
  and recalculates. On macOS clicking a button or a plot does not take the
  focus from a box, so a typed value was never applied by itself.
- Choices (parameter set, mode, size, automatic p0) still apply at once.
- The Data box no longer cuts off its text (Info stopped at "BF1"): folder,
  info and vd list are short lines, full paths in the tooltips.

### Changed: default look of the 2D cursor traces

- Blue, solid, width 1.0, 95 % opacity (0.9.35-0.9.37: black, dotted, 0.5,
  75 %). A saved copy of the old default is ignored, so it changes without a
  visit to Preferences; a style you chose yourself is kept.

1822 tests (5 new).

## 0.9.37 - 2026-12-13 (test build -- not published until confirmed)

### Fixed: no TRACT button

Reported on 0.9.36: "I do not see the tract button at all" -- it was only an
item in the File menu.

- A **TRACT…** button now appears on the toolbar, next to CEST…, while the
  spectrum selected on the plot is a TRACT experiment, and is not shown for any
  other spectrum ("tract button only for tract data"). Selecting another
  spectrum, removing it, Clear and undo update it at once; deciding costs no
  disk access.
- File -> TRACT… stays, enabled for the same selection or for one TRACT
  experiment selected in the explorer (raw TRACT data without pdata).
- The empty TRACT window says what to select.

1817 tests (3 new).

## 0.9.36 - 2026-12-13 (test build -- not published until confirmed)

### Added: TRACT window -- rotational correlation time, without a second program

The standalone TRACT tool (tract_core.py / tract_gui.py), built into HelSpin.

- **File -> TRACT…** opens it in its own window, like CEST. The item is active
  when the spectrum selected on the plot was recorded with a TRACT pulse
  program (tractf3gpphwg, or any name containing "tract"). Otherwise a single
  TRACT experiment selected in the explorer is used, so raw TRACT data with no
  pdata works too. Experiments can also be dragged onto the window or opened
  with Open….
- The same analysis and the same numbers as tract_core.py, checked against it
  on synthetic experiments: spectra, rates, eta, tau_c, Monte-Carlo errors,
  per-peak table, sliding window, and identical report and CSV text.
- The same tabs (Overview, Spectra, Per peak, Sliding window, Report). Plots
  have the CEST right-click menu -- Save image in every format, Copy image,
  markers -- a crosshair, and wheel zoom on the spectra.
- Settings apply when changed (no Analyse button). Reload reads ser and the
  vd list again, e.g. while the experiment is still acquiring.

### Fast, and HelSpin never waits for it

tract_gui froze for ~1.3 s on every parameter-set change; here:

- Reading and fitting run on the window's own thread; neither window freezes,
  even on a network share.
- The analysis is staged and cached: a parameter set, field or S^2 change
  re-calculates tau_c only -- about 0.1 s including the redraw. A full
  re-analysis is ~20 ms of computation (was ~270 ms).
- The window opens at once; the first result follows about a second later,
  while scipy's fitting code loads in the background (once per session).
- tau_c is solved for all Monte-Carlo samples at once (was 6000 np.roots
  calls, three quarters of the run time); automatic p0 transforms once
  instead of 360 times.
- Only the visible tab is drawn.
- Nothing TRACT-related, nor scipy.optimize, is imported at start-up; the File
  menu check reads at most one acqus.

### Fixed compared with the standalone tool

- S^2 = 0 or a CSA angle at the magic angle crashed (division by zero): the
  value is ignored or reported.
- A ser still being written (incomplete last FID) could be read with the
  wrong record layout: the incomplete FID is now dropped, with a note.
- DTYPA = 1 (32-bit float) data was read as integers.
- Missing acqus values, a missing vd list, fewer than three delays, or S^2 /
  baseline-node entries that are not numbers give a message instead of a
  traceback.

1814 tests (78 new).

## 0.9.35 - 2026-12-13 (test build -- not published until confirmed)

### Added: Trace off, and how 2D cursor traces look

Requested after 0.9.34: "trace off and preference for line width and colour,
opacity, dotted".

- **Trace off** in the 2D right-click menu, under Trace F2 / F1 / F1 + F2,
  ticked while no trace is shown. Clicking the ticked trace item still turns
  traces off too.
- **Preferences -> 2D traces**: colour, width, style (dotted, dashed, solid,
  dash-dot) and opacity, next to the marker settings, remembered between
  sessions. One colour for every map's trace (before: each map's own colour).
- Default: black, dotted, width 0.5, 75 % opacity -- a trace no longer hides
  the contours it crosses.

1736 tests (17 new).

## 0.9.34 - 2026-12-13 (test build -- not published until confirmed)

### Added: traces at the cursor in 2D

Requested: "in 2D mode the cursor can show the trace of the current cursor
position -- right menu: show trace F1, or F2, or both".

- Right-click a 2D map: **Trace F2 (row)**, **Trace F1 (column)**,
  **Trace F1 + F2**. The slice through the map at the cursor is drawn on the
  map and follows the pointer -- the row nearest the cursor's F1 along F2
  (positive up), the column along F1 (positive left). Clicking the ticked
  item again turns traces off.
- Every drawn map gets its slice in its own colour, on one scale (intensity x
  Y scale; the tallest point in view reaches a quarter of the plot), so
  overlaid maps compare as scaled. **Trace height -> Taller / Shorter /
  Reset** in the same menu.
- Side by side, every panel shows its slice.
- Traces are an overlay like the crosshair: never in a saved or copied image,
  a session or undo.

### Fixed: crosshair on the second and later 2D panels

Side by side, only the first panel had a crosshair; it now follows the panel
under the pointer.

1719 tests (22 new).

## 0.9.33 - 2026-12-13 (test build -- not published until confirmed)

### Added: every processed data set (procno) in the explorer

Reported: "different processing data is not shown here". The explorer
listed experiments only, and every drop read `pdata/1`, so a second
processing of the same FID could not be opened at all.

- Experiments now open (arrow, or double-click) onto their procnos:
  `pdata/1`, `pdata/2`, ... with their shape (1D/2D) and, on hover, their
  title. Each is dragged onto the plot on its own, so different processings,
  F2/F1 projections, rows/columns stored in another procno, or the
  off-resonance and difference spectra of an STD can be overlaid.
- A procno other than 1 is named `sample/expno/procno` on the plot and in
  sessions; `pdata/1` is the same spectrum as the experiment row (dropping
  both adds it once) and keeps its `sample/expno` name, so plots and sessions
  from earlier versions are unchanged.
- Procnos without a 1r/2rr, or with a 3D spectrum, are greyed with the reason
  in the tooltip and the status bar.
- Procnos are read only when an experiment is opened: browsing, start-up and
  the background index cost exactly what they did. Right-click an opened
  experiment -> **Refresh** (or Refresh All) lists new procnos after
  processing in TopSpin.
- Refresh All re-reads a reprocessed procno on the plot, like any spectrum.
- The CEST panel accepts a dragged procno (reads that procno's 2rr).
- `helspin --check SAMPLE/EXPNO` lists the experiment's procnos.

### Fixed: an experiment whose pdata/1 is empty could not be dropped

The explorer offered it (it checks every procno), but the drop read
`pdata/1` and failed -- e.g. an STD with its spectra in pdata/2..4. Dropping
the experiment now loads the first procno that holds a spectrum.

### Fixed: shape and ppm axis of procnos that differ from the experiment

A procno's 1D/2D shape now comes from its own files: a 1D projection kept in
a 2D experiment was read as 2D and failed. A column / F1 projection (15N,
13C) is calibrated from its own procs -- nmrglue's acqus-based calibration
would have put it on the 1H scale. Ordinary 1D, 2D and pseudo-2D spectra are
calibrated exactly as before.

1697 tests (37 new).

## 0.9.32 - 2026-12-09 (test build -- not published until confirmed)

### Added: Subtract and Add for 2D maps

Select two 2D spectra and press **Subtract** or **Add**: the result is a new
2D map, **Δ A − B** or **Δ A + B**, by the same rules as in 1D. Before 0.9.32
both buttons refused 2D maps, and the only sign was a status message asking
for "two different 1D spectra".

- Each map's Y scale is applied first, so the result is what is on screen.
- Only the region both maps cover, in F1 and in F2, on a common grid with as
  many points per axis as the larger map -- never index by index.
- Maps on the same grid (a titration series) are combined point by point,
  with no interpolation.
- A difference switches Pos-only contours to Pos + Neg, in the same undo
  step, and the status bar says so. A sum keeps the setting.
- Sessions rebuild the map from its recipe, with its contour settings.

### Fixed: Refresh All with a difference or sum on the plot

Refresh tried to re-read a difference from its made-up path ("a::-::b"),
which the reader cannot do, so every 1D difference was reported as
unreadable. Differences and sums (1D and 2D) are now skipped by the file
check and recomputed when a spectrum they were made from is re-read, with the
scales they were made with -- as a session restore does.

### Changed: messages when Subtract / Add cannot be done

The status bar now gives the reason: the spectra do not overlap (in 2D: in
both F1 and F2), a 1D and a 2D spectrum were selected, or the same spectrum
was selected twice.

### Fixed: Greek letters in the manual PDF

"Base σ" (and the new "Δ A − B") printed with a gap or a box: the PDF's
built-in fonts have no Greek. Greek letters are now set in DejaVu Sans
(shipped with matplotlib) and embedded, so every viewer shows them.

1660 tests (27 new).

## 0.9.31 - 2026-12-08 (test build -- not published until confirmed)

### Added: Left / Right buttons next to Full

**Left** shows the left half of the full ppm range and **Right** the right
half -- in 2D the F2 axis, with F1 shown in full. On a 1H axis that puts the
amide/aromatic region of a 15N HSQC on Left and the methyl region of a methyl
HMQC on Right. The halves are of the data (what Full shows), so they work for
any nucleus and sweep width. Each press is one undo step, and the range boxes
follow.

The bottom bar's buttons are now as wide as their text instead of Qt's
80 px each. The bar sets the window's minimum width, and with Left / Right at
80 px it would have grown from 1229 to 1401 px in 2D -- wider than many
laptop screens. With both new buttons it is now narrower than before
(2D 1205 px, 1D 812 px).

### Changed: Neg colour menu reads Show / Hide

The menu items are **Show** and **Hide** (were Shown / Not shown), and the
button reads **Neg hidden** (was Neg not shown) while a spectrum's negative
contours are off. Behaviour unchanged.

### Faster: 2D contour redraws

Every 2D redraw used to recompute each map's noise statistics (two medians
over the whole matrix) and contour the whole matrix, even when zoomed into a
corner. Now:

- only the part of the matrix under the view (plus two grid points) is
  contoured -- the lines inside the view are exactly those of the whole map,
  and exported SVG/PDF/EPS files carry only what is visible;
- the noise statistics are computed once per matrix;
- contour lines are kept per level, so changing colour, opacity, line style,
  labels or Pos/Neg/Both generates no contours, and one more contour level
  computes one level.

Three overlaid 1024 x 2048 HSQCs (both signs, 12 levels), one redraw:

| | 0.9.30 | 0.9.31 |
|---|---|---|
| full view | 1185 ms | 200 ms (720 ms first time) |
| Left / Right half | 1240 ms | 240 ms |
| zoomed region | 1130 ms | 130 ms |
| new contour factor, zoomed | 1180 ms | 140 ms |
| new contour factor, full view | 1240 ms | 550 ms |

Checked against matplotlib 3.8.0 / contourpy 1.0.7 as well as current
versions. Rendered views match 0.9.30 pixel for pixel apart from a few
antialiased pixels where a loop now starts at a different point.

The manual PDF now prints every superscript digit (the 5 of 15N was a black
box).

1633 tests (26 new).

## 0.9.30 - 2026-12-07 (test build -- not published until confirmed)

### Added: positive and negative colours in Preferences

Preferences now has two colour columns per spectrum slot:

- **Colour** -- the 1D colour and the 2D POSITIVE contour colour, as before.
- **2D negative** -- the colour of that slot's negative contours. **Auto**
  (the default) shows and uses the complement of the positive colour, darkened
  if needed to stay visible on white, and follows the positive colour as you
  change it. Click the swatch to choose a colour of your own (Auto goes off);
  click **Auto** to go back. Unticking Auto keeps the colour shown as a fixed
  choice.

**Apply palette** and **Reset to defaults** set every negative back to Auto.
OK applies the slot colours to the spectra on the plot and to spectra
dropped later, and saves them for the next start, as the other slot
settings already are. Settings and sessions from earlier versions have no
negative colours and read as Auto.

### Added: Shown / Not shown for one spectrum's negative contours

The **Neg colour** menu in the spectrum list starts with **Negative
contours: Shown / Not shown**, exactly one ticked. Not shown hides the
selected spectrum's negative contours only -- for a map whose negative
levels are just noise or artefacts while another map's are real. It works
on top of the Pos / Neg / Both buttons: negatives are drawn only where both
allow them. The button reads **Neg not shown** while they are off, the
spectrum's name loses its **-** key, and the setting is saved in sessions
(earlier sessions: shown).

1607 tests (18 new).

## 0.9.29 - 2026-12-07 (test build -- not published until confirmed)

### Added: negative 2D contours, and Pos / Neg / Both buttons

Until now a 2D map drew POSITIVE contour levels only, so every negative peak
-- the CH2 peaks of a multiplicity-edited HSQC, folded peaks, NOE/ROE
cross-peaks of opposite sign -- was simply not on the plot.

- **Negative contours.** The negative levels mirror the positive ones: same
  noise-based floor, same factor, same number of levels.
- **Pos / Neg / Both** -- three toolbar buttons, exactly one lit, like
  Overlay / Stacked. They appear in 2D mode only, so the 1D toolbar is
  unchanged. Both is the default. The choice applies to every map on the
  canvas, is one Undo step, and is saved in sessions.
- **Colour pairs.** Each 2D spectrum is drawn in two colours: its own colour
  for positive contours and, by default, the COMPLEMENTARY colour (hue turned
  half way round the colour wheel) for negative ones. Black and greys, which
  have no hue to turn, pair with red. The negative colour follows the
  spectrum's colour until you choose one yourself.
- **Both colours stay visible.** Any contour colour with less than 3:1
  contrast against the white plot (WCAG non-text contrast) is darkened,
  keeping its hue, until it reaches 3:1. This catches pale palette colours
  (Rainbow yellow, Tol light blue) and pale complements (blue's complement
  is yellow). Colours that are already visible are drawn exactly as chosen.
  1D traces are not affected.
- **Neg colour** in the spectrum list (2D only, under **Pos colour**):
  *Choose...* sets a spectrum's negative colour; *Automatic* returns it to the
  complement. Both buttons show a swatch of the colour as drawn. A new palette
  or Preferences slot colours reset the pairs to automatic.
- **Names say which is which.** With Both, each name on the plot (overlay
  corner names and panel titles) is followed by a **+** and a **-** in the
  pair's two colours. With Pos or Neg alone the name is in the colour drawn.
- **Sessions.** A session saved now keeps the Pos/Neg/Both choice and any
  chosen negative colours. A session from an earlier version restores with
  **Pos** -- that is what it showed when it was saved.

Only contour levels the data actually reaches are drawn. A map with no
negative peaks asks for no negative levels at all (older matplotlib turned
such a request into a warning and a stray contour at the data minimum; the
same could already happen for the positive levels of an all-negative map).

### Fixed: the spectrum list showed the previous spectrum's values

Picking another spectrum in the list did not refresh the boxes beside it:
Y scale, Y offset, X offset and the contour settings still showed the
spectrum selected before, and one arrow click then applied that value (plus
a step) to the newly selected spectrum. The boxes now follow the selection.
The colour picker also opens on the spectrum's own colour instead of white.

### Fixed: toolbar buttons out of step after Undo or Open Session

Undoing a switch to Stacked left the Stacked button lit over an overlay, and
opening a session did not update Overlay/Stacked or Grid. These buttons, and
the new Pos/Neg/Both, are now re-read from the canvas after every Undo, Redo
and Open Session.

### Tests

- New tests/test_contour_signs.py: the colour rules for every palette
  colour, the negative ladder, drawing in each sign mode (including maps with
  no peaks of one sign, with warnings as errors), names and keys, export,
  undo, sessions old and new, the spectrum list, and the buttons.
- The toolbar overflow check no longer counts the deliberately hidden 2D
  buttons as overflowed; a new test checks that showing them shrinks the
  toolbar before anything overflows.
- Three tests left a window open (two canvas tests, and the main() test,
  whose window is also made active); it then caught the mouse events of
  test_copy_image's crosshair test, which failed in a full run and passed on
  its own. They are closed now.
- Release bundles are packed with one thread, so two builds of the same
  tag give the same bytes again on a multi-core machine.

1589 tests (67 new).

## 0.9.28 - 2026-11-06 (test build -- not published until confirmed)

### Fixed: Refresh All did not bring reprocessed data onto the plot

Reported: a spectrum on the plot was reprocessed in TopSpin (new 2rr);
Refresh All changed nothing on the plot. Refresh All only updated the
explorer: a plotted spectrum was read once, when dropped, and dropping it
again was silently ignored -- the only way to see the new data was to remove
the spectrum and drag it in again.

Now Refresh All also checks every PLOTTED spectrum (a few file-date checks
each, on a worker thread) and re-reads only those whose processed files
(1r/2rr, procs, proc2s) changed. The data are replaced in place: colour,
scale, offsets, label, visibility and the current view stay. The status bar
says how many were updated. If a re-read fails (TopSpin still writing), the
earlier data stay on the plot, the reason is shown, and the explorer row is
not greyed; the next Refresh tries again. Dropping a plotted experiment again
re-reads it in the same way.

### Faster: an open sample is listed once per refresh

Refreshing an open sample listed it, and the disk check added in 0.9.23 then
listed it again. It is now one pass.

(0.9.27's AQ / t1max columns are included; 0.9.27 was not tested on its own.)

1518 tests (up from 1511).

## 0.9.27 - 2026-11-06 (test build -- not published until confirmed)

### Added: AQ and t1max columns in the explorer

For comparing experiments at a glance:

- **AQ (ms)** -- acquisition time of the directly detected dimension (t2max
  for a 2D): TD / (2 SW_h), from acqus.
- **t1max (ms)** -- maximum evolution time of a 2D's indirect dimension:
  TD1 / (2 SW_h1) for complex F1 acquisition (FnMODE QSEQ, TPPI, States,
  States-TPPI, echo-antiecho), TD1 / SW_h1 for QF; empty for 1D and for
  pseudo-2D series (FnMODE undefined), where F1 is a list, not a time.

Both are read with the other row details (AQ from the acqus already read;
t1max costs one small extra read, for 2D rows only) and kept in the saved
index. A saved index from an earlier version has no such values: its rows
still appear at once, and their details are read once more in the
background (at once for what is on screen) so the columns fill in.

The fields carried from one listing of a sample to the next are now kept in
one list (`carry_meta`) instead of two hand-written copies.

1511 tests (up from 1492).

## 0.9.26 - 2026-11-06 (test build -- not published until confirmed)

### No failure mark outlives a success -- audit of every failure state

After 0.9.25 (a failed drop kept a row grey for good) every place in the
explorer that can mark something as failed was checked. Found and fixed:

- A data root that failed once (share not mounted) stayed marked failed after
  a later successful search.
- A sample whose refresh failed once stayed marked after a later good one.
- The opposite: a root or sample that failed BEFORE it was ever listed lost
  its failure mark at once, so its reason was never shown.
- A row whose details (acqus) could not be read -- mid-acquisition, a share
  hiccup -- was read once and never again; it stayed grey with empty columns.
  The next disk check (opening the sample, Refresh All) now reads it again.

New guard, tests/test_failure_marks.py: for every place that marks a
failure, a test that the mark is shown and that a later success clears it --
plus a test that counts those places in the code, so a new one cannot be
added without its own test.

1492 tests (up from 1483).

## 0.9.25 - 2026-11-06 (test build -- not published until confirmed)

### Fixed: a row greyed by a failed load stayed grey for good

Reported: experiments 20 and 21 stayed grey after Refresh All, although
`helspin --check` found complete 2rr/2ri/2ir/2ii (processed minutes earlier).
Dropping an experiment that cannot be loaded greys its row with the reason --
for example while TopSpin is still writing it. That mark was never cleared:
not by Refresh All, not by re-opening the sample, only by restarting.

Now when a check of the disk finds the processed data present, the failure
is cleared and the row is usable again (it is marked again if the next drop
fails). Refresh All re-checks every open sample at once, regardless of when
it was last checked.

1483 tests (up from 1480).

## 0.9.24 - 2026-11-06 (test build -- not published until confirmed)

### Fixed: 2D spectra stored row by row (XDIM = 0) never loaded

Reported: experiment 10 (sf_mehmqcgp, SI 2048 x 512) greyed out and never
shown, although `--check` found its 2rr. Its procs/proc2s have XDIM = 0: the
data are stored row by row, not in TopSpin's usual tiles. nmrglue cannot
untile that; it printed "unable to reorder data" on the terminal and returned
one flat array, which HelSpin refused as "not 2D" -- in every version -- and
0.9.23 then greyed the row as unreadable. Row-by-row data need no untiling:
HelSpin now reshapes them by SI(F1) x SI(F2) when the file has exactly that
many points, and explains (instead of drawing garbage) when it does not.

1480 tests (up from 1478).

## 0.9.23 - 2026-11-06 (test build -- not published until confirmed)

### Fixed: the explorer showed out-of-date experiment states

Reported with `helspin --check` on the reporter's local copy: experiment 10
had its processed 2D data (2rr) but was greyed out in the explorer, while 1
and 2, whose 1r had been removed, were still offered. The explorer answered
from its saved index, and nothing told it the data had changed: processing
writes inside the experiment folder, and `rsync -a` gives copied folders
their original (old) dates, so no date check -- not the start-up re-check,
not Refresh's -- could notice.

Now opening a sample shows the saved answer at once and then checks its
experiments against the disk in the background: rows for data processed,
copied in or deleted since are corrected (and repainted), new experiments
appear, and the index is updated. The check is repeated at most every 30 s
per sample, so opening and closing does not keep re-reading a share.

### A cut-short 2rr is explained instead of drawn scrambled

nmrglue only printed "unable to reorder data" on the terminal and returned
the 2D tiles unsorted. HelSpin now says which 2rr does not match its own size
parameters (usually an incomplete copy) instead of showing a garbled map.

1478 tests (up from 1471).

## 0.9.22 - 2026-11-06 (test build -- not published until confirmed)

### Search over a slow share: one listing per sample

Measured on the reporting machine with 0.9.21: macOS's own `find` listed
2184 folders of NMR600_2026 in 20 s (~9 ms each), while HelSpin managed 10
samples/s -- about ten network requests per sample, with parallel requests
gaining nothing on that share. Per sample the search had: asked the sample's
entry in its parent "are you a folder?", "are you a link?", listed the
sample, and listed its first experiment.

Now a sample costs ONE listing in the common case:

- A folder holding experiment-like numbers (and files) is a sample on its
  own listing; no experiment inside it is opened. Only ambiguous folders --
  numbers beside named folders, or only year-like numbers -- are looked
  into, so a "2026" or "600" beside real folders still cannot hide them.
- No entry is asked its type. Folders are found by listing them; names that
  are clearly files (`.zip`, `.pdf`, ...) are never tried, and listing an
  other file fails at once.
- Link checks are made only before going into a folder that is not a
  sample, never for the samples themselves.

Model of that share (requests one at a time, 3 round trips per listing,
entry types not reported): 8.5 -> 3.4 round trips per sample, 35 -> 95
samples/s. Where parallel requests do help: 481 -> 166 round trips.

On a local disk: 10,000 samples (800,000 files) found in 0.25 s (0.9.21:
0.55 s). The library defaults for the sample limit were still 5000 in two
places; they now follow SAMPLE_LIMIT.

`helspin --scan` now measures what one folder listing costs on the share
(the earlier "one request takes ~0 ms" timed a cached request) and whether
several at once are faster, and reports folders listed per sample.

1471 tests (up from 1463).

## 0.9.21 - 2026-11-06 (test build -- not published until confirmed)

### Faster search over network shares

Reported: `helspin --scan` of a whole volume extremely slow. Two costs had
crept into the search in 0.9.18-0.9.20, and they hit hardest on shares that
do not report whether an entry is a folder (each such check is a network
round trip):

- Every numbered entry of every sample was type-checked to find its
  experiments: one round trip per EXPERIMENT, the very cost the search was
  designed to avoid. Experiments are now recognised by name, and only the
  lowest-numbered few are looked into.
- Every folder that was not a sample was listed twice. Each folder is now
  listed once; that one listing decides whether it is a sample and gives the
  folders to search below it.
- The remaining type checks inside one folder now run in parallel.

Measured on a simulated share, 150 samples x 12 experiments, 10 ms per
request: where entry types are not reported, 2297 round trips and 3.7 s
(0.9.20) -> 481 round trips and 0.5 s (0.9.17: 497 and 2.4 s); where they are
reported, 332 -> 316 round trips, 0.4 s.

`helspin --scan` now reports how long one request to the share takes, and
shows the search's speed while it runs.

1463 tests (up from 1462).

## 0.9.20 - 2026-11-06 (test build -- not published until confirmed)

### Fixed: one unreadable folder could hide or stop the whole search

Reported on 0.9.19: nothing under `NMR600_2026/data/ETHZ` found on a large
shared volume, although `helspin --why` walks straight to it. `--why` looks
only at the folders on the way down; the search lists every sibling too, and
there one bad entry could lose data silently:

- An entry whose type could not be read (permission denied on a linked
  folder, an entry the share would not stat) made the whole folder's listing
  come back EMPTY, dropping every sample below that folder.
- Anything unexpected in one folder (for example a folder named "²", which
  counts as a digit but is not a number) raised out of the search and ended
  it: everything later in name order -- on a volume, the newest year -- was
  never reached. The failure went to a signal that nothing listened to, so
  nothing was ever shown.

Errors are now handled one entry and one folder at a time; a listing that
fails is retried once; the rest of the search always continues. What could
not be read is recorded with the index and reported in the status bar, by
`helspin --why`, and by the new `helspin --scan`. A search that fails
outright is now shown in the status bar.

### Fixed: a search too big for one session never reached the end

Diagnosis from the reporting machine: the saved search of the whole volume
`/Volumes/Active_RD_NMR600` held exactly 5000 samples (the limit before
0.9.16), was incomplete, and ended inside `Fragment libraries`, which sorts
before `NMR600_2026`. No later version had replaced it: each start searched
the volume again from the top, and a search cut short by closing HelSpin
saved none of its progress -- so the end of the volume was never reached.

A running search now saves its progress, and the next start resumes AFTER
the last sample it reached (folders before that point are not even listed
again). The samples found so far are shown at once, as before. A resumed
search never removes rows (it saw only the rest of the root); a full one or
Refresh still does.

### Added: `helspin --scan ROOT [--find PATH]`

Runs the explorer's own search of a data root from a terminal and reports
the samples found per top-level folder, every folder it could not read, and
whether PATH's sample was found. `--why` now also checks, at each level,
that the folder appears in the search's own listing of its parent, and
reports links whose target cannot be read.

1462 tests (up from 1433).

## 0.9.19 - 2026-11-06

### Find samples by the folders they are in

Reported: "not only NRAS but the ETHZ directory is not discovered". The tree
lists samples directly under their data root by their own names, so a group
folder such as ETHZ is nowhere on screen, and the filter matched only sample
names and pulse programmes -- typing "ETHZ" found nothing even when every
sample below it had been found. The filter now also matches the folders
between the data root and each sample (`ETHZ`, `Shared/NRAS`, ...), and
hovering over a sample shows its folder.

### `helspin --why` reports the saved index accurately

It reported the CURRENT sample limit for a search cut off under an older
version's lower one, and "an earlier session" instead of a date. A finished
search now records when it ran and, if it stopped early, at which limit;
`--why` reports both, and says when a saved search is incomplete or from an
older version (and will therefore be repeated at the next start). Starting
from the saved index does not count as a search.

1433 tests (up from 1420).

## 0.9.18 - 2026-11-06

### Fixed: whole folders of data not found

Reported: no data at all found under the data root NMR600_2026, for samples
like `NMR600_2026/data/ETHZ/Shared/NRAS/20260821_NRAS_Hideo_Hari_700`. Any
folder containing a numbered subfolder was taken for a sample, and the search
never looks inside a sample -- so one numbered folder that is NOT an
experiment (a year such as `2026`, an instrument such as `600`, a `1`) next to
real folders made its parent a "sample" and hid everything below it.

A folder is now a sample only if its numbered subfolders hold experiment
files (`acqus`, `fid`, `ser`, `pdata`, ...); the lowest-numbered three are
looked at, so an aborted first experiment does not matter. This costs one
more listing per sample during a search; discovery now runs 16 checks at a
time instead of 8, so it takes the same time as before (measured: 600
samples, 4 ms per operation, 0.40 s either way).

Data roots searched under the old rule are searched again, once, at the next
start: the rows appear at once from the saved index, and wrongly detected
"samples" are replaced by what is really below them when the search finishes.
Experiment lists and metadata already read are kept.

### Added: `helspin --why PATH`

Explains, from a terminal, why the explorer does or does not show the data
at PATH (a sample or any folder below it, e.g. `.../5/pdata/1`): it retraces
the search from the data root level by level -- searched, sample, too deep,
a link back into the root, a pdata folder -- and says whether the sample is
in the explorer's saved index (if not, Refresh). `--root` names the data
root; otherwise the ones set in HelSpin are used.

1420 tests (up from 1392).

## 0.9.17 - 2026-11-06

### Data roots of up to 100,000 samples

The per-root limit is now 100,000 samples (20,000 in 0.9.16). Reaching it --
or coming within 10% of it -- now shows a warning dialog, once per root and
session, besides the note on the root's row: at the limit the newest data
is what goes missing, so it should not pass unnoticed.

Raising the limit costs smaller roots nothing; every cost scales with the
samples actually present. Before raising it, the costs of a 100,000-sample
root were measured, and three that grew faster than the root were fixed:

- Streaming discovered samples into the tree rebuilt a lookup of every row
  for each batch of 40 -- quadratic: 19 s of frozen window at 100,000
  samples, 0.85 s at 20,000. Now 1.4 s and 0.26 s.
- While indexing, the cache was serialised on the GUI thread every 4 s
  (1.6 s each at 100,000). Saves are now spaced by how long they take, so
  serialising stays under ~5% of the time; small roots still save every 4 s.
- Each filter keystroke re-tested every sample (0.65 s at 100,000). Above
  5000 samples the filter now applies once typing pauses (250 ms).

Index entries use less memory (slots: ~190 MB for 100,000 samples x 10
experiments) and load faster.

### Fast finding, written down

HANDOFF.md gains "Fast finding -- keep in EVERY version": the rules that keep
the explorer fast (cache first, tiered and parallel discovery, every root
indexed, Refresh reaching inside samples, no per-batch cost that grows with
the root, paced saves, the limit and its warnings), each tied to the tests
that guard it.

1392 tests (up from 1375).

## 0.9.16 - 2026-11-04

### Fixed: Refresh did not show what is on disk

Refresh re-walked a data root for new and removed samples but never looked
inside samples it had not expanded. An experiment processed after it was
indexed -- TopSpin writes inside the experiment folder, which leaves the
sample folder's date untouched -- stayed hidden however often Refresh was
pressed. Now refreshing a root also re-lists, in the background, every known
sample that changed or still has an experiment in progress (no pdata yet,
no processed spectrum, or no acqus), and expanded samples gain rows for new
experiments as they are found. At start-up, samples changed in the last two
weeks with experiments in progress are re-checked by themselves.

Re-listing a sample reads metadata only for new or unfinished experiments;
already processed ones keep their cached values.

### Fixed: the newest data was not found in large data roots

Discovery stopped at 5000 samples, and because it walks folders in name
order, the samples cut off were the last ones -- with date-prefixed names,
the newest. Refresh hit the same limit, so new data never appeared. The limit
is now 20000 (still a guard against adding a whole disk by mistake), and a
root that reaches it says so on its own row, not in a passing status message.

### Faster: finding samples

Discovery checked folders one after another, one network round trip each.
The checks of a folder's subfolders now run 8 at a time, in the same order as
before. Measured on a simulated share (4 ms per file operation): 600 samples
found in 0.4 s instead of 2.6 s.

1375 tests (up from 1359).

## 0.9.15 - 2026-11-04

### Fixed: data roots added earlier stayed slow to browse

Reported: browsing was slow on data roots added in earlier sessions, and
removing a root and adding it back made it fast. The background indexer --
which reads every sample's experiment list and metadata once and caches it,
so later sessions need no network access to open a sample -- worked on ONE
root at a time, and each root that started replaced the previous root's
queue. At start-up all configured roots start together, so every root but
the last lost its indexing, every session: those roots never became fully
cached, each launch redid part of the work, and opening a sample there meant
listing it over the share again. Re-adding a root made it the last one,
which is why that helped.

Every root now keeps its own work in one shared queue until it is done.
Measured on a simulated share (4 roots, 4 ms per file operation): before,
after a full first session only one root was fully indexed (others 0-30%),
and each later session still did ~1100-1500 file operations; now all roots
are complete after the first session, and a later session does one quick
check per sample (160 operations) and opens any sample with no file access.

Also fixed:

- Removing one data root cancelled every other root's indexing; it now
  stops only that root's.
- Each cache save kept a full copy of the root's index in memory for the
  rest of the session (one per save, every few seconds while indexing) --
  megabytes per save on a large share. Saves are now released when written.
- The background progress counts all roots together and clears when done.
- Adding a folder that is already a data root is refused with a message
  (two entries for one folder doubled the background work).

1359 tests (up from 1350).

## 0.9.14 - 2026-11-04

No change to the application (same as 0.9.12 and 0.9.13).

### README: installing the ready-made apps

The README -- the page GitHub shows first -- still said there was no
double-click installer and covered only the conda route. Its Installing
section now starts with the two ways (ready-made app or release zip), and
has short sections for the macOS .dmg -- including the current first-launch
step, System Settings → Privacy & Security → **Open Anyway**, since macOS 15
no longer accepts right-click → Open -- and the Windows installer
(SmartScreen's **More info → Run anyway**). The example tag is current.

## 0.9.13 - 2026-11-04

No change to the application itself (same as 0.9.12); this release is about
installing it on a Mac.

### macOS: first-launch instructions brought up to date

On macOS 15 (Sequoia) and later, right-click → Open no longer gets an
unnotarised app past Gatekeeper, so the documented route stopped working.
INSTALL.md, MANUAL and the build script's closing note now give the current
one -- click Done, then System Settings → Privacy & Security → **Open
Anyway** -- with the Terminal alternative (`xattr -dr com.apple.quarantine
/Applications/HelSpin.app`), what to do on a managed Mac, and what "is
damaged and can't be opened" means.

### macOS: signed and notarised disk images (optional)

`packaging/build_macos.sh` can now produce a .dmg that opens on any Mac with
no warning. With an Apple Developer ID (Apple Developer Program, 99 USD/year)
set in `HELSPIN_CODESIGN_IDENTITY`, PyInstaller signs every binary with
hardened runtime and `packaging/entitlements.plist`; with a notarisation
profile (`HELSPIN_NOTARY_PROFILE`) or API key as well, the script notarises
the image with Apple, fails unless Apple accepts it, staples the ticket and
checks Gatekeeper's verdict. With nothing set the build is ad-hoc signed
exactly as before.

### Added: a GitHub workflow that builds the .dmg

`.github/workflows/macos-dmg.yml` builds the disk image on GitHub's Macs
(Apple Silicon; Intel on request) and attaches it to a draft release, like
the Windows installer workflow. It signs and notarises when the signing
secrets are present (packaging/BUILD.md lists them), and is ad-hoc otherwise.

1350 tests (up from 1334).

## 0.9.12 - 2026-11-04

### Fixed: clicking the plot changed the x range

Reported on 0.9.11: after applying a ppm range, a click on the 1D plot gave a
nonsense range instead of keeping the one applied. Three faults combined:

- **The range boxes showed the PREVIOUS range after Apply.** Recording the
  undo step (which happens before the change) refreshed the boxes from the
  plot, so whenever Apply opened a new undo step the plot showed the new
  range and the boxes the old one. The boxes are now refreshed only after a
  change -- by Apply itself, a zoom on the plot, or undo/redo.
- **Leaving a box applied it.** The boxes applied on every loss of focus,
  so clicking the plot applied whatever they held: the stale pair above, or
  half-typed numbers. Moving from Left to Right applied a mixed pair. Now
  only **Enter** or **Apply** applies; moving between the boxes applies
  nothing; leaving them for the plot or anything else in the window puts
  back the range on the plot. Switching to another window keeps the typing.
- **A click in X zoom was a box zoom.** A press and release counted as a
  click only if both landed on exactly the same data point, so the pixel or
  two a trackpad click moves zoomed into a 0.02 ppm sliver. A drag now has
  to move 5 screen pixels (scaled on Retina/HiDPI displays). The same rule
  stops a click from nudging the selected spectrum.

Also fixed in the box zoom: it is now one undo step; a purely horizontal
drag zooms (it was ignored); releasing past the frame zooms to the edge
(it was cancelled); an X box zoom keeps an explicit Y zoom (it threw it
away); in stacked mode the box never crops the lanes. Dragging a spectrum is
now one undo step. Opening a session shows the session's own range in the
boxes, not the full data range.

### Added: Copy image

Right-click → **Copy image** on the main canvas and both CEST plots, and
**Edit → Copy Image** (Ctrl+Shift+C / Cmd+Shift+C), put the figure on the
clipboard to paste into PowerPoint, Keynote, Word and the like -- the same
picture as Save image (300 dpi, white, no crosshair). A failed save or copy
now says so in the status bar; a failed save used to read "Could not load".

### Fixed: unreadable ON buttons in the toolbar (macOS, light mode)

Dock Explorer, Stacked and Labels, when on, showed white text on a pale grey
bezel. Qt's macOS style paints an ON text-only toolbar label in the menu
highlight colour (white), which only suits the dark bezel of dark mode. The
label is now drawn in the normal text colour; the bezel, button sizes and
everything else stay native. macOS only -- Windows already drew these
correctly and is unchanged. Never addressed before: this is not a dark-mode
fix that missed light mode.

1334 tests (up from 1261); full suite green.

## 0.9.10 - 2026-10-29

### Fixed: pinned markers were invisible in 2D mode

Horizontal and vertical markers were drawn only in the 1D rendering path, so
they disappeared the moment a 2D spectrum was shown -- the lines were still
stored, just never painted. They now draw in both 2D layouts: on the contour
axes in Overlay, and on every panel in side-by-side view (with the value
written once rather than over each panel). Both F1 and F2 markers are
meaningful on a 2D map. (Add them by right-clicking the plot.)

### Fixed: marker colour/width/style was not remembered

The marker appearance set in Preferences is a nested value, and it was dropped
by both the save and the load of display preferences, so any change reverted to
the default crosshair look on the next launch. It now persists. Marker colour,
thickness, dash and opacity are in Preferences; the default still matches the
cursor so a marker reads as a pinned cursor position until you change it.

## 0.9.9 - 2026-10-29

### Fixed: wrong ppm calibration on STSR/STSI-stripped spectra

A spectrum processed with a strip (STSR/STSI) stores only a cropped region of
the processed data, but nmrglue's `guess_udic` returns the sweep width and
carrier of the *whole* spectrum — its own docstring warns these values "are
incorrect" when STSI/STSR are set. HelSpin built its ppm axis straight from
them, so the full spectral width was spread across the cropped points and the
axis was badly miscalibrated (a ~24 ppm strip could be labelled as the full
~199 ppm). Reported from 2D ¹H–¹³C data; it affected 1D and 2D alike.

The reader now reconstructs the strip's true sweep width and carrier from
FTSIZE, STSR and STSI (the real resolution survives the crop in FTSIZE). It is
applied per dimension and only when that dimension is genuinely stripped, so:

- a normal, unstripped spectrum is never touched (an unstripped axis has
  STSI = 0, where the naive correction would zero the sweep width);
- in 2D, a strip on F2 no longer disturbs an unstripped F1 (and vice versa);
- stale or inconsistent strip metadata (STSI not matching the stored data
  length) is ignored rather than allowed to corrupt a correct axis.

The CEST direct-dimension axis had the same latent fault (it divided by the
stored point count instead of the full transform size) and is fixed the same
way — a no-op for unstripped data.

Added `tests/test_strip_stsr_stsi.py`: unit tests for the guards and
end-to-end 1D and 2D reads, including a check that the result matches
nmrglue's own `strip_fake` reference.

## 0.9.8 - 2026-10-26

### Changed: Quit is red and always visible at the right end of the toolbar

On a narrower window the toolbar used to hide its last buttons behind a
"»" overflow (a second line), and Quit -- being last -- disappeared first.
Quit now sits in a one-button toolbar of its own, pinned to the right end of
the row, in bold red (a lighter red in dark mode). A one-button toolbar has
no overflow, so Quit cannot be pushed off. It is no longer offered in the
toolbar's right-click show/hide menu.

When the row gets tight, the other buttons shrink first (smaller text in
three steps, then tighter spacing); only if even the smallest size does not
fit does the "»" overflow take the rightmost of them. Widening the window
restores the normal look.

### Fixed: the packaged app (PyInstaller) crashed on launch

Both PyInstaller specs used `helspin/__main__.py` as the entry script, which
runs outside its package, so its first relative import failed ("attempted
relative import with no known parent package") and the built app never
opened. A small entry script, `packaging/helspin_entry.py`, now imports it
as `helspin.__main__`. Verified by building the bundle and launching it.

### Fixed: the packaged app's version

A bundle carries no package metadata, so the title bar and About would have
said "0.0.0+unknown". The specs now ship a `VERSION` file read from
`pyproject.toml` at build time. The Windows .exe version resource
(Properties -> Details), a hand-written file stuck at 0.5.4, is now
generated from the same version on every build.

1250 tests (up from 1190).

## 0.9.7 - 2026-10-01

### Added: crosshair on the CEST plots

Both CEST plots now show the main canvas's crosshair: grey dashed lines that
follow the pointer, with the x value (ppm, Hz or ms) above the frame and the
y value at the right. It hides outside the axes, while panning, and is never
written into a saved image. Readouts are kept out of the constrained layout,
so the plot does not shift as the pointer moves.

### Changed: Rows is now a range -- from row N to row M (or to end)

0.9.6 could only keep the FIRST N rows. **Rows: from row … to row …**
selects any range, e.g. from row 9 to end to drop blank leading rows. CEST
offsets are cut identically; nutation pulse lengths keep their true values
for the selected rows (skipping rows no longer relabels them). A range that
selects nothing falls back to every row with a note. Overlay labels read
"[rows 9–64]".

1190 tests (up from 1178).

## 0.9.6 - 2026-09-30

### Added: drag to move the Z-spectrum view

Left-drag on the Z-spectrum pans x and y together; the point under the
pointer stays under it, the range boxes follow, and double-click still
resets. Right-click (menu) and double-click are not taken as a drag.

### Added: use only the first N rows of the pseudo-2D

**Rows:** in the CEST header (default *all*) limits both tabs to the first N
rows -- e.g. 16 or 8 -- to drop trailing increments without signal. CEST
offsets are cut with the rows, so no false "PARTIAL" warning. Changing it
refits/rebuilds whatever was already done; the path line shows "N of M
rows". Experiments added for comparison use the same cut and are labelled
"[first N]"; existing overlays are left as measured.

1178 tests (up from 1159).

## 0.9.5 - 2026-09-30

### Manual brought up to date

MANUAL.md / MANUAL.pdf now carry the current version (the header still said
0.5.17) and document the CEST panel as it is: choosing the measured peak by
typing or from the Resonances list, comparing several CEST experiments step
by step, the right-click menu, markers and Save image, the carrier (O1P) and
offset axis, and which frequency-list formats are read. Figure export (§10)
lists the actual formats. CEST limitations are added to §13.

### Fixed: double-click did not reset the Z-spectrum view

Documented, and the handler existed, but it was never connected to the
canvas. Left double-click now returns to the full range; right double-click
is ignored so it cannot fight the context menu.

### Fixed: black boxes in MANUAL.pdf

The PDF's built-in fonts have no subscript-zero or Unicode minus glyph, so
"I₀" printed as a solid box. build_manual.py now emits them as markup.

1159 tests (up from 1158).

## 0.9.4 - 2026-09-30

### CEST plots now work like the main canvas

- **Right-click menu** on both CEST plots (nutation and Z-spectrum), worded
  and ordered as on the main canvas: Save image…, Full range, Add vertical /
  horizontal marker here, Remove nearest marker, Clear all markers. The
  Z-spectrum menu also has Add CEST experiment to plot…, Keep current
  Z-spectrum on plot, and Remove all overlays. On macOS right-click is a
  two-finger click or Control-click.
- **Save image** uses the main canvas's writer and formats: PNG, JPEG, TIFF,
  SVG, PDF, EPS, PS and PowerPoint, 300 dpi, text editable in vector
  output. The code now lives in one place, `ui/figure_export.py`, shared by
  both canvases.
- **Markers** as on the main canvas: pinned in data units, labelled with
  their value (ppm or Hz, I/I0, ms), kept through zoom, rebuilds, overlays
  and saving, and styled from Preferences. Switching the Z-spectrum between
  ppm and Hz converts vertical markers.
- **Drag and drop**: drag one or more expnos from the browser onto the CEST
  window to overlay them on the Z-spectrum. On an empty panel the first is
  loaded as the main curve.

1158 tests (up from 1131). (First published as 1201: three files were
counted twice when summing the chunked run.)

## 0.9.3 - 2026-09-30

### Added: Save image in the CEST panel

A "Save image…" button (Ctrl+S / Cmd+S) saves the plot on the current tab,
nutation or Z-spectrum, as PNG, PDF, SVG or TIFF; raster formats at 300 dpi
on a white background. The default file name is built from the experiment
(`<name>_<expno>_zspectrum.png`) with characters Windows forbids replaced. A
name typed without a suffix gets `.png`. The on-screen view is not changed.
Saving an empty tab is refused with a message.

### Added / fixed: comparing CEST experiments on one plot

The overlay list and its buttons (and the resonance list) had been built
since 0.8.0 but were never placed in the window, so they could not be used.
They are now shown under "Compare (overlaid Z-spectra)" and "Resonances",
and the control column scrolls on small screens.

- "Add experiment…" measures another CEST expno with the CURRENT half-width,
  measurement, reference and error-bar settings and overlays it, leaving the
  loaded experiment untouched. The peak nearest the current main peak is
  used (nearest the carrier when nothing is loaded). Non-CEST data, a
  missing FQ1LIST, or more rows than offsets are reported in the notes, not
  raised; a partial series is flagged.
- Selecting several expnos in the browser and opening CEST loads the first
  and overlays the rest; reopening replaces the comparison instead of
  stacking duplicates.
- Overlays are drawn with points and, when enabled, error bars.
- Keep / Remove / Clear now redraw without refitting the current curve.
  Previously they re-ran the fit, and with no Z-spectrum built a removed
  overlay stayed on the plot.
- Overlays remain visible after loading another experiment, before its
  Z-spectrum is built.

### Fixed

- Loading a new experiment left the previous plots in place, so "Show
  fitted curves" or Save could redraw or save the old data.
- "Plot offset in ppm" did nothing until the next build, and switching it
  left the X range boxes in the old unit. It now redraws and reseeds.
- Unticking "Error bars" now hides them without a rebuild.
- Removing several selected overlays deletes by index highest first.

1131 tests (up from 1104), 27 new in `tests/test_cest_compare_and_save.py`.

## 0.9.2 - 2026-09-25

### Fixed: the marker menu appeared but nothing could be selected

Right-clicking the canvas showed the menu with every marker entry greyed
out, and no marker could be added at all.

`SpectrumCanvas` is a QWidget WRAPPING a FigureCanvas, not a canvas itself,
so `self.figure` does not exist. Reaching for it raised AttributeError on
every right-click -- and a broad `except Exception` turned that into "no
click position", which is exactly the state the entries are greyed for. The
feature had never worked; the except clause hid the reason.

The conversion now maps the click into the child canvas, flips Qt's
top-left origin to matplotlib's bottom-left, and scales by the device pixel
ratio so a HiDPI screen is not off by a factor of two. A click outside the
plotting area returns nothing, as it should. The broad except is gone, so a
future mistake here fails loudly instead of silently disabling the menu.

Three regression tests cover it: a click at the centre of the plot must map
inside the axes, a click in the margin must not, and the menu entries must
end up enabled.

1104 tests (up from 1101).


## 0.9.1 - 2026-09-25

### Fixed: two more test fixtures that depended on thread scheduling

`NoisyReader` and `BigSmallReader` decided which of their two spectra was
the large one from a CALL COUNTER rather than from the path. The canvas
loads concurrently, so the answer depended on which thread won -- and worse,
a counter shared between threads can hand the same index to both reads,
producing two IDENTICAL spectra and a normalisation factor of 1.0.

`test_normalise_to_noise_uses_mad_not_sigma` failed exactly that way on a
fast machine while passing on a slower one. Both readers are now keyed on
the path, and a regression test forces the strong spectrum to finish LAST so
the ordering is exercised deterministically instead of being left to the
scheduler.

This is the same class of fault fixed in `DifferentLengthReader` in 0.6.3;
these two were missed then. A grep for counter-keyed readers found no
others.

1101 tests (up from 1100).


## 0.9.0 - 2026-09-25

### Pinned markers on the spectrum canvas

Right-click the canvas and choose **Add vertical marker here** or **Add
horizontal marker here**. The marker stays where the click landed, labelled
with its value to the precision set by Cursor decimals. **Remove nearest
marker** and **Clear all markers** are in the same menu; both are greyed
rather than hidden when they do not apply, so the menu keeps a stable shape.

Markers are stored in DATA coordinates, so they stay on the feature through
pan, zoom and rescale. A marker that drifted off the peak it was placed on
would be worse than none.

"Remove nearest" measures distance in axes FRACTIONS rather than data units.
A ppm axis and an intensity axis have wildly different scales, so comparing
raw differences would make vertical markers always look nearer and remove
the wrong one whenever both kinds were on the plot.

Appearance -- colour, width, dash and opacity -- is set in Preferences and
defaults to the crosshair's own style, since a marker is a pinned cursor
position and should look like one until told otherwise.

1100 tests (up from 1088).


## 0.8.0 - 2026-09-08

### Multiple peaks

**Find peak** now selects the resonance nearest the CARRIER rather than the
tallest one. The carrier is what FQ1LIST offsets are measured from, so the
peak beside it is the one the experiment is about; picking the tallest would
silently choose a different resonance on a sample where an impurity or
reference is stronger than the analyte. The carrier position is reported in
the notes -- it is not the same as the observed peak, and on real 19F data
the two were 0.137 ppm apart, which is why the direct-saturation dip sat at
+78 Hz rather than zero.

A **peak list** shows every resonance found, with its offset from the
carrier and its height. The main peak is marked and always measured; tick
others to build a Z-spectrum for each, drawn dashed on the same axes and
normalised to its own I0 so a weak resonance stays comparable with a strong
one. Double-click promotes a peak to main. **Peak centre** remains freely
editable, so a resonance the detector missed can still be measured by typing
its position.

Detection is driven by noise, not by a fraction of the tallest peak. A
fraction alone fails when one resonance dominates: 5% of the main peak still
sat above the baseline ripple and returned 94 "peaks", and picking the one
nearest the carrier then chose noise at -116.804 ppm instead of the true
resonance at -116.663. The threshold is adjustable, because there is no
universal value -- on the same sample the main peak was 55x noise and a
plausible second resonance only 6x -- and the list is capped so that too low
a setting cannot fill it with ripple.

### Fixed

- Peak detection ran on row 0, which is only unsaturated when the frequency
  list happens to START with a remote offset. A list beginning at -1800 Hz
  would have had its first row partly saturated, and detection would then
  have run on a suppressed spectrum. It now uses the row with the most total
  signal.
- The notes box was filled before peak detection appended to it, so the
  carrier line never appeared.
- The main peak was never flagged or ticked: the spin box stores four
  decimals, so a peak read straight from the spectrum never compared equal
  to it. Matched within the box's precision now.

1088 tests (up from 1075).


## 0.7.1 - 2026-09-07

### Show or hide fitted curves

A **Show fitted curves** checkbox in the header, applying to both tabs. It
hides the drawn curve -- the nutation sine and the Lorentzian dip -- and
leaves the measured points, the residual strip and every reported number
untouched. The fit still runs; only the line goes.

One shared setting rather than one per tab, because the reason to hide a fit
is to look at the data, and that intent does not change between the two.

Toggling redraws from the LAST fit instead of refitting: on a 32-row
nutation the global grid search is not free, and repeating it could report a
different number for a plot the user only meant to view differently. The
current zoom survives the toggle.

1075 tests (up from 1070).


## 0.7.0 - 2026-09-06

### Overlay several Z-spectra

**Keep on plot** adds the current Z-spectrum to an overlay set drawn beneath
the working one, with **Remove** and **Clear all** beside it. Entries label
themselves with the experiment, saturation field and D18, since the usual
reason to overlay is a power or duration series and an expno alone does not
say which is which.

Each kept spectrum stores its own normalised curve, so experiments with
different receiver gain, scan count or concentration stay comparable, and an
overlay entry survives its dataset being unloaded. This is what Part 7 of the
19F CEST manual actually asks for: the same sample at 30/60/100 Hz, or a
ligand-only control against ligand-plus-protein, on one axis.

The sigma band is hidden while an overlay is showing, since it belongs to
one spectrum and would be read as applying to all of them.

### Wheel zoom

Scroll to zoom X about the cursor, shift-scroll for Y, double-click to
reset. The zoom is anchored on the pointer so the feature under examination
stays put. The range boxes remain as a numeric readout and follow the wheel;
they were a poor primary control for hunting a dip.

Their precision went from one decimal to three -- one decimal cannot express
a ppm offset, so the readout rounded away from what the plot was showing.

### Fixed

On the first build the plot kept matplotlib's autoscale margins while the
range boxes already showed the data range, so the two disagreed and
**Full range** visibly moved the plot. Limits are now seeded before drawing.

### Integration window

Unchanged in behaviour -- it always was a symmetric centre +/- half-width in
ppm, applied identically to every row -- but it never said so. The field is
now labelled "Half-width (+/-)" and a **Window** readout shows the resulting
span and how many points it covers, on both tabs. The point count is what
decides whether an integral is averaging noise or accumulating baseline.

### Fixed

A version bump performed by search-and-replace failed silently when the
pattern did not match, so this release was first built claiming 0.6.4.
Caught by verifying the version from the INSTALLED zip rather than from the
source. A test now compares `helspin.__version__` against `pyproject.toml`,
so a bump that does not take fails the suite instead of shipping.

1070 tests (up from 1050).


## 0.6.4 - 2026-09-06

### Wheel zoom on the Z-spectrum

Scroll to zoom x about the cursor; hold Shift to zoom y. Anchored on the
pointer rather than the axis centre, so the feature you are looking at stays
put instead of walking off the edge. The range boxes follow the wheel, so
they no longer snap the view back on the next keystroke. Typing bounds is
fine for a precise window and hopeless for hunting a dip, which is what the
Z-spectrum is for.

### Two-dip fitting

**Fit two dips together** fits the deepest dip and the best other candidate
simultaneously, reporting both positions, widths, their separation in Hz and
ppm, and the minor dip's share of total depth.

Fitted together rather than sequentially: the major dip's wings reach under
the minor one, so fitting it alone and subtracting biases the minor depth by
whatever the wing contributes there. Each centre is constrained to stay near
its seed, so the pair cannot collapse onto one feature -- the usual failure
of a two-component fit. Validated against a synthetic two-state profile:
minor dip recovered at 649.7 Hz and depth 0.1188 against true values of 650
and 0.12.

**The percentage is a depth ratio, not a populated fraction**, and the panel
says so. Dip depth depends on the exchange rate, the saturation field, D18
and both states' relaxation as well as on population, so a small population
in fast exchange can dig deeper than a larger one in slow exchange. The
ratio is reproducible and comparable between experiments run under identical
conditions -- a titration or a control series -- but a real population needs
Bloch-McConnell fitting against several saturation fields.

### Unchanged, for the record

Integration was already a symmetric window in ppm: **Peak centre** plus
**Half-width** give centre +/- half, applied identically to every row, and
the integral is a plain sum of the real points inside it. The absolute scale
does not matter because it cancels in I/I0.

1061 tests (up from 1050).


## 0.6.3 - 2026-09-06

### Fixed: CEST panel read one row instead of the whole series

nmrglue 0.11 and earlier hand back a pseudo-2D `ser` FLAT -- one long 1-D
array rather than (rows, points) -- while 0.12 shapes it correctly. The
reader's `np.atleast_2d` turned that into a single enormous row, so the
panel reported "1 rows from ser", drew an empty plot, and only complained
when Build Z-spectrum was pressed. A flat array is now reshaped using TD(F1),
and one that does not divide evenly is refused rather than guessed at, with
truncation or an incomplete download named as the likely cause. The row
count is checked at LOAD time, so a mismatch appears in the notes box
immediately.

The dependency floor is raised to `nmrglue>=0.12` accordingly, though the
reshape means 0.11 now works too.

### Fixed: the CEST panel kept the application alive after Quit

The panel was created parentless, so it was a second top-level window --
and Qt exits when the LAST window closes. Quit left the process running with
no main window to quit from. It is now parented to the main window with the
Window flag, so it keeps its own title bar but cannot outlive its parent,
and `closeEvent` closes it explicitly. This is the same trap the detached
explorer fell into in an earlier release; the fix follows the same pattern.

### Fixed: two labels could land in the same slot

Automatic label positions are cached on first draw from the then-current
index. When a spectrum dropped second finished loading first, it was drawn
alone at index 0 and took the top slot; the first-dropped one then arrived,
was correctly inserted ahead of it, and took the top slot as well. Inserting
a trace ahead of others now clears the cached positions below it so the
column renumbers. Labels the user has dragged, and positions restored from a
session, are left alone.

### Fixed: a test fixture that depended on thread scheduling

`DifferentLengthReader` decided which spectrum carried the unique peak from
a call counter rather than the path. The canvas loads concurrently, so the
answer depended on which thread won -- the same commit passed on one machine
and failed on another with a sign-flipped result. Now keyed on the path.

Both label and subtract regressions are covered by tests that force reversed
completion deterministically rather than racing threads, since machine-speed
dependence is precisely how these hid for two releases.

1050 tests (up from 1045), passing under nmrglue 0.11 and 0.12.


## 0.6.2 - 2026-09-04

### Finding a second dip

The Z-spectrum tab now reports every local minimum that clears a
significance threshold, stated in sigma rather than absolute depth:

    Noise (1 sigma) 0.0021 in I/I0

    OTHER CANDIDATE DIPS (2)
       offset        depth   significance
          +900 Hz   0.0290     4.0 sigma   (+1.594 ppm)
          -400 Hz   0.0246     3.4 sigma   (-0.708 ppm)

Absolute depth means different things on different samples: with 42 offsets
the scatter was 0.0072 and a 0.007 dip was noise; with 64 it was 0.0021 and
the same dip is a 3-sigma feature.

**Subtract fitted dip** removes the fitted direct-saturation profile so its
wings stop hiding smaller features nearby. A display aid for LOCATING a dip,
not a quantitative correction -- it assumes the two features simply add,
which Bloch-McConnell would not.

### Error bars

Per-point one-sigma errors, measured from the signal-free part of each row's
own spectrum and propagated through the I0 division, with a shaded +/-1
sigma band behind the trace.

Two things were needed to make the numbers honest. Taking a MAD over the
whole non-peak region read 2.8x the true scatter, because a 19F spectrum
holds resonances besides the one being measured; the estimate now takes the
quietest chunk instead. And the absolute scale is anchored to the spread of
the repeated I0 references, which is the same measurement made more than
once and so needs no modelling -- relative differences between rows are
kept, so a genuinely noisier row still shows a longer bar.

### Zoom

X and Y range boxes on the Z-spectrum plus a **Full range** button. The X
axis stays inverted when zoomed; `set_xlim` silently undoes the inversion if
given its pair the other way round, which would mirror the spectrum. An
inverted or empty range is ignored rather than blanking the plot, since it
is a normal intermediate state while typing.

### Fixed

**The CEST section of MANUAL.md, which 0.6.1 removed by accident.** It was
written into the release checkout rather than the working tree, so the next
build reverted it. Restored, with the 0.6.1 and 0.6.2 additions folded in.

The release bundle now carries a `HEAD` ref, so `git clone` of it works.
0.6.0 and 0.6.1 were built with `main --tags` only and failed with
"remote HEAD refers to nonexistent ref"; the documented `git fetch` route
was unaffected.

1045 tests (up from 1032).


## 0.6.1 - 2026-09-04

### Truncated Z-spectra now plot instead of being refused

`F1QF(calclist(F19sat, 1))` steps the frequency list in order, so row *i* is
offset *i*. A series that lost its tail is therefore still correctly labelled
for every row it has, and refusing it outright discarded usable data. The
panel now plots what exists and names what is missing:

    PARTIAL: 32 of 42 offsets. Missing +1100 to +9000 Hz (10 offsets).

The opposite direction is still refused. More rows than offsets means there
is no way to know which offset the extras belong to, so any pairing would be
invented rather than merely incomplete. A single row is refused too.

Also warns when every surviving I0 reference lies on one side of the
carrier, since I0 then carries any baseline tilt across the whole spectrum.

### Calibration reports the CNST to set on the spectrometer

The fit said how wrong the field was but not what to do about it. It now
prints the values to type:

    TO SET ON THE SPECTROMETER
      true field    set CNST    -> pulse         -> PLW
         30.0 Hz       26.66   9375.8 us    1.55818e-05 W
         60.0 Hz       53.33   4687.9 us    6.23273e-05 W  <-- target
        100.0 Hz       88.88   2812.8 us    0.000173131 W

Lowering CNST is the whole adjustment, and in `19f_cest` it is the only one
available: that sequence computes `plw25 = plw1*pow(p1/p25,2)` with no
`#ifndef MANUAL` guard, so anything typed into PLW25 is overwritten when the
pulse program compiles. (`19f_calib_nut` does guard its `plw8`, so that one
can also be set by hand under `-DMANUAL`.) The quoted PLW is computed with
the same relation the pulse program uses, so it can be checked in `eda`.

The record sheet carries the settings too, and the output now reminds you to
record the true field in the title -- acqus will show the lowered CNST, not
the field actually applied.

1032 tests (up from 1027).


## 0.6.0 - 2026-09-04

### CEST mode

A dedicated CEST panel (toolbar `CEST…`, or File → CEST…) covering both
Waudby-lab pseudo-2D experiments: `19f_calib_nut` nutation calibration and
`19f_cest` Z-spectra. It opens as its own window because both experiments
reduce a pseudo-2D series to one number per row, plotted against pulse
duration or saturation offset -- quantities the shared ppm canvas cannot
express.

**Calibration tab.** Signed peak integration over a fixed window applied
identically to every row, fitted to `C + A*sin(2*pi*B1*t + phi)` or its
damped form, with the model chosen on AICc. Reports the fitted B1 with an
error bar, T2 effective, residuals, and the corrected power.

**Z-spectrum tab.** Peak height (default), integral or fixed-point
measurement against saturation offsets read from the experiment's own
FQ1LIST, normalised to I0 from the remote reference offsets, with optional
Lorentzian dip fitting. Exports CSV; the calibration tab exports a record
sheet matching Part 8 of the 19F CEST manual.

### Three findings from real 19F data that shaped the implementation

**Processed data can silently lose offsets.** `xf2` stores SI(F1) rows and
TopSpin defaults SI to a power of two, so a 42-offset series processed at
SI(F1) = 32 loses ten rows -- on the test dataset, the entire +1.95 to
+3.19 ppm wing plus both high-frequency I0 references. The 2rr is a valid
32-row file with no record of the loss. CEST mode therefore treats the
FQ1LIST as the authority on row count, reads raw `ser` by default, and says
so when pdata disagrees. SI(F1) > TD(F1) is the healthy case and is trimmed,
not rejected: the surplus rows are blank padding, and a retained all-zero row
would plot as spurious total saturation.

**A sine fit with a free frequency is multimodal.** `curve_fit` seeded
naively reached 100.0, 105.3 or 112.9 Hz on the SAME series depending only
on the initial T2, at residuals from 4% to 35% -- the reported field was an
artefact of the starting guess. Fits now run a global separable
least-squares search first: holding B1 and T2 fixed makes the model linear
in the remaining parameters, so those are solved exactly at every grid point
and only the genuinely non-linear ones are scanned. `curve_fit` then
polishes from the global optimum and is rejected if it worsens the residual.

**Peak height and integration each win one experiment.** For a nutation,
integration averages noise over a peak whose sign is the measurement, and
narrowing the window from +/-0.20 to +/-0.03 ppm cut residuals from 7.0% to
3.9%. For a Z-spectrum, repeated reference offsets scattered by 0.007 using
height against 0.090 using the integral, because a saturated peak leaves a
drifting baseline an integral accumulates without bound -- badly enough to
drive I/I0 negative. Each tab defaults to what its own data supports.

### Other notes

- The calibration correction factor `(nominal/fitted)^2` is reported
  separately from any change of target field. Only the former transfers, so
  a nutation acquired at CNST8 = 100 Hz corrects a CEST experiment run at
  CNST25 = 60 Hz without re-calibrating; reporting only the product invites
  applying it to a power already computed for the target field.
- Reproducing TopSpin's own 2rr from `ser` requires reversing before
  phasing, negating PHC1 and adding 180 degrees to PHC0. Verified at
  correlation +0.9957 against the shipped processed data; the sign-flipped
  variant reaches -0.9957, which is the right curve inverted and would turn
  a Z-spectrum upside down while looking plausible.
- Row `i` of a nutation uses `p9 + (i-1)*inp9`, not `i*inp9`. They coincide
  only because the pulse program sets `p9 == inp9`; under `-DMANUAL` they
  need not, and reading both from acqus keeps a manual acquisition correct.
- Pulse programs are classified on substrings, since sites rename them --
  the test data ships `19f_calib_nut.iw` and `19f_cest.iw`.

80 new tests (1027 total).


All notable changes to HelSpin are recorded here. Versions follow
[Semantic Versioning](https://semver.org/). The project is pre-1.0: spectra
render, overlay and stack, and export to publication figures, but the tool is
still short of a 1.0 in polish and breadth.

**Versioning convention:** the version in `pyproject.toml` is the single
source of truth; `helspin --version`, the delivered zip's filename, and this
file must always agree with it. **Every delivery bumps the version** so any
build can be traced back to a specific entry here.

- **patch** (`0.0.X`) — bug fixes and incremental improvements at the current
  pre-rendering stage.
- **minor** (`0.X.0`) — reserved for `0.1.0` = spectrum rendering working
  (the first genuinely usable release), then each substantial feature after.
- **major** (`X.0.0`) — a build ready to hand to others as finished.

> Earlier snapshots used a `0.1.0.devN` suffix. That was dropped in favour of
> plain `0.0.X` patch numbers, which are more honest about the project being
> pre-rendering — `0.1.0` (no suffix) is now reserved for when rendering
> works. `0.0.1` corresponds to what was previously built as `0.1.0.dev1`.

## [0.5.17] — 2026-09-03

### Fixed: the seeded ppm ranges were the wrong windows

The defaults added in 0.5.14 were seeded from a misreading of the request. One
of them, **-1 to -12 ppm**, is a window lying entirely below zero, where a ¹H
spectrum has nothing at all — a default that has to be deleted before the
control becomes useful, which is worse than having no default.

Replaced with the three windows a ¹H spectrum is actually read in, most-used
first, since that is the order the menu is read in:

| Range | Typical use |
|---|---|
| 0 to 12 ppm | the standard ¹H sweep |
| -1 to 13 ppm | the same, with a margin at each end |
| 5 to 13 ppm | downfield only: aromatics, amides |

A test now checks the shape of every default rather than only its text: each
must have real width, must reach above 0 ppm, must span at least 5 ppm, and
must be stored high-to-low to match the descending axis. A future edit that
reintroduces a window below zero, or a sliver too narrow to be a starting
point, fails rather than shipping.

Anyone who already ran 0.5.14 or later has the old values saved in their
settings; these seeds apply on a first run. Selecting a range you use and
applying it moves it to the top, and the unwanted ones fall off the end of the
list of eight with use.

### Tests

947, up from 946.

## [0.5.16] — 2026-09-03

### Fixed: spectra could load in the wrong order, with the wrong colours

Found by the **first ever run of the test suite on macOS**. One test failed
there and had never failed on Linux: `select_trace(1)` set the index to 1, but
the trace at index 1 was the one dropped *first*.

Not a test artefact. Loads run on a `QThreadPool` and were appended on
arrival, so the list was ordered by **completion**, not by what the user
dropped. Two trivial loads happened to finish in order on Linux; macOS
scheduled them differently and they did not.

The consequences were worse than a shuffled list. The slot style is chosen by
position, so **colour depended on completion order too**: drop four spectra
and they could come out in a different order, in different colours, each time.
On a network share — where read times genuinely vary with file size and
caching — this could happen on any platform, and would be near-impossible to
diagnose from the symptom, which is simply "the colours changed".

Each dataset now records the position it was dropped at, when it is *queued*,
and lands there however the loads finish. A load that overtakes an earlier one
still ends up behind it. Colour is keyed on that position rather than on how
many traces have arrived, so two spectra overtaking each other can no longer
be given the same colour. Selection follows the trace that arrived first
rather than the end of the list, which it may no longer be once an earlier
drop lands in front of it.

Five tests cover it: out-of-order completion, fully reversed completion,
colours matching between in-order and out-of-order canvases, the selection
index pointing at the trace it names, and a later drop still going to the end
rather than being reordered into an earlier batch.

### Note on macOS performance

`helspin --version` took 7.5 s of wall clock for 0.9 s of CPU with the
repository on OneDrive, and 18 s on another run. PySide6 reads the source of
every module it imports, and OneDrive's on-demand hydration turns each of
those reads into a possible network round trip. Moving the working copy off
cloud-synced storage removes it.

Worth doing before any PyInstaller build: it reads every file in the tree, and
a sync stall mid-build can bundle a partially hydrated file.

### Tests

946, up from 941.

## [0.5.15] — 2026-09-03

### macOS app bundle and .dmg

`packaging/build_macos.sh` builds `HelSpin.app` and wraps it in
`HelSpin-<version>-<arch>.dmg`: a disk image a colleague drags to
Applications, with **no Python, conda or pip needed** on the machine that
installs it. Interpreter and every library travel inside the bundle.

Added: `packaging/helspin_macos.spec` (PyInstaller, mirroring the Windows
spec), `helspin/resources/icon.icns` generated from the existing artwork with
the full size ladder down to 16px, a macOS section in `packaging/BUILD.md`,
and installation instructions in `INSTALL.md` and the manual.

**This has to be built on a Mac, and it has not been built or tested.**
PyInstaller freezes the interpreter and shared libraries of the machine it
runs on, so it does not cross-compile, and `hdiutil` is macOS-only. What is
shipped here is the tooling; the first real build is yours to run. The script
refuses to run anywhere but macOS rather than producing something broken, and
its shell syntax, the spec's Python, the version reader and the icon were all
verified.

Details that will matter on the day:

- **Ad-hoc signing is not optional.** On Apple Silicon an unsigned binary is
  killed on launch rather than warned about, so the script signs ad-hoc — that
  is what makes the app start at all on an M-series Mac. It does **not**
  satisfy Gatekeeper on someone else's machine: the first launch there needs a
  right-click → Open, or `xattr -dr com.apple.quarantine`. `BUILD.md` covers
  proper Developer ID signing and notarisation for when that is worth 99 USD a
  year.
- **The build is single-architecture.** An Apple Silicon build will not run on
  an Intel Mac, or the reverse; PySide6 publishes no universal2 wheels, so a
  fat binary is not available. The architecture is in the filename so the two
  cannot be confused.
- **The script verifies before packaging.** It checks the dependencies are
  importable, then runs the built binary with `--version` — a bundle missing a
  library fails there rather than at a user's first double-click.
- **Info.plist** declares Retina support (without it the whole UI is drawn at
  1x and upscaled), dark-mode tolerance, a 10.15 floor matching PySide6's
  wheels, `.helspin` session files as a document type, and the folder and
  network-volume usage descriptions macOS now requires — without those the
  consent prompt for a mounted spectrometer share is denied outright rather
  than shown.
- **Still one-directory.** A `.app` is a directory, so Qt's libraries stay
  visible and replaceable in `Contents/Frameworks`. One-file mode would put
  the distribution out of LGPL compliance and must not be used.

### Manual

A new *Installing* section covering the drag-to-Applications route and the
Gatekeeper step, with the sections after it renumbered.

### Tests

941, unchanged. The macOS packaging is build tooling; nothing in the
application changed, and there is no way to exercise a macOS bundle from this
platform.

## [0.5.14] — 2026-09-01

### Spectrum names now sit beside their own spectra

Reported: in a stack every name was in a column at the top, so a reader had to
match colours to work out which name belonged to which trace.

In stacked mode each label is now placed at its own lane. Overlay is unchanged
— there every trace shares one baseline, so there is no per-spectrum height to
sit beside and the corner column remains the only sensible arrangement.

The anchor is the lane **baseline**, not the trace's data maximum, and that
distinction is the whole reason this is safe. An earlier version of HelSpin
placed labels at the data maximum, so scaling a spectrum dragged its label
around the plot; the fixed corner was the fix for that. A baseline does not
move when a trace is scaled or magnified, so names stay put — two tests assert
exactly that, one for `y_scale` and one for the stacked Y-zoom gain.

Positions are recomputed each draw rather than cached, so a name follows its
lane through a zoom. A label you have dragged keeps its offset; **Reset label
positions** still returns everything to the default.

### Recent ppm ranges are seeded, and survive a restart

Two changes, because the second made the first worth having.

They are now **persisted**. Recent ranges lived only in memory, so they
vanished on quit — a "recent" list that never survived long enough to be
recent. They are written on every change rather than at shutdown, so a crash
is not what loses them.

The list is also **seeded** rather than starting empty, with three common
windows: `-1 to -12`, `0 to 10`, and `-2 to 15` ppm. Ranges you apply go to
the front, so the list becomes yours with use.

Stored high-to-low, since the ppm axis descends — the same normalisation the
two boxes already apply, so typing either order gives the same result. A
corrupt or hand-edited settings value falls back to the defaults, and a single
unusable row is skipped rather than discarding the good ones.

### Fixed: the test suite was writing to real user settings

Found immediately, because adding persistence made it visible: recent ranges
accumulated across runs until assertions broke, since each run inherited the
previous run's state.

The cause was that `tests/conftest.py` never isolated QSettings, so the suite
had always been reading and writing the settings of whoever ran it. That is
bad twice over — a test could quietly overwrite a developer's own data roots
and preferences, and state left behind by one run leaked into the next.

QSettings is now redirected to a temporary directory for the run, and cleared
before each test. Per-test, not just per-run: sharing one directory across the
suite means a test that persists something changes what the next test sees,
and the order tests happen to run in starts deciding whether they pass.

### Also removed

A duplicate `_STYLES_KEY` in `core/settings.py`, left behind when the shadowed
slot-style functions were removed in 0.5.11. The first definition was dead —
the second immediately replaced it — but a reader would have had to check
which one won.

### Tests

941, up from 931.

## [0.5.13] — 2026-09-01

### User manual

`MANUAL.md`, and `MANUAL.pdf` built from it — 17 pages covering data roots and
the browser, overlay vs stacked, per-spectrum scale and Y offset, the X offset
and why a shifted trace is labelled, both zoom toggles and how Y zoom differs
in stacked mode, the ppm window, undo, sessions, export, file locations,
troubleshooting, and a plainly stated list of known limitations.

Figures are real exports from the running application, not mock-ups, so they
cannot show something the software does not do.

`packaging/build_manual.py` regenerates the PDF, and it is now step 1 of the
release checklist in `HANDOFF.md`. Kept as a script so the PDF cannot drift
away from the Markdown, and written against reportlab — which the project
already depends on — rather than a converter needing LaTeX or a headless
browser on every machine that cuts a release.

### Corrected: the README and CHANGELOG described software that no longer exists

Both still carried their earliest status text. The README announced "dataset
browser and application shell working. No comparison canvas yet" and quoted
732 tests; the CHANGELOG header said the project was "pre-rendering: the
spectrum rendering engine is not implemented yet".

None of that has been true for many releases. Anyone downloading this would
have been told the tool cannot do the thing it does. The "What is next"
section likewise still listed rendering as unbuilt, and described a filled
slot as showing "its colour and the dropped dataset's label, not a plotted
spectrum".

Both headers now describe the working tool, and the roadmap lists what is
actually outstanding: the Preferences dialog, the TopSpin bridge, differences
ignoring an X offset, and Windows/macOS verification.

## [0.5.12] — 2026-09-01

### Fixed: Y zoom moved the baselines in stacked mode and hid spectra

Reported: in stacked mode, Y zoom slid the lanes around and pushed whole
spectra off the canvas.

The cause was that stacked mode zoomed the **window**, exactly as overlay
does. In overlay that is right — one frame, one set of traces. In stacked mode
the layout *is* a set of lanes at fixed baselines, so narrowing the window
does not magnify the stack, it crops it: the lanes above the cursor leave the
frame and those spectra vanish with no indication they were ever there.

**Stacked mode now magnifies the traces instead of moving the window.** The
wheel scales the drawn amplitude of every spectrum together, and nothing in
that path touches `_y_range`, `_y_limits` or `_stack_step` — so baselines stay
exactly where they were. Verified directly: ten notches of zoom leave the
baselines at the same values to six decimal places, and every trace is still
drawn with its lane inside the frame.

Overlay is untouched and still zooms the window, which is correct there and
which you reported as working.

### Fixed alongside: the magnification undid itself on the next load

Found while testing the above. The stacked frame *included* the gain, on the
reasoning that no lane should fall outside it. But that frame is recomputed on
load, remove and window change — so it grew to swallow the magnification the
moment any of those happened. Zoom in, drop in one more spectrum, and the
peaks silently shrank back toward their original size for no reason visible to
the user.

The frame is now a property of the **lanes alone** — baselines and the
unmagnified envelope — and is provably independent of the gain: identical
limits at gain 1, 2.5, 100 and 10⁶. Magnified peaks overflow their lane and
can run off the canvas, which is intended and is what turning the intensity up
in a stacked plot does.

### No limit on the magnification

The gain had a ceiling of 10⁴ and a floor of 10⁻⁴. Both are removed. A weak
signal beside a strong one can need many orders of magnitude, and a silent
ceiling just stops the wheel working with no explanation. Two hundred notches
now reaches ~10⁸ and keeps going.

The one remaining rejection is a value that is not a usable number. Infinity
or zero would draw a blank plot with no way back — that is a broken zoom, not
a big one — so a step that would produce either is refused and the previous
gain stands. Tested from 10³⁰⁸ upward: the gain stays finite and the frame
stays finite and ordered.

### Checked for collateral damage

- **Lane spacing** (`_stack_step`) does not read the gain, so lanes cannot
  spread apart as you zoom — that would be the reported fault by another
  route.
- **Per-trace scale and offset** are untouched by magnifying; the view changes,
  the spectra's relationship to each other does not.
- **"To bottom" and "Bottom all"** position by the *drawn* floor, which does
  include the gain, so bottoming while magnified still lands the baseline
  where the trace actually is. Both verified while zoomed.
- **Fit Y** and **reset** clear the magnification, and clearing it is
  undoable.
- The gain is saved in sessions and undoable; a session without the field
  reads as unmagnified.
- **X zoom in stacked mode** does not magnify — only the Y toggle does.
- Switching to overlay and back preserves the magnification.

### One test was rewritten, deliberately

`test_zoom_applies_in_stacked_mode` asserted that the window narrowed in
stacked mode — that is, it encoded the bug being fixed here. Keeping it
passing would have meant keeping the fault. It now asserts the opposite: the
traces magnify and the window does not move.

A second test of mine failed for a better reason and was corrected rather than
the code: adding a spectrum adds a lane, so the frame legitimately grows and
the peak's *share of the canvas* changes. What must not change is the
magnification and the height the trace is drawn at, which is what it now
checks.

### Tests

931, up from 908. Thirty cover stacked-mode magnification: baselines unmoved
zooming in and out, no spectrum lost over forty notches, the frame provably
independent of the gain, magnification surviving a load, no ceiling, no floor,
no path to infinity, rendering at 10¹⁰⁰, bottoming while magnified, and
overlay mode still zooming the window.

## [0.5.11] — 2026-09-01

### Y zoom, alongside X zoom

The adjustment bar's **Zoom** button is now **X zoom**, and a **Y zoom**
button sits next to it. With Y zoom on, the wheel zooms the intensity axis
about the cursor, moving all spectra together.

The two toggles are **independent, not exclusive**: with both on the wheel
zooms both axes at once, which is what the 2D view has always done and is the
obvious reading of two separate switches.

Y zoom is distinct from the wheel's default job, and the distinction is the
point. Scaling the selected trace changes one spectrum's relationship to the
others. Y zoom magnifies the whole view and changes **nothing** between them —
a test asserts no `y_scale` or `y_offset` is touched while zooming.

Behaviour worth knowing:

- **It works with nothing selected.** The zoom checks run before the "is a
  spectrum selected?" check, or the feature would be silently dead until a
  trace happened to be clicked.
- **An explicit zoom outranks automatic framing.** It survives loading another
  spectrum, removing one, redrawing, an x zoom, and an x offset — every path
  that clears the cached frame. This is the same rule `_ppm_range` already
  followed; without it, dropping in one more spectrum would silently throw the
  zoom away.
- **Turning the toggle off is not an undo.** The zoom stays until something
  clears it. **Fit Y** is the way back.
- Zooming about the cursor keeps the point under the pointer fixed, so a peak
  of interest does not walk off the edge.
- Saved in sessions, and undoable — a wheel burst folds into one undo step.
- Box-drag zoom stays with X zoom only; Y zoom is wheel-driven, as asked.

### Fixed: Fit Y could not be undone

Found while testing the above, and **introduced by it**. Every other change to
the vertical window pushes an undo step, but `reset_y_limits` — what the
**Fit Y** button calls — did not. Before Y zoom existed it only cleared a
cache, so there was nothing to undo. Once it could also discard a window the
user had set deliberately, one stray click destroyed a carefully placed zoom
with no way back.

Now undoable, with two deliberate details. It pushes **only when there is
something to lose**, since an unconditional push would fill the history with
steps that restore nothing visible. And it carries **its own coalescing key**
rather than sharing `"y_zoom"`: sharing it would let a Fit Y landing inside
the coalescing window fold into the wheel burst before it, so a single undo
would jump back past both and the intermediate zoom — the state the user is
trying to recover — would never be reachable.

### Windows

The wheel is the one place Windows genuinely differs, so it was checked rather
than assumed. matplotlib's Qt backend computes the scroll step from
`angleDelta/120` on X11 — always a clean ±1 — but prefers raw `pixelDelta`
elsewhere, so on Windows a precision touchpad can report a step of 40 or 120
instead of 1.

The handler reads the step as **direction only**, never as a magnitude to
raise the zoom factor to. That is correct here: `1.1**120` is not a zoom, it
is a blank plot. Tests now cover a step of 120, a step of 0.2, a step of 0
falling back to `event.button`, and an unrecognised button (a horizontal wheel
must not be read as "up").

**The honest limit:** these are Linux runs. A standard mouse wheel is exactly
10% per notch and verified. A Windows precision touchpad fires *more events
per gesture*, so zoom will feel faster there — that is pre-existing X zoom
behaviour which Y zoom now shares, and judging whether it needs damping takes
a real Windows machine. The zoom maths was deliberately not changed on
speculation.

### Tests

908, up from 851. The Y zoom set covers the toggle, the wheel in both
directions, cursor-anchored zooming, stacked mode, 2D (where the Y toggle
drives F1 and the X toggle still drives both, unchanged), survival across
load/remove/redraw/x-zoom/x-offset, the escape hatches, undo and coalescing,
session round-tripping, and the degenerate cases: zero-height windows,
inverted pairs, non-finite values, an empty canvas, 60 notches out and 200 in
without the axis reaching infinity or collapsing.

## [0.5.10] — 2026-08-25

### X offset: shift a spectrum along the ppm axis

The horizontal counterpart of the Y offset, per-trace and on the selected
spectrum. **Spectrum list → X offset**, in ppm. For aligning spectra that were
referenced slightly differently, and for skewing a stack into a cascade.

It follows the Y offset's hard-won rule exactly: **the offset is a pure
translation and never re-fits the frame.** Re-fitting the x limits so a
shifted trace stayed inside them would widen the view every time one spectrum
was nudged, making every *other* spectrum appear to slide and compress while
the user adjusted a single one — the same regression that was fixed once on
the y axis. Shift far enough and the trace runs off the edge rather than the
view chasing it. The control is bounded to half a spectrum width so that
cannot happen by accident.

Details worth knowing:

- **The raw data is never touched.** `drawn_ppm()` applies the shift at draw
  time, in one place, so the plot, the exports and the frame cannot disagree
  about where a trace is. `trace.ppm` remains the true chemical shift, and an
  unshifted trace gets the original array back with no copy — the common case
  does not pay for the feature.
- **The step and range come from the spectrum's own width.** A fixed range
  would be wrong in both directions: 100 ppm is absurd for a ¹H spectrum
  spanning 12, and far too small for ¹³C spanning 200.
- **Four decimals**, because a real referencing correction is routinely
  0.01–0.05 ppm and the Y offset's single decimal would round most of them to
  zero.
- Undo coalesces per-keystroke spin box edits into one step, as elsewhere.
- Saved in sessions. A session written before this release has no field, and
  absent is read as zero — the truthful reading of a file that carried no
  shift.
- **Clear X offsets** returns every trace to its true shift in one action,
  which is how it is needed: having aligned several spectra by eye, checking
  whether a difference is real means putting them all back at once.

### A shifted spectrum says so

This is the one place the X offset is deliberately *not* a mirror of the Y
offset. Moving a trace vertically changes nothing a reader would interpret.
Moving it horizontally moves it along the chemical shift axis, and chemical
shift is data — a shifted peak no longer reads at its true value.

So a non-zero shift is stated in two places: in the spectrum list while
working, and **in the on-plot label**, which is what ends up in the figure.
A trace shifted by a quarter of a ppm is drawn as `SampleB  [+0.250 ppm]`.
The marker disappears the moment the shift returns to zero.

This is a defensible default rather than an obviously correct one. If the
annotation is unwanted on a finished figure, say so and it can become a
preference — but silently shifting a chemical shift axis is not something the
software should do without the figure admitting it.

### Not changed, and worth a decision

Differences and sums still work from **unshifted** data. If two spectra are
aligned with an X offset and then subtracted, the subtraction uses their true
ppm axes, not the aligned ones. That is arguably the wrong behaviour — align
then subtract is a real workflow — but changing it silently alters the result
of an existing operation, so it is left alone pending a decision. Peak readout
likewise always reports true, unshifted ppm.

### Tests

851, up from 832. Nineteen cover the offset itself: that the frame does not
move, that the raw data is untouched, that a user-set zoom survives, that
non-finite values are refused, undo and coalescing, session round-tripping,
and that the label marker appears and disappears with the shift.

## [0.5.9] — 2026-08-25

### Contact address

`iwai@ligsciss.com` now appears in **Help → About**, as a clickable mailto
link (the dialog was switched to rich text for this — a plain-text address in
a dialog you cannot easily copy out of means retyping it by hand).

It is also in the **licence**, which mattered more than the About box. Section
2 previously read "To enquire about a commercial licence, contact the
copyright holder, H. Iw-ai" and gave no way to do so — the commercial route
had no entry point at all. Both `LICENSE` and the shipped
`helspin/resources/LICENSE.txt` were updated, and a test now asserts the two
stay byte-identical, since the packaged build shows the resources copy and a
silent divergence would leave users reading the stale one.

The address is defined once, as `helspin.CONTACT_EMAIL`, so About and the
licence cannot drift apart.

### Linux compatibility

The app already ran on Linux; this release is the result of auditing it
properly rather than assuming. Verified by launching against a real X11
display, not the offscreen platform the test suite uses.

**Symlinked data was invisible — the one finding that would have cost real
data.** All three directory walkers used `is_dir(follow_symlinks=False)`. A
data root holding links to the real instrument mounts —
`~/nmr/spect600 -> /mnt/raw/spect600`, an ordinary Linux and macOS
arrangement — reported *nothing* under them: no error, no dimmed row, just an
apparently empty share. The two walkers also disagreed with each other, one
following links and the other not, so the answer depended on which code path
asked.

Symlinks are now followed, with `(device, inode)` tracking so a link pointing
at an ancestor is not descended twice. Identity comes from the filesystem, not
from comparing resolved path strings: two paths can name one directory, and on
a network mount the resolved text can differ between runs. `scan_expnos` was
changed to match — otherwise a sample recognised *through* a linked expno
would have listed zero experiments, a row that opens onto nothing.

Six tests cover this: linked mount found, linked expno listed, ancestor loop
terminates without duplicates, two links to one directory yield one result,
broken link does not abort the scan, and the two walkers agree.

**Wayland dock icon.** A Wayland compositor ignores `setWindowIcon()` entirely
and takes the dock icon from an installed desktop entry, so the title bar was
correct while the dock showed a placeholder. Added
`_claim_linux_desktop_identity()` — the Linux counterpart to the Windows
`AppUserModelID` already handled — plus `packaging/helspin.desktop` carrying
`StartupWMClass`, which is what matches an already-running window back to the
entry rather than giving it a second, iconless dock item.

**`XDG_CACHE_HOME` is honoured.** Where `/home` is a slow NFS mount, this is
routinely redirected to local disk; ignoring it wrote the cache of a network
mount back onto the network, the one placement that defeats its purpose.
Relative values are ignored per the XDG spec. `HELSPIN_CACHE_DIR` still wins.

**Audited and found correct, no change needed:** QSettings paths, matplotlib
(uses `backend_qtagg`, never pyplot, so no backend selection to get wrong),
the monospace font fallback (`StyleHint.TypeWriter` resolves on a bare
distro), `Ctrl+` shortcuts (Qt maps these to Cmd on macOS automatically), and
the `os.name == "nt"` branch in `paths.py`. Bruker writes `acqus`, `pdata` and
`1r` in lowercase consistently, so exact-case matching is right on a
case-sensitive filesystem — INSTALL.md notes the one way this bites, data
copied from Windows by a tool that changed case.

### Fixed: image export under a dotted directory

`request_save_image` carefully used `Path(path).suffix`, with a comment
explaining why a manual split was wrong. Its sibling `save_image` then did
`path.rsplit(".", 1)[-1]` — the exact bug the comment warns about. Saving to
`/data/v1.2/figure` read `2/figure` as the image format and matplotlib
rejected it. Reachable by any direct caller; the dialog route was already
safe.

### Also found: a method that shadowed another

`SpectrumCanvas.set_label_offset` was defined twice. The second definition —
the live one, which sets `label_offset` and `label_pos` and emits
`tracesChanged` — silently replaced the first, whose `label_dx`/`label_dy`
fields therefore stayed at zero forever. No user-visible fault, because the
surviving implementation is the correct one, but anyone reading the first
definition would have been reading dead code.

The shadowed definition is removed. The two fields are kept, documented and
still added when drawing (they are zero, so this changes nothing): they appear
in the undo snapshot and in saved sessions, and removing them would stop an
older `.helspin` file restoring.

### INSTALL.md

A full Linux section: the `libxcb-cursor0` requirement and its per-distro
package names, `QT_DEBUG_PLUGINS=1` for diagnosing the next missing library by
name, venv and conda routes, Wayland desktop-entry installation, SMB and NFS
mount commands (read-only, since HelSpin never writes to the share), where
settings and cache live, and Linux-specific troubleshooting including the
`QT_QPA_PLATFORM=offscreen` trap that has cost this project debugging time
before.

### Discovery speed: back to the 0.5.8 cost, measured

Browsing speed is what this application is for, so the symlink change was
benchmarked against 0.5.8 rather than assumed free. It was not free, twice
over.

**One round trip per directory.** `DirEntry.stat()` is a real filesystem
round trip, unlike `is_dir()` and `is_symlink()`, which answer from the
directory listing already read. Loop protection called stat on every child
directory: on a synthetic 400-sample share that measured **448 extra stat
calls where 0.5.8 made none** — roughly a second over SMB, spent on nothing
for the overwhelming majority of shares, which contain no symlinks at all.

Only a symlink can create a cycle, so only a symlink now pays for a stat.
`is_symlink()` is free, so the check that decides costs nothing.

**One round trip per sample.** The first correction introduced a worse one:
de-duplicating *results* by resolved path meant a single link anywhere on a
share cost one resolve per sample found. Fixed by testing the link instead of
the results — a link whose target lies inside the root is not followed at all,
because everything under it is reachable by its real path anyway. That is also
what bounds a self-referential link, and it costs one resolve per link.

Measured, same 400-sample tree, discovery only:

| Share | 0.5.8 | first attempt | shipped |
|---|---|---|---|
| 400 samples, no symlinks | 0 | 448 | **0** |
| 395 samples + 5 symlinks | 0 | 405 | **11** |
| 400 symlinks (worst case) | 0 | 800 | 801 |

Directory listings are unchanged throughout at 498, so the walk itself costs
what it always did. The last row is a share made entirely of links, where each
one genuinely has to be resolved; the cost is proportional to links, which is
the most that can be said for it.

Two tests hold the line: a symlink-free tree must cost **exactly zero** stat
calls, and one link among twenty-one samples must cost at most three path
resolutions.

### macOS: verified unchanged, after fixing a regression found doing so

macOS is the primary platform, so the Linux work above was re-checked against
it rather than assumed safe. One serious regression turned up, introduced by
this release's own symlink change.

**Directory de-duplication would have emptied an SMB share.** Loop protection
was keyed on `(st_dev, st_ino)` for every directory. Several network
filesystems — some SMB/CIFS and FUSE mounts among them — report `st_ino` as 0
for *every* entry. Every directory on such a share therefore had the same
identity, so the walk kept the first sample and silently discarded the rest: a
share holding four hundred samples would have shown one. macOS reaches
spectrometer shares over SMB, so this was squarely aimed at the main platform.

Fixed by only trusting an identity the filesystem actually provides: a real
inode is used where there is one; where there is not, a symlink falls back to
its resolved path (enough to break a self-referential loop, which is the case
that must not run forever) and a real directory is not tracked at all. A tree
of real directories cannot contain a cycle, so nothing is lost by that. Two
tests now cover it, including a simulated inode-less share.

**`setDesktopFileName` is now guarded to Linux.** It was being called on every
platform. Qt almost certainly ignores it on macOS — but "almost certainly
ignored" is not a reason to alter application identity on the platform the
project is developed and mainly used on. A test asserts it is not called on
darwin or win32, and the mirror-image case (the Windows taskbar call running
on macOS) is asserted too.

**Confirmed unchanged on macOS:** the cache location, including with
`XDG_CACHE_HOME` set, which happens on a Mac with cross-platform dotfiles —
the XDG branch is behind a `linux` guard and macOS still resolves to
`~/.cache/helspin`. The `NoRole` fix that keeps "Quit" off the system app menu,
and the `raise_()`/`activateWindow()` pair that stops a Python-launched window
opening behind others, are both untouched. The About dialog's switch to rich
text uses `QMessageBox.about`, which renders markup on all platforms.

The honest limit: this was verified by reading the changed code paths,
simulating each platform branch, and testing on Linux. **No macOS machine was
available, so the Mac run is still yours to make.** The symlink change is the
one to watch, and reverting it is documented in HANDOFF.md.

### Removed: a second and third shadowed definition

The same fault as `set_label_offset`, found by re-running the linter after the
macOS pass: `load_slot_styles` and `save_slot_styles` were each defined twice
in `core/settings.py`, the second silently replacing the first. The dead
copies are removed; the live pair is untouched, so behaviour is identical.

Worth knowing for later: the surviving `save_slot_styles` is the *less*
defensive of the two. It writes `json.dumps(list(styles))` without coercing
the fields, where the dead copy coerced colour, style and width and returned
quietly on bad input. Callers only ever pass dicts built by the Preferences
dialog, and `load_slot_styles` validates on the way back in, so nothing is
broken — but it was not changed here, because tightening it is a behaviour
change and this release had enough of those.

### Removed: a residual employer identifier

A sweep for proprietary identifiers found one the earlier scrub missed: a
test fixture directory name in `test_browser_speed.py` that carried a
compound-code prefix. Renamed to `260728_SampleC_50uM`, matching the neutral
placeholders used everywhere else. The old name is deliberately not written
out here — recording it in the changelog would put it straight back into the
repository it was being removed from.

It was present in all six commits, so the **git history was rewritten** — a
file-level fix would have left it recoverable by anyone who cloned the
repository. Every object in the pack, reachable or not, was then scanned to
confirm it is gone. Commit hashes have therefore changed; tags were carried
over to the rewritten commits.

Everything else came back clean. Checked across all history: no occurrence of
the employer name in any form, no internal hostnames, UNC paths or mount
points, no real sample names, no usernames. Apparent matches in `logo.png`,
`icon.png` and `icon.ico` are byte sequences inside compressed pixel data, not
metadata — the images carry no text chunks at all. `Example Pharma Ltd` in the
licence tests is a deliberate placeholder. The remaining `ABC-124`, `IW`,
`Z:\nmr` and `D:\NMRdata` are illustrative placeholders in documentation and
TopSpin-identifier parsing tests, not real values.

### Speed: measured, not assumed

Following symlinks means asking the filesystem questions the old walker never
asked, and on a share every question is a network round trip. Measured against
0.5.8 on an identical 400-sample tree, counting round trips rather than
wall-clock time — local timings hide precisely the cost that matters remotely.

| | 0.5.8 | 0.5.9 |
|---|---|---|
| Directory reads, no symlinks | 498 | **498** |
| Extra stat calls, no symlinks | 0 | **0** |
| Root of 8 linked mounts | 2 reads, **0 samples found** | 498 reads, **400 samples found** |
| Extra stat calls, 8 links | — | **8** |

The ordinary case is **unchanged, exactly**: one directory read per directory
and not one stat more. The extra work is paid per *symlink*, not per
directory, so it scales with the handful of links a root actually has rather
than with the hundreds of directories under it. On a 3 ms link that is ~24 ms
added to a scan of roughly 1.5 s — under 2%, and only when links are present.

Two things make that possible and must not be undone:

- **Only symlinks are stated.** `is_symlink()` is free — it comes from the
  directory read — so the stat sits inside that branch and a link-free tree
  never reaches it.
- **The root is resolved once**, and a link pointing back inside it is not
  followed at all, since everything under it is reachable by its real path
  anyway. That single comparison replaces de-duplicating the *results*, which
  would have cost a resolve per sample found — 400 round trips on a
  400-sample share, the moment one link appeared anywhere.

Tree expansion (`scan_expnos`, which runs on every click) still costs two
directory reads per sample, unchanged.

Two tests now hold this in place: one asserts zero stat calls on a
symlink-free tree, the other that the count tracks the number of links rather
than the number of directories.

### Tests

832, up from 800.

## [0.5.8] — 2026-08-04

### Y offset is a translation again, not a rescale

0.5.7 fixed a trace sliding off-screen by re-fitting the frame whenever the
offset changed. That was the wrong fix and it caused a worse bug: recomputing
the frame from the lane positions rescaled the view, so moving one spectrum
made **every** spectrum appear to change size — the reported "reset all Y
scaling". Offset no longer touches the frame at all. It moves the selected
spectrum up or down within a fixed frame and changes nothing else: not the
scale, not the other spectra, not the view. The lane frame already reserves
room for the offset range the spin box allows, so a moved trace stays on the
canvas without any reframe. A test now pins that moving one offset leaves
every spectrum's apparent height and every other spectrum's position
unchanged.

### Larger icon

Cropped tighter to the mark so the sphere and wordmark fill the frame instead
of floating in white space.

### Tests

800 (was 799).

## [0.5.7] — 2026-08-04

### Y offset in stacked mode made spectra vanish

Two faults compounded. The offset spin step was **5% of the raw intensity
span** — about 1e9 for a 2e10 spectrum — so a single arrow click threw the
trace a billion units, and the range was effectively unbounded, which is how a
value like -34,517,863,967 (straight from the screenshots) got entered at all.
And in stacked mode the frame is built from the drawn lane positions, which
include each trace's offset, but the frame was only recomputed when the trace
*set* changed — so a nudged trace moved while its frame did not, and slid off
the canvas. The reported "peak disappeared".

Now: one click nudges by **2% of the spectrum's own height**, the offset is
capped at a few spectrum-heights (beyond which it only ejects the trace), and
an offset change in stacked mode re-fits the frame so the moved trace stays on
screen. Overlay is untouched — its frame ignores offset by design.

### Hot-cold no longer runs through white

The diverging ramp passed through near-white at its centre (`#F7F7F7` and
neighbours), which is invisible on the white plot background — so the middle
spectra of a series disappeared. The centre is now a visible teal→olive
transition; the ends stay blue and red.

### Greyscale palette leans on dashes

For black-and-white figures, the greyscale palette now cycles solid, dashed,
dotted and dash-dot so that traces are told apart by dash pattern — the only
thing that survives greyscale printing — rather than by near-identical greys.
The greys themselves were also spread wider in tone.

### New icon

The full HelSpin logo — sphere, spin ring, vector arrow and the HelSpin
wordmark — from the supplied artwork, as the app and taskbar icon, with a
matching multi-resolution ICO.

### Tests

799 (was 796).

## [0.5.6] — 2026-08-04

### Ten spectrum slots, not eight

Preferences now has ten colour/style/width rows and the palettes fill ten, so
up to ten overlaid spectra each get their own colour. The two extra default
colours (a grey and a deep teal) continue the colour-blind-safe set.

### Two ordered palettes: Rainbow and Hot-cold

The existing palettes are sets chosen so their members stay *distinguishable*
— the right thing for unrelated samples. These two are ordered ramps, for a
series where the colour should track the order:

- **Rainbow** — spectral red→violet, for a plain progression (a titration, a
  time course). Wrong for unrelated samples, since neighbours in the sequence
  land on adjacent hues.
- **Hot-cold** — a blue→white→red diverging ramp, for a series with a
  meaningful centre: difference spectra either side of zero, a variable swept
  above and below a midpoint. Blue and red read as the two directions, white
  as the middle. Not for unrelated samples — the pale central colours vanish
  on white.

### Default line style confirmed solid

A fresh configuration was already all solid, and now is across all ten slots.
Only the greyscale palette, chosen deliberately, introduces dashes — and Reset
puts every slot back to solid.

### New icon

The mark plus a **12Spin** wordmark set at 45°, white with a red outline, on
the navy field. Regenerated as both the PNG and the multi-resolution ICO.

### Tests

796 (was 792).

## [0.5.5] — 2026-08-04

### Windows installer scaffolding

Everything needed to build a one-click `setup.exe`, under `packaging/`:

- `helspin.spec` — PyInstaller, one-directory (see below), bundling the
  licence, notices and artwork at the path the licence dialog reads them from.
- `helspin.iss` — Inno Setup: a per-user install needing no administrator
  rights, a Start Menu entry, the licence shown and accepted before install,
  and an uninstaller.
- `build_installer.py` — runs both stages, taking the version from
  `pyproject.toml` so nothing drifts, and refusing to run if a tool is
  missing.
- `BUILD.md` — the guide, including the two non-negotiables.
- A multi-resolution `icon.ico` (16–256 px), so the taskbar and Explorer have
  a crisp size rather than a badly down-sampled 512.

The spec was dry-run to completion here: it resolves every import, bundles the
resources to `helspin/resources/`, and produces the collected app directory.
That validates the spec. **The actual Windows build must run on Windows** —
PyInstaller bundles the platform it runs on — so the produced `.exe` is
untested by me and you are its first runner.

Two things the guide is firm about, both already established in this project:

- **One-directory, never one-file.** Qt is LGPL and a recipient must be able
  to relink it; a one-file exe unpacks to a temp dir and cannot be. One-dir
  keeps every Qt DLL replaceable.
- **The installer is unsigned.** It works, but SmartScreen warns and managed
  machines block it — the same publisher rule that blocked `helspin-gui.exe`.
  Signing needs a certificate the project does not have yet, and the
  pip-install route stays the reliable path onto a managed machine until then.
  Don't buy a certificate until demand justifies it.

### Tests

792, unchanged — packaging adds no runtime code.

## [0.5.4] — 2026-08-04

### Proprietary identifiers removed from the source

A scan before preparing the repository for GitHub found real employer data in
docstrings, documentation and test fixtures: compound and target codes, a
spectrometer path, and the employer's name in a code comment. All replaced
with neutral equivalents of the same shape, so the examples still illustrate
what they were written to illustrate.

This mattered before publishing anywhere, and it is the kind of thing that is
invisible until someone looks for it — the codes had been copied into tests as
realistic-looking sample names months ago.

Two tests searched for text that no longer existed and were repaired rather
than deleted.

### Ready to push

`.gitignore` covers Python artefacts, environments, and — deliberately —
HelSpin's own runtime state (`index-*.json`, `licence.json`, `trial.json`,
`*.helspin`) and anything that looks like real spectra (`data/`, `nmr/`,
`*.fid`, `*.ser`, `1r`, `2rr`). Committing a colleague's dataset by accident
should require effort.

The delivered archive contains an initialised repository with one commit and
the tag `v0.5.4`, so publishing is three commands and no reconstruction.

### Tests

792, unchanged.

## [0.5.3] — 2026-08-04

### Preferences were only half-saved

Only the slot styles were persisted. Grid spacing, x decimals, label size,
opacity, cursor decimals and grid Y were applied to the canvas and **never
written anywhere**, so the dialog appeared to work and silently reverted on
the next launch. All of them are stored now and restored at start-up.

Values read back from settings are treated as untrusted input — a settings
file is user-editable and survives upgrades, so a bad entry falls back to the
default rather than reaching the canvas, and one bad field does not discard
the good ones.

### Choose a palette instead of eight colours

**Preferences → Palette**, with six published schemes:

| | |
|---|---|
| Okabe–Ito | the current default; the standard colour-blind-safe set |
| Tol bright | more saturated, holds up on a projector |
| Tol muted | lower chroma, easier as thin lines on white paper |
| High contrast | for projection and poor lighting |
| Matplotlib tab10 | familiar from most Python figures; **not** colour-blind safe |
| Print (greyscale) | for journals that print in black and white |

Published schemes rather than hand-picked colours, because each was designed
so its members stay distinguishable — the property that matters when four
spectra are overlaid and two nearly coincide. Five of the six are safe for the
common forms of colour blindness; tab10 is included because familiarity is
sometimes worth more, but that trade should be made knowingly.

Two details:

- **Applying is an explicit button press**, so opening the dropdown to read
  the names cannot overwrite colours already chosen by hand.
- **The greyscale palette also sets line styles.** In a black-and-white figure
  hue conveys nothing and the dash pattern is the only thing telling two
  spectra apart, so that palette is unusable without them. Every other palette
  leaves the styles alone.

The chosen palette is saved with the other preferences.

### Tests

792 (was 785), including that every palette offers eight distinct colours —
a repeat would make two spectra indistinguishable.

## [0.5.2] — 2026-08-04

### Attribution

Copyright and authorship are now stated where they need to be: the LICENSE
header, the NOTICE, the package metadata, and the About box — *Copyright ©
2026 H. Iw-ai. All rights reserved. Written and developed by H. Iw-ai.* The
licence's commercial-enquiry clause names the copyright holder, since a
licence nobody can address an enquiry to is not much use.

The About box also lost a claim that had been wrong for many versions: that
the build contained the browser only and the comparison canvas was not
implemented.

### Defaults confirmed

Grid off, labels on — both were already correct, and both now have tests, so
neither drifts. A grid is a reading aid the user asks for; spectrum names are
needed the moment there is more than one trace.

### Tests

785 (was 781), including that opacity applies to the spectra and not to the
labels.

## [0.5.1] — 2026-08-04

### The grid was half-drawn in 1D and absent in 2D

**1D** drew vertical rules only — `grid(False, axis="y")` was explicit, on the
reasoning that a horizontal grid cuts across a stacked plot and reads as part
of the data. That is true when stacked, and wrong in overlay, where the y axis
is a single shared intensity scale and a reader wants to measure against it.
Now: **both axes in overlay, x only when stacked**. Stacked is left alone
deliberately — every spectrum there has its own offset and scale, so a y value
means something different for each one, and ruling lines across them would
imply a shared scale that does not exist.

**2D** had no grid code at all, in either the overlay or the panel path, so
the toolbar toggle silently did nothing there. Both axes are chemical shifts
in 2D and reading a peak position off a contour map is exactly what a grid is
for, so both are drawn.

All three paths now share one `_apply_grid`, which is why the toggle could be
on with nothing on screen: there was no single place that answered "draw the
grid".

### Grid spacing for the vertical axis

**Preferences → Grid Y**, alongside the existing x spacing, 0 for automatic.
Separate values because in 2D the axes cover quite different ranges — 10 ppm
of proton against 150 of carbon — so one number cannot suit both. Saved with
the session.

### Licence file and trial expiry — recorded, not enforced

`helspin/core/licence.py` reads a licence file if present and otherwise starts
a **six-month trial**, dated from FIRST RUN rather than from the build, so a
copy installed a year late still gets a fair six months. The status shows at
the top of Help → Licence…

**Nothing enforces it.** No caller blocks a feature, refuses to start or nags,
and there is a test asserting that an expired trial does not prevent the
canvas being built — so enforcement cannot arrive by accident. Switching it on
later is then a decision rather than a scramble.

Two deliberate choices worth knowing:

- **A commercial licence file with no readable expiry falls back to the
  trial** rather than being treated as unlimited. That is the failure a typo
  would otherwise create silently.
- **`verify()` returns False and signatures are not trusted.** The file is
  plain JSON, so a user can edit the date — which is fine while nothing is
  enforced, and *not* fine the moment it is. If enforcement is switched on,
  the file must carry an Ed25519 signature and `verify` must check it,
  otherwise the whole mechanism is decoration. The `signature` field and
  `verified` flag exist now so adding that changes neither the file format nor
  any call site.

### Tests

781 (was 766), including an expired trial, a corrupt file, a missing expiry,
an unwritable config directory, and the grid on every path.

## [0.5.0] — 2026-08-04

Minor rather than patch: the licence changed, which is not a bug fix.

### Licence: free for academic use, commercial use by arrangement

The project previously declared **MIT**, which permits anyone — including a
company — to use, modify and sell it. That was never the intent, and the
window to change it is now: nothing has been published, so no copy exists in
the wild under the old terms. MIT cannot be retracted from copies already
distributed.

`LICENSE` is a plain-language, source-available licence: free for academic
research, teaching, personal use and 90-day evaluation; commercial use
requires a separate licence. It says explicitly that this is **not** an
open-source licence and asks that HelSpin not be described as one, since
restricting commercial use disqualifies it under the Open Source Definition.
A university group doing company-funded research is covered by the academic
grant — the test is who does the work, not who pays.

### Licence readable from inside the application

**Help → Licence…**, with a second tab for third-party notices. Two reasons:
a user cannot honour a condition they have never seen, and Qt's LGPL requires
its licence and the offer of source to travel with the binary — a packaged
build may have no visible LICENSE file at all, so a menu entry is how that
obligation is met.

The dialog reads the texts from the installed package rather than embedding
them, so what a user reads is byte-for-byte what was shipped. A missing file
falls back to a summary rather than failing to open.

`NOTICE` records every dependency's licence, including the parts that are
easy to miss: scipy's binary wheels bundle libgfortran (GPL v3 *with* the GCC
Runtime Library Exception) and libquadmath (LGPL v2.1). It also records the
build rule — one-directory, never one-file — that keeps Qt replaceable.

### Labels toggle

**Labels** in the toolbar, beside Grid, switches the on-plot spectrum names.
On by default, because an overlay of unlabelled traces is unreadable. Off for
a figure whose caption already names the spectra, and for a crowded 2D map
where the names sit over the data. Applies to the 2D overlay's corner labels
as well.

### Tests

766 (was 762).

## [0.4.17] — 2026-08-04

Documentation only, no code change.

Records the launch route for managed Windows machines, where policy blocks
unsigned executables from a user profile path. pip generates
`helspin-gui.exe` at install time, unsigned, in the environment's `Scripts`
folder — precisely what such a rule catches, which surfaces as "Access is
denied" when running it. `pythonw.exe` ships with conda and is signed, so
`pythonw -m helspin` runs the identical application through a permitted
launcher. Verified against an installed copy, `--check` and `--version`
included.

## [0.4.16] — 2026-08-04

### Undo appeared to do nothing — two separate faults

**A spin box emits `valueChanged` on every keystroke.** Typing `21.114` fired
five changes and pushed five snapshots, so one undo moved the scale from
21.114 to 21.11 — indistinguishable from undo doing nothing at all. Repeated
changes to the same property within a second are now folded into the snapshot
already taken, which is the state *before* the burst began, so one undo
reverts the whole edit. Applies to scale, offset, ppm range and wheel zoom, so
a zoom gesture of several notches is also one step.

**Opening a session left the previous history in place.** A second Ctrl+Z
after opening a file swapped the whole restored session out for whatever had
been on the canvas beforehand. Opening a session is a new document and now
starts with an empty history.

Both were reproduced before being fixed, and both have tests: typing five
values must produce one undo step, and an opened session must survive an undo.

### File before Edit

Menus appear in creation order and the Edit block had been inserted above the
File one. File-then-Edit is the order every desktop application uses, and
menus are found by position as much as by name.

### Shorter cursor readouts

Two decimals by default instead of four, and **configurable in Preferences**
(0–6). Four places filled the status bar and the plot margin for no extra
information — two is enough to place a peak.

The unit is dropped where it is redundant: the plot's crosshair labels sit
directly against an axis already labelled `ppm`, and the 2D status readout is
prefixed `F2`/`F1`, which already says these are chemical shifts. It is kept
in the 1D status readout, where the second number is an intensity and the pair
would otherwise be ambiguous.

### Tests

762 (was 759).

## [0.4.15] — 2026-08-04

### An empty data root now explains itself

A root containing nothing recognisable sat there refusing to expand, with no
message — indistinguishable from one still loading, or from a bug. It now says
what it looked for and how deep it went.

### Documented: how deep a data root is searched

There is no fixed depth, and the behaviour is now pinned by tests: a folder
counts as a sample when it holds at least one numbered experiment folder, and
discovery searches down until it finds them. Pointing at the share, at one
user's `nmr` folder, or at a single sample all work. Measured limits: **eight
folder levels** below the root (the cap exists so a mistaken root cannot walk
a whole disk) and **5000 samples** (the status bar reports truncation). Cost
scales with folders visited, not experiments. Written up in the README.

### Tests

759 (was 756), including samples planted at depths 1, 3, 8 and beyond the cap.

## [0.4.14] — 2026-08-04

### Windows taskbar icon

The icon was never removed — it ships in 0.4.11, 0.4.12 and 0.4.13 alike, and
the installed wheel in each contains the same 336 KB `resources/icon.png`.
What was missing is Windows-specific: without an explicit **AppUserModelID**,
Windows attributes the taskbar button to the host interpreter rather than to
the application. The window's own title-bar icon is correct, while the taskbar
and Alt-Tab show a generic Python icon and group HelSpin with any other Python
window — which reads as "the icon is gone".

The process now claims the identity `HelSpin.NMR.Viewer` before any window is
created. The ID is deliberately not version-stamped, so a pinned taskbar
shortcut survives an upgrade. No-op on macOS and Linux, and a failure is
ignored: a wrong icon is not worth refusing to start over.

### Tests

756 (was 755).

## [0.4.13] — 2026-08-04

### The crosshair now labels both axes

Corrects a misreading on my part in 0.4.12: the request was for the value on
the PLOT, beside the crosshair, not in the status bar.

The vertical line had carried its ppm value since the crosshair existed; the
horizontal one never had, so half the crosshair was decoration. The y value is
now drawn at the right-hand edge, tracking the horizontal line — a mirror of
the x label above the frame, pinned in axes coordinates on one axis and data
coordinates on the other.

In 2D both read as chemical shifts (`0.5963 ppm` above, `17.9706 ppm` at the
right), which matters most for the indirect dimension, since F1 is often the
one being read off. In 1D the second number is an intensity and is formatted
as one.

Two details that took a measurement rather than a guess:

- **A reserved right margin.** The label sits outside the axes, and
  `tight_layout` cannot know about an artist added after it runs — so the
  first version placed the label correctly and matplotlib then clipped it off
  at the figure edge. Verified against the renderer's window extent, and a
  test now asserts no crosshair label extends past the figure.
- **A translucent backing box**, so a long value or a narrow window leaves the
  number readable where it meets the frame.

### Tests

755 (was 751).

## [0.4.12] — 2026-08-04

### The 2D cursor readout only named one dimension

In 2D both numbers under the cursor are chemical shifts, but the second was
printed bare and formatted as if it were an intensity — so the F1 position was
on screen the whole time without saying what it was or carrying a unit. Now
reads `F2 2.9813 ppm    F1 18.7500 ppm`. The 1D readout is unchanged, where
the second number really is an intensity.

### Undo and redo

In the Edit menu, on **Ctrl+Z** and **Ctrl+Shift+Z** (with Ctrl+Y also
accepted). Both entries grey out when there is nothing to go back to, so the
menu states what is possible rather than offering a no-op.

Covers removing and clearing spectra, Subtract/Add, scale and offset changes,
Bottom All and To bottom, arrangement changes, and every zoom including the
wheel — so "unzoom" is Ctrl+Z.

Snapshots record the **view state**, not the data: trace objects are held by
reference and only their display fields are copied. The obvious alternative —
reusing `session_state()`/`restore_session()` — reloads every file from disk,
which would make undoing a scale change cost a round trip per spectrum on a
network share. Holding the removed Trace objects alive in the stack is also
what makes undoing a Remove instant and exact, data included; there is a test
asserting that an undo performs no reads at all. The stack is bounded at 40,
and any new action discards the redo path, since once history branches the old
forward path no longer describes anything reachable.

### Tests

751 (was 745).

## [0.4.11] — 2026-08-04

### Full did nothing in 2D

It reset `_ppm_range` only — and in 2D the view is driven by `_f1_range` and
`_f2_range`, which nothing cleared. So the button cleared a value nothing was
reading. All three are reset now, and the range boxes are told about it.

### Quit left the detached explorer open

Qt exits when the LAST window closes, so a detached explorer kept the process
alive with no main window left to quit from. Closing the main window now
re-attaches the explorer first and then closes: re-attaching rather than
hiding means the explorer's own close path runs as it always does, and the
widget cannot be left parented to a window that is going away.

### Application icon

The supplied artwork now ships inside the package and is set on the
application (Windows taskbar and Alt-Tab), the main window, and the detached
explorer. A missing resource costs the icon, not the application.

**The wordmark is not in the icon**, which is also the answer to the "(p)"
question. The icon is the mark alone — sphere, spin ring and vector arrow —
cropped square from the artwork above the lettering. Two reasons: at 16-32px,
where a window and taskbar icon actually live, a wordmark is illegible
whatever colour it is; and the lettering is 3D-rendered with bevels, shadows
and reflections, so deleting the parentheses and recolouring the "p" by
editing pixels would have left visible damage. Attempts at compositing a
replacement background are what the discarded intermediate versions showed.
The full artwork ships too, as `resources/logo.png`, for use where there is
room for it. If the wordmark is wanted without the parentheses, it is worth
re-rendering from whatever produced it rather than retouching the PNG.

### Tests

745 (was 742).

## [0.4.10] — 2026-08-04

### F1 top and bottom were the wrong way round

My fault in 0.4.9. Renaming the F1 boxes from "left/right" to "top/bottom" was
right, but the values stayed where they were — and F1 is drawn with the LOW
ppm value at the top (`set_ylim(high, low)`). So the box marked "top" held 35
while 35 sat along the bottom axis. The pair now reads down the plot: top box
= what is at the top. The accessor still hands the canvas `(high, low)`, which
is what `set_ylim` needs; only the box each value lands in moved.

### Zoom mode

A **Zoom** toggle sits next to the range boxes it drives. Off by default, so
the wheel keeps its existing meaning (scaling the selected spectrum). On:

- **the wheel zooms about the cursor** — the point under the pointer stays
  put, so a peak of interest does not walk off the edge and turn one gesture
  into three;
- **dragging draws a box** and zooms into it, in 1D and 2D alike;
- in 2D both axes zoom together, so F1 and F2 stay consistent;
- **the range boxes follow**, in both dimensions. A zoom done on the plot that
  did not reach the boxes would leave them showing a range that is no longer
  displayed, and the next Apply would jump the view back. Typing numbers still
  works exactly as before.

A toggle rather than a modifier key: scaling with the wheel and zooming with
the wheel are both wanted often, and holding a key while scrolling is awkward.
A drag below a minimum size is treated as a click, so a tremor cannot zoom to
a few points of noise with no obvious way back.

### Opacity in Preferences

0.05 to 1.00, applied to every line and contour. It matters most for the
superimposed 2D maps added in 0.4.9: opaque contours hide each other exactly
where they cross, which is where the comparison is being made. Clamped above
zero — a fully transparent spectrum is an invisible one with no clue why.

### Tests

742 (was 735).

## [0.4.9] — 2026-08-04

Three observations from the report, all three correct.

### Overlay and Stacked did the same thing in 2D

`_redraw_2d` ignored the arrangement setting entirely and always drew adjacent
panels, so there was **no way to superimpose two contour maps at all**. That is
the comparison that matters most in 2D: chemical-shift perturbation work — apo
against ligand-bound, exactly the pair in the report — is read by seeing how
far each peak *moved*, and that only shows when the maps share axes.

The code carried a docstring asserting that overlaying contour maps is
unreadable. It is not; it is standard practice, and the user was right.

- **Overlay** now superimposes every 2D map on one set of axes, each in its
  own colour, each named in the corner in that colour (superimposed maps have
  no panel titles to tell them apart).
- **Stacked** keeps the adjacent panels, which remain the right answer for
  maps too crowded to superimpose.
- A 1D trace still gets its own panel in either mode: it cannot share a
  vertical axis with a contour map, since one is intensity and the other ppm.

### F1 range was labelled "left" and "right"

F1 is the indirect dimension and is drawn vertically. Now "top" and "bottom",
reading top-down to match the plot.

### Scaling one stacked spectrum shrank all the others

Confirmed, and worse than described. The lane grid was recomputed from the
tallest scaled span on **every** redraw, so scaling one spectrum re-laid the
entire stack. Measured with three spectra, scaling the middle one:

| | neighbours' height |
|---|---|
| all at scale 1 | 29% of canvas |
| middle x5 | 8% |
| middle x20 | **2%** |

The grid is now remembered. Scaling a spectrum grows it within its lane and,
past a point, clips it at the canvas edge — which is what the report asked for
and what a stacked display is expected to do. Same measurement after the fix:
the neighbours stay at 29% and hold their baselines exactly, while the scaled
trace reaches 576% and truncates.

**Fit Y re-establishes the lane grid**, so there is a way back once the
heights no longer suit the layout. Bottom All and switching arrangement do the
same, since both are layout actions.

### Tests

734 (was 732).

## [0.4.8] — 2026-08-03

Windows 11 preparation. Two real bugs found by auditing the package for
Windows before writing install instructions, rather than after.

- **Exported figures could be written with no extension.** The export dialog
  checked for an existing extension with `path.rsplit("/", 1)[-1]`, but Qt
  returns NATIVE separators — so on Windows the entire path came back as the
  "filename", and a dot anywhere in it ("OneDrive - Company Corp", a versioned
  folder, a dotted user name) read as an extension already being present. Now
  uses `Path(path).suffix`, which is correct on both platforms.
- **Launching the app opened a console window behind it.** `[project.scripts]`
  produces a console entry point. Added `[project.gui-scripts]` with
  `helspin-gui`, which is linked against pythonw and opens no console. The
  console `helspin` is kept, because `--version` and `--check` need a terminal
  to print to. On macOS and Linux the two are equivalent.

Audited and found already correct: no POSIX-only calls anywhere in the
package; the index cache uses `%LOCALAPPDATA%\HelSpin\cache` on Windows;
`domain/paths.py` already recognises both drive-letter and UNC forms; cache
writes go through a pid-stamped temporary plus `os.replace`, which is atomic
on Windows too.

**Still not done:** there is no standalone installer or bundled `.exe`. Windows
runs from a Python environment, as documented in the README.

### Tests

732.

## [0.4.7] — 2026-08-03

### Vertical scale is decided by what is on screen

The follow-up screenshot showed the surviving spectrum flattened into a line
along the top of the plot. That is a second fault, independent of the stacked
framing fixed in 0.4.6, and it explains a lot of what came before it.

Every vertical calculation measured the **whole** spectrum. A 19F spectrum
runs from -29 to -180 ppm and is routinely examined over a 10 ppm slice, so a
strong peak a hundred ppm outside the view was setting the frame height, the
stack lane height, and the Fit Y result. Measured on a synthetic case matching
the report — a 4e12 peak at -60 ppm, viewing -120 to -130 — the data actually
being looked at occupied **0.9% of the canvas**.

Everything that decides a vertical extent now measures only the visible ppm
window: the overlay frame, the stacked frame, the stack lane height, the
bottoming floor (already done in 0.4.4, now sharing one helper), and
`fit_to_drawn`. Same case after the fix: **89%** of the canvas in overlay,
and ~93% of its own lane in a three-way stack.

Changing the horizontal window now also refits the vertical one, since one is
derived from the other. Zooming into a quiet region used to keep the scale set
by the peaks outside it, which is the same flat line by another route.

### Also

`full_range()` refits vertically too, for the same reason.

### Tests

731 (was 726). The reported sequence end to end — Bottom All in overlay, then
switch to Stacked, with an out-of-view peak present — asserting that neither
spectrum vanishes and neither is squashed flat; plus lane sizing, zoom
refitting, and Fit Y respecting the window.

## [0.4.6] — 2026-08-03

### Stacked mode lost a spectrum

Switching to Stacked made one spectrum vanish. The stacked frame was built
from **raw** data extents plus a **scaled** stack step, and ignored `y_offset`
entirely — so the frame and the traces ended up on different scales. Measured
with the reported values (y_scale 21, y_offset −2.04e12): the frame came out
as −1.9e11 … 2.5e12 while the lower trace was drawn at −2.04e12 … 7.1e10,
entirely below it.

Stacked framing now uses the **drawn** positions — scale, offset and stack
step together — so a lane cannot fall outside the frame. That is the contract
of stacked mode: N spectra, N lanes, all of them on the canvas.

### "Bottom" in a stack means the bottom of that spectrum's lane

With the frame coherent, `y_offset = anchor − floor` places each trace on the
floor of its own lane, because the drawing already adds the stack step for its
position. No special case, and adding one would double-count the step.
Measured across 2, 3 and 4 spectra:

| spectra | baselines (fraction of canvas height) |
|---|---|
| 2 | 5%, 51% |
| 3 | 5%, 36%, 66% |
| 4 | 5%, 28%, 51%, 73% |

Evenly spaced, the second of two in the middle, and repeating Bottom All does
not move anything.

### Two more disappearing-spectrum paths, found while testing

- **Scaling a trace in stacked mode** could push it off the canvas. The lane
  height is the tallest scaled span, so scaling changes the layout itself, not
  just one trace inside a fixed frame — the frame now follows.
- **Switching back to Overlay** after bottoming a stack hid everything: the
  offsets that suit a stack are large, and the overlay frame is built from raw
  data and ignores offsets by design. Changing arrangement now frames what was
  actually drawn.

### Removed: Match NS·RG

Removed at the user's request, and fairly. In the reported case both spectra
were the same experiment from the same series, so NS and RG matched, the
factor was 1.0, and the button appeared to do nothing — while silently
overwriting the manual `y_scale` that had been dialled in. A correction that
usually does nothing and occasionally undoes your work is not worth a toolbar
slot.

What is kept is the part that answers the question without acting on it: **NS
and RG still travel with each spectrum and appear in the list tooltip**, so
when two spectra differ wildly in height the reason is visible. If it is ever
wanted back, the useful form is multiplying the existing scale rather than
replacing it, and only when the values actually differ.

### Tests

726. Stacked lanes across 2/3/4 spectra, everything staying on canvas through
switch → bottom → re-bottom → scale → switch back.

## [0.4.5] — 2026-08-03

"Two different 1D spectra have a large difference in scaling." Checked, and
the honest answer is in two parts.

### The display is not lying to you

Bruker stores processed data as integers with a separate exponent, `NC_proc`,
and forgetting it is the classic source of spurious factors of 2^n. Verified
directly: two datasets holding the same true intensity, stored with `NC_proc`
0 and 8, load at a ratio of **1.000**. That path is correct.

### The difference is real, and HelSpin gave you no way to remove it

Bruker intensities scale linearly with the number of scans and the receiver
gain. NS 16 / RG 101 against NS 512 / RG 2050 is a factor of **~640** before
any chemistry is involved, so comparing the raw numbers compares the
acquisition rather than the sample.

`domain/overlay.py` has had `acquisition_scale()` since 0.1, with a docstring
saying in as many words that raw comparison between two spectra is meaningless
without it — **and nothing ever called it**. The reader parsed NS and RG,
stored them on `Spectrum1D`, and then dropped them at the worker boundary,
because the load signal carried only path, ppm, intensity and label. The
values existed at every stage except the one that could use them.

Now:

- **NS and RG cross the boundary with the data** and live on the trace, and
  they survive a session round trip.
- **"Match NS·RG" in the toolbar** scales every 1D trace by 1/(NS × RG),
  expressed relative to the first trace so it keeps a scale of 1.0 and the
  numbers in the panel stay readable. It works through the ordinary `y_scale`,
  so the correction is visible and editable rather than a hidden adjustment,
  and it finishes with a fit so the result is on screen.
- **A spectrum with no NS/RG recorded is named, not guessed.** Giving it a
  factor of 1 would place it on a scale it is not on — precisely the failure
  the action exists to prevent.
- **The list tooltip shows NS and RG**, so when two spectra differ wildly in
  height the reason is visible instead of mysterious.

One caveat worth knowing: if a dataset's `procs` cannot be parsed, nmrglue
warns and returns *unscaled* data — a silent factor of 2^NC_proc, commonly
256×. That warning currently goes nowhere a user would see it.

### Tests

725 (was 719): the parameters surviving the load and the session, the ~640×
case being corrected exactly, the first trace staying at 1.0, and a spectrum
without parameters being left alone and reported.

## [0.4.4] — 2026-08-03

"To bottom" / "Bottom All" misplaced spectra and could push them off the
canvas. Three separate faults, all of which bite hardest on exactly the data
in the report: 19F spectra with intensities around 1e12, a scale of 28 from
"Same noise", and a narrow window (-120 to -130 ppm) inside a very wide sweep
(-29 to -180 ppm).

### The offset control could not represent the value it was showing

`Y offset` was a spin box limited to ±1e12. Intensities of 1e11–1e12 are
ordinary, so the offset separating two such spectra is easily larger — and a
spin box does not refuse an out-of-range value, it silently **displays the
clamped one**. A trace positioned at 3.4e12 read `1000000000000.0`, which is
exactly the round number in the report. One touch of the control would then
have applied that wrong number and thrown the spectrum across the canvas. The
range is now sized from the data (and never below ±1e12). The `Y scale` box
was capped at 1e6 against a canvas limit of 1e9, with the same display
problem; both now match the canvas.

### The baseline was taken from data that is not on screen

`move_to_bottom` used `nanmin` of the **whole** spectrum. A 19F spectrum shown
from -120 to -130 ppm can span -29 to -180 ppm in full, and the global minimum
may be an artefact hundreds of ppm outside the window — so the trace was
aligned to a baseline nobody could see and the visible part landed somewhere
arbitrary. It now uses the lowest point within the visible ppm window, with
`y_scale` applied, because that is what is actually drawn.

### Aligning them one at a time made them disagree

`move_all_to_bottom` looped over `move_to_bottom`, which redrew and refitted
the frame between traces — so each spectrum was placed against a frame the
previous one had just moved, and the offsets came out different. Worse, the
anchor was the *current axis* floor, so pressing "To bottom" twice walked the
spectrum down the canvas one click at a time. The anchor is now taken from the
raw-data frame, which does not move when offsets change: one anchor, computed
once, applied to every trace, then a single redraw. Repeatable and idempotent.

### And the result is now visible

A trace scaled up by 28x extends far beyond the raw envelope the frame is
derived from, so it landed correctly and was still off-screen. Bottoming now
finishes with `fit_to_drawn()`, framing what is actually plotted.

### Tests

719 (was 713), covering all four: the common baseline across different
scales, the scaled trace staying inside the canvas, idempotency under repeated
presses, the out-of-window artefact being ignored, and the offset control
showing a 3.4e12 offset intact.

## [0.4.3] — 2026-08-03

"I still do not understand why some spectra cannot be shown." Fair — and while
investigating, the dimming turned out to be wrong as often as it was right.

### The check was concluding "no data" from three situations that are not that

- **A spectrum in a non-default procno was missed.** If `pdata/1` existed and
  held no `1r`/`2rr`, the search stopped there. Bruker routinely puts the
  result elsewhere: an STD difference (`stddiffesgp`) writes on-resonance,
  off-resonance and the difference into *separate* procnos, and `pdata/1` can
  hold parameters and nothing plottable. Those datasets — very likely the
  dimmed `stddiffesgp.3` rows in the report — were marked unusable while their
  spectra sat in `pdata/2` or `pdata/3`. Every procno is checked now. Found by
  the new `--check` command on its first run.
- **"Could not read" was recorded as "nothing there".** An `OSError` from a
  share hiccup or a permissions quirk returned `False` and was **cached**, so
  one momentary glitch greyed a good dataset out for that session and every
  session after. The answer is now tri-state — True / False / **None for
  "could not tell"** — and only a definite answer is stored.
- **Refresh never re-checked.** Processing an experiment writes inside
  `<expno>/pdata`, which does not change the *sample* directory's mtime, so
  nothing would ever revisit the verdict. A dataset processed in TopSpin after
  HelSpin first looked stayed marked "no data" for ever, and Refresh — the one
  thing you would try — appeared to do nothing. Refresh now clears it.

### Dimming warns, it no longer blocks

A dimmed row is **draggable again**. Given the three failure modes above, a
wrong guess should not turn into "this file cannot be opened at all". The drop
attempt is the final word and reports the real error; the dimming is advice.

### It now says why

- The tooltip names **what was actually found**, e.g. *"no 1r or 2rr in any
  procno (checked: 1, 2; pdata/1 holds: procs, outd, title)"*, or *"no pdata
  directory — acquired but never processed"*.
- **Selecting a row puts that reason in the status bar**, so it takes a click
  rather than knowing to hover.
- **`helspin --check <sample-or-experiment>`** prints a per-experiment report
  from the shell — OK / NO / ?? plus the reason — without opening a window.
  Run it on a sample whose rows look wrong and it will say exactly what is on
  disk, rather than what HelSpin concluded.

### Tests

713 (was 707). The non-default-procno case, the unreadable-pdata case, the
refresh-re-checks case, and the `--check` report.

## [0.4.2] — 2026-08-03

### Sessions keep their difference spectra

Saving a session and reopening it silently threw away every subtracted (and
summed) spectrum. `restore_session` skipped any trace marked `is_difference`,
because a difference has no file behind it — its `path` is synthetic
(`<a>::-::<b>`) — and there was nothing to re-read.

The session format already stores paths rather than arrays, on the grounds
that the data is on disk and re-reading keeps a saved view honest if the
processing is redone. A difference now follows the same principle one level
up: what is stored is the **recipe** — the two source paths, the operator, and
the y-scales the sources carried when the operation was performed — and
restore re-derives the trace from it.

Details that matter:

- **The saved scales are used, not the current ones.** The arrays on screen
  were computed with the scaling in force when Subtract was pressed, and
  changing a source's scale afterwards does not retroactively change the
  difference. Re-deriving with whatever the sources happen to be scaled to at
  load time would quietly produce a different spectrum from the one that was
  saved. Verified byte-identical against the original arrays.
- **Order is preserved.** Restore fills one slot per saved entry and compacts
  afterwards, rather than appending as it goes. "Bottom All" reorders traces,
  so a difference is not necessarily below its sources.
- **A difference whose sources are missing is reported, not invented.** It
  appears in the "could not be reloaded" list alongside missing files.
- **Sessions written by 0.4.1 and earlier still load.** Their derived entries
  carry no recipe, so those traces are reported as unrecoverable while the
  rest of the session restores normally.
- The interpolation maths moved into one module-level `combine_arrays()` used
  by both Subtract/Add and the restore path, so a re-derived difference cannot
  drift from the one that was saved.

Also removed a duplicated block of five fields in the `Trace` dataclass
(`pulse_program`, `nucleus`, `label_offset`, `label_base_pos`,
`is_difference` were each declared twice) — harmless, but the kind of thing
that makes the next edit land in the wrong copy.

### Tests

707 (was 703), including a byte-identical round trip, the ordering case, the
saved-scales case, the missing-sources case, and the old-format case.

## [0.4.1] — 2026-08-03

Five issues reported against 0.4.0. Four were real bugs; one ("could load 3
spectra but not more") was a genuine failure that the UI threw away.

### Failures were invisible, which made everything look like a different bug

The position readout under the cursor called `statusBar().showMessage()` — the
**same slot every warning uses** — on every mouse movement over the plot. So
"Could not load …", "Canvas is in 1D mode, clear it first" and every other
explanation survived for as long as it took to move the mouse, usually
milliseconds. With a clean terminal and a wiped status bar, a refused or
failed drop was indistinguishable from a drag that never registered. The
readout now has its own permanent widget on the right of the status bar, and
warnings stay up for 15 seconds.

**There is no limit on how many spectra can be loaded** — tested with ten
separate drops, plus remove/re-drop/clear cycles. What stopped at three were
loads that failed and could not say so.

### An unprocessed experiment looked exactly like a usable one

The index treated "the `pdata` directory exists" as "there is a spectrum
here". An experiment that was acquired but never processed has a `pdata/1`
full of parameter files and no `1r`, so it was listed as droppable and then
failed on drop. The index now records whether a procno really holds `1r`/
`2rr` — checked in the background pass, so nothing the user waits for gets
slower — and such rows are **dimmed, non-draggable, and explain themselves in
a tooltip** rather than being silently omitted. A drop that fails anyway now
marks the row it came from, greyed out with the reason.

### Also fixed

- **Contour controls (Contours / Factor / Base σ) showed in 1D.**
  `set_mode()` had the logic but was only reached through the canvas's
  `modeChanged` signal, which fires on a *change* — so at start-up, in 1D,
  nothing had ever called it. The panel now starts in 1D on its own.
- **A failed load leaked its pending metadata.** The entry keyed on that path
  was never cleared, so a later successful load of the same dataset picked up
  the PULPROG/nucleus stashed by the attempt that failed.
- **Start-up was dominated by imports, not indexing.** `nmrglue` was imported
  at module level and costs ~0.8 s (it pulls in scipy) — and nothing on the
  start-up path needs it any more, since browser rows are filled by the
  stdlib-only `read_acqus_fast`. Made lazy: **app import 1428 ms → 574 ms**,
  with neither nmrglue nor scipy loaded until a spectrum is actually read.
  (The test suite got 30% faster as a side effect.)

### Tests

703 (was 692). `tests/test_reported_issues_040.py` covers all five reports;
two of the bugs above were found by those tests rather than by inspection.

## [0.4.0] — 2026-08-03

Browsing rework. 0.3.0 was reported as unusable on a real network share: the
tree took minutes to show anything, samples could not be opened at all, and
rows could not be dragged. Those were four separate faults, and all four are
fixed here.

### The four faults

**1. Nothing appeared for minutes.** `build_index()` walked into every
experiment directory of every sample before a single row could be drawn:
measured at 1808 filesystem operations for 120 samples / 1440 experiments,
i.e. roughly one round trip per experiment. Scaled to a real root (400
samples, 8000 experiments) that is ~9600 round trips — three minutes at 20 ms
of share latency, nearly eight at 50 ms — with a blank tree throughout. If the
app was closed before it finished, nothing was cached and the next launch
started over.

Indexing is now three tiers, cheapest first, each cached independently:

* **discovery** stops at the first integer-named child, so it costs one
  listing per DIRECTORY VISITED and nothing per experiment — 128 operations
  where the old build took 1808, a 14x reduction — and it *streams*, so rows
  appear while the walk is still running instead of after it;
* **detail** (a sample's experiments) is read when a sample is opened, and
  records every interesting filename from the one listing it already pays for;
* **metadata** (PULPROG/nucleus/date) is read once per experiment in the
  background and cached, so a second session needs no reads at all.

Projected time to the first visible row on a 400-sample root: 184s → 16s at
20 ms latency, 460s → 40s at 50 ms. Opening a sample whose detail is cached
now costs **zero** filesystem access.

**2. A filtered sample could not be opened.** With text in the filter box, the
proxy accepted a matching sample row and then tested each experiment row
against the same text — "2607" is not in "1", "11" or "21" — so every child
was filtered out, the expander arrow vanished, and the row collapsed. This is
what "it does not open at all" was. An experiment under a sample that matched
BY NAME is now always shown; a PULPROG query still narrows within a sample.

**3. Rows could not be dragged until their metadata read returned.**
`mimeData()` skipped any row whose probe had not completed, so the drag
payload was empty and the drag silently did nothing — on a share, for as long
as the read took. The payload never needed the probe: the index already knows
which raw files each experiment has, and `fid` vs `ser`+`acqu2s` is the
dimensionality. Rows are draggable the moment they appear. A processed-only
dataset (no raw data, so nothing structural to go on) reports dimensionality
0 and the canvas settles it when it loads, via the new `read_auto`.

**4. Metadata reads queued ahead of the spectrum being dropped.** Every row
cost nine round trips — re-confirming the directory is an expno, reading
acqus, up to four stats for dimensionality, and a title file no column
displays — and all of it went on `QThreadPool.globalInstance()`, the same
queue the canvas loads dropped spectra from. A drop could sit behind hundreds
of directory listings. Now: `probe_row()` costs **one** read (asserted by
test), acqus is parsed for the dozen keys a row needs rather than all ~415
(3.1 ms → 0.38 ms per file), and there are three separate queues — interactive
work, background indexing, and the canvas's own global pool.

### Also fixed

- **Double free on shutdown (present in 0.3.0).** Qt deletes a `QRunnable` as
  soon as `run()` returns, while the browser and the canvas both kept Python
  references to in-flight tasks. Dropping those references freed the C++
  object a second time: a segfault with no Python traceback, arriving whenever
  a close raced real work. Every task now sets `setAutoDelete(False)`.
- **Workers outliving the objects they read.** Nothing was stopping background
  work at teardown, so the collector could free Node objects while a pool
  thread was still walking their paths. Populators are now held strongly until
  shut down, shutdown drains the pools, and the browser and main window both
  shut down on close.
- **`parent()` reported row 0 for every data root**, because a root node has
  no parent Node and its `row` property answers 0 whatever its real position
  is. With two roots configured the proxy mapped the second root's children
  onto the first.
- **`applyChildren` announced a row insert even when there were none**
  (`beginInsertRows(idx, 0, max(len-1, 0))`), leaving the view's row count one
  ahead of the model's for every empty sample.
- **`Node.__eq__` recursed without bound.** The generated dataclass equality
  compared `parent` and `children`, which are cyclic; two nodes with the same
  path recursed until the stack ran out. Reachable by adding the same data
  root twice. Nodes now compare by identity, which is also what makes
  `children.index(node)` a pointer comparison.
- **Refreshing a data root froze the GUI** for the length of a full re-walk.
  Refresh is asynchronous now, and still merges in place, so expansion state
  and already-read metadata survive.
- Non-integer NS/RG values (`NS= 16.0`) no longer raise from `int()`.
- The index cache uses `%LOCALAPPDATA%` on Windows rather than a dot-directory
  that roaming profiles would copy around; temp files carry the pid so two
  HelSpin windows on one root cannot interleave a write.

### New

- **Background indexing.** Once a root's samples are listed, its experiment
  lists and metadata are read quietly on a low-priority pool and cached. This
  is what makes the second look instant, and it is also what lets the PULPROG
  filter reach samples that were never expanded — the limitation 0.3.0
  documented as a follow-up.
- **Progress in the status bar** while discovering and indexing. Silence for
  two minutes is indistinguishable from a hang.
- **Visible rows are read first.** Scrolling schedules metadata reads for
  what is on screen plus a screenful below, so the rows being looked at do not
  queue behind rows that are not.
- **Staleness is checked in the background** — one stat per indexed sample,
  once per root per session — so an experiment that finishes while HelSpin is
  open appears without pressing Refresh.

### Tests

692 (was 674). New `tests/test_browser_speed.py` asserts round-trip COUNTS
rather than wall-clock times: a timing assertion on a build machine says
nothing about a share, but the number of round trips is exactly what the
latency multiplies.

## [0.3.0] — 2026-08-02

Minor bump: how the browser reads a data root has been redesigned.

### Fixed
- **Experiments never appeared under a sample.** Opening a sample listed its
  directory and then made two more calls per experiment to decide whether it
  had processed data. On a share that is slow enough to look broken.
- **Only part of a data root was listed**, and what appeared did not match the
  directory on disk.

### Added: a persistent index
Both problems had the same root cause -- browsing lazily, one directory
listing per expansion, with every call a network round trip. That cost is now
paid **once**, by a single bulk walk, and kept:

- one `os.scandir` per directory, never a `stat` per file (DirEntry already
  carries the type flag from the directory read);
- one listing per experiment, from which `acqus` and `pdata` presence are both
  read, instead of a separate call for each;
- the result written to a JSON cache keyed by the root's path, so every later
  open is a local file read rather than a network walk.

Measured on a simulated share at 2 ms per call, 90 samples / 620 experiments:

| | time |
|---|---|
| first build (walks the share, then caches) | 1.9 s |
| every later open, from cache | **6 ms** |
| expanding a sample | **5 ms** |

Staleness is checked with one `stat` per sample rather than a re-walk, and
Refresh always rebuilds. A cache that is corrupt, truncated or from an older
format is ignored and rebuilt rather than causing a failure. Writes go through
a temporary file, so an interrupted write cannot leave an unreadable cache.

A sample added after the index was built still opens: it is read directly
rather than showing as empty.

### Notes
- The cache lives in `~/.cache/helspin` (override with `HELSPIN_CACHE_DIR`).
- Experiments with no `pdata` are not listed, since only processed data can be
  displayed.

## [0.2.1] — 2026-08-02

### Fixed
- **Most samples were invisible.** The browser listed samples by enumerating
  every EXPNO and taking their parent directories, and that scan stopped after
  200 expnos. With 8 experiments per sample, a data root holding 400 samples
  showed **25**. Measured, not guessed: a synthetic 400-sample root listed 25.

  Sample discovery is now its own scan. A directory containing any
  integer-named subdirectory IS a sample, so the walk stops at the first one
  and never descends into it. The limit is on SAMPLES (5000, generous) and
  when it is hit the tree reports truncation rather than quietly showing part
  of the data. Same root now lists all 400.

- **A data root could not be removed.** Right-click a data root -> "Remove
  data root". It removes the configured entry only, never any files, and the
  change is saved so it does not return on the next run.

### Performance
The old route needed two stat calls per experiment to answer a question about
directories. `os.scandir` carries the directory-type flag from the single
directory read, so no extra stat is needed, and identifying a sample exits at
its first experiment instead of enumerating all of them.

Measured on a simulated share at 2 ms per filesystem call, 120 samples x 8
experiments: **477 calls -> 122 calls**. Note the old figure covers only the
25 samples it managed to reach before its cap; scanning the whole root the old
way would have taken roughly 2000 calls, so the real-world difference on a
large root is far larger than the raw ratio suggests. Whether each experiment
is usable is still settled on expansion, where the cost is paid only for what
you actually open.

## [0.2.0] — 2026-08-02

Minor bump: saving and restoring a working view is a substantial feature.

### Added
- **Save / Open Session** (File menu, Ctrl+S / Ctrl+O) writing a `.helspin`
  file that restores the whole view: which spectra are loaded, their scales,
  offsets, colours, line styles, visibility, dragged names, arrangement, ppm
  and F1/F2 ranges, grid, axis decimals and contour settings.

  Spectra are stored as PATHS, not as copied arrays: the data already exists
  on disk, the arrays are large, and re-reading keeps a saved session honest
  if the processing is later redone. Files that cannot be re-read are listed
  in a warning rather than silently dropped -- a session that quietly loses
  half its spectra is worse than one that says so. Derived spectra
  (differences and sums) are skipped on restore, since their path is
  synthetic; recreate them with Subtract / Add.

  Y limits are deliberately NOT restored: they are derived from the data and a
  saved pair could be stale after reprocessing.

- **Adjustable 2D contour settings**, per spectrum in the panel and applicable
  to all at once:
  - **Contours** -- how many levels to draw.
  - **Factor** -- the multiplication ratio between successive levels. Values
    of 1 or below are refused, as they would repeat the same level forever.
  - **Base sigma** -- the lowest contour as a multiple of the noise estimate.
    Below about 3 the plot fills with noise contours.

  The controls are hidden in 1D, where they mean nothing, and colours remain
  per-spectrum through the existing Colour button and Preferences.

## [0.1.5] — 2026-08-02

### Fixed
- **Preferences for ppm decimals, grid spacing and name size did nothing.**
  The dialog collected all three and the handler never applied them -- an
  earlier edit that was supposed to add those calls silently failed to match
  and was never verified. All three are applied now, and survive later
  redraws.
- **Panel buttons were truncated** to "iubtrac" / "temove". Five buttons never
  fit one row in a side panel; they are now a 2-column grid, each showing its
  full label at any sensible width.

### Changed
- **Range bar reordered**: Full first, then the left and right ppm boxes, then
  Apply.
- **Recent ranges read low to high** ("0 -> 10 ppm"). The remembered list is a
  description of a range, so it is written from the smaller number to the
  larger; the two boxes keep the axis order (left box = higher ppm) because
  they map onto the plot's edges.
- **Clear is bold** and carries a tooltip, since it discards every loaded
  spectrum and should not look like the adjustments beside it.

### Added
- About now credits: written and developed by H.Iw-ai.

## [0.1.4] — 2026-08-02

### Fixed
- **Subtract stopped working (regression from 0.1.2).** Selecting a spectrum
  called `select_trace`, which emitted `tracesChanged`, which rebuilt the
  spectra list -- and the rebuild wiped the selection. So picking a second
  spectrum silently deselected the first and Subtract never saw two. Two
  changes: `select_trace` no longer emits `tracesChanged` (it only changes a
  highlight), and a rebuild now restores the whole selection rather than just
  the current row.
- **Selecting the wrong number of spectra said nothing**, which looked like a
  broken button. It now explains what is needed, including that Ctrl-click
  (Cmd-click on macOS) adds to a selection.
- **ppm range still read as reversed.** The root cause was that different
  parts used different orders: the plot descended, the boxes kept whatever was
  typed, and the recent list showed ascending. Now ONE convention throughout,
  the NMR one -- left box is the left edge of the plot and therefore the
  HIGHER ppm; boxes normalise on Apply; the recent list shows "12.00 -> 1.00
  ppm"; `set_range` normalises too. Either typing order is still accepted.

### Added
- **Add spectra**, alongside Subtract, sharing exactly the same machinery:
  interpolation onto a common ppm axis, y-scale applied first, same
  validation. Labelled with a delta so a derived spectrum is unmistakable.
- **Real 2D panel controls.** In 2D the bottom bar gains an independent F1
  range and the main pair becomes F2, both seeded from the data and both
  normalised to descending. The F1 controls are hidden in 1D, where the
  indirect dimension is meaningless.

## [0.1.3] — 2026-08-02

### Fixed
- **Dropping a 2D spectrum crashed** with "zero-size array to reduction
  operation fmax which has no identity". 2D traces keep EMPTY ppm/intensity
  arrays -- their data lives in matrix/ppm_f1/ppm_f2 -- and several 1D-only
  routines called `np.nanmax` on them regardless. Introduced with the 2D work
  in 0.1.0 and present in 0.1.1 and 0.1.2.

  Rather than patch the one reported traceback, every method that touches
  1D data was audited. Four had the same latent crash: `ppm_bounds`,
  `autoscale_traces`, `move_to_bottom` and `normalise_to_noise`. All now go
  through a single `_visible_1d()` guard that excludes 2D and empty traces,
  so the class of bug is closed rather than one instance of it.

### Tests
- Regression coverage for every affected path with only 2D loaded, with a
  hidden 2D trace alongside visible 1D data, and on an empty canvas.
- 633 tests.

## [0.1.2] — 2026-08-02

### Fixed
- **Recent ranges read backwards.** The stored pair is (high, low) because
  that is the order the descending ppm axis needs, but the list displayed that
  order literally, so "1 to 12 ppm" came back as "12.00 – 1.00". Entries are
  now shown low-to-high, the way a range is read aloud, while the plot keeps
  the NMR convention of high ppm on the left.
- **Spectrum names could not be moved.** Dragging alone was unreliable,
  particularly for a name sitting underneath a trace.

### Added
- **Explicit legend offset per spectrum** (Name x / y in the spectra panel).
  Reproducible, reaches names that are awkward to grab, clamped inside the
  plot, and preserved when the spectrum is rescaled. Dragging still works.
- **Pulse programme in the on-plot name** — two experiments on the same
  sample differ only by pulse programme, which is exactly when a bare name is
  ambiguous.
- **Difference spectra are marked** with a delta and a true minus sign
  ("Δ A − B") so they are unmistakable in the legend, and carry an
  `is_difference` flag.
- **Explicit 1D / 2D canvas mode.** The mode is derived from the data (no
  switch to remember) and shown in the title bar and status line. Dropping a
  2D spectrum onto a 1D canvas -- or the reverse -- is refused with a clear
  message rather than silently accepted: a contour map and a 1D trace share no
  meaningful vertical axis, so the mixed figure would look fine and mean
  nothing.
- **Separate F1 and F2 ranges in 2D**, each normalised to descending.

## [0.1.1] — 2026-08-02

### Fixed
- **Closing the detached explorer wrecked the main window.** `QDockWidget` was
  the wrong tool: a floated dock kept a stale geometry, re-docking left the
  central area not re-laid-out, and the tree could end up drawn over the main
  window. Replaced with explicit re-parenting between the splitter and a plain
  top-level window, which is predictable. Closing that window simply hands the
  explorer back and restores the three-panel proportions.
- **2D datasets could be listed but never opened.** Dimensionality was
  determined only from raw `fid`/`ser` files, which are routinely deleted or
  never copied off the spectrometer. A processed-only 2D dataset therefore
  appeared in the browser (it has `2rr`) and then failed to probe. It now
  falls back to the processed data -- which is what gets displayed anyway.

### Added
- **Difference spectra.** Select exactly two spectra and press **Subtract** to
  add A − B as a new spectrum. The two are INTERPOLATED onto a common ppm axis
  first: subtracting index-by-index is the classic silent error here, because
  two spectra rarely share a point count and the result then compares
  different chemical shifts. Each spectrum's Y scale is applied first, so a
  difference taken after "Same noise" reflects what is on screen.
- **Draggable spectrum names.** Drag a name to move it beside its trace.
  Positions are held in axes fractions, so a dragged name stays where it was
  put when the spectrum is rescaled.

### Note on 2D
There is no separate "2D mode" to switch to, by design: the app reads each
dataset's dimensionality and arranges accordingly. 2D spectra get contour
panels side by side, 1D spectra share a panel, and a mixed selection gets
both.

## [0.1.0] — 2026-08-02

**2D spectra display.** This was the milestone reserved for `0.1.0`: the app
can now show the data it reads, in both dimensionalities.

### Added
- **2D contour display.** Dropping a 2D dataset renders it as a contour map.
  Two or three 2D spectra are placed in **side-by-side panels with shared
  axes**, so zooming one moves all and peaks stay aligned for comparison.
  Overlaying contour maps was deliberately not done -- overlapping them is
  unreadable, which is why NMR software compares 2D spectra in adjacent
  panels.
- Contour levels follow a **geometric ladder from a noise-based floor** (MAD
  estimate). Evenly spaced levels either drown the plot in noise contours or
  show only the tallest peak. The Y scale control doubles as the usual
  "contour level" adjustment.
- **Mixed 1D and 2D** in one figure: each 2D spectrum gets a panel, all 1D
  spectra share one alongside. Hiding every 2D returns to the plain 1D view.
- 2D figures export through the same right-click Save image path.

### Fixed
- **The explorer did not return properly when its window was closed.** Qt
  hides a closed dock by default, so a floating explorer vanished with no
  obvious way back, and clearing the floating flag alone left it mis-sized.
  The dock now intercepts its own close and re-docks, and re-docking removes
  and re-adds it so Qt rebuilds the layout and restores a sane width.
- **EMF removed from the export menu.** matplotlib cannot write EMF, and the
  external-Inkscape route silently produced nothing when Inkscape was absent.
  Offering a format that usually fails is worse than not offering it; SVG, PDF
  and EPS remain and are vector with editable text.

## [0.0.10] — 2026-08-02

### Fixed
- **The explorer could not be re-docked** once floated. The button's label was
  the only record of the state, so dragging the dock out by its title bar left
  label and reality disagreeing and the button then did the wrong thing. State
  is now read from the dock itself. Closing a floating explorer re-docks it
  rather than losing it.
- **Dead space around the plot.** The canvas now has an explicit expanding
  size policy, so it fills the window instead of keeping a stale size after
  the explorer was floated.
- **The cursor crosshair was baked into exported images.** It is a UI overlay
  and is cleared before every save.
- **Yellow was still in the default palette** (slot 5, from the domain
  palette, which the earlier change missed). Removed: it has the lowest
  contrast against white of the Okabe-Ito set and vanishes at publication line
  widths. Order is now by contrast on white, black then strong blue.

### Added
- **"Same noise" button** — scales every spectrum so their NOISE levels match,
  making peak heights directly comparable across different scan counts or
  receiver gain. Noise is estimated by median absolute deviation, not standard
  deviation, because the peaks are outliers and a plain sigma would measure
  signal rather than noise. Declines honestly (with a message) when noise
  cannot be estimated.
- **PowerPoint (.pptx) export** — one slide sized to the figure.
- **EMF export via Inkscape.** matplotlib genuinely cannot write EMF; the
  figure is exported as SVG and converted. Without Inkscape the error says
  exactly that instead of writing a mislabelled file.
- **ppm axis decimal places** in Preferences: automatic, or 1 / 1.0 / 1.00.
- **Spectrum-name size** in Preferences, which also spaces the names further
  apart so a long list stops overlapping the traces.

### Not done in this release
- **2D spectra still are not displayed** (side-by-side, stacked or overlay).
  This is a substantial piece of work and is the next milestone; shipping a
  half-working contour view would be worse than not shipping one.

## [0.0.9] — 2026-08-02

### Added
- **Save image, from a right-click on the spectrum** — PNG, JPEG, TIFF, SVG,
  PDF, EPS and PS. Written exactly as displayed: the tight-bounding-box option
  and any layout change are deliberately avoided, because they silently
  re-crop and re-scale, so the file would not match the canvas.
- **Vector exports keep text editable.** matplotlib converts text to outlines
  by default, which defeats the point of vector output; SVG now carries real
  `<text>` and PDF/PS/EPS embed TrueType, so labels can be edited downstream.
  Background is white by default, with a transparent option.
- **Detachable data explorer.** The browser is now a dock: "Detach Explorer"
  opens it as its own resizable window, so long Bruker sample names are
  readable without squeezing the plot.
- **ppm value shown at the cursor**, drawn on the plot above the crosshair
  rather than only in the status bar.

### Changed
- **Auto Y now fits every spectrum inside the canvas.** It scales each
  spectrum and then frames what is actually drawn, including offsets, in both
  overlay and stacked. Previously a scaled trace could run off the top.
- **Default colours reordered**: slot 2 is now a strong blue rather than
  orange, which was muddy against black both on screen and in print. Yellow
  (#F0E442) removed entirely -- nearly invisible as a thin line on white.

## [0.0.8] — 2026-08-02

### Fixed
- **Y-scale ceiling made strong/weak pairs impossible to compare.** The scale
  was clamped at 1000x, but a 5 mM reference beside a 50 uM sample is ~1000x
  on its own, so autoscale was silently clipped. Range widened to 1e-9..1e9.
- **Unticking a spectrum rescaled everything**, and re-ticking did not restore
  the previous view. Visibility is a viewing action and no longer re-fits the
  frame; only adding/removing spectra or switching arrangement does.
- **The grid drew horizontal lines too.** A horizontal grid cuts across every
  stacked spectrum and reads as part of the data. Now X (ppm) only.
- **The ppm boxes rewrote what you typed.** Enter "0 to 12" and they flipped
  to "12 to 0" under you. The boxes now keep exactly what was entered; the
  plot interprets the pair and always draws high ppm on the left, per NMR
  convention.

### Added
- **Auto Y** — scales each spectrum individually so they are all legible, and
  runs automatically when a second spectrum is dropped. Re-fitting the frame
  alone cannot rescue a weak spectrum, since the frame must fit the strong
  one. Fully adjustable afterwards.
- **Move to bottom**, per spectrum ("To bottom") and for all at once
  ("Bottom All"), putting spectra on a common baseline.
- **Grid spacing in Preferences** — a fixed interval in ppm (e.g. 0.5), or
  Automatic.

## [0.0.7] — 2026-08-02

Regression fixes. Three controls that 0.0.5/0.0.6 claimed to add were in fact
broken in the running application, despite passing tests — the tests drove
code paths the GUI does not use. Root causes and the lesson are recorded in
`HANDOFF.md`.

### Fixed
- **Y scale showed almost no signal.** The vertical range was computed at the
  FIRST drop and never recomputed, so a spectrum loaded afterwards with a much
  smaller intensity was drawn as a flat line at zero against the first one's
  scale. The range is now re-fitted whenever the set of spectra changes
  (autoscale on drop and on removal) while still being held fixed during
  scale/offset edits, which is what keeps those adjustments visible.
- **Scroll-wheel scaling never worked.** `canvas.wheelEvent = fn` was assigned
  on the *instance*; Qt dispatches virtual methods through the class, so it was
  ignored — and it shadowed the backend's own handler, killing matplotlib's
  `scroll_event` as well. Now handled through `scroll_event`. Verified with a
  real `QWheelEvent`, not a direct call.
- **Dragging a spectrum did nothing.** Motion events were not being delivered
  without a button held. The canvas subclass now sets `setMouseTracking(True)`.
  Verified with real `QMouseEvent`s.
- **`Full` did not update the ppm boxes**, leaving them showing a range that
  was not what was on screen.

### Added
- **Global line width in Preferences** — one value plus "Apply to all",
  instead of setting eight boxes by hand. Per-slot widths remain
  individually overridable afterwards.
- **Preferences are saved and reused as the default next run** (colour, line
  style and width for all eight slots), via `QSettings`. A corrupt stored
  value degrades to defaults rather than preventing startup.
- **`HANDOFF.md`** — architecture, hard-won decisions with the reasons, known
  bugs, repeated failure modes, and a delivery checklist, for continuing in a
  fresh session.

## [0.0.6] — 2026-08-02

Corrections to six issues reported against 0.0.5, several of them fixes from
that release that had not actually landed correctly.

### Fixed
- **Arrangement buttons read backwards.** A single button labelled with the
  *current* mode was ambiguous — it was impossible to tell whether the label
  named the state or the action. Replaced with two checkable buttons,
  Overlay and Stacked, with exactly one lit at any time.
- **Spectrum names moved when a spectrum was scaled.** The 0.0.5 labels were
  anchored to each trace's data maximum, so scaling dragged the name around
  the plot — the opposite of what was asked for. They are now pinned in
  axes-fraction coordinates, top-left, one per line, and never move.
- **Y offset could not be set.** Dragging was restricted to stacked mode, so
  in overlay it silently did nothing, and there was no way to type an exact
  value. Dragging now works in both arrangements, and a Y offset box sits
  beside Y scale in the spectra panel. Its range covers real NMR intensities
  (±1e12) rather than a token ±100.
- **The ppm range would not accept "0 to 10".** Editing either box applied a
  range immediately, built from that value plus whatever stale value was in
  the other box — so a two-box range could never be entered cleanly. Nothing
  is applied now until **Apply** is pressed, at which point both values are
  read together and normalised to the descending order the axis uses.

### Changed
- **Line style and width moved out of the canvas panel into Preferences**,
  where the rest of the appearance settings live.
- **Preferences now covers eight spectrum slots**, each with its own colour,
  line style (solid / dashed / dotted / dash-dot) and line width. Slot N
  applies to the Nth spectrum loaded, so appearance is configurable before
  anything is dropped, not only afterwards.
- The spectra panel keeps only what is genuinely per-loaded-spectrum:
  selection, visibility, Y scale, Y offset, an individual colour override,
  and Remove.

### Known limitations
- 2D spectra still are not displayed; dropping one says so.
- Preferences are not persisted between runs.

## [0.0.5] — 2026-08-02

Plot usability pass, addressing eight reported issues.

### Fixed
- **Y scale had no visible effect.** matplotlib autoscales the y-axis, so
  multiplying a trace's intensity simply grew the axis to match and the
  picture looked identical. Y limits are now pinned once established, so
  scaling actually changes what you see. "Reset Y" recomputes them.
- **The ppm range would not accept "0 to 12".** Typing the range in ascending
  order was rejected outright, which just looked broken. Either order is now
  accepted and normalised to the descending order the ppm axis uses, with the
  boxes updated to match what was applied.
- **Datasets that cannot be displayed are no longer listed.** The browser
  showed every expno, including ones with no processed data, which then failed
  with "cannot find" on drop. Expnos are now filtered on the presence of an
  actual processed-data file (`1r` for 1D, `2rr` for 2D) at the source.

### Added
- **Spectrum name drawn on the plot**, at each trace's own top-left in its own
  colour, so it travels with its spectrum instead of sitting in a legend.
- **Crosshair cursor** with a live ppm / intensity readout in the status bar.
- **Drag to reposition** the selected spectrum vertically in stacked mode.
  Deliberately inert in overlay, where which trace a drag refers to would be
  ambiguous.
- **Line style per spectrum** — solid, dashed, dotted, dash-dot — alongside
  the existing per-spectrum colour.
- **Grid toggle**, deliberately faint (alpha 0.25) so it reads as an aid
  rather than competing with the peaks.

### Known limitations
- 2D spectra still are not displayed; dropping one says so.
- Preferences are not persisted between runs.

## [0.0.4] — 2026-08-02

Usability pass on the spectrum canvas: spectra are identifiable, individually
scalable, and the appearance is configurable.

### Fixed
- **Legend showed a bare expno number** ("1", "30") with no sample name, which
  is useless when comparing — every sample has an expno 1. Labels are now
  "<sample>/<expno>", and the drag payload also carries the sample name, pulse
  program, and nucleus.
- **The ppm range boxes started at 0.000/0.000.** Typing into them before
  anything was loaded produced a degenerate near-zero-width view. They are now
  seeded from the loaded spectra's actual ppm span the first time data arrives.
- **Hiding every spectrum crashed the redraw** (`max()` on an empty sequence).
  The empty-state guard checked whether any traces existed rather than whether
  any were *visible*. Now both "nothing loaded" and "all hidden" render an
  empty canvas with an appropriate message.

### Added
- **Per-spectrum vertical scaling.** Select a spectrum and scroll the wheel
  over the plot, or type an exact value in the Y scale box. Scaling is
  per-trace, so a weak spectrum can be brought up without touching the others.
  Refuses zero, negative, and non-finite values, and is clamped so a fast
  scroll cannot drive it to zero or overflow.
- **Loaded-spectra panel** on the right: select which spectrum the scale
  controls act on, toggle visibility, change an individual colour, or remove
  it. The selected trace is drawn thicker so it is obvious which one is active.
- **Real Preferences dialog** — line width and the colour cycle, applied to
  spectra already drawn as well as new ones. Replaces the previous honest
  stub. Cancel genuinely changes nothing.
- **Per-trace y offset** (`set_y_offset` / `nudge_y_offset`) for moving a
  single trace vertically.

### Changed
- **One arrangement toggle instead of two buttons.** Its label always names
  the current mode (Overlay / Stacked) and the tooltip says what a click will
  do, rather than two checkable buttons where both could look unset.
- **Clear is now a true reset** — traces, selection, ppm range, and the range
  boxes. Leaving a stale range behind made the next drop appear on a
  nonsensical axis.
- **Stacked spacing accounts for scaling**, so a scaled-up trace no longer
  overlaps its neighbour.

### Known limitations
- 2D spectra still are not displayed (contour rendering to come); dropping one
  says so rather than failing silently.
- Preferences are not yet persisted between runs.

## [0.0.3] — 2026-08-02

**Spectra are now actually displayed.** The layout-first flow (define a figure
with N slots, then fill them) is gone: drag one or more datasets straight onto
the canvas and they are loaded and drawn. Arrangement is a toggle you flip
afterwards, not a decision forced up front.

### Fixed
- **REGRESSION from 0.0.2: samples could not be expanded at all.** Making
  `canFetchMore` always return False removed the expander arrows entirely --
  `QSortFilterProxyModel` derives `hasChildren()` from `rowCount()` when
  `canFetchMore()` is False, so every unexpanded sample looked childless.
  `canFetchMore` now correctly reports True for unloaded nodes; the
  GUI-thread-blocking concern it was meant to solve is handled in `fetchMore`
  instead, which delegates the scan to the async populator (and therefore
  still schedules the metadata probes that make rows draggable).

### Added
- **Real spectrum rendering.** `read_1d` / `read_2d` are implemented against
  nmrglue's processed-data reader (pdata -- what TopSpin shows), with the ppm
  calibration rebuilt into the domain's `AxisCalibration`.
- **`SpectrumCanvas`**: a matplotlib canvas that accepts dataset drops
  directly and plots them. Loading runs on a worker thread, so dropping
  several spectra does not block on the slowest one, and each appears as it
  arrives.
- **Overlay / Stacked toggle** and **Clear** on the toolbar; the ppm range
  controls are live from the start rather than gated behind creating a figure.
- Load failures are reported in the status bar instead of failing silently.
  Dropping a 2D dataset says plainly that 2D display is not implemented yet.

### Removed
- The **New Figure** dialog and the slot/box layout flow are no longer wired
  into the app. The modules remain in the tree for a future "more control"
  mode, but the default path is now just: drag spectra on, look at them.

### Known limitations
- **2D spectra are not displayed yet** (contour rendering is still to come);
  dropping one reports this rather than silently ignoring it.
- Export, undo, and the TopSpin bridge remain unbuilt.

## [0.0.2] — 2026-08-02

Bug-fix release. The instant-expansion feature added in 0.0.1 had a real
defect in the actual GUI (as opposed to the tests): metadata columns never
filled in, and datasets could not be dragged. Both are fixed here, along with
refresh no longer collapsing the tree. Still no spectrum **rendering** — that
remains the trigger for `0.1.0`.

### Fixed
- **Metadata columns stuck on "…" and drag not working.** Two compounding
  causes, both real:
  - Qt calls `fetchMore` synchronously the moment a node is expanded. That
    synchronous fetch populated the expno rows and marked the node fetched
    *before* the browser could schedule the background metadata probes — so
    the probes were never scheduled. Rows appeared but stayed unprobed, their
    columns stuck on the "…" placeholder, and because an unprobed row has
    unknown dimensionality it was not draggable. Fixed by driving all
    population explicitly through the async populator (`canFetchMore` is now
    always False) so expansion always schedules probes.
  - The background probe worker mutated the model and emitted `dataChanged`
    from the worker thread, which Qt item models forbid. Split into a
    pure-I/O half (safe on the worker) and an apply half (GUI thread only).
    Also fixed the probe task's result signal never being connected, and the
    task being garbage-collected mid-flight.
- **Refresh collapsed the whole tree.** Refresh now merges in place — adding
  new files, removing vanished ones, and keeping existing node objects — so
  expanded folders stay open and already-loaded metadata is not thrown away.
  Previously it cleared and rebuilt, collapsing everything, and (via a
  separate `_index_for` bug) refreshing a data root silently did nothing.

### Notes
- The empty-looking behaviour was GUI-only; the existing tests passed because
  they populated via a code path that bypassed Qt's synchronous fetch. A new
  regression test expands *through the tree*, the way a user does, and would
  fail without this fix (verified by reverting the fix — the PULPROG column
  stays "…").

## [0.0.1] — 2026-08-02

First release under the plain (non-`devN`) scheme. Browser-and-layout tool;
no spectrum **rendering** yet (a filled slot shows its colour and label, not
a plotted trace) — that remains the next milestone and the trigger for
`0.1.0`.

### Added
- **Resizable Name column.** The Name column is now user-widenable, fixing
  long Bruker sample names being clipped with no way to see them. Metadata
  columns size sensibly and `stretchLastSection` is off so Date does not
  re-squeeze Name.
- **Quit on the toolbar.** Quit is now an explicit toolbar button (far
  right) as well as in the File menu — on macOS a menu action literally
  named "Quit" gets auto-relocated into the system application menu, which
  made it look missing.
- **`CHANGELOG.md`** (this file) and **version-stamped zip filenames**
  (`helspin-<version>.zip`) so deliveries are traceable.

### Changed
- **Instant sample expansion.** Expanding a sample no longer reads every
  expno's `acqus` file up front. Rows appear from directory structure alone
  (zero file reads); PULPROG/nucleus/dimensionality/date columns fill in via
  background per-row probes. Measured ~2400x faster to first paint than the
  old probe-then-show path on a simulated 50 ms/read network share (30
  expnos: ~1.5 s to first row -> ~0.6 ms).
- **Faster drag start.** Dragging a dataset from the browser now uses a
  small custom drag pixmap instead of Qt's default full-row render, which
  re-rendered every column in the native style before the drag could begin.

### Fixed
- The browser's left/centre splitter inverted itself after a figure was
  created (handed most of the window to the browser); it now preserves the
  intended proportions.
- An emptiness check that used `mime.formats()` (always truthy, because the
  model always sets the format) is now a decoded-payload check, so a
  non-draggable selection no longer starts an empty drag.

## Baseline (pre-0.0.1)

Initial development, before the per-delivery version convention. Established
the core of the application.

### Working
- **Dataset browser** — data root -> sample -> expno tree over Bruker data,
  async population, type-to-filter (sample name / PULPROG).
- **Explicit refresh** — right-click a node, "Refresh All", or F5. No
  automatic file-watching (unreliable over SMB/NFS shares).
- **Application shell** — toolbar, browser (left), canvas (centre), ppm
  adjustment bar (bottom).
- **New Figure dialog** — 1D/2D counts and arrangement (Overlay / Stacked /
  Tiled / Subtracted for 1D; Overlay / Tiled for 2D) with live validation;
  generates an empty, colour-assigned slot layout.
- **Drag-and-drop** — drag one or more expnos onto slots; multi-select fills
  sequential slots.
- `helspin --version` prints the version without needing a display.

### Notable fixes during early development
See the "Bugs the tests (or a genuinely fresh install) caught" section of
`README.md` for the full list — including two real test-suite hangs from
blocking Qt modals, a `numpy<2.5` pin (nmrglue crash on fresh install), a
`pyproject.toml` entry point that referenced a non-existent module, and
`load_data_roots` crashing on malformed settings.

### Not yet implemented (as of 0.0.1)
- Spectrum **rendering** (`read_1d`/`read_2d`, matplotlib canvas) — the next
  milestone, and the trigger for version 0.1.0.
- Preferences dialog (honest stub), paste, export (SVG/EPS/PS/TIFF/JPEG),
  undo/redo, the TopSpin bridge, 2D contour rendering.
