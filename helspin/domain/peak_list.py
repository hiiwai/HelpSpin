"""Peak lists: the peaks of one spectrum, their text formats, and edits.

A list knows each dimension's nucleus and keeps its peaks in the order
(indirect ..., direct), as the spectrum matrix does. Formats differ in order
and are converted when written and read.

Every peak has an ``ident`` that never changes and is never reused, so the
same peak can be followed from one spectrum to the next in a titration.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from xml.sax.saxutils import escape, quoteattr

AUTO, HAND = "auto", "hand"


class PeakListError(ValueError):
    """A peak list that cannot be read, with the reason."""


@dataclass
class Peak:
    ident: int
    ppm: tuple[float, ...]                    # (indirect ..., direct)
    height: float = 0.0
    score: float = math.nan                   # 0..1; NaN when not judged
    origin: str = AUTO                        # found, or added by hand
    label: str = ""


@dataclass
class PeakList:
    nuclei: tuple[str, ...]                   # ("15N", "1H"), direct last
    peaks: list[Peak] = field(default_factory=list)
    noise: float = 0.0
    spectrum: str = ""                        # where it was picked
    pulse_program: str = ""                   # Bruker PULPROG: the kind of spectrum
    mhz: tuple[float, ...] = ()               # of each nucleus

    @property
    def ndim(self) -> int:
        return len(self.nuclei)

    def next_ident(self) -> int:
        return max((p.ident for p in self.peaks), default=0) + 1

    def experiment(self) -> str:
        """One line for formats with no place of their own for this. The
        nuclei and field are there because laboratories rename programs."""
        if not self.pulse_program:
            return ""
        nuclei = ", ".join(f"{n} {f:.3f} MHz" for n, f in
                           zip(self.nuclei, self.mhz, strict=True)) if self.mhz else ""
        return f"PULPROG {self.pulse_program}" + (f" ({nuclei})" if nuclei else "")

    def sorted_by_score(self) -> list[Peak]:
        return sorted(self.peaks, key=lambda p: (
            -p.score if math.isfinite(p.score) else -2.0, -abs(p.height)))


# -- HelSpin's own format: everything, losslessly --------------------------


def to_json(peaks: PeakList) -> str:
    data = asdict(peaks)
    for p in data["peaks"]:
        if not math.isfinite(p["score"]):
            p["score"] = None
    return json.dumps({"format": "helspin-peaks-1", **data}, indent=1)


def from_json(text: str) -> PeakList:
    try:
        data = json.loads(text)
        if data["format"] != "helspin-peaks-1":
            raise PeakListError(f"unknown peak list format {data['format']!r}")
        found = PeakList(tuple(data["nuclei"]), [], float(data["noise"]),
                         str(data["spectrum"]), str(data.get("pulse_program", "")),
                         tuple(map(float, data.get("mhz", ()))))
        for p in data["peaks"]:
            score = math.nan if p["score"] is None else float(p["score"])
            found.peaks.append(Peak(int(p["ident"]), tuple(map(float, p["ppm"])),
                                    float(p["height"]), score, str(p["origin"]),
                                    str(p["label"])))
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise PeakListError(f"not a HelSpin peak list ({exc})") from None
    return found


# -- XEASY / CYANA ----------------------------------------------------------


def _atom_names(nuclei: Sequence[str]) -> list[str]:
    """INAME labels: 1H -> HN when it pairs with 15N, else the element."""
    has_n = any("N" in n for n in nuclei)
    names = []
    for i, nucleus in enumerate(nuclei):
        element = re.sub(r"[^A-Za-z]", "", nucleus) or "X"
        if element == "H" and has_n and i == len(nuclei) - 1:
            element = "HN"
        while element in names:
            element += "2"
        names.append(element)
    return names


def to_xeasy(peaks: PeakList) -> str:
    """CYANA / XEASY .peaks: w1 is the direct dimension, then the others."""
    order = [peaks.ndim - 1, *range(peaks.ndim - 1)]
    names = _atom_names(peaks.nuclei)
    lines = [f"# Number of dimensions {peaks.ndim}"]
    lines += [f"#INAME {i + 1} {names[d]}" for i, d in enumerate(order)]
    if peaks.pulse_program:
        lines.append(f"# {peaks.experiment()}")
    for p in peaks.peaks:
        shifts = " ".join(f"{p.ppm[d]:7.3f}" for d in order)
        zeros = " ".join(["0"] * peaks.ndim)
        line = (f"{p.ident:5d} {shifts} 1 U {p.height:10.3e} 0.00e+00 e 0 {zeros}")
        lines.append(line + (f" # {p.label}" if p.label else ""))
    return "\n".join(lines) + "\n"


def from_xeasy(text: str, nuclei: Sequence[str],
               limits: Sequence[tuple[float, float]]) -> PeakList:
    """Read a .peaks file onto a spectrum with these nuclei and ppm ranges.

    The columns may be in any order. They are matched to the spectrum by
    #INAME where that decides it and by which order puts most peaks inside
    the spectrum where it does not (two 13C dimensions, no header).
    """
    from itertools import permutations

    n = len(nuclei)
    rows: list[tuple[int, list[float], float, str]] = []
    names: dict[int, str] = {}
    program = ""
    for line in text.splitlines():
        header = re.match(r"#\s*INAME\s+(\d+)\s+(\S+)", line)
        if header:
            names[int(header[1]) - 1] = header[2]
            continue
        kind = re.match(r"#\s*PULPROG\s+(\S+)", line)
        if kind:
            program = kind[1]
        dims = re.match(r"#\s*Number of dimensions\s+(\d+)", line)
        if dims and int(dims[1]) != n:
            raise PeakListError(f"a {dims[1]}D peak list cannot be used on a {n}D")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        body, _, comment = line.partition("#")
        parts = body.split()
        try:
            ident = int(parts[0])
            shifts = [float(x) for x in parts[1:1 + n]]
            if len(shifts) < n or len(parts) < n + 4:
                continue                       # continuation: more assignments
            height = float(parts[n + 3])
        except (ValueError, IndexError):
            continue
        rows.append((ident, shifts, height, comment.strip()))
    if not rows:
        raise PeakListError("no peaks found in the file")

    def element(name: str) -> str:
        letters = re.sub(r"[^A-Za-z]", "", name).upper()
        return letters[:1]

    def fitness(order: Sequence[int]) -> tuple[int, int]:
        # order[d] is the file column of spectrum dimension d
        named = sum(element(names.get(order[d], "")) == element(nuclei[d])
                    for d in range(n))
        inside = sum(all(min(lim) <= s[order[d]] <= max(lim)
                         for d, lim in enumerate(limits)) for _, s, _, _ in rows)
        return named, inside

    best = max(permutations(range(n)), key=fitness)
    found = PeakList(tuple(nuclei), pulse_program=program)
    used: set[int] = set()
    for ident, shifts, height, comment in rows:
        if ident in used:
            ident = max(used) + 1
        used.add(ident)
        found.peaks.append(Peak(ident, tuple(shifts[best[d]] for d in range(n)),
                                height, math.nan, HAND, comment))
    return found


# -- Sparky, CSV, TopSpin ---------------------------------------------------


def to_sparky(peaks: PeakList) -> str:
    head = "      Assignment " + " ".join(f"{f'w{i + 1}':>10}" for i in range(peaks.ndim))
    lines = [head + "   Data Height", ""]
    for p in peaks.peaks:
        name = re.sub(r"\s+", "_", p.label) or "-".join("?" * peaks.ndim)
        shifts = " ".join(f"{x:10.3f}" for x in p.ppm)
        lines.append(f"{name:>16} {shifts} {p.height:13.0f}")
    return "\n".join(lines) + "\n"


def to_csv(peaks: PeakList) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    top = peaks.ndim
    writer.writerow(["peak", *[f"F{i + 1} {n} (ppm)" for i, n in enumerate(peaks.nuclei)],
                     "height", "height / noise", "score", "origin", "label",
                     "pulse program", "MHz"])
    for p in peaks.peaks:
        score = f"{p.score:.3f}" if math.isfinite(p.score) else ""
        snr = f"{abs(p.height) / peaks.noise:.1f}" if peaks.noise > 0 else ""
        writer.writerow([p.ident, *[f"{p.ppm[d]:.4f}" for d in range(top)],
                         f"{p.height:.6g}", snr, score, p.origin, p.label,
                         peaks.pulse_program, " ".join(f"{f:.3f}" for f in peaks.mhz)])
    return out.getvalue()


def to_topspin(peaks: PeakList) -> str:
    """peaklist.xml, which TopSpin reads from a procno folder."""
    n = peaks.ndim
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<PeakList>", f"  <PeakList{n}D>",
             f'    <PeakList{n}DHeader creator="HelSpin" '
             f"source={quoteattr(peaks.spectrum)}>",
             f"      <PeakPickDetails>{escape(peaks.experiment())}</PeakPickDetails>",
             f"    </PeakList{n}DHeader>"]
    for p in peaks.peaks:
        at = " ".join(f'F{i + 1}="{x:.5f}"' for i, x in enumerate(p.ppm))
        note = f" annotation={quoteattr(p.label)}" if p.label else ""
        lines.append(f'    <Peak{n}D {at}{note} intensity="{p.height:.6g}" type="0"/>')
    lines += [f"  </PeakList{n}D>", "</PeakList>"]
    return "\n".join(lines) + "\n"


WRITERS = {
    "CYANA / XEASY (*.peaks)": (".peaks", to_xeasy),
    "Sparky (*.list)": (".list", to_sparky),
    "CSV table (*.csv)": (".csv", to_csv),
    "TopSpin (*.xml)": (".xml", to_topspin),
    "HelSpin (*.json)": (".json", to_json),
}


def match(a: PeakList, b: PeakList, scale: Sequence[float],
          reach: float = 1.0) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Pair two lists of one spectrum: (pairs of idents, only in a, only in b).

    Closest pairs first, each peak once, none further apart than ``reach``
    peak widths (``scale`` is the width per dimension in ppm).
    """
    close = []
    for p in a.peaks:
        for q in b.peaks:
            if abs(p.ppm[-1] - q.ppm[-1]) > reach * scale[-1]:
                continue
            far = math.dist([x / s for x, s in zip(p.ppm, scale, strict=True)],
                            [x / s for x, s in zip(q.ppm, scale, strict=True)])
            if far <= reach:
                close.append((far, p.ident, q.ident))
    left, right = {p.ident for p in a.peaks}, {q.ident for q in b.peaks}
    pairs = []
    for _far, i, j in sorted(close):
        if i in left and j in right:
            left.discard(i)
            right.discard(j)
            pairs.append((i, j))
    return pairs, sorted(left), sorted(right)
