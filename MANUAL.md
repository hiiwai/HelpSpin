# HelSpin — User Manual

Version 0.10.6

Compare Bruker NMR spectra and build publication figures.

Contact: iwai@ligsciss.com

---

## 1. What HelSpin is for

You have a folder of Bruker datasets and a question that needs several of them
side by side: did the reaction go, does this batch match the reference, which
of six conditions gave the cleanest product. HelSpin opens them together,
lets you line them up, and exports the result at publication quality.

It reads Bruker data directly from wherever it already lives, including a
mounted spectrometer share. **It never writes to your data.** Everything you
adjust — scale, position, colour, zoom — is display state, held in HelSpin and
saved in its own session files.

---

## 2. Installing

On macOS, if you have `HelSpin-<version>-<arch>.dmg`: open it and drag
HelSpin to Applications. No Python or conda is needed. Check the architecture
in the filename: `arm64` for Apple Silicon, `x86_64` for Intel; they are not
interchangeable.

If the image is not notarised by Apple, the first launch is blocked
("Apple could not verify “HelSpin” is free of malware"). Click **Done**, then
**System Settings → Privacy & Security → Open Anyway** (once only). On macOS
15 and later, right-click → Open no longer gets past this. `INSTALL.md` has
the details and a Terminal alternative.

On Windows, run `HelSpin-<version>-setup.exe`. On Linux, unpack
`HelSpin-<version>-linux-x86_64.tar.gz` and run `./install.sh` in it. Neither
needs Python or conda.

Otherwise, see `INSTALL.md`. Installed with Python, Linux needs one system
library (`libxcb-cursor0`) before the first run.

---

## 3. Getting started

### Adding a data root

**File → Add Data Root…**, then pick the folder your datasets sit under. Point
it at a directory that *contains* sample folders, not at a single dataset.
HelSpin walks down looking for the Bruker structure (a sample folder holding
numbered experiment folders -- numbered folders with `acqus`, `fid`, `ser`
or `pdata` in them) and shows what it finds. Other numbered folders, such as
a year (`2026`) or an instrument (`600`), are searched through, not taken
for samples.

You can add more than one root — a network share and a local archive, say —
and they persist between sessions.

Symlinks are followed, so a root made of links to the real instrument mounts
works normally. Links pointing back at a parent are detected and not followed
twice, so a loop cannot hang the scan.

### The browser

The left panel is the tree: root → sample → experiment → processed data.
Samples are listed directly under their data root, whatever folders they sit
in; hover over a sample to see its folder (e.g.
`NMR600_2026/data/ETHZ/Shared/NRAS`).

**Processed data (procnos).** Open an experiment (its arrow) to see each of
its processed data sets — `pdata/1`, `pdata/2`, … — with its shape (1D/2D);
hover over one for its title. Each can be dragged onto the plot on its own,
so two processings of the same FID (another window function, an F2 or F1
projection, a row or column of a 2D, the off-resonance and difference
spectra of an STD) can be overlaid. A procno other than 1 is named
`sample/expno/procno` on the plot (e.g. `261211GB1/41/2`); `pdata/1` is the
same spectrum as the experiment row and keeps its `sample/expno` name.
Procnos without a 1r or 2rr are greyed, with the reason in the tooltip.
Dragging the experiment row itself loads `pdata/1` — or, when `pdata/1`
holds no spectrum, the first procno that does. Procnos are read only when you
open an experiment, so browsing is as fast as before; right-click an opened
experiment → **Refresh** (or Refresh All) after processing into a new procno
in TopSpin.

Type in the filter box to narrow by sample name, pulse programme, or any
folder name between the data root and the sample — `ETHZ` shows every
sample below an `ETHZ` folder, `Shared/NRAS` those below that one. The
filter reaches samples that have not been expanded yet.

The tree does **not** watch the filesystem. Network shares make that
unreliable, so refreshing is explicit: right-click a node to refresh it, or
**Refresh All** / **F5**. Refreshing a data root finds new and removed
samples, and also looks inside known samples — expanded or not — for new
experiments and for experiments processed since they were last seen. That
second part runs in the background ("Indexing in background…").

**Refresh All** (toolbar, File menu, F5) refreshes the explorer *and* the
plot: every plotted spectrum whose processed data changed on disk -- you
reprocessed it in TopSpin, or copied a new version in -- is read again and
replaced in place, keeping its colour, scale, offset and label. Unchanged
spectra are not read again. Dropping a plotted experiment onto the plot again
does the same for that one spectrum.

The explorer's **AQ (ms)** column shows the acquisition time of the directly
detected dimension, AQ = TD / (2 SW_h) (for a 2D, t2max); **t1max (ms)** shows
the maximum evolution time of a 2D's indirect dimension, TD1 / (2 SW_h1) for
complex F1 acquisition (TD1 / SW_h1 for QF), empty for 1D and pseudo-2D
series. Hover over a column header for the definition.

Opening a sample always checks its experiments against the disk: the rows
appear at once from what HelSpin knew, then any experiment processed,
deleted or copied in since is corrected within a moment (on a local disk,
instantly). Greyed-out means "no processed spectrum on disk right now".

At start-up HelSpin also re-checks, by itself, samples changed in the last
two weeks that still have experiments in progress, so freshly processed
data usually appears without a refresh.

A data root holding more than 100,000 samples is cut off at that point: its
row says so, and HelSpin warns once in a dialog -- also when a root comes
within 10% of the limit. Add a more specific folder as its own data root
instead.

### Opening spectra

Drag a dataset onto the canvas, or double-click it. Repeat to add more. Each
one becomes a *trace* listed in the right-hand panel.

If a dataset does not appear, ask HelSpin what it sees on disk:

```
helspin --check /path/to/SAMPLE
```

That reports, experiment by experiment, whether a plottable spectrum is
actually there.

---

### The toolbar

**Quit** is the red button at the right end of the toolbar. It always stays
there, whatever the window width. When the window is too narrow for every
button, the other buttons get smaller text first; only if that is still not
enough do the rightmost of them move behind **»** (click it to reach them).
Widen the window and they return to normal size.

## 4. Arrangements: overlay and stacked

**Overlay** draws every spectrum on one set of axes, sharing a baseline. Use it
to compare peak positions and relative intensities directly.

![Overlay](docs/img/overlay.png)

**Stacked** gives each spectrum its own lane, evenly spaced. Use it when the
traces would otherwise obscure each other, and for showing a progression.

In a stack each spectrum's name sits **beside its own trace**, so a reader
does not have to match colours to work out which is which. The name is
anchored to the lane's baseline, so it stays put when you scale or magnify the
spectrum, and follows the lane when you zoom. Drag a name to reposition it;
**Reset label positions** puts them back.

![Stacked](docs/img/stacked.png)

Switch with the arrangement control. The frame is re-fitted on switching,
because offsets that suit one layout rarely suit the other.

### 2D maps: positive and negative contours

A 2D spectrum is drawn as contours. **Overlay** superimposes the maps on one
set of axes; **Stacked** puts each in its own panel, all sharing the same ppm
axes. In the spectrum list, **Contours** sets how many levels are drawn,
**Factor** the ratio between successive levels, and **Base σ** the lowest
level as a multiple of the noise.

Peaks of both signs are drawn. In 2D mode three toolbar buttons choose which:

- **Pos** — positive contours only
- **Neg** — negative contours only (CH₂ of an edited HSQC, folded peaks,
  opposite-sign NOE/ROE cross-peaks)
- **Both** — the default

The negative levels mirror the positive ones: same lowest level, same factor,
same count. The choice applies to every map on the canvas and is one Undo step.

**Each spectrum has a colour pair.** Positive contours are drawn in the
spectrum's colour, negative ones in its **complementary** colour (the
opposite hue). Black and greys have no hue to turn, so they pair with red.
Change the spectrum's colour and its negative colour follows.

![Positive and negative contours, two spectra](docs/img/contours.png)

With **Both**, every name on the plot is followed by a **+** and a **−** in the
pair's two colours, so a reader can tell which lines are which. With **Pos**
or **Neg** alone, the name is in the colour drawn.

**Both colours are always visible.** A colour too pale to see as a thin line
on white — Rainbow yellow, a light blue, or the complement of a strong blue,
which is yellow — is darkened, keeping its hue, until it has at least 3:1
contrast with the white background. Colours that are already visible are drawn
exactly as chosen.

### Traces at the cursor

Right-click a 2D map and choose **Trace F2 (row)**, **Trace F1 (column)** or
**Trace F1 + F2**: the 1D slice through the map at the cursor is drawn on the
map and follows the pointer. The row is the one nearest the cursor's F1 and
is drawn along F2, positive up; the column is drawn along F1, positive to the
left. **Trace off** (ticked while no trace is shown) turns them off; so does
clicking the ticked item again.

- Every map on the plot gets its own slice, all on **one scale** (intensity ×
  Y scale): overlaid maps compare as you have scaled them, and the wheel
  changes the selected map's trace with its contours.
- How traces look is set in **Preferences → 2D traces**: one colour for every
  trace, width, style (solid, dotted, dashed, dash-dot) and opacity. Default:
  blue, solid, width 1.0, 95 % opacity. Remembered between sessions, like the
  marker style.
  The tallest point in view reaches a quarter of the plot; **Trace height →
  Taller / Shorter / Reset** changes that.
- Side by side, every panel shows its slice at the same position.
- Traces are never part of a saved or copied image, a session or undo.

---

## 5. Adjusting a spectrum

Select a trace in the right-hand panel first — adjustments apply to the
selection.

### Y scale — the wheel

With both zoom toggles off, the **mouse wheel over the plot scales the selected
spectrum** vertically. This changes that spectrum's height relative to the
others, which is what you want when one sample is far more concentrated than
another.

Nothing happens if no trace is selected. That is deliberate: guessing which
spectrum you meant would be worse than asking you to click one.

### Y offset

Moves the selected spectrum up or down. Pure translation — it does not rescale
anything and does not re-fit the view. You can also drag the selected spectrum
on the plot; a plain click (without moving a few pixels) never moves it, and
a drag is one step for Edit → Undo.

**To bottom** drops the selected spectrum to the baseline; **Bottom all** does
every spectrum at once.

### X offset — shifting along ppm

**Spectrum list → X offset**, in ppm. Shifts the selected spectrum
horizontally. Two uses: correcting spectra that were referenced slightly
differently, and skewing a stack into a cascade.

![X offset](docs/img/xoffset.png)

The step size and range come from the spectrum's own width, so the control
behaves sensibly for a ¹H spectrum spanning 12 ppm and a ¹³C one spanning 200.
You can shift up to half a spectrum width in either direction.

> **A shifted spectrum says so.** An X offset moves a trace along the chemical
> shift axis, so its peaks no longer read at their true values. HelSpin marks
> any shifted trace in the spectrum list *and on the plot label* —
> `2 h  [+0.150 ppm]` — so a figure never quietly claims a peak sits somewhere
> it does not. The marker disappears when the shift returns to zero.
>
> The underlying data is never modified. Peak readout always reports true,
> unshifted ppm, and **Clear X offsets** returns everything to its real
> chemical shift in one action.

### Appearance

Colour, line width and line style are per-spectrum, in the spectrum list.
Defaults come from the slot palette in Preferences, so the first spectrum you
open always looks the same way.

In 2D the button reads **Pos colour**, and **Neg colour** appears under it.
Its menu has two parts:

- **Negative contours: Show / Hide** — whether the selected spectrum's
  negative contours are drawn at all. Use **Hide** for a map whose
  negative levels are only noise or artefacts while another map's are real.
  It works together with the toolbar: negatives are drawn only where
  **Neg** or **Both** is on *and* the spectrum shows them. The button reads
  **Neg hidden** while they are off.
- **Colour: Choose… / Automatic** — pick the selected spectrum's negative
  colour yourself, or return it to the complement of its colour.

Each button shows a small swatch of the colour as drawn.

**Preferences** sets both colours for each slot. The **Colour** column is the
1D colour and the 2D positive colour; the **2D negative** column is the
negative contour colour. **Auto** (the default) uses the complement of the
positive colour and follows it when you change it; click the swatch to choose
your own colour, and **Auto** to go back. **Apply palette** and **Reset to
defaults** set every negative back to Auto. OK applies the colours to the
spectra on the plot and to spectra you drop later, and keeps them for the
next start.

The boxes in the spectrum list always show the values of the spectrum
selected in the list; click another spectrum and they change with it.

### Subtracting and adding spectra

Select two spectra in the list (Ctrl-click, Cmd-click on macOS) and press
**Subtract** (first − second) or **Add**. The result is a new spectrum,
named **Δ A − B** or **Δ A + B**, with its own colour, that you can scale,
hide, export and save in a session like any other. This works for two 1D
spectra and, from 0.9.32, for two 2D maps.

- Each spectrum's **Y scale** is applied first, so the result is what you see
  on screen — after **Same noise**, for example.
- Only the ppm region **both** spectra cover is kept (in 2D: in F1 and in
  F2), on a shared grid with as many points as the larger spectrum. Spectra
  are never subtracted point by point by index, which would compare
  different chemical shifts.
- Two 2D maps on the **same grid** — a titration series, acquired and
  processed alike — are combined point by point, with no interpolation.
- A 2D **difference** is mostly about where it goes negative: if only
  **Pos** contours are shown, HelSpin switches to **Both** and says so in the
  status bar. One **Ctrl+Z** takes back both.
- **Refresh All** recomputes a difference or sum when one of its source
  spectra was reprocessed, with the scales it was made with. A session
  rebuilds it the same way.
- When it cannot be made, the status bar says why: the spectra do not
  overlap, a 1D and a 2D spectrum were selected, or the same spectrum twice.

---

## 6. Zooming

Two independent toggles in the bottom bar: **X zoom** and **Y zoom**. They are
not exclusive — with both on, the wheel zooms both axes at once.

| Toggle | What the wheel does |
|---|---|
| Both off | Scales the **selected spectrum** vertically |
| X zoom | Zooms the ppm axis about the cursor |
| Y zoom (overlay) | Zooms the intensity axis about the cursor |
| Y zoom (stacked) | **Magnifies all spectra**, leaving the lanes where they are |
| Both on | Zooms both axes together |

Zooming keeps the point under the cursor fixed, so a peak of interest does not
walk off the edge.

With **X zoom** on, you can also drag a box on the plot to zoom into it.
A click is never a zoom: the pointer has to move a few pixels first, so
clicking the plot keeps the range you have. Dragging past the frame zooms up
to the edge. The pointer is a cross while a drag selects a region. A box zoom is one step for Edit → Undo. With **Y zoom** also on,
the box sets the vertical range too (overlay only — in a stack the box sets
the ppm range and leaves the lanes alone).

With only **Y zoom** on, a drag selects the heights to zoom into (F1 in a 2D) and
the horizontal range stays. In a stack it magnifies all spectra, as the wheel does.

With the PP window open, X zoom and Y zoom are on or off in both windows.

### Y zoom in stacked mode is different, on purpose

In a stack, the layout *is* a set of lanes at fixed baselines. Narrowing the
vertical window there would not magnify the stack — it would crop it, pushing
whole spectra off the canvas.

So in stacked mode the wheel **magnifies the traces** and leaves the baselines
exactly where they are. Peaks grow in place, overflow their lane, and can run
off the top of the canvas.

![Stacked and magnified](docs/img/stacked_zoom.png)

That overflow is intended. Bringing up a weak signal beside a strong one can
need magnification of many orders of magnitude, so **there is no limit** in
either direction.

### Getting back

- **Fit Y** — re-frames the vertical axis and clears any Y zoom or
  magnification.
- **Full** — shows everything, in every axis.
- **Left** / **Right** — the left or right half of what Full shows (see
  section 7).
- **Ctrl+Z** — undoes it, including Fit Y.

A zoom is sticky: it survives loading another spectrum, removing one, changing
the ppm window and redrawing. Turning the toggle off does not undo it. Only
Fit Y, Full, reset or undo clear it.

---

## 7. Setting the ppm window

The bottom bar takes a typed range. ppm axes descend, so the **left** box is
the higher value. **Enter** or **Apply** sets it; **Full** clears it.

**Left** and **Right**, next to **Full**, show the left or right half of the
full ppm range — of every spectrum loaded, like Full. On a ¹H axis Left is
the high-ppm side (amides and aromatics: a ¹⁵N HSQC) and Right the low-ppm
side (aliphatics and methyls: a methyl HMQC). In 2D they split F2 and show F1
in full. The halves are of the data, not fixed ppm values, so they work for
any nucleus and sweep width. Each press is one undo step, and the range boxes
show the half afterwards.

Moving between the two boxes applies nothing, so you can type both before
applying. If you click the plot (or anything else in the window) without
applying, the boxes go back to the range on the plot — the plot keeps the
range you last applied.

Recently used ranges are remembered **between runs**, so returning to a window
you use often is one click. The list starts seeded with three common windows
rather than empty:

| Range | Typical use |
|---|---|
| 0 to 12 ppm | the standard ¹H sweep |
| -1 to 13 ppm | the same, with a margin at each end |
| 5 to 13 ppm | downfield only: aromatics, amides |

Ranges you apply are added to the front, so the list becomes yours with use.

Narrowing the window re-fits the vertical frame to the data actually in view —
otherwise zooming into a quiet region would keep the scale set by peaks
outside it and show you a flat line. An explicit Y zoom outranks that and is
kept.

---

## 8. Undo

**Ctrl+Z** / **Ctrl+Y** (or **Ctrl+Shift+Z**). Forty steps.

Undo covers display state — scales, offsets, zooms, colours, adding and
removing spectra. It never re-reads a file, so undoing a change costs nothing
even with data on a slow share, and undoing a removal brings the spectrum back
instantly with its data intact.

Typing into a spin box is one undo step, not one per keystroke.

---

## 9. Sessions

**File → Save Session…** writes everything about the current view: which
datasets are open, and every scale, offset, colour, zoom and window. **File →
Open Session…** restores it.

Sessions store *paths*, not spectra. If the underlying data has moved, the
session cannot find it — keep the data root stable, or re-add the root.

Restoring clears the undo history, so an opened session cannot be undone into
the state that preceded it.

A session keeps the **Pos / Neg / Both** choice and any negative colours you
chose. A session saved before 0.9.29 opens with **Pos**, because that version
drew only positive contours — the session shows what it showed then.

---

## 10. Exporting a figure

Right-click the canvas → **Copy image** puts the figure on the clipboard, to
paste straight into PowerPoint, Keynote, Word, a mail or a chat. Also
**Edit → Copy Image** (Ctrl+Shift+C; on a Mac Cmd+Shift+C). It is the same
picture as a saved PNG: 300 dpi, white background, no cursor crosshair.

Right-click the canvas → **Save image…**. Formats: PNG, JPEG, TIFF, SVG,
PDF, EPS, PostScript and PowerPoint (one slide). The format follows the
extension, or the chosen filter if you type none. SVG, PDF and EPS stay
vector with editable text and are what you want for a manuscript.

- **300 dpi** for raster formats, on a white background.
- The exported figure matches what is on screen — same size, same limits,
  including X offset markers and pinned markers. The cursor crosshair is
  left out.
- The CEST plots save through exactly the same code and formats (see CEST
  mode).

---

## 11. Where HelSpin keeps its files

| What | macOS / Linux | Windows |
|---|---|---|
| Settings | `~/.config/HelSpin/` | registry |
| Checked spectra (PP window) | `~/Library/Application Support/HelSpin/` / `~/.local/share/helspin/` | `%LOCALAPPDATA%\HelSpin` |
| Index cache, licence | `~/.cache/helspin/` | `%LOCALAPPDATA%\HelSpin\cache` |

On Linux, `XDG_CACHE_HOME` is honoured — worth setting if `/home` is a slow
network mount, since the cache belongs on local disk. `HELSPIN_CACHE_DIR`
overrides it explicitly on any platform.

Deleting the cache is safe; it is rebuilt on the next scan.

---

## 12. Troubleshooting

**A sample is missing from the tree.** Ask HelSpin why, from a terminal:

```
helspin --why /path/to/SAMPLE
```

It retraces the explorer's search from your data root to that folder, says
at each level what it decided (searched, a sample, too deep, a link...), and
whether the sample is in the explorer's saved index -- if not, press
Refresh (F5). Any folder below the sample works too, e.g. `.../5/pdata/1`.
`helspin --check /path/to/SAMPLE` then reports, experiment by experiment,
whether a plottable spectrum is there; `helspin --check
/path/to/SAMPLE/EXPNO` also lists that experiment's procnos.

To see what a search of a whole data root finds -- and which folders it
could not read -- run the explorer's own search from a terminal:

```
helspin --scan /path/to/DATA_ROOT --find /path/to/SAMPLE
```

It reports how many samples it found in each top-level folder, every folder
or entry it could not read (and skipped), and whether the given sample was
found. On a large share this takes as long as the explorer's first search.
Note that Bruker writes `acqus`, `pdata` and `1r` in lower case and Linux
filesystems are case-sensitive, so data copied from Windows by a tool that
changed case will not be recognised.

**Permission denied on a share.** Confirm you can read it outside HelSpin
first (`ls /mnt/nmr`). An unreadable subtree is stepped over silently by
design, so one locked folder does not cost you the rest of the share.

**Linux: the application will not start**, with a Qt platform plugin error.
Install `libxcb-cursor0` (Debian/Ubuntu), `xcb-util-cursor` (Fedora/Arch).
See INSTALL.md.

**Linux: the window never appears, no error.** Check for a leftover
`QT_QPA_PLATFORM=offscreen` in your shell.

**A spectrum vanished after zooming.** Press **Fit Y**.

**The plot looks wrong and you cannot say why.** **Full**, then **Fit Y**,
returns to a neutral view without closing anything.

---

## 13. Known limitations

Stated plainly, because finding these out mid-figure is worse.

- **Differences and sums ignore an X offset.** If you align two spectra
  horizontally and then subtract, the subtraction uses their true ppm axes,
  not the aligned ones.
- **No automatic file-watching.** Refresh is explicit, by design — see §2.
- **The TopSpin bridge is not wired up.** TopSpin identifiers parse, but there
  is no live connection to a running TopSpin.
- **CEST: no mouse picking of the measured peak.** Type the shift or pick
  from the Resonances list.
- **CEST: overlays share one "offset from carrier" axis.** Experiments
  recorded with different O1P do not line up on it.
- **CEST: two-word frequency-list headers** (`sfo hz`, `bf ppm`) are refused.
- **Windows and macOS are not yet verified end to end.** Development and the
  test suite currently run on Linux. The Windows installer path in particular
  has not been exercised from start to finish.

---

## 14. Licence

Free for academic research, teaching and personal use. Commercial use requires
a licence — enquiries to **iwai@ligsciss.com**. Full terms in `LICENSE`, and
readable in the application at **Help → Licence**.

Qt (via PySide6) is LGPLv3 and is packaged one-directory so its shared
libraries stay replaceable. nmrglue, NumPy and SciPy are BSD; matplotlib is
BSD-style.

---

## Markers

Right-click the spectrum canvas to pin a vertical or horizontal marker where
you clicked, labelled with its value. **Remove nearest marker** drops the
closest one; **Clear all markers** empties them.

Markers are held in data coordinates, so they stay on the feature when you
pan, zoom or rescale. Their colour, width, dash and opacity are in
Preferences, and default to matching the cursor crosshair.

## CEST mode

Toolbar **CEST…**, or File → CEST…. Opens its own window. If exactly one
experiment is selected in the browser it is loaded straight away.

The panel handles both Waudby-lab pseudo-2D experiments and picks the tab
from PULPROG: `19f_calib_nut` opens the calibration tab, `19f_cest` the
Z-spectrum tab.

**Show fitted curves** (in the header) hides the fitted lines on both tabs
and leaves the measured points, residuals and reported numbers. Useful for
judging a marginal dip against the data rather than against the model drawn
through it.

### Using only some rows (from row N to row M)

**Rows:** in the header selects which rows (t1 increments, counted from 1)
both tabs use: **from row** N **to row** M, or *to end*. Use it to drop
blank or bad rows at the start (*from row 9 to end*) or the end (*from row 1
to row 56*). The default, from row 1 to end, uses every row.

- In CEST the matching saturation offsets are dropped with the rows, so
  keep at least one I₀ reference offset inside the range.
- In the calibration tab the pulse lengths keep their true values: row 9 is
  still the ninth pulse length, not the first.
- Whatever was already fitted or built is redone at once. The file path line
  shows e.g. "rows 9–64 of 64". A range that selects nothing falls back to
  every row, with a note.
- Experiments added for comparison use the same range and their legend entry
  says so ("[rows 9–64]"). Curves already overlaid keep the rows they were
  measured with.

### Which data it reads

**Raw `ser` by default.** `xf2` stores SI(F1) rows, and TopSpin defaults SI
to a power of two — so a 42-offset series processed at SI(F1) = 32 silently
loses ten offsets. The resulting `2rr` is a valid file with no record of the
loss. The panel treats the frequency list as the authority on how many rows
should exist, and says so in the notes box when pdata disagrees.

Set **Source** to *Processed 2rr* if you want the phasing you set in
TopSpin; the panel will still warn if rows are missing. SI(F1) larger than
TD(F1) is fine — the surplus rows are blank padding and are trimmed.

To keep TopSpin's own view complete, set `1 SI` to the next power of two
above your offset count (64 for 42 offsets) before `xf2`, and accept the
blank trailing rows.

### Calibration tab

Choose a peak centre and half-width, then **Fit nutation**. The window is
symmetric — centre ± half-width, so 0.03 means a 0.06 ppm span — and the
**Window** readout shows the resulting range and its point count. It is
applied identically to every row and the result stays signed, because the
sign inversion across rows is the measurement.

- **Measurement** — integration is the default and the right choice here.
  A narrow window works best: on 19F test data, residuals fell from 7.0% at
  ±0.20 ppm to 3.9% at ±0.03 ppm.
- **Model** — *Automatic* compares a plain sine against a damped one on
  AICc and reports which won and by how much.
- **Target field** — the field you want. It need not match this
  calibration's CNST8.

Results end with a **TO SET ON THE SPECTROMETER** table giving the `CNST`
value to type for each true field, with the pulse length and power the
sequence will derive from it. Lowering `CNST` is the whole adjustment, and
in `19f_cest` it is the only one available — that sequence recomputes
`plw25` unconditionally, so anything typed into `PLW25` is overwritten when
the pulse program compiles. Record the true field in the title, since acqus
will show the lowered `CNST` rather than the field you applied.

Results also give the fitted B1 with an error bar, T2 effective, residuals,
and two power figures kept deliberately apart: the **correction factor**
`(nominal/fitted)²`, which multiplies any nominal power on the same probe
and tuning and so transfers to a CEST experiment at a different field; and
the absolute power for your target field, which also changes the field and
therefore does not transfer. **Export record…** writes a record sheet
matching Part 8 of the 19F CEST manual.

### Z-spectrum tab

Saturation offsets are read from the experiment's own `lists/f1/` copy of
the FQ1LIST. A bare column of Hz offsets (the usual form) and lists headed by
a single keyword — `O1`/`Hz`, `P`/`ppm`, `SFO` (absolute MHz) or `BF` — are
understood, as are comments and Windows line endings. Lists with a two-word
TopSpin header such as `sfo hz` or `bf ppm` are currently refused with
"frequency list unreadable" rather than misread. Without a list the
panel says so rather than plotting against row number. A series with fewer
rows than offsets is plotted against the offsets it has, with the missing
range named; more rows than offsets is refused, since the extras cannot be
matched to anything.

- **Measurement** — peak height is the default and usually correct. On 19F
  test data, repeated reference offsets scattered by 0.007 using height
  against 0.090 using the integral: a saturated peak leaves a drifting
  baseline that an integral accumulates without bound, far enough to drive
  I/I₀ negative.
- **Reference from** — offsets at least this far out are averaged to give
  I₀. *Automatic* picks the remote ones. Two or more give a scatter figure,
  which is a direct measure of the noise on every other point — include a
  couple of remote offsets in your list for this reason.
- **Fit deepest dip** — a Lorentzian on the points near the dip, reporting
  its centre in Hz and ppm from the carrier. A dip sitting on the carrier is
  flagged as likely direct saturation rather than exchange. Every other
  minimum clearing the sigma threshold is listed with its significance.
- **Error bars from spectrum noise** — one sigma per point, anchored to the
  spread of the repeated I0 references. A shaded band marks ±1 sigma.
- **Subtract fitted dip** — removes the fitted profile so direct-saturation
  wings stop hiding a smaller dip beside them. For locating a feature, not
  for quantifying it.
- **Fit two dips together** — fits the deepest dip and the best other
  candidate simultaneously, so the major dip's wings do not bias the minor
  depth. Reports both positions, their separation, and the minor dip's share
  of total depth. That share is a **depth ratio, not a population**: dip
  depth also depends on exchange rate, saturation field, `D18` and
  relaxation. Comparable between experiments run under identical conditions;
  not a substitute for Bloch-McConnell.
- **Zooming** — scroll to zoom X about the cursor, shift-scroll for Y,
  double-click to reset. The range boxes are a readout and follow the wheel;
  **Full range** also resets. The direct-saturation dip runs to near zero, so
  the baseline where a bound-state dip would sit is compressed — zooming Y to
  roughly 0.95–1.02 is usually what makes one visible.
- **Plot offset in ppm** — switches the x axis between ppm and Hz. The
  range boxes and any vertical markers are converted with it.

### Choosing the peak that is measured

The Z-spectrum is built from ONE window of the pseudo-2D rows: every row is
measured over **Peak centre ± Half-width**, and that value divided by I₀ is
one point.

- **Type it** — enter the shift in **Peak centre** (e.g. `-132.975`), set
  **Half-width (±)**, check the **Window** readout (range and point count),
  then click **Build Z-spectrum**. Typing does not rebuild by itself, and
  **Find peak** would overwrite your value with the peak nearest the carrier.
- **Pick from the list** — the **Resonances** list shows the peaks found in
  the least-saturated row. Double-click one to make it the main peak.
- **Picking with the mouse** on the 1D rows is not available yet; the panel
  does not display the rows themselves.

### Comparing several CEST experiments on one plot

Each overlaid curve is normalised to its OWN I₀, so experiments with
different gain, scans or concentration remain comparable. Entries are
labelled with the experiment, saturation field (CNST25) and D18.

1. **Open experiment…** and choose the first CEST expno folder (the numbered
   folder, not its parent), then **Build Z-spectrum**.
2. Right-click the plot → **Add CEST experiment to plot…**, or use the
   **Add experiment…** button under *Compare (overlaid Z-spectra)*. Choose
   the second expno folder.
3. Repeat for more. **Remove** drops the selected entries, **Clear all**
   removes them all; **Keep on plot** keeps the current curve before you load
   another experiment in its place.

Shortcuts: select several expnos in the browser and open CEST (the first is
loaded, the rest overlaid), or drag expnos from the browser onto the CEST
window.

Added experiments are measured with the CURRENT half-width, measurement,
reference and error-bar settings, on the peak nearest the current main peak.
If one cannot be added, the reason ("not a CEST experiment", "no FQ1LIST",
"could not load" — usually the wrong folder) appears in the notes box at the
top of the window.

Use this for the power series (30/60/100 Hz) and the partner-free control
from Part 7 of the 19F CEST manual — a real exchange feature moves
predictably with field and is absent from the control, and both are far
easier to judge on one axis. The x axis is the offset from EACH
experiment's own carrier, so compare experiments recorded with the same
O1P.

### Right-click menu, markers and saving

Right-click either CEST plot (on a Mac: two-finger click or Control-click).
The menu matches the main canvas:

- **Save image…** — same formats and writer as the main canvas (PNG, JPEG,
  TIFF, SVG, PDF, EPS, PS, PowerPoint; 300 dpi raster), exactly as zoomed.
  Also the **Save image…** button in the header, Ctrl+S / Cmd+S.
- **Copy image** — the same picture on the clipboard, to paste elsewhere.
- **Full range** (Z-spectrum) — back to the whole data range.
- **Add vertical / horizontal marker here**, **Remove nearest marker**,
  **Clear all markers** — pinned in data units and labelled with their value
  (ppm or Hz, I/I₀, ms), kept through zoom, rebuilds, overlays and saving,
  styled from Preferences like the main canvas.
- **Add CEST experiment to plot…**, **Keep current Z-spectrum on plot**,
  **Remove all overlays** (Z-spectrum).

A **crosshair** follows the pointer on both CEST plots, with its x and y
values printed at the frame, as on the main canvas. It is not saved in
images.

Scroll the wheel over the plot to zoom x about the cursor; hold Shift to
zoom y; **drag with the left button to move the view**; double-click to
reset. The range boxes follow.

### Carrier (O1P) and the offset axis

The x axis is the saturation offset from the **carrier**, i.e. the
transmitter position O1P, not from the observed peak. The carrier in ppm is
computed as (SFO1 − SF)/SF, so it stays correct after re-referencing with SR.
Offsets are converted between Hz and ppm with SFO1. A check that both are
right: the direct-saturation dip must be fitted at the peak's own offset from
the carrier (shown in the notes box and the resonance list).

### Working with several resonances

**Find peak** picks the resonance nearest the carrier — the one the
saturation offsets are measured from, and normally the one you want. The
**peak list** below shows everything found, with each peak's offset from the
carrier. The main peak is marked and always measured; tick another to add
its Z-spectrum to the plot as a dashed curve, or double-click to make it the
main peak instead. **Peak centre** stays freely editable if the detector
misses one (see *Choosing the peak that is measured*).

Note that the carrier and the observed peak are different things. The peak
is where you measure intensity; the carrier is the zero of the saturation
axis. If they differ, the direct-saturation dip appears off-centre — a
0.137 ppm difference put it at +78 Hz on the test data. Setting O1P exactly
on the resonance avoids this.

**detect above N x noise** controls how many peaks are listed. There is no
universal setting: on one sample the main peak was 55x noise and a plausible
second resonance only 6x. Lower it to look for weak resonances, raise it
when the list fills with baseline ripple.

### Hunting a bound-state dip

1. Shift-scroll to about 0.95–1.02 in y so the baseline fills the plot.
2. Tick **Subtract fitted dip** to flatten the direct-saturation wings.
3. Read the candidate list. Three sigma is worth following up, five is
   convincing.
4. Confirm it: a real exchange feature persists in a repeat, moves
   predictably with saturation field, and is absent from a partner-free
   control. Direct saturation sits on the carrier; a bound state does not.

If nothing clears the threshold, the limit is noise rather than the tool.
More scans, longer `D18`, or higher concentration lower the sigma figure,
and the candidate list will follow.

This locates dips; it does not measure exchange. Turning a centre and depth
into kex and a populated fraction needs Bloch-McConnell fitting against
several saturation fields, which is not attempted.

## PP window (peak picking)

**PP…** on the toolbar, next to TRACT…, or **File → PP (peak picking)…**, picks the peaks of one
processed 2D or 3D spectrum: the 2D selected in **Loaded spectra**. When no 2D
is on the plot, the 2D or 3D selected in the explorer is opened. While the
window is open it follows the selection in Loaded spectra, and **Spectrum** at
its top switches between the plotted spectra and those opened in it; each keeps
its corrections until HelSpin is closed. An experiment can also be dragged in
from the explorer (a 3D, for example), and **Open…** reads Bruker folders, NMRPipe
spectra stored in one file, and XEASY spectra (`.16` with its `.param`). The
spectrum must already be processed (`2rr` or `3rrr`).

Picking starts by itself. It takes a few seconds for a 2D and up to about a
minute for a 3D, and can be stopped.

- **Least score** decides how sure a peak must be. HelSpin finds it for each
  spectrum (**Auto**). Move the slider to change it: left gives more peaks,
  including doubtful ones; right gives only the surest. Tick **Auto** to return
  to the value found. It acts at once, and peak numbers do not change.
- **From contours**, beside Height / noise, sets it by eye: turn the wheel until
  the map shows no noise, then press it. Peaks lower than the lowest contour are
  left out. Turning the wheel later does not change the peaks; press it again for
  that. Least score still applies, so a doubtful peak can stay out although the
  map shows it. Peaks you added, moved or kept by hand stay. Not for a 3D, which has no map.
- **Height / noise**, **Sign** and **Leave out** (a range of the direct
  dimension, for example around water) also act at once. Only positive peaks
  are shown unless Sign says otherwise.
- **Method** chooses how peaks are found:
  - *MR-Ai (recommended)*.
  - *ARTINA*: every maximum is judged by the peak picking network of ARTINA
    (Klukowski, Riek and Güntert, Nat. Commun. 13, 6151 (2022)). For spectra of
    proteins detected on 1H. See below.
  - *DEEP Picker*: a separate program (Li et al., Nat. Commun. 12, 5229 (2021))
    for 2D spectra. It also finds overlapped peaks that are only a shoulder on
    a stronger one. See below.
  - *Everything above the noise*: every maximum, without any judgement.

**ARTINA needs its trained model once.** HelSpin may not include it. The first
time you choose ARTINA, HelSpin asks: **Download** fetches it from its authors at
nmrtist.org (about 20 MB); **Choose file…** takes `ARTINA_peak_picking.zip` or a
`fold_1.h5` you already have. Their terms allow non-commercial use and do not
allow passing the model on. Please cite the paper when you use it.

ARTINA takes longer than MR-Ai: about 10 to 20 seconds for a 2D, and up to
about two minutes for a 3D. It judges the 4000 strongest maxima; the window says when
there were more. **Auto** is a fixed 0.90 here. Because the lists of the two
methods come from different networks, **Peak lists** in the main window
shows where they disagree.

**DEEP Picker has to be installed once.** The first time you choose it, HelSpin
asks: **Install** fetches its source code from its authors (github.com) and the
Eigen library (gitlab.com), 16 MB in all, and compiles it on your computer, which
takes about a minute. This needs a C++ compiler: on a Mac, Apple's command line
tools (in Terminal: `xcode-select --install`). **Choose file…** takes a
`deep_picker` program you already have. It is under GPL 3.0 and not part of
HelSpin. It takes a few seconds per 2D. Its score in HelSpin is its own confidence,
lowered for peaks close to the noise. Check its weak peaks: it takes more noise
than MR-Ai.

![The PP window](docs/img/pp_window.png)

The map is HelSpin's own plot and is used the same way: the wheel changes the
contour height; with **X zoom** or **Y zoom** on, the wheel zooms and a box can
be dragged; **Full** shows everything. When the spectrum is also on the main
plot, this window always shows the one selected in Loaded spectra, and starts
with the same range and contours. From there each window has its own: zoom in on
one peak here while the main window shows everything. Tick **Follow main zoom**
to keep range and contours the same in both; HelSpin remembers the choice.

Found peaks are red **+**, peaks added or moved by hand red **×**, and selected
ones have an orange ring. Grey **+** are doubtful places that just missed the
least score: they are not in the list. **Double-click a grey one to confirm it**;
it turns red and is in the list (**Doubtful** hides the grey ones). **Scores** writes the score beside each peak, **Numbers** its
number or label. Peaks are corrected only in this window:

| | |
|---|---|
| Double-click, or **hp** in the right-click menu | add a peak at the nearest top |
| Ctrl+drag a peak (Mac: Cmd+drag) | move it exactly there |
| **mp** in the right-click menu, then click | move that peak to the click; Esc: leave it |
| **np** in the right-click menu, or **To top (np)** | move that peak, or all selected ones, to the nearest highest point, at most three peak widths away; a top that already has a peak is not used |
| Click, Ctrl+click (Mac: Cmd+click) | select a peak, select several |
| Delete, or **dp** in the right-click menu | remove the selected peaks, or that peak |
| Ctrl+Z | undo the last correction |
| Double-click a table row | centre the map on that peak |

A 3D is listed in the table and not drawn.

#### Adapt: take a list to the next titration point

Some peaks move far in a titration and others not at all. Instead of picking every
point anew, carry the list along, with the same numbers and labels:

1. Open the next spectrum in PP and press **Start from list…**. It offers the
   spectra open in PP, the lists in the sample's folder, and any other file.
2. Press **Adapt: Region…**, or right-click and **Adapt region…**, and drag a box
   around some peaks. Each goes to the peak top near it. **Selected** and **All** do
   the same for the selected peaks or for every peak.
3. Look at the peaks marked with a violet diamond: **Next to check** shows one
   after the other, and the table says why (From column). Correct them with mp, np
   or Ctrl/Cmd and drag, or press **Right as it is**.
4. **Save list…** suggests the next number. Go on with the next spectrum.

![Adapt in the PP window](docs/img/pp_adapt.png)

- The peaks are placed together, so two never land on one top, and a peak does not
  take the one its neighbour needs.
- **up to** is how far a peak may go, in ppm of 1H. 15N counts 0.14 times and 13C
  0.25 times as much: 0.10 allows 0.7 ppm in 15N.
- **Region…** and **Selected** look further for a peak that has no free top so near:
  up to five times as far, for a top of like height. Such a peak is always marked.
  **All** keeps to **up to**.
- Adapt works on the peaks as they are in the window; nothing has to be saved first.
  A peak you moved away by hand goes back to its top too.
- Tops lower than **Height / noise** do not count.
- A peak stays where it is, and is marked, when there is no top in reach (it may
  have broadened away) or when another peak took the top. The line below the map says
  so, with the distance to the nearest free top. Also marked: a long move,
  a much weaker top, and a place where another top is as close.
- One **Undo** takes back the whole step.

Check crowded places even without a mark. On a made-up titration of a real HSQC
(five steps, a third of the peaks moving 0.05 ppm on average) 92 of 100 peaks
ended in the right place, and about 1 in 100 was wrong without a mark. Most of the
others had run into another peak, so there was no top of their own.
Small concentration steps help.

**Save list…** writes the peaks shown, for CYANA / XEASY (`.peaks`), Sparky
(`.list`), TopSpin (`.xml`), as a table (`.csv`) or as HelSpin's own file
(`.json`). The Bruker pulse program, nuclei and field are written too, except in
Sparky lists, which have no place for them.

For a **titration or temperature series**, tick **Point of a titration or
temperature series** when you save. HelSpin suggests the next number (01, 02, 03 …);
ligand, protein and temperature are written in the list. The
temperature comes from the spectrum (TE). Every field can stay empty. The number
is put in front of the file name, `02_sample_31.peaks`, and a `.peaks` list
begins with comment lines:

```
# Picked from sample/31
# Point 2; ligand 50 uM; protein 100 uM; temperature 298 K
```

Peaks are unassigned; a typed label is written as a comment or an
annotation. 

**For Bruker Dynamics Center**, press **For Dynamics Center** in the Save list
dialog. This writes `peaklist.xml` into the spectrum's own folder (`pdata/1`), where
Dynamics Center finds it with "use peak list at spectrum". For another spectrum,
such as a pseudo-3D T1 or T2 series, choose "use any other peak list" there and give
this file. HelSpin asks before it replaces a list of TopSpin or Dynamics Center, and keeps
the old one as `peaklist_before_helspin_1.xml`. Dynamics Center needs residues for
its plots: a label such as `G10` is written as it expects, `10GlyN/10GlyH` (in
15N-1H spectra). Atoms can be given too: `W43NE1-HE1`. Peaks without a label stay unnamed.
To save elsewhere, use **Save as…** with the type "Bruker Dynamics Center".

To compare lists, use Peak lists in the main window. For a 3D, or a
spectrum that is not on the main plot, **Compare…** here counts what agrees with
another `.peaks` or `.json` list, and shows it on a 2D as green squares.

### Peak lists in the main window

The PP window is for making one list; the main window shows several at once.
With a 2D on the plot, **Peak lists** appears below Loaded spectra.

![Peak lists on the main plot](docs/img/peak_lists.png)

- **Each method you pick with in PP has its own row.** The one open in PP follows
  your corrections; the others stay as they were. So pick with MR-Ai, then
  choose ARTINA or DEEP Picker in PP, and both are on the plot.
- **Saved lists appear by themselves** (`.peaks` and HelSpin `.json`) when they lie
  in the sample's folder or the experiment's and belong to a spectrum on the plot. HelSpin goes by what
  the list says it was picked from, else by the experiment number in its name:
  `GB1_30.peaks` belongs to experiment 30. The newest is ticked if the spectrum
  shows no other list. **Refresh All** looks again.
- **Lists of a series** are named by number and concentration, `01, 50 µM`, and
  stand in the order of their numbers. Point at one to see its whole header.
- **Add…** shows a saved list from anywhere else on the spectrum selected in
  Loaded spectra.
- The tick switches a list on and off. Each has its own colour and mark;
  **Colour** changes the colour. With more than one list, the plot has a key
  (hidden with **Labels**), also in saved and copied images.
- **Select two lists of one spectrum** to see how many peaks are in both and how
  many only in one. With just two ticked, that is shown without selecting.
- **Numbers** writes the labels or numbers beside the peaks.
- With several spectra on the plot, each list stays on its own spectrum. Take a
  spectrum off and its lists go with it; they return when it is plotted again.

Peaks cannot be changed on this plot. HelSpin remembers added lists, ticks, colours
and lists you removed for the next start. Peaks that were never saved are gone
when HelSpin closes: use **Save list…** in PP.

**Keep as checked** copies the spectrum and its peaks into HelSpin's own folder
once you have corrected them, with the pulse program, nuclei and field, as training material for later versions. The
picker does not learn from them yet.

How good it is: on spectra of three proteins with expert-edited lists, each
protein scored by a picker that had not seen it, the best agreement (F1) was
0.94 to 0.96 for the 15N HSQCs. 3D spectra are harder, and noisy ones clearly
worse: check them. In a 2D, a weak peak among strong ones can score below
the value found: lower Least score to see it. On very noisy spectra Auto finds
far more of the peaks than a fixed value, but also lets some noise through. Spectra of other kinds have not been tested.

ARTINA on the same spectra, also scored by a model that had not seen the
protein: about as good as MR-Ai in 3D (mean average precision 0.78, MR-Ai 0.80)
and less good in 15N HSQCs (0.93, MR-Ai 0.98).

DEEP Picker on the three 15N HSQCs: 0.96. With Auto it found 93 of the 99 peaks that
lie close to another one, but also more false peaks than MR-Ai.

---

## TRACT window

**File → TRACT…** estimates the rotational correlation time τc from a
**tractf3gpphwg** experiment (Lee et al. 2006): the 15N α and β spin states
relax at different rates, η = (R_fast − R_slow)/2, and η gives τc. It is the
standalone TRACT tool (tract_core.py / tract_gui.py) built into HelSpin, with
the same settings and the same numbers.

A **TRACT…** button appears on the toolbar, next to CEST…, while the spectrum
**selected on the plot** was recorded with a TRACT pulse program (any name
containing "tract"); for other spectra it is not shown. **File → TRACT…** does
the same, and is also active for a single TRACT experiment selected in the
explorer — so raw TRACT data that was never processed (no pdata to plot) can be
analysed too. In the window, **Open…** chooses an experiment, and experiments
can be dragged in from the explorer.

With several TRACT experiments, **TRACT…** opens the one you added or clicked
last, in Loaded spectra or in the explorer. Which one is shown is in the first
bold line of the window and in the figure title: sample/number, temperature,
field and number of scans (GB1/12, 284 K, 600 MHz, NS 32). The
temperature is TE from that experiment's acqus: the temperature that was set,
not one measured in the sample.

The window reads the raw `ser`, the `vdlist` (or `lists/vd/<VDLIST>` in
TopSpin 5) and acqus, and works on its own thread: HelSpin stays usable while
it reads and fits.

- **Analyse** (bottom of the settings, Ctrl+R / ⌘R) recalculates everything
  with the settings as shown, including a number typed but not yet confirmed:
  processing, peak picking, every fit and the Monte Carlo start again from the
  FIDs, and the plots on every tab, the per-peak table and the report are
  redrawn. Choices
  (parameter set, mode, size, automatic p0) also apply at once, and a number
  box applies on Enter. A parameter set, field or S² change re-calculates τc
  only and is immediate; processing and integration changes re-fit.
- Numbers can be typed with a decimal point or a decimal comma, whatever the
  system language; in the S² and baseline-node lists, separate values with
  ";" or spaces when using decimal commas (0,9; 0,85).
- The line under the result states the model it was computed with (CSA, θ,
  r(NH), field) and the run number and time, so every Analyse is visible
  even when the numbers do not change.
- Pressing **TRACT…** again for the experiment already open only brings the
  window forward; your edits stay. **Reload** reads it again.
- **Reload** reads ser and the vd list again — e.g. while the experiment is
  still acquiring (an incomplete last FID is ignored, with a note).
  **vd list…** uses another list.
- **Processing**: line broadening, size, automatic or manual p0, p1, group
  delay (from acqus GRPDLY).
- **Integration**: *Peak windows* (the strongest peaks in the range, each
  integrated over ± half window with a local baseline) or *Region* (the whole
  range, with optional baseline nodes). S/N is reported for peak windows.
- **τc model**: field (BF1 by default), the 15N CSA parameter set (Yao 2010
  all residues / β-strand / α-helix, or the TRACT paper values; editing a
  value makes it Custom), a list of S² values — the first is used for the
  plots, the per-peak table and the sliding window — and the number of
  Monte-Carlo samples for the τc error.

Tabs: **Overview** (one figure with two panels: the decays of the 1st and 2nd
FID of each pair with the fits, and a stack of spectra with the integration
windows), **Spectra** (shortest
and longest delay), **Per peak** (R, η and τc for each peak window),
**Sliding window** (τc along the amide region) and **Report** (the text
summary, also the header of the CSV). Notes below the result say when
something needs checking — e.g. the 2nd FID decaying faster than the 1st.

Each plot has the same right-click menu as the CEST plots: **Save image…**
(PNG, JPEG, TIFF, SVG, PDF, EPS, PS, PowerPoint), **Copy image** and markers.
The spectra plots zoom with the wheel (Shift: vertical) and pan with a drag.
**Save image…** in the window saves the Overview, the shortest-delay spectrum
or the sliding-window plot, depending on the tab. **Export CSV…** writes the
decays and the per-peak table.

The Overview is saved and copied as one figure, always 12 × 4.6 inches
whatever the window size, so figures of different experiments have the same
layout. It is drawn by the standalone tool's own code, so it is the same figure
tract_core and tract_gui made. HelSpin adds the words needed to compare
experiments: the experiment number, the temperature, the ¹H field and the number
of scans in the title
(298 K, 400 MHz, NS 32, from acqus TE, the Field box and NS), which FID of the
pair is **fast** and which **slow** (from the fitted rates), the first delay and
what was integrated on the y axis, and what the grey bands are. Your zoom and
markers are kept. To save one half, right-click it and choose **Save this panel
only…** or **Copy this panel only** (6 × 4.6 inches).
